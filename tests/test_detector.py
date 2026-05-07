from __future__ import annotations

import unittest
from datetime import UTC, datetime

from money_maker.config import RuntimeConfig, RiskConfig
from money_maker.detectors import CrossMarketArbitrageDetector
from money_maker.models import Quote
from money_maker.prediction import SpreadPredictor


class DetectorTest(unittest.TestCase):
    def test_detects_profitable_cross_market_route_after_costs(self) -> None:
        runtime = RuntimeConfig(min_net_spread_bps=5, max_position_usd=1_000, history_window=10)
        risk = RiskConfig(min_confidence=0.1, min_depth_usd=100)
        detector = CrossMarketArbitrageDetector(runtime, risk, SpreadPredictor(10, 5))
        now = datetime.now(tz=UTC)
        quotes = [
            Quote(
                market="Low",
                symbol="BTC/USDT",
                bid=99.8,
                ask=100.0,
                bid_size=20,
                ask_size=20,
                fee_bps=2,
                slippage_bps=1,
                latency_ms=100,
                observed_at=now,
            ),
            Quote(
                market="High",
                symbol="BTC/USDT",
                bid=101.0,
                ask=101.2,
                bid_size=20,
                ask_size=20,
                fee_bps=2,
                slippage_bps=1,
                latency_ms=100,
                observed_at=now,
            ),
        ]

        opportunities = detector.detect(quotes, now)

        self.assertEqual(len(opportunities), 1)
        opportunity = opportunities[0]
        self.assertEqual(opportunity.buy_market, "Low")
        self.assertEqual(opportunity.sell_market, "High")
        self.assertGreater(opportunity.net_spread_bps, 5)
        self.assertGreater(opportunity.estimated_profit_usd, 0)

    def test_filters_unprofitable_route(self) -> None:
        runtime = RuntimeConfig(min_net_spread_bps=20, max_position_usd=1_000, history_window=10)
        risk = RiskConfig(min_confidence=0.1, min_depth_usd=100)
        detector = CrossMarketArbitrageDetector(runtime, risk, SpreadPredictor(10, 20))
        now = datetime.now(tz=UTC)
        quotes = [
            Quote(
                market="A",
                symbol="ETH/USDT",
                bid=100.0,
                ask=100.1,
                bid_size=20,
                ask_size=20,
                fee_bps=5,
                slippage_bps=2,
                latency_ms=100,
                observed_at=now,
            ),
            Quote(
                market="B",
                symbol="ETH/USDT",
                bid=100.2,
                ask=100.3,
                bid_size=20,
                ask_size=20,
                fee_bps=5,
                slippage_bps=2,
                latency_ms=100,
                observed_at=now,
            ),
        ]

        self.assertEqual(detector.detect(quotes, now), [])

    def test_onchain_gas_cost_reduces_edge_and_sets_kind(self) -> None:
        runtime = RuntimeConfig(min_net_spread_bps=5, max_position_usd=1_000, history_window=10)
        risk = RiskConfig(min_confidence=0.1, min_depth_usd=100)
        detector = CrossMarketArbitrageDetector(runtime, risk, SpreadPredictor(10, 5))
        now = datetime.now(tz=UTC)
        quotes = [
            Quote(
                market="Uniswap",
                symbol="WETH/USDC",
                bid=99.8,
                ask=100.0,
                bid_size=20,
                ask_size=20,
                fee_bps=1,
                slippage_bps=1,
                latency_ms=100,
                venue_type="onchain",
                gas_cost_usd=1.0,
                observed_at=now,
            ),
            Quote(
                market="SushiSwap",
                symbol="WETH/USDC",
                bid=101.0,
                ask=101.2,
                bid_size=20,
                ask_size=20,
                fee_bps=1,
                slippage_bps=1,
                latency_ms=100,
                venue_type="onchain",
                gas_cost_usd=1.0,
                observed_at=now,
            ),
        ]

        opportunity = detector.detect(quotes, now)[0]

        self.assertEqual(opportunity.kind, "onchain_cross_pool")
        self.assertLess(opportunity.net_spread_bps, opportunity.gross_spread_bps)
        self.assertIn("Fixed gas cost", " ".join(opportunity.risk_notes))

    def test_notional_sweep_selects_best_profit_size(self) -> None:
        runtime = RuntimeConfig(
            min_net_spread_bps=5,
            max_position_usd=1_000,
            quote_sizes_usd=(100, 250, 500, 1000),
            history_window=10,
        )
        risk = RiskConfig(min_confidence=0.1, min_depth_usd=100)
        detector = CrossMarketArbitrageDetector(runtime, risk, SpreadPredictor(10, 5))
        now = datetime.now(tz=UTC)
        quotes = [
            Quote(
                market="Low",
                symbol="ETH/USDT",
                bid=99.8,
                ask=100.0,
                bid_size=20,
                ask_size=20,
                fee_bps=1,
                slippage_bps=1,
                latency_ms=100,
                gas_cost_usd=2.0,
                observed_at=now,
            ),
            Quote(
                market="High",
                symbol="ETH/USDT",
                bid=101.0,
                ask=101.2,
                bid_size=20,
                ask_size=20,
                fee_bps=1,
                slippage_bps=1,
                latency_ms=100,
                gas_cost_usd=0.0,
                observed_at=now,
            ),
        ]

        opportunity = detector.detect(quotes, now)[0]

        self.assertEqual(opportunity.best_notional_usd, 1000)
        self.assertEqual(opportunity.max_profitable_notional_usd, 1000)
        self.assertGreater(len(opportunity.profit_curve), 1)


if __name__ == "__main__":
    unittest.main()
