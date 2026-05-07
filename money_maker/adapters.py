from __future__ import annotations

import json
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from .config import MarketConfig
from .models import Quote


class MarketDataProvider(ABC):
    def __init__(self, market: MarketConfig) -> None:
        self.market = market

    @abstractmethod
    def fetch_quotes(self) -> list[Quote]:
        raise NotImplementedError


class StaticMarketDataProvider(MarketDataProvider):
    def fetch_quotes(self) -> list[Quote]:
        source = self.market.source
        raw_quotes = source.get("quotes")
        if not isinstance(raw_quotes, dict):
            raise ValueError(f"static source for {self.market.name} must define quotes")
        observed_at = datetime.now(tz=UTC)
        quotes: list[Quote] = []
        for symbol in self.market.symbols:
            item = raw_quotes.get(symbol)
            if not item:
                continue
            bid = float(item["bid"])
            ask = float(item["ask"])
            bid_size = float(item.get("bid_size", item.get("size", 0.0)))
            ask_size = float(item.get("ask_size", item.get("size", 0.0)))
            bid_levels = _levels(item.get("bid_levels"))
            ask_levels = _levels(item.get("ask_levels"))
            data_quality = str(
                item.get(
                    "data_quality",
                    "orderbook_depth"
                    if bid_levels and ask_levels
                    else "top_of_book"
                    if bid_size > 0 and ask_size > 0
                    else "partial",
                )
            )
            quotes.append(
                Quote(
                    market=self.market.name,
                    symbol=symbol,
                    bid=bid,
                    ask=ask,
                    bid_size=bid_size,
                    ask_size=ask_size,
                    fee_bps=self.market.fee_bps,
                    slippage_bps=self.market.slippage_bps,
                    latency_ms=self.market.latency_ms,
                    venue_type=self.market.venue_type,
                    chain=self.market.chain,
                    protocol=self.market.protocol,
                    gas_cost_usd=self.market.gas_cost_usd,
                    data_quality=data_quality,
                    bid_levels=bid_levels,
                    ask_levels=ask_levels,
                    observed_at=observed_at,
                )
            )
        return quotes


class HttpJsonMarketDataProvider(MarketDataProvider):
    def fetch_quotes(self) -> list[Quote]:
        source = self.market.source
        url_template = str(source["url"])
        timeout = float(source.get("timeout_seconds", 5.0))
        observed_at = datetime.now(tz=UTC)
        quotes: list[Quote] = []
        for symbol in self.market.symbols:
            url = url_template.format(symbol=urllib.parse.quote(symbol, safe=""))
            with urllib.request.urlopen(url, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            bid = float(_get_path(payload, str(source["bid_path"])))
            ask = float(_get_path(payload, str(source["ask_path"])))
            bid_size = float(_get_path(payload, str(source.get("bid_size_path", "")), default=0.0))
            ask_size = float(_get_path(payload, str(source.get("ask_size_path", "")), default=0.0))
            bid_levels = _levels(_get_path(payload, str(source.get("bid_levels_path", "")), default=[]))
            ask_levels = _levels(_get_path(payload, str(source.get("ask_levels_path", "")), default=[]))
            data_quality = (
                "orderbook_depth"
                if bid_levels and ask_levels
                else "top_of_book"
                if bid_size > 0 and ask_size > 0
                else "partial"
            )
            quotes.append(
                Quote(
                    market=self.market.name,
                    symbol=symbol,
                    bid=bid,
                    ask=ask,
                    bid_size=bid_size,
                    ask_size=ask_size,
                    fee_bps=self.market.fee_bps,
                    slippage_bps=self.market.slippage_bps,
                    latency_ms=self.market.latency_ms,
                    venue_type=self.market.venue_type,
                    chain=self.market.chain,
                    protocol=self.market.protocol,
                    gas_cost_usd=self.market.gas_cost_usd,
                    data_quality=data_quality,
                    bid_levels=bid_levels,
                    ask_levels=ask_levels,
                    observed_at=observed_at,
                )
            )
        return quotes


class BinanceSpotBookTickerProvider(MarketDataProvider):
    """Unauthenticated Binance spot best bid/ask provider."""

    def fetch_quotes(self) -> list[Quote]:
        source = self.market.source
        base_url = str(source.get("base_url", "https://api.binance.com")).rstrip("/")
        timeout = float(source.get("timeout_seconds", 5.0))
        observed_at = datetime.now(tz=UTC)
        quotes: list[Quote] = []
        for symbol in self.market.symbols:
            exchange_symbol = _exchange_symbol(source, symbol, style="compact")
            url = f"{base_url}/api/v3/ticker/bookTicker?symbol={exchange_symbol}"
            payload = self._request_json(url, timeout)
            quotes.append(
                Quote(
                    market=self.market.name,
                    symbol=symbol,
                    bid=float(payload["bidPrice"]),
                    ask=float(payload["askPrice"]),
                    bid_size=float(payload.get("bidQty", 0.0)),
                    ask_size=float(payload.get("askQty", 0.0)),
                    fee_bps=self.market.fee_bps,
                    slippage_bps=self.market.slippage_bps,
                    latency_ms=self.market.latency_ms,
                    venue_type=self.market.venue_type,
                    chain=self.market.chain,
                    protocol=self.market.protocol,
                    gas_cost_usd=self.market.gas_cost_usd,
                    data_quality="top_of_book",
                    observed_at=observed_at,
                )
            )
        return quotes

    def _request_json(self, url: str, timeout: float) -> Any:
        return _request_json(url, timeout)


class OkxSpotTickerProvider(MarketDataProvider):
    """Unauthenticated OKX market ticker provider."""

    def fetch_quotes(self) -> list[Quote]:
        source = self.market.source
        base_url = str(source.get("base_url", "https://www.okx.com")).rstrip("/")
        timeout = float(source.get("timeout_seconds", 5.0))
        observed_at = datetime.now(tz=UTC)
        quotes: list[Quote] = []
        for symbol in self.market.symbols:
            inst_id = _exchange_symbol(source, symbol, style="dash")
            url = f"{base_url}/api/v5/market/ticker?instId={urllib.parse.quote(inst_id)}"
            payload = self._request_json(url, timeout)
            data = payload.get("data") or []
            if not data:
                raise ValueError(f"OKX ticker response for {inst_id} has no data")
            item = data[0]
            quotes.append(
                Quote(
                    market=self.market.name,
                    symbol=symbol,
                    bid=float(item["bidPx"]),
                    ask=float(item["askPx"]),
                    bid_size=float(item.get("bidSz", 0.0)),
                    ask_size=float(item.get("askSz", 0.0)),
                    fee_bps=self.market.fee_bps,
                    slippage_bps=self.market.slippage_bps,
                    latency_ms=self.market.latency_ms,
                    venue_type=self.market.venue_type,
                    chain=self.market.chain,
                    protocol=self.market.protocol,
                    gas_cost_usd=self.market.gas_cost_usd,
                    data_quality="top_of_book",
                    observed_at=observed_at,
                )
            )
        return quotes

    def _request_json(self, url: str, timeout: float) -> Any:
        return _request_json(url, timeout)


class KrakenSpotTickerProvider(MarketDataProvider):
    """Unauthenticated Kraken spot ticker provider."""

    def fetch_quotes(self) -> list[Quote]:
        source = self.market.source
        base_url = str(source.get("base_url", "https://api.kraken.com/0")).rstrip("/")
        timeout = float(source.get("timeout_seconds", 5.0))
        observed_at = datetime.now(tz=UTC)
        quotes: list[Quote] = []
        for symbol in self.market.symbols:
            pair = _exchange_symbol(source, symbol, style="kraken")
            url = f"{base_url}/public/Ticker?pair={urllib.parse.quote(pair)}"
            payload = self._request_json(url, timeout)
            errors = payload.get("error") or []
            if errors:
                raise ValueError(f"Kraken ticker response for {pair} returned errors: {errors}")
            result = payload.get("result") or {}
            if not result:
                raise ValueError(f"Kraken ticker response for {pair} has no result")
            item = next(iter(result.values()))
            ask = item["a"]
            bid = item["b"]
            quotes.append(
                Quote(
                    market=self.market.name,
                    symbol=symbol,
                    bid=float(bid[0]),
                    ask=float(ask[0]),
                    bid_size=float(bid[2] if len(bid) > 2 else bid[1]),
                    ask_size=float(ask[2] if len(ask) > 2 else ask[1]),
                    fee_bps=self.market.fee_bps,
                    slippage_bps=self.market.slippage_bps,
                    latency_ms=self.market.latency_ms,
                    venue_type=self.market.venue_type,
                    chain=self.market.chain,
                    protocol=self.market.protocol,
                    gas_cost_usd=self.market.gas_cost_usd,
                    data_quality="top_of_book",
                    observed_at=observed_at,
                )
            )
        return quotes

    def _request_json(self, url: str, timeout: float) -> Any:
        return _request_json(url, timeout)


def build_provider(market: MarketConfig) -> MarketDataProvider:
    source_type = str(market.source.get("type", "")).lower()
    if source_type == "static":
        return StaticMarketDataProvider(market)
    if source_type == "http_json":
        return HttpJsonMarketDataProvider(market)
    if source_type == "binance_spot":
        return BinanceSpotBookTickerProvider(market)
    if source_type == "okx_spot":
        return OkxSpotTickerProvider(market)
    if source_type == "kraken_spot":
        return KrakenSpotTickerProvider(market)
    raise ValueError(f"unsupported source type for {market.name}: {source_type}")


def _number_map(value: Any) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    return {str(key): float(item) for key, item in value.items()}


def _symbol_number(value: Any, symbol: str) -> float:
    if isinstance(value, dict):
        return float(value.get(symbol, 0.0))
    return float(value)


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
        levels.append((float(price), float(size)))
    return tuple(levels)


def _get_path(payload: Any, path: str, default: Any | None = None) -> Any:
    if not path:
        return default
    current = payload
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part, default)
        elif isinstance(current, list):
            current = current[int(part)]
        else:
            return default
    return current


def _request_json(url: str, timeout: float) -> Any:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _exchange_symbol(source: dict[str, Any], symbol: str, style: str) -> str:
    symbol_map = source.get("symbol_map") or {}
    if isinstance(symbol_map, dict) and symbol in symbol_map:
        return str(symbol_map[symbol])
    if style == "compact":
        return symbol.replace("/", "").replace("-", "").upper()
    if style == "dash":
        return symbol.replace("/", "-").upper()
    if style == "kraken":
        if "/" in symbol:
            base, quote = symbol.split("/", 1)
        elif "-" in symbol:
            base, quote = symbol.split("-", 1)
        else:
            return symbol.upper()
        aliases = {"BTC": "XBT"}
        return f"{aliases.get(base.upper(), base.upper())}{quote.upper()}"
    return symbol
