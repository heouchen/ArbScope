# ArbScope

ArbScope is a self-contained arbitrage detection system for on-chain pools and prediction
markets. It continuously monitors multiple venues, estimates net edge after costs, predicts whether
each spread is likely to persist, and surfaces actionable opportunities through a CLI, SQLite
history, and a lightweight HTTP dashboard.

This project does not guarantee profit. It models fees, slippage, depth and latency, but real
execution risk remains. It does not sign, route or submit trades.

## What It Detects

- On-chain cross-pool arbitrage for the same pair, for example buying `WETH/USDC` from one DEX pool
  and selling through another.
- Prediction market complete-set arbitrage, for example buying the cheapest exhaustive set of
  outcomes when total cost is below $1.
- Prediction market cross-platform same-outcome spreads, for example buying `YES` on Polymarket and
  selling `YES` on another platform when bid/ask edge remains after costs.
- Net spread after fees, expected slippage, latency penalty and configured on-chain gas cost.
- Position sizing uses a notional sweep from `quote_sizes_usd`, capped by observed depth and
  `max_position_usd`.
- Short-horizon spread prediction using recent momentum, volatility and threshold distance.
- Stable opportunity signatures with a configurable dedupe window, so history stores opportunity
  updates instead of repeated tick noise.

## Quick Start

Run one monitoring tick with read-only public quote endpoints:

```bash
python -m money_maker snapshot --config config.example.json
```

Run continuous monitoring and write detected opportunities to SQLite:

```bash
python -m money_maker monitor --config config.example.json
```

Start the dashboard:

```bash
python -m money_maker serve --config config.example.json --host 127.0.0.1 --port 8765
```

Then open `http://127.0.0.1:8765`.

## Configuration

The example config uses unauthenticated read-only market data. Each venue defines cost assumptions,
latency and a data source. The monitor does not sign, route or submit trades.

Supported on-chain quote source types:

- `static`: fixed quotes, useful for tests or controlled local checks.
- `http_json`: generic unauthenticated HTTP JSON ticker endpoint. Configure JSON paths for bid,
  ask and optional sizes.
- `binance_spot`, `okx_spot`, `kraken_spot`: unauthenticated best bid/ask adapters.

Supported prediction market source types:

- `static_prediction`: fixed prediction market quotes.
- `polymarket_gamma`: read-only Polymarket Gamma metadata/prices, no trading keys.
- `kalshi_markets`: read-only Kalshi public market data parser.

Example `http_json` source:

```json
{
  "type": "http_json",
  "url": "https://example.com/ticker?symbol={symbol}",
  "bid_path": "data.bid",
  "ask_path": "data.ask",
  "bid_size_path": "data.bidSize",
  "ask_size_path": "data.askSize"
}
```

`config.prediction-live.example.json` shows how to map equivalent events across Polymarket and
Kalshi for read-only monitoring. Cross-platform same-outcome spreads are only treated as arbitrage
when `event_mappings_path` points to a registry that explicitly maps platform IDs, outcomes,
settlement wording, expiration time and risk level. Unmapped cross-platform differences are ignored
by the actionable arbitrage detector and shown only as `prediction_price_dislocation` research
signals.

For prediction markets, set `outcome_count` on static quotes when the event has more than two
outcomes. Complete-set arbitrage is only emitted when the monitor has quotes for every declared
outcome.

## Outputs

- Console alerts with route, prices, confidence, estimated net profit and risk notes.
- SQLite database at `runtime.db_path`, defaulting to `data/opportunities.sqlite3`.
- HTTP endpoints:
  - `/api/status`
  - `/api/health`
  - `/api/snapshot`
  - `/api/opportunities?limit=50`
  - `/api/prediction-opportunities?limit=50`
  - `/api/opportunity-history?signature=...`

## Tests

```bash
python -m unittest discover -s tests
```
