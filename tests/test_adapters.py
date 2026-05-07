from __future__ import annotations

import unittest

from money_maker.adapters import (
    BinanceSpotBookTickerProvider,
    KrakenSpotTickerProvider,
    OkxSpotTickerProvider,
)
from money_maker.config import MarketConfig


class FakeBinanceProvider(BinanceSpotBookTickerProvider):
    def _request_json(self, url: str, timeout: float):
        self.last_url = url
        return {
            "symbol": "BTCUSDT",
            "bidPrice": "65000.10",
            "bidQty": "0.50",
            "askPrice": "65001.20",
            "askQty": "0.40",
        }


class FakeOkxProvider(OkxSpotTickerProvider):
    def _request_json(self, url: str, timeout: float):
        self.last_url = url
        return {
            "code": "0",
            "msg": "",
            "data": [
                {
                    "instId": "BTC-USDT",
                    "bidPx": "65002.10",
                    "bidSz": "0.30",
                    "askPx": "65003.20",
                    "askSz": "0.20",
                }
            ],
        }


class FakeKrakenProvider(KrakenSpotTickerProvider):
    def _request_json(self, url: str, timeout: float):
        self.last_url = url
        return {
            "error": [],
            "result": {
                "XBTUSDT": {
                    "a": ["65004.20", "1", "0.25"],
                    "b": ["65003.10", "1", "0.35"],
                }
            },
        }


class ExchangeAdapterTest(unittest.TestCase):
    def test_binance_book_ticker_parsing(self) -> None:
        market = MarketConfig.from_dict(
            {
                "name": "Binance",
                "symbols": ["BTC/USDT"],
                "fee_bps": 10,
                "source": {"type": "binance_spot", "base_url": "https://api.binance.com"},
            }
        )
        provider = FakeBinanceProvider(market)

        quote = provider.fetch_quotes()[0]

        self.assertIn("symbol=BTCUSDT", provider.last_url)
        self.assertEqual(quote.bid, 65000.10)
        self.assertEqual(quote.ask_size, 0.40)

    def test_okx_ticker_parsing(self) -> None:
        market = MarketConfig.from_dict(
            {
                "name": "OKX",
                "symbols": ["BTC/USDT"],
                "source": {"type": "okx_spot", "base_url": "https://www.okx.com"},
            }
        )
        provider = FakeOkxProvider(market)

        quote = provider.fetch_quotes()[0]

        self.assertIn("instId=BTC-USDT", provider.last_url)
        self.assertEqual(quote.bid, 65002.10)
        self.assertEqual(quote.ask_size, 0.20)

    def test_kraken_ticker_parsing_with_symbol_map(self) -> None:
        market = MarketConfig.from_dict(
            {
                "name": "Kraken",
                "symbols": ["BTC/USDT"],
                "source": {
                    "type": "kraken_spot",
                    "base_url": "https://api.kraken.com/0",
                    "symbol_map": {"BTC/USDT": "XBTUSDT"},
                },
            }
        )
        provider = FakeKrakenProvider(market)

        quote = provider.fetch_quotes()[0]

        self.assertIn("pair=XBTUSDT", provider.last_url)
        self.assertEqual(quote.ask, 65004.20)
        self.assertEqual(quote.bid_size, 0.35)


if __name__ == "__main__":
    unittest.main()
