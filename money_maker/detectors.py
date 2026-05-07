from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from .config import RuntimeConfig, RiskConfig
from .models import Opportunity, Quote, min_data_quality
from .prediction import SpreadPredictor


class CrossMarketArbitrageDetector:
    def __init__(
        self,
        runtime: RuntimeConfig,
        risk: RiskConfig,
        predictor: SpreadPredictor,
    ) -> None:
        self.runtime = runtime
        self.risk = risk
        self.predictor = predictor

    def detect(self, quotes: list[Quote], observed_at: datetime) -> list[Opportunity]:
        by_symbol: dict[str, list[Quote]] = defaultdict(list)
        for quote in quotes:
            by_symbol[quote.symbol].append(quote)

        opportunities: list[Opportunity] = []
        for symbol, symbol_quotes in by_symbol.items():
            if len(symbol_quotes) < 2:
                continue
            for buy_quote in symbol_quotes:
                for sell_quote in symbol_quotes:
                    if buy_quote.market == sell_quote.market:
                        continue
                    opportunity = self._evaluate_pair(symbol, buy_quote, sell_quote, observed_at)
                    if opportunity:
                        opportunities.append(opportunity)

        opportunities.sort(
            key=lambda item: (item.estimated_profit_usd, item.confidence, item.net_spread_bps),
            reverse=True,
        )
        return opportunities

    def _evaluate_pair(
        self,
        symbol: str,
        buy_quote: Quote,
        sell_quote: Quote,
        observed_at: datetime,
    ) -> Opportunity | None:
        if sell_quote.bid <= buy_quote.ask:
            gross_spread_bps = (sell_quote.bid - buy_quote.ask) / buy_quote.ask * 10_000
        else:
            gross_spread_bps = (sell_quote.bid / buy_quote.ask - 1) * 10_000

        max_depth_usd = min(
            buy_quote.ask_size * buy_quote.ask,
            sell_quote.bid_size * sell_quote.bid,
            self.runtime.max_position_usd,
        )
        if max_depth_usd <= 0:
            return None

        gross_spread_bps = (sell_quote.bid / buy_quote.ask - 1) * 10_000
        latency_seconds = (buy_quote.latency_ms + sell_quote.latency_ms) / 1000
        latency_penalty_bps = latency_seconds * self.runtime.latency_penalty_bps_per_second
        variable_cost_bps = (
            buy_quote.fee_bps
            + sell_quote.fee_bps
            + buy_quote.slippage_bps
            + sell_quote.slippage_bps
            + latency_penalty_bps
        )
        fixed_cost_usd = buy_quote.gas_cost_usd + sell_quote.gas_cost_usd
        profit_curve = tuple(
            _onchain_profit_point(
                notional,
                max_depth_usd,
                gross_spread_bps,
                variable_cost_bps,
                fixed_cost_usd,
            )
            for notional in _candidate_sizes(self.runtime.quote_sizes_usd, max_depth_usd)
        )
        executable_points = [point for point in profit_curve if bool(point["executable"])]
        profitable_points = [
            point for point in executable_points if float(point["estimated_profit_usd"]) > 0
        ]
        if not executable_points:
            return None
        best_point = max(executable_points, key=lambda point: float(point["estimated_profit_usd"]))
        max_profitable_notional = (
            max(float(point["notional_usd"]) for point in profitable_points)
            if profitable_points
            else 0.0
        )
        best_notional = float(best_point["notional_usd"])
        estimated_profit_usd = float(best_point["estimated_profit_usd"])
        net_spread_bps = float(best_point["net_edge_bps"])

        key = f"{symbol}|{buy_quote.market}|{sell_quote.market}"
        prediction = self.predictor.update(key, net_spread_bps)

        risk_notes = self._risk_notes(
            net_spread_bps=net_spread_bps,
            prediction_confidence=prediction.confidence,
            max_depth_usd=max_depth_usd,
            latency_seconds=latency_seconds,
            prediction_direction=prediction.direction,
            fixed_cost_usd=fixed_cost_usd,
            is_onchain=buy_quote.venue_type == "onchain" or sell_quote.venue_type == "onchain",
        )

        if net_spread_bps < self.runtime.min_net_spread_bps:
            return None
        if prediction.confidence < self.risk.min_confidence:
            return None
        if max_depth_usd < self.risk.min_depth_usd:
            return None
        if estimated_profit_usd <= 0:
            return None

        action = (
            f"Buy {symbol} on {buy_quote.market} at {buy_quote.ask:.8g}; "
            f"sell on {sell_quote.market} at {sell_quote.bid:.8g}; "
            f"best notional ${best_notional:,.2f}; "
            f"max profitable notional ${max_profitable_notional:,.2f}."
        )

        kind = (
            "onchain_cross_pool"
            if buy_quote.venue_type == "onchain" or sell_quote.venue_type == "onchain"
            else "cross_market"
        )

        return Opportunity(
            kind=kind,
            symbol=symbol,
            buy_market=buy_quote.market,
            sell_market=sell_quote.market,
            buy_price=buy_quote.ask,
            sell_price=sell_quote.bid,
            gross_spread_bps=gross_spread_bps,
            net_spread_bps=net_spread_bps,
            expected_net_spread_bps=prediction.expected_net_spread_bps,
            confidence=prediction.confidence,
            max_notional_usd=max_depth_usd,
            best_notional_usd=best_notional,
            max_profitable_notional_usd=max_profitable_notional,
            profit_curve=profit_curve,
            data_quality=min_data_quality(buy_quote.data_quality, sell_quote.data_quality),
            source_latency_ms=max(buy_quote.latency_ms, sell_quote.latency_ms),
            lifecycle_status="new",
            first_seen_at=observed_at,
            last_seen_at=observed_at,
            peak_edge_bps=net_spread_bps,
            estimated_profit_usd=estimated_profit_usd,
            observed_at=observed_at,
            action=action,
            risk_notes=tuple(risk_notes),
            buy_quote=buy_quote,
            sell_quote=sell_quote,
        )

    def _risk_notes(
        self,
        net_spread_bps: float,
        prediction_confidence: float,
        max_depth_usd: float,
        latency_seconds: float,
        prediction_direction: str,
        fixed_cost_usd: float,
        is_onchain: bool,
    ) -> list[str]:
        notes: list[str] = []
        if net_spread_bps < self.runtime.min_net_spread_bps * 1.5:
            notes.append("Net spread is close to the configured threshold.")
        if prediction_confidence < max(0.7, self.risk.min_confidence):
            notes.append("Prediction confidence is moderate; use smaller size.")
        if max_depth_usd < self.runtime.max_position_usd:
            notes.append("Depth is limiting the executable notional.")
        if latency_seconds > 1.0:
            notes.append("Combined quote latency is high; require fresh executable quotes.")
        if prediction_direction == "fading":
            notes.append("Recent spread momentum is fading.")
        if fixed_cost_usd > 0:
            notes.append(f"Fixed gas cost included in edge: ${fixed_cost_usd:.2f}.")
        if is_onchain:
            notes.append("Check pool reserves, MEV risk, block latency and final on-chain gas before acting.")
        notes.append("Confirm balances, transfer constraints and order-book depth before execution.")
        return notes


def _candidate_sizes(configured_sizes: tuple[float, ...], max_depth_usd: float) -> list[float]:
    sizes = sorted({float(size) for size in configured_sizes if float(size) > 0})
    sizes = [size for size in sizes if size <= max_depth_usd]
    if max_depth_usd > 0 and not any(abs(size - max_depth_usd) < 0.01 for size in sizes):
        sizes.append(max_depth_usd)
    return sorted(sizes)


def _onchain_profit_point(
    notional_usd: float,
    max_depth_usd: float,
    gross_edge_bps: float,
    variable_cost_bps: float,
    fixed_cost_usd: float,
) -> dict[str, float | bool]:
    executable = notional_usd <= max_depth_usd + 1e-9
    profit = notional_usd * (gross_edge_bps - variable_cost_bps) / 10_000 - fixed_cost_usd
    net_edge_bps = profit / notional_usd * 10_000 if notional_usd > 0 else 0.0
    return {
        "notional_usd": notional_usd,
        "net_edge_bps": net_edge_bps,
        "estimated_profit_usd": profit,
        "executable": executable,
    }
