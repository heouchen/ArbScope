from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from money_maker.config import AppConfig
from money_maker.engine import ArbitrageMonitor


class EngineTest(unittest.TestCase):
    def test_monitor_tick_collects_quotes_and_stores_opportunities(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = AppConfig.from_dict(
                {
                    "runtime": {
                        "min_net_spread_bps": 5,
                        "max_position_usd": 1000,
                        "db_path": str(Path(tmpdir) / "opportunities.sqlite3"),
                    },
                    "risk": {"min_confidence": 0.1, "min_depth_usd": 100},
                    "markets": [
                        {
                            "name": "Low",
                            "symbols": ["BTC/USDT"],
                            "fee_bps": 1,
                            "slippage_bps": 1,
                            "latency_ms": 50,
                            "source": {
                                "type": "static",
                                "quotes": {
                                    "BTC/USDT": {
                                        "bid": 99.9,
                                        "ask": 100.0,
                                        "bid_size": 20,
                                        "ask_size": 20,
                                    }
                                },
                            },
                        },
                        {
                            "name": "High",
                            "symbols": ["BTC/USDT"],
                            "fee_bps": 1,
                            "slippage_bps": 1,
                            "latency_ms": 50,
                            "source": {
                                "type": "static",
                                "quotes": {
                                    "BTC/USDT": {
                                        "bid": 100.5,
                                        "ask": 100.6,
                                        "bid_size": 20,
                                        "ask_size": 20,
                                    }
                                },
                            },
                        },
                    ],
                }
            )
            monitor = ArbitrageMonitor(config)

            snapshot = monitor.tick()

            self.assertEqual(len(snapshot.quotes), 2)
            self.assertEqual(len(snapshot.opportunities), 1)
            self.assertEqual(monitor.store.count(), 1)

    def test_monitor_tick_supports_prediction_markets_without_onchain_markets(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = AppConfig.from_dict(
                {
                    "runtime": {
                        "min_net_spread_bps": 10,
                        "max_position_usd": 1000,
                        "db_path": str(Path(tmpdir) / "prediction.sqlite3"),
                    },
                    "risk": {"min_confidence": 0.1, "min_depth_usd": 100},
                    "markets": [],
                    "event_mappings": [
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
                    ],
                    "prediction_markets": [
                        {
                            "name": "Polymarket",
                            "source": {
                                "type": "static_prediction",
                                "quotes": [
                                    {
                                        "event_id": "event-1",
                                        "question": "Will it happen?",
                                        "outcome": "YES",
                                        "bid": 0.44,
                                        "ask": 0.45,
                                        "size": 2000,
                                    },
                                    {
                                        "event_id": "event-1",
                                        "question": "Will it happen?",
                                        "outcome": "NO",
                                        "bid": 0.53,
                                        "ask": 0.54,
                                        "size": 2000,
                                    },
                                ],
                            },
                        },
                        {
                            "name": "Kalshi",
                            "source": {
                                "type": "static_prediction",
                                "quotes": [
                                    {
                                        "event_id": "event-1",
                                        "question": "Will it happen?",
                                        "outcome": "YES",
                                        "bid": 0.52,
                                        "ask": 0.53,
                                        "size": 2000,
                                    },
                                    {
                                        "event_id": "event-1",
                                        "question": "Will it happen?",
                                        "outcome": "NO",
                                        "bid": 0.46,
                                        "ask": 0.47,
                                        "size": 2000,
                                    },
                                ],
                            },
                        },
                    ],
                }
            )
            monitor = ArbitrageMonitor(config)

            snapshot = monitor.tick()

            self.assertEqual(snapshot.quotes, ())
            self.assertEqual(len(snapshot.prediction_quotes), 4)
            self.assertGreaterEqual(len(snapshot.prediction_opportunities), 1)
            self.assertGreaterEqual(monitor.store.count_prediction(), 1)

    def test_monitor_dedupes_opportunities_within_runtime_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = AppConfig.from_dict(
                {
                    "runtime": {
                        "min_net_spread_bps": 5,
                        "max_position_usd": 1000,
                        "dedupe_window_seconds": 3600,
                        "db_path": str(Path(tmpdir) / "dedupe.sqlite3"),
                    },
                    "risk": {"min_confidence": 0.1, "min_depth_usd": 100},
                    "markets": [
                        {
                            "name": "Low",
                            "symbols": ["BTC/USDT"],
                            "fee_bps": 1,
                            "slippage_bps": 1,
                            "latency_ms": 50,
                            "source": {
                                "type": "static",
                                "quotes": {
                                    "BTC/USDT": {
                                        "bid": 99.9,
                                        "ask": 100.0,
                                        "bid_size": 20,
                                        "ask_size": 20,
                                    }
                                },
                            },
                        },
                        {
                            "name": "High",
                            "symbols": ["BTC/USDT"],
                            "fee_bps": 1,
                            "slippage_bps": 1,
                            "latency_ms": 50,
                            "source": {
                                "type": "static",
                                "quotes": {
                                    "BTC/USDT": {
                                        "bid": 100.5,
                                        "ask": 100.6,
                                        "bid_size": 20,
                                        "ask_size": 20,
                                    }
                                },
                            },
                        },
                    ],
                }
            )
            monitor = ArbitrageMonitor(config)

            monitor.tick()
            monitor.tick()

            self.assertEqual(monitor.store.count(), 1)

    def test_lifecycle_transitions_from_new_to_active_to_gone(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = AppConfig.from_dict(
                {
                    "runtime": {
                        "min_net_spread_bps": 5,
                        "max_position_usd": 1000,
                        "dedupe_window_seconds": 0,
                        "db_path": str(Path(tmpdir) / "lifecycle.sqlite3"),
                    },
                    "risk": {"min_confidence": 0.1, "min_depth_usd": 100},
                    "markets": [
                        {
                            "name": "Low",
                            "symbols": ["BTC/USDT"],
                            "source": {
                                "type": "static",
                                "quotes": {"BTC/USDT": {"bid": 99.9, "ask": 100.0, "size": 20}},
                            },
                        },
                        {
                            "name": "High",
                            "symbols": ["BTC/USDT"],
                            "source": {
                                "type": "static",
                                "quotes": {"BTC/USDT": {"bid": 101.0, "ask": 101.1, "size": 20}},
                            },
                        },
                    ],
                }
            )
            monitor = ArbitrageMonitor(config)

            first = monitor.tick()
            second = monitor.tick()
            monitor.providers = []
            third = monitor.tick()

            self.assertEqual(first.opportunities[0].lifecycle_status, "new")
            self.assertEqual(second.opportunities[0].lifecycle_status, "active")
            self.assertEqual(third.opportunities[0].lifecycle_status, "gone")

    def test_partial_quotes_are_filtered_by_quality_threshold(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = AppConfig.from_dict(
                {
                    "runtime": {
                        "min_data_quality": "top_of_book",
                        "db_path": str(Path(tmpdir) / "quality.sqlite3"),
                    },
                    "risk": {"min_confidence": 0.1, "min_depth_usd": 100},
                    "markets": [
                        {
                            "name": "Low",
                            "symbols": ["BTC/USDT"],
                            "source": {
                                "type": "static",
                                "quotes": {"BTC/USDT": {"bid": 99.9, "ask": 100.0}},
                            },
                        },
                        {
                            "name": "High",
                            "symbols": ["BTC/USDT"],
                            "source": {
                                "type": "static",
                                "quotes": {"BTC/USDT": {"bid": 101.0, "ask": 101.1}},
                            },
                        },
                    ],
                }
            )
            monitor = ArbitrageMonitor(config)

            snapshot = monitor.tick()

            self.assertEqual(snapshot.quotes, ())
            self.assertEqual(snapshot.opportunities, ())


if __name__ == "__main__":
    unittest.main()
