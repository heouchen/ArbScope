from __future__ import annotations

import json
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from .config import EventMapping, PredictionMarketConfig, RiskConfig, RuntimeConfig
from .models import PredictionMarketOpportunity, PredictionMarketQuote, min_data_quality
from .prediction import SpreadPredictor


class PredictionMarketDataProvider(ABC):
    def __init__(self, market: PredictionMarketConfig) -> None:
        self.market = market

    @abstractmethod
    def fetch_quotes(self) -> list[PredictionMarketQuote]:
        raise NotImplementedError


class StaticPredictionMarketProvider(PredictionMarketDataProvider):
    def fetch_quotes(self) -> list[PredictionMarketQuote]:
        observed_at = datetime.now(tz=UTC)
        quotes = self.market.source.get("quotes")
        if not isinstance(quotes, list):
            raise ValueError(f"static prediction source for {self.market.name} must define quotes")
        return [self._quote_from_dict(item, observed_at) for item in quotes]

    def _quote_from_dict(
        self, item: dict[str, Any], observed_at: datetime
    ) -> PredictionMarketQuote:
        return PredictionMarketQuote(
            platform=self.market.name,
            event_id=str(item["event_id"]),
            question=str(item.get("question", item["event_id"])),
            outcome=str(item["outcome"]).upper(),
            bid=float(item["bid"]),
            ask=float(item["ask"]),
            bid_size=float(item.get("bid_size", item.get("size", 0.0))),
            ask_size=float(item.get("ask_size", item.get("size", 0.0))),
            fee_bps=self.market.fee_bps,
            slippage_bps=self.market.slippage_bps,
            latency_ms=self.market.latency_ms,
            url=str(item.get("url", self.market.url)),
            outcome_count=int(item.get("outcome_count", 2)),
            market_id=str(item.get("market_id", item.get("event_id", ""))),
            outcome_id=str(item.get("outcome_id", item.get("outcome", ""))).upper(),
            data_quality=str(item.get("data_quality", "top_of_book" if item.get("size", item.get("ask_size", 0.0)) else "partial")),
            bid_levels=_levels(item.get("bid_levels")),
            ask_levels=_levels(item.get("ask_levels")),
            observed_at=observed_at,
        )


class PolymarketGammaProvider(PredictionMarketDataProvider):
    """Read-only Polymarket Gamma market metadata and prices."""

    def fetch_quotes(self) -> list[PredictionMarketQuote]:
        source = self.market.source
        base_url = str(source.get("base_url", "https://gamma-api.polymarket.com")).rstrip("/")
        clob_base_url = str(source.get("clob_base_url", "https://clob.polymarket.com")).rstrip("/")
        timeout = float(source.get("timeout_seconds", 5.0))
        default_size = float(source.get("default_size", 1000.0))
        fetch_order_books = bool(source.get("fetch_order_books", False))
        observed_at = datetime.now(tz=UTC)
        quotes: list[PredictionMarketQuote] = []
        for item_config in source.get("markets", []):
            slug = str(item_config.get("slug", ""))
            market_id = str(item_config.get("id", ""))
            if slug:
                url = f"{base_url}/markets?slug={urllib.parse.quote(slug)}"
            elif market_id:
                url = f"{base_url}/markets/{urllib.parse.quote(market_id)}"
            else:
                raise ValueError("polymarket_gamma market entries need slug or id")
            payload = self._request_json(url, timeout)
            market = _first_market(payload)
            event_id = str(item_config.get("event_id", market.get("conditionId") or slug or market_id))
            question = str(item_config.get("question", market.get("question", event_id)))
            outcomes = _json_array(market.get("outcomes"))
            token_ids = _json_array(market.get("clobTokenIds"))
            order_books = {}
            if fetch_order_books:
                for token_id in token_ids:
                    if not token_id:
                        continue
                    book_url = f"{clob_base_url}/book?token_id={urllib.parse.quote(str(token_id))}"
                    order_books[str(token_id)] = self._request_json(book_url, timeout)
            quotes.extend(
                _polymarket_quotes(
                    platform=self.market.name,
                    event_id=event_id,
                    market_id=str(market.get("conditionId") or market_id or slug),
                    question=question,
                    outcomes=outcomes,
                    token_ids=token_ids,
                    order_books=order_books,
                    best_bid=market.get("bestBid"),
                    best_ask=market.get("bestAsk"),
                    default_size=default_size,
                    fee_bps=self.market.fee_bps,
                    slippage_bps=self.market.slippage_bps,
                    latency_ms=self.market.latency_ms,
                    url=str(market.get("url", item_config.get("url", self.market.url))),
                    observed_at=observed_at,
                )
            )
        return quotes

    def _request_json(self, url: str, timeout: float) -> Any:
        return _request_json(url, timeout)


class KalshiMarketsProvider(PredictionMarketDataProvider):
    """Read-only Kalshi public market data parser."""

    def fetch_quotes(self) -> list[PredictionMarketQuote]:
        source = self.market.source
        base_url = str(source.get("base_url", "https://api.elections.kalshi.com/trade-api/v2")).rstrip(
            "/"
        )
        timeout = float(source.get("timeout_seconds", 5.0))
        default_size = float(source.get("default_size", 1000.0))
        fetch_order_books = bool(source.get("fetch_order_books", False))
        observed_at = datetime.now(tz=UTC)
        market_configs = source.get("markets", [])
        if not isinstance(market_configs, list) or not market_configs:
            raise ValueError("kalshi_markets source must define markets")
        tickers = [str(item["ticker"]) for item in market_configs]
        url = f"{base_url}/markets?tickers={urllib.parse.quote(','.join(tickers))}"
        payload = self._request_json(url, timeout)
        items = payload.get("markets") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            raise ValueError("Kalshi markets response must contain a markets list")

        metadata = {str(item["ticker"]): item for item in market_configs}
        quotes: list[PredictionMarketQuote] = []
        for item in items:
            ticker = str(item.get("ticker"))
            meta = metadata.get(ticker, {})
            event_id = str(meta.get("event_id", ticker))
            question = str(meta.get("question", item.get("title", event_id)))
            if fetch_order_books:
                book_url = f"{base_url}/markets/{urllib.parse.quote(ticker)}/orderbook"
                orderbook = self._request_json(book_url, timeout)
                quotes.extend(
                    _kalshi_orderbook_quotes(
                        platform=self.market.name,
                        event_id=event_id,
                        market_id=ticker,
                        question=question,
                        orderbook=orderbook,
                        default_size=default_size,
                        fee_bps=self.market.fee_bps,
                        slippage_bps=self.market.slippage_bps,
                        latency_ms=self.market.latency_ms,
                        url=str(meta.get("url", self.market.url)),
                        observed_at=observed_at,
                    )
                )
                continue
            yes_bid = _cents_or_decimal(item.get("yes_bid"))
            yes_ask = _cents_or_decimal(item.get("yes_ask"))
            no_bid = _cents_or_decimal(item.get("no_bid"))
            no_ask = _cents_or_decimal(item.get("no_ask"))
            if no_bid is None and yes_ask is not None:
                no_bid = 1 - yes_ask
            if no_ask is None and yes_bid is not None:
                no_ask = 1 - yes_bid
            if yes_bid is None or yes_ask is None or no_bid is None or no_ask is None:
                continue
            quotes.extend(
                [
                    PredictionMarketQuote(
                        platform=self.market.name,
                        event_id=event_id,
                        question=question,
                        outcome="YES",
                        bid=yes_bid,
                        ask=yes_ask,
                        bid_size=default_size,
                        ask_size=default_size,
                        fee_bps=self.market.fee_bps,
                        slippage_bps=self.market.slippage_bps,
                        latency_ms=self.market.latency_ms,
                        url=str(meta.get("url", self.market.url)),
                        outcome_count=2,
                        market_id=ticker,
                        outcome_id="YES",
                        data_quality="top_of_book",
                        observed_at=observed_at,
                    ),
                    PredictionMarketQuote(
                        platform=self.market.name,
                        event_id=event_id,
                        question=question,
                        outcome="NO",
                        bid=no_bid,
                        ask=no_ask,
                        bid_size=default_size,
                        ask_size=default_size,
                        fee_bps=self.market.fee_bps,
                        slippage_bps=self.market.slippage_bps,
                        latency_ms=self.market.latency_ms,
                        url=str(meta.get("url", self.market.url)),
                        outcome_count=2,
                        market_id=ticker,
                        outcome_id="NO",
                        data_quality="top_of_book",
                        observed_at=observed_at,
                    ),
                ]
            )
        return quotes

    def _request_json(self, url: str, timeout: float) -> Any:
        return _request_json(url, timeout)


class PredictionMarketArbitrageDetector:
    def __init__(
        self,
        runtime: RuntimeConfig,
        risk: RiskConfig,
        predictor: SpreadPredictor,
        event_mappings: tuple[EventMapping, ...] = (),
    ) -> None:
        self.runtime = runtime
        self.risk = risk
        self.predictor = predictor
        self.mapped_event_ids = {mapping.event_id for mapping in event_mappings}

    def detect(
        self, quotes: list[PredictionMarketQuote], observed_at: datetime
    ) -> list[PredictionMarketOpportunity]:
        opportunities: list[PredictionMarketOpportunity] = []
        opportunities.extend(self._detect_same_outcome_spreads(quotes, observed_at))
        opportunities.extend(self._detect_complete_sets(quotes, observed_at))
        opportunities.sort(
            key=lambda item: (item.estimated_profit_usd, item.confidence, item.net_edge_bps),
            reverse=True,
        )
        return opportunities

    def _detect_same_outcome_spreads(
        self, quotes: list[PredictionMarketQuote], observed_at: datetime
    ) -> list[PredictionMarketOpportunity]:
        by_position: dict[str, list[PredictionMarketQuote]] = defaultdict(list)
        for quote in quotes:
            by_position[quote.position_key].append(quote)

        opportunities: list[PredictionMarketOpportunity] = []
        for position, position_quotes in by_position.items():
            if len(position_quotes) < 2:
                continue
            buy_quote = min(position_quotes, key=lambda quote: quote.ask)
            sell_quote = max(position_quotes, key=lambda quote: quote.bid)
            if buy_quote.platform == sell_quote.platform or sell_quote.bid <= buy_quote.ask:
                continue
            profit_curve = tuple(
                _same_outcome_profit_point(
                    notional,
                    buy_quote,
                    sell_quote,
                    self.runtime,
                )
                for notional in _candidate_sizes(
                    self.runtime.quote_sizes_usd,
                    _same_outcome_max_notional(buy_quote, sell_quote, self.runtime),
                )
            )
            executable_points = [point for point in profit_curve if bool(point["executable"])]
            profitable_points = [
                point for point in executable_points if float(point["estimated_profit_usd"]) > 0
            ]
            if not executable_points:
                continue
            best_point = max(executable_points, key=lambda point: float(point["estimated_profit_usd"]))
            buy_cost = _buy_cost(buy_quote, self.runtime)
            sell_credit = _sell_credit(sell_quote, self.runtime)
            gross_edge_bps = (sell_quote.bid - buy_quote.ask) * 10_000
            net_edge_bps = float(best_point["net_edge_bps"])
            notional = _same_outcome_max_notional(buy_quote, sell_quote, self.runtime)
            profit = float(best_point["estimated_profit_usd"])
            best_notional = float(best_point["notional_usd"])
            max_profitable_notional = (
                max(float(point["notional_usd"]) for point in profitable_points)
                if profitable_points
                else 0.0
            )
            key = f"prediction|same_outcome|{position}|{buy_quote.platform}|{sell_quote.platform}"
            prediction = self.predictor.update(key, net_edge_bps)
            is_mapped = buy_quote.event_id in self.mapped_event_ids
            kind = (
                "prediction_same_outcome_spread"
                if is_mapped
                else "prediction_price_dislocation"
            )
            opportunity = self._build_opportunity(
                kind=kind,
                event_id=buy_quote.event_id,
                question=buy_quote.question,
                gross_edge_bps=gross_edge_bps,
                net_edge_bps=net_edge_bps,
                expected_net_edge_bps=prediction.expected_net_spread_bps,
                confidence=prediction.confidence,
                max_notional_usd=notional,
                best_notional_usd=best_notional,
                max_profitable_notional_usd=max_profitable_notional,
                profit_curve=profit_curve,
                estimated_profit_usd=profit,
                observed_at=observed_at,
                action=(
                    (
                        f"Buy {buy_quote.outcome} on {buy_quote.platform} at {buy_quote.ask:.4f}; "
                        f"sell {sell_quote.outcome} on {sell_quote.platform} at {sell_quote.bid:.4f}; "
                        f"best notional ${best_notional:,.2f}."
                    )
                    if is_mapped
                    else (
                        f"Price dislocation for {buy_quote.outcome}: {buy_quote.platform} ask "
                        f"{buy_quote.ask:.4f} vs {sell_quote.platform} bid {sell_quote.bid:.4f}. "
                        "Not actionable until event_mappings confirms equivalent settlement."
                    )
                ),
                risk_notes=(
                    (
                        "Requires equivalent market resolution rules across platforms.",
                        "Confirm fills are executable; this monitor does not place orders.",
                    )
                    if is_mapped
                    else (
                        "No registry mapping confirms these markets are equivalent.",
                        "Treat this as a research signal, not an arbitrage opportunity.",
                    )
                ),
                legs=(buy_quote, sell_quote),
            )
            if self._passes(opportunity):
                opportunities.append(opportunity)
        return opportunities

    def _detect_complete_sets(
        self, quotes: list[PredictionMarketQuote], observed_at: datetime
    ) -> list[PredictionMarketOpportunity]:
        by_event: dict[str, list[PredictionMarketQuote]] = defaultdict(list)
        for quote in quotes:
            by_event[quote.event_id].append(quote)

        opportunities: list[PredictionMarketOpportunity] = []
        for event_id, event_quotes in by_event.items():
            cheapest_by_outcome: dict[str, PredictionMarketQuote] = {}
            for quote in event_quotes:
                current = cheapest_by_outcome.get(quote.outcome)
                if current is None or quote.ask < current.ask:
                    cheapest_by_outcome[quote.outcome] = quote
            if len(cheapest_by_outcome) < 2:
                continue
            expected_outcome_count = max(quote.outcome_count for quote in event_quotes)
            if len(cheapest_by_outcome) != expected_outcome_count:
                continue
            legs = tuple(cheapest_by_outcome[outcome] for outcome in sorted(cheapest_by_outcome))
            if len({leg.platform for leg in legs}) > 1 and event_id not in self.mapped_event_ids:
                continue
            raw_cost = sum(leg.ask for leg in legs)
            net_cost = sum(_buy_cost(leg, self.runtime) for leg in legs)
            gross_edge_bps = (1 - raw_cost) * 10_000
            max_notional = min(
                min(leg.ask_size for leg in legs) * net_cost,
                self.runtime.max_position_usd,
            )
            profit_curve = tuple(
                _complete_set_profit_point(notional, legs, self.runtime)
                for notional in _candidate_sizes(self.runtime.quote_sizes_usd, max_notional)
            )
            executable_points = [point for point in profit_curve if bool(point["executable"])]
            profitable_points = [
                point for point in executable_points if float(point["estimated_profit_usd"]) > 0
            ]
            if not executable_points:
                continue
            best_point = max(executable_points, key=lambda point: float(point["estimated_profit_usd"]))
            net_edge_bps = float(best_point["net_edge_bps"])
            notional = max_notional
            profit = float(best_point["estimated_profit_usd"])
            best_notional = float(best_point["notional_usd"])
            max_profitable_notional = (
                max(float(point["notional_usd"]) for point in profitable_points)
                if profitable_points
                else 0.0
            )
            key = f"prediction|complete_set|{event_id}|{'/'.join(leg.platform for leg in legs)}"
            prediction = self.predictor.update(key, net_edge_bps)
            opportunity = self._build_opportunity(
                kind="prediction_complete_set",
                event_id=event_id,
                question=legs[0].question,
                gross_edge_bps=gross_edge_bps,
                net_edge_bps=net_edge_bps,
                expected_net_edge_bps=prediction.expected_net_spread_bps,
                confidence=prediction.confidence,
                max_notional_usd=notional,
                best_notional_usd=best_notional,
                max_profitable_notional_usd=max_profitable_notional,
                profit_curve=profit_curve,
                estimated_profit_usd=profit,
                observed_at=observed_at,
                action=(
                    "Buy complete outcome set: "
                    + "; ".join(
                        f"{leg.outcome} on {leg.platform} at {leg.ask:.4f}" for leg in legs
                    )
                    + f"; cap notional at ${notional:,.2f}."
                ),
                risk_notes=(
                    "Complete-set edge assumes these outcomes exhaust the resolution space.",
                    "Check platform-specific fees, settlement currency and oracle wording.",
                    "This monitor does not sign or submit trades.",
                ),
                legs=legs,
            )
            if self._passes(opportunity):
                opportunities.append(opportunity)
        return opportunities

    def _build_opportunity(
        self,
        *,
        kind: str,
        event_id: str,
        question: str,
        gross_edge_bps: float,
        net_edge_bps: float,
        expected_net_edge_bps: float,
        confidence: float,
        max_notional_usd: float,
        best_notional_usd: float,
        max_profitable_notional_usd: float,
        profit_curve: tuple[dict[str, float | bool], ...],
        estimated_profit_usd: float,
        observed_at: datetime,
        action: str,
        risk_notes: tuple[str, ...],
        legs: tuple[PredictionMarketQuote, ...],
    ) -> PredictionMarketOpportunity:
        notes = list(risk_notes)
        if net_edge_bps < self.runtime.min_net_spread_bps * 1.5:
            notes.append("Net edge is close to the configured threshold.")
        if confidence < max(0.7, self.risk.min_confidence):
            notes.append("Prediction confidence is moderate; use smaller size.")
        return PredictionMarketOpportunity(
            kind=kind,
            event_id=event_id,
            question=question,
            gross_edge_bps=gross_edge_bps,
            net_edge_bps=net_edge_bps,
            expected_net_edge_bps=expected_net_edge_bps,
            confidence=confidence,
            max_notional_usd=max_notional_usd,
            best_notional_usd=best_notional_usd,
            max_profitable_notional_usd=max_profitable_notional_usd,
            profit_curve=profit_curve,
            data_quality=min_data_quality(*(leg.data_quality for leg in legs)),
            source_latency_ms=max((leg.latency_ms for leg in legs), default=0),
            lifecycle_status="new",
            first_seen_at=observed_at,
            last_seen_at=observed_at,
            peak_edge_bps=net_edge_bps,
            estimated_profit_usd=estimated_profit_usd,
            observed_at=observed_at,
            action=action,
            risk_notes=tuple(notes),
            legs=legs,
        )

    def _passes(self, opportunity: PredictionMarketOpportunity) -> bool:
        return (
            opportunity.net_edge_bps >= self.runtime.min_net_spread_bps
            and opportunity.confidence >= self.risk.min_confidence
            and opportunity.max_notional_usd >= self.risk.min_depth_usd
            and opportunity.estimated_profit_usd > 0
        )


def build_prediction_provider(market: PredictionMarketConfig) -> PredictionMarketDataProvider:
    source_type = str(market.source.get("type", "")).lower()
    if source_type == "static_prediction":
        return StaticPredictionMarketProvider(market)
    if source_type == "polymarket_gamma":
        return PolymarketGammaProvider(market)
    if source_type == "kalshi_markets":
        return KalshiMarketsProvider(market)
    raise ValueError(f"unsupported prediction market source type for {market.name}: {source_type}")


def _buy_cost(quote: PredictionMarketQuote, runtime: RuntimeConfig) -> float:
    latency_bps = quote.latency_ms / 1000 * runtime.latency_penalty_bps_per_second
    return quote.ask * (1 + (quote.fee_bps + quote.slippage_bps + latency_bps) / 10_000)


def _sell_credit(quote: PredictionMarketQuote, runtime: RuntimeConfig) -> float:
    latency_bps = quote.latency_ms / 1000 * runtime.latency_penalty_bps_per_second
    return quote.bid * (1 - (quote.fee_bps + quote.slippage_bps + latency_bps) / 10_000)


def _candidate_sizes(configured_sizes: tuple[float, ...], max_notional_usd: float) -> list[float]:
    sizes = sorted({float(size) for size in configured_sizes if float(size) > 0})
    sizes = [size for size in sizes if size <= max_notional_usd]
    if max_notional_usd > 0 and not any(abs(size - max_notional_usd) < 0.01 for size in sizes):
        sizes.append(max_notional_usd)
    return sorted(sizes)


def _same_outcome_max_notional(
    buy_quote: PredictionMarketQuote,
    sell_quote: PredictionMarketQuote,
    runtime: RuntimeConfig,
) -> float:
    buy_cost = _buy_cost(buy_quote, runtime)
    return min(
        buy_quote.ask_size * buy_cost,
        sell_quote.bid_size * buy_cost,
        runtime.max_position_usd,
    )


def _same_outcome_profit_point(
    notional_usd: float,
    buy_quote: PredictionMarketQuote,
    sell_quote: PredictionMarketQuote,
    runtime: RuntimeConfig,
) -> dict[str, float | bool]:
    buy_cost = _buy_cost(buy_quote, runtime)
    sell_credit = _sell_credit(sell_quote, runtime)
    max_notional = _same_outcome_max_notional(buy_quote, sell_quote, runtime)
    executable = notional_usd <= max_notional + 1e-9
    units = notional_usd / max(buy_cost, 0.0001)
    profit = units * (sell_credit - buy_cost)
    return {
        "notional_usd": notional_usd,
        "net_edge_bps": profit / notional_usd * 10_000 if notional_usd > 0 else 0.0,
        "estimated_profit_usd": profit,
        "executable": executable,
    }


def _complete_set_profit_point(
    notional_usd: float,
    legs: tuple[PredictionMarketQuote, ...],
    runtime: RuntimeConfig,
) -> dict[str, float | bool]:
    net_cost = sum(_buy_cost(leg, runtime) for leg in legs)
    max_notional = min(min(leg.ask_size for leg in legs) * net_cost, runtime.max_position_usd)
    executable = notional_usd <= max_notional + 1e-9
    units = notional_usd / max(net_cost, 0.0001)
    profit = units * (1 - net_cost)
    return {
        "notional_usd": notional_usd,
        "net_edge_bps": profit / notional_usd * 10_000 if notional_usd > 0 else 0.0,
        "estimated_profit_usd": profit,
        "executable": executable,
    }


def _request_json(url: str, timeout: float) -> Any:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _clamp_probability(value: float) -> float:
    return min(0.999, max(0.001, value))


def _json_array(value: Any) -> list[Any]:
    if isinstance(value, str):
        return json.loads(value)
    if isinstance(value, list):
        return value
    return []


def _first_market(payload: Any) -> dict[str, Any]:
    if isinstance(payload, list):
        if not payload:
            raise ValueError("market response is empty")
        return payload[0]
    if isinstance(payload, dict):
        if "markets" in payload and isinstance(payload["markets"], list):
            return _first_market(payload["markets"])
        return payload
    raise ValueError("market response must be an object or list")


def _polymarket_quotes(
    *,
    platform: str,
    event_id: str,
    market_id: str,
    question: str,
    outcomes: list[Any],
    token_ids: list[Any],
    order_books: dict[str, Any],
    best_bid: Any,
    best_ask: Any,
    default_size: float,
    fee_bps: float,
    slippage_bps: float,
    latency_ms: int,
    url: str,
    observed_at: datetime,
) -> list[PredictionMarketQuote]:
    normalized = [str(outcome).upper() for outcome in outcomes]
    quotes: list[PredictionMarketQuote] = []
    for outcome, token_id in zip(normalized, token_ids, strict=False):
        book = order_books.get(str(token_id))
        bid_levels = _levels((book or {}).get("bids")) if isinstance(book, dict) else ()
        ask_levels = _levels((book or {}).get("asks")) if isinstance(book, dict) else ()
        if not bid_levels or not ask_levels:
            continue
        bid_levels = tuple(sorted(bid_levels, key=lambda item: item[0], reverse=True))
        ask_levels = tuple(sorted(ask_levels, key=lambda item: item[0]))
        quotes.append(
            PredictionMarketQuote(
                platform=platform,
                event_id=event_id,
                question=question,
                outcome=outcome,
                bid=bid_levels[0][0],
                ask=ask_levels[0][0],
                bid_size=bid_levels[0][1],
                ask_size=ask_levels[0][1],
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
                latency_ms=latency_ms,
                url=url,
                outcome_count=max(2, len(normalized)),
                market_id=market_id,
                outcome_id=str(token_id),
                data_quality="orderbook_depth",
                bid_levels=bid_levels,
                ask_levels=ask_levels,
                observed_at=observed_at,
            )
        )
    if quotes:
        return quotes
    if set(normalized) == {"YES", "NO"} and best_bid is not None and best_ask is not None:
        yes_bid = float(best_bid)
        yes_ask = float(best_ask)
        price_map = {
            "YES": (yes_bid, yes_ask),
            "NO": (_clamp_probability(1 - yes_ask), _clamp_probability(1 - yes_bid)),
        }
    else:
        return []
    for outcome, (bid, ask) in price_map.items():
        quotes.append(
            PredictionMarketQuote(
                platform=platform,
                event_id=event_id,
                question=question,
                outcome=outcome,
                bid=bid,
                ask=ask,
                bid_size=default_size,
                ask_size=default_size,
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
                latency_ms=latency_ms,
                url=url,
                outcome_count=max(2, len(normalized), len(price_map)),
                market_id=market_id,
                outcome_id=outcome,
                data_quality="top_of_book",
                observed_at=observed_at,
            )
        )
    return quotes


def _kalshi_orderbook_quotes(
    *,
    platform: str,
    event_id: str,
    market_id: str,
    question: str,
    orderbook: Any,
    default_size: float,
    fee_bps: float,
    slippage_bps: float,
    latency_ms: int,
    url: str,
    observed_at: datetime,
) -> list[PredictionMarketQuote]:
    book = orderbook.get("orderbook", orderbook) if isinstance(orderbook, dict) else {}
    yes_bids = tuple(sorted(_levels(book.get("yes")), key=lambda item: item[0], reverse=True))
    no_bids = tuple(sorted(_levels(book.get("no")), key=lambda item: item[0], reverse=True))
    if not yes_bids or not no_bids:
        return []
    yes_asks = tuple(sorted(((1 - price, size) for price, size in no_bids), key=lambda item: item[0]))
    no_asks = tuple(sorted(((1 - price, size) for price, size in yes_bids), key=lambda item: item[0]))
    return [
        PredictionMarketQuote(
            platform=platform,
            event_id=event_id,
            question=question,
            outcome="YES",
            bid=yes_bids[0][0],
            ask=yes_asks[0][0],
            bid_size=yes_bids[0][1] or default_size,
            ask_size=yes_asks[0][1] or default_size,
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
            latency_ms=latency_ms,
            url=url,
            outcome_count=2,
            market_id=market_id,
            outcome_id="YES",
            data_quality="orderbook_depth",
            bid_levels=yes_bids,
            ask_levels=yes_asks,
            observed_at=observed_at,
        ),
        PredictionMarketQuote(
            platform=platform,
            event_id=event_id,
            question=question,
            outcome="NO",
            bid=no_bids[0][0],
            ask=no_asks[0][0],
            bid_size=no_bids[0][1] or default_size,
            ask_size=no_asks[0][1] or default_size,
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
            latency_ms=latency_ms,
            url=url,
            outcome_count=2,
            market_id=market_id,
            outcome_id="NO",
            data_quality="orderbook_depth",
            bid_levels=no_bids,
            ask_levels=no_asks,
            observed_at=observed_at,
        ),
    ]


def _cents_or_decimal(value: Any) -> float | None:
    if value is None or value == "":
        return None
    number = float(value)
    if number > 1:
        return number / 100
    return number


def _levels(value: Any) -> tuple[tuple[float, float], ...]:
    if not isinstance(value, list):
        return ()
    levels: list[tuple[float, float]] = []
    for item in value:
        if isinstance(item, dict):
            price = item.get("price")
            size = item.get("size")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            price, size = item[0], item[1]
        else:
            continue
        levels.append((_cents_or_decimal(price) or 0.0, float(size)))
    return tuple((price, size) for price, size in levels if price > 0)
