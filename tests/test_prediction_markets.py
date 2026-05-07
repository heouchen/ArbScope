from __future__ import annotations

import unittest
from datetime import UTC, datetime

from money_maker.config import EventMapping, PredictionMarketConfig, RiskConfig, RuntimeConfig
from money_maker.models import PredictionMarketQuote
from money_maker.prediction import SpreadPredictor
from money_maker.prediction_markets import (
    KalshiMarketsProvider,
    PolymarketGammaProvider,
    PredictionMarketArbitrageDetector,
)


class PredictionMarketDetectorTest(unittest.TestCase):
    def test_detects_complete_set_and_same_outcome_edges(self) -> None:
        runtime = RuntimeConfig(min_net_spread_bps=10, max_position_usd=1000)
        risk = RiskConfig(min_confidence=0.1, min_depth_usd=100)
        detector = PredictionMarketArbitrageDetector(
            runtime,
            risk,
            SpreadPredictor(20, runtime.min_net_spread_bps),
            event_mappings=(
                EventMapping.from_dict(
                    {
                        "event_id": "event-1",
                        "platforms": {
                            "Polymarket": {"market_id": "event-1"},
                            "Kalshi": {"market_id": "event-1"},
                        },
                        "outcome_mappings": {
                            "Polymarket": {"YES": "YES", "NO": "NO"},
                            "Kalshi": {"YES": "YES", "NO": "NO"},
                        },
                        "settlement_summary": "Equivalent test event.",
                        "expiration_time": "2026-12-31T00:00:00Z",
                        "risk_level": "low",
                    }
                ),
            ),
        )
        now = datetime.now(tz=UTC)
        quotes = [
            PredictionMarketQuote(
                platform="Polymarket",
                event_id="event-1",
                question="Will it happen?",
                outcome="YES",
                bid=0.45,
                ask=0.46,
                bid_size=2000,
                ask_size=2000,
                fee_bps=0,
                slippage_bps=1,
                latency_ms=100,
                observed_at=now,
            ),
            PredictionMarketQuote(
                platform="Polymarket",
                event_id="event-1",
                question="Will it happen?",
                outcome="NO",
                bid=0.52,
                ask=0.53,
                bid_size=2000,
                ask_size=2000,
                fee_bps=0,
                slippage_bps=1,
                latency_ms=100,
                observed_at=now,
            ),
            PredictionMarketQuote(
                platform="Kalshi",
                event_id="event-1",
                question="Will it happen?",
                outcome="YES",
                bid=0.52,
                ask=0.53,
                bid_size=2000,
                ask_size=2000,
                fee_bps=0,
                slippage_bps=1,
                latency_ms=100,
                observed_at=now,
            ),
            PredictionMarketQuote(
                platform="Kalshi",
                event_id="event-1",
                question="Will it happen?",
                outcome="NO",
                bid=0.45,
                ask=0.46,
                bid_size=2000,
                ask_size=2000,
                fee_bps=0,
                slippage_bps=1,
                latency_ms=100,
                observed_at=now,
            ),
        ]

        opportunities = detector.detect(quotes, now)
        kinds = {opportunity.kind for opportunity in opportunities}

        self.assertIn("prediction_complete_set", kinds)
        self.assertIn("prediction_same_outcome_spread", kinds)
        self.assertTrue(all(opportunity.estimated_profit_usd > 0 for opportunity in opportunities))

    def test_unmapped_same_outcome_spread_is_not_actionable(self) -> None:
        runtime = RuntimeConfig(min_net_spread_bps=10, max_position_usd=1000)
        risk = RiskConfig(min_confidence=0.1, min_depth_usd=100)
        detector = PredictionMarketArbitrageDetector(
            runtime,
            risk,
            SpreadPredictor(20, runtime.min_net_spread_bps),
        )
        now = datetime.now(tz=UTC)
        quotes = [
            PredictionMarketQuote(
                platform="Polymarket",
                event_id="unmapped-event",
                question="Will it happen?",
                outcome="YES",
                bid=0.45,
                ask=0.46,
                bid_size=2000,
                ask_size=2000,
                fee_bps=0,
                slippage_bps=1,
                latency_ms=100,
                observed_at=now,
            ),
            PredictionMarketQuote(
                platform="Kalshi",
                event_id="unmapped-event",
                question="Will it happen?",
                outcome="YES",
                bid=0.52,
                ask=0.53,
                bid_size=2000,
                ask_size=2000,
                fee_bps=0,
                slippage_bps=1,
                latency_ms=100,
                observed_at=now,
            ),
        ]

        opportunities = detector.detect(quotes, now)

        self.assertFalse(
            any(opportunity.kind == "prediction_same_outcome_spread" for opportunity in opportunities)
        )
        self.assertEqual({opportunity.kind for opportunity in opportunities}, {"prediction_price_dislocation"})

    def test_complete_set_requires_all_configured_outcomes(self) -> None:
        runtime = RuntimeConfig(min_net_spread_bps=10, max_position_usd=1000)
        risk = RiskConfig(min_confidence=0.1, min_depth_usd=100)
        detector = PredictionMarketArbitrageDetector(
            runtime,
            risk,
            SpreadPredictor(20, runtime.min_net_spread_bps),
        )
        now = datetime.now(tz=UTC)
        quotes = [
            PredictionMarketQuote(
                platform="Polymarket",
                event_id="event-2",
                question="Which team wins?",
                outcome="A",
                bid=0.20,
                ask=0.21,
                bid_size=2000,
                ask_size=2000,
                fee_bps=0,
                slippage_bps=1,
                latency_ms=100,
                outcome_count=3,
                observed_at=now,
            ),
            PredictionMarketQuote(
                platform="Kalshi",
                event_id="event-2",
                question="Which team wins?",
                outcome="B",
                bid=0.20,
                ask=0.21,
                bid_size=2000,
                ask_size=2000,
                fee_bps=0,
                slippage_bps=1,
                latency_ms=100,
                outcome_count=3,
                observed_at=now,
            ),
        ]

        opportunities = detector.detect(quotes, now)

        self.assertFalse(
            any(opportunity.kind == "prediction_complete_set" for opportunity in opportunities)
        )


class FakePolymarketProvider(PolymarketGammaProvider):
    def _request_json(self, url: str, timeout: float):
        self.last_url = url
        return [
            {
                "conditionId": "condition-1",
                "question": "Will it happen?",
                "outcomes": "[\"Yes\", \"No\"]",
                "outcomePrices": "[\"0.45\", \"0.55\"]",
                "bestBid": "0.44",
                "bestAsk": "0.46",
            }
        ]


class FakeKalshiProvider(KalshiMarketsProvider):
    def _request_json(self, url: str, timeout: float):
        self.last_url = url
        return {
            "markets": [
                {
                    "ticker": "TEST-1",
                    "title": "Will it happen?",
                    "yes_bid": 52,
                    "yes_ask": 53,
                    "no_bid": 47,
                    "no_ask": 48,
                }
            ]
        }


class PredictionProviderTest(unittest.TestCase):
    def test_polymarket_gamma_provider_parses_binary_quotes(self) -> None:
        config = PredictionMarketConfig.from_dict(
            {
                "name": "Polymarket",
                "source": {
                    "type": "polymarket_gamma",
                    "markets": [{"slug": "test-slug", "event_id": "event-1"}],
                },
            }
        )
        provider = FakePolymarketProvider(config)

        quotes = provider.fetch_quotes()

        self.assertIn("slug=test-slug", provider.last_url)
        self.assertEqual({quote.outcome for quote in quotes}, {"YES", "NO"})
        self.assertEqual(quotes[0].event_id, "event-1")

    def test_kalshi_provider_parses_cents_quotes(self) -> None:
        config = PredictionMarketConfig.from_dict(
            {
                "name": "Kalshi",
                "source": {
                    "type": "kalshi_markets",
                    "markets": [{"ticker": "TEST-1", "event_id": "event-1"}],
                },
            }
        )
        provider = FakeKalshiProvider(config)

        quotes = provider.fetch_quotes()

        self.assertIn("tickers=TEST-1", provider.last_url)
        self.assertEqual({quote.outcome for quote in quotes}, {"YES", "NO"})
        yes_quote = next(quote for quote in quotes if quote.outcome == "YES")
        self.assertEqual(yes_quote.bid, 0.52)
        self.assertEqual(yes_quote.ask, 0.53)


if __name__ == "__main__":
    unittest.main()
