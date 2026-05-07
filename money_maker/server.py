from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .engine import MonitorService


def serve(service: MonitorService, host: str, port: int) -> None:
    service.start()
    handler = _handler_factory(service)
    server = ThreadingHTTPServer((host, port), handler)
    try:
        print(f"Dashboard running at http://{host}:{port}")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        service.stop()


def _handler_factory(service: MonitorService) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self._send_html(INDEX_HTML)
                return
            if parsed.path == "/api/status":
                self._send_json(service.status())
                return
            if parsed.path == "/api/health":
                status = service.status()
                self._send_json(
                    {
                        "ok": bool(status["running"]),
                        "status": status,
                        "errors": list(service.monitor.latest_snapshot().errors),
                    }
                )
                return
            if parsed.path == "/api/snapshot":
                self._send_json(service.monitor.latest_snapshot().to_dict())
                return
            if parsed.path == "/api/opportunity-history":
                params = parse_qs(parsed.query)
                signature = params.get("signature", [""])[0]
                limit = int(params.get("limit", ["100"])[0])
                if not signature:
                    self.send_error(HTTPStatus.BAD_REQUEST, "signature is required")
                    return
                self._send_json(service.monitor.store.opportunity_history(signature, limit))
                return
            if parsed.path == "/api/opportunities":
                params = parse_qs(parsed.query)
                limit = int(params.get("limit", ["50"])[0])
                self._send_json({"opportunities": service.monitor.store.recent_opportunities(limit)})
                return
            if parsed.path == "/api/prediction-opportunities":
                params = parse_qs(parsed.query)
                limit = int(params.get("limit", ["50"])[0])
                self._send_json(
                    {
                        "opportunities": service.monitor.store.recent_prediction_opportunities(
                            limit
                        )
                    }
                )
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Money Maker Arbitrage Monitor</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f6f7f9;
      --surface: #ffffff;
      --ink: #17202a;
      --muted: #5d6b7a;
      --line: #d8dee6;
      --good: #0a7a4b;
      --warn: #9a5b00;
      --bad: #b42318;
      --accent: #0b5cad;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font: 14px/1.45 ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      padding: 14px 20px;
      border-bottom: 1px solid var(--line);
      background: var(--surface);
      position: sticky;
      top: 0;
      z-index: 2;
    }
    h1 {
      margin: 0;
      font-size: 18px;
      font-weight: 700;
      letter-spacing: 0;
    }
    main {
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 16px;
      padding: 16px 20px 28px;
    }
    .status {
      display: grid;
      grid-template-columns: repeat(5, minmax(120px, 1fr));
      gap: 1px;
      border: 1px solid var(--line);
      background: var(--line);
    }
    .metric {
      min-height: 72px;
      padding: 12px;
      background: var(--surface);
    }
    .label {
      color: var(--muted);
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0;
    }
    .value {
      margin-top: 6px;
      font-size: 22px;
      font-weight: 700;
      white-space: nowrap;
    }
    .toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .filters {
      display: grid;
      grid-template-columns: repeat(7, minmax(120px, 1fr));
      gap: 8px;
      align-items: end;
    }
    .filter {
      display: grid;
      gap: 4px;
    }
    select, input {
      min-height: 34px;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: var(--surface);
      color: var(--ink);
      padding: 6px 8px;
    }
    button {
      min-width: 38px;
      min-height: 34px;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: var(--surface);
      color: var(--ink);
      cursor: pointer;
    }
    button:hover { border-color: var(--accent); }
    section {
      border: 1px solid var(--line);
      background: var(--surface);
    }
    section h2 {
      margin: 0;
      padding: 12px 14px;
      font-size: 15px;
      border-bottom: 1px solid var(--line);
    }
    .table-wrap { overflow-x: auto; }
    table {
      width: 100%;
      border-collapse: collapse;
      min-width: 920px;
    }
    th, td {
      padding: 10px 12px;
      border-bottom: 1px solid var(--line);
      text-align: left;
      vertical-align: top;
    }
    th {
      color: var(--muted);
      font-size: 12px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0;
      background: #fbfcfd;
    }
    tr:last-child td { border-bottom: 0; }
    .num { text-align: right; font-variant-numeric: tabular-nums; }
    .good { color: var(--good); font-weight: 700; }
    .warn { color: var(--warn); font-weight: 700; }
    .bad { color: var(--bad); font-weight: 700; }
    .muted { color: var(--muted); }
    .action { max-width: 360px; }
    @media (max-width: 820px) {
      header, .toolbar { align-items: flex-start; flex-direction: column; }
      main { padding: 12px; }
      .status { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .value { font-size: 19px; white-space: normal; }
    }
  </style>
</head>
<body>
  <header>
    <h1>Money Maker Arbitrage Monitor</h1>
    <div class="toolbar">
      <span class="muted" id="updated">Waiting for first tick</span>
      <button id="refresh" title="Refresh">Refresh</button>
    </div>
  </header>
  <main>
    <div class="status">
      <div class="metric"><div class="label">Running</div><div class="value" id="running">-</div></div>
      <div class="metric"><div class="label">Ticks</div><div class="value" id="ticks">0</div></div>
      <div class="metric"><div class="label">Quotes</div><div class="value" id="quotes">0</div></div>
      <div class="metric"><div class="label">Live Opps</div><div class="value" id="liveOpps">0</div></div>
      <div class="metric"><div class="label">Stored Opps</div><div class="value" id="storedOpps">0</div></div>
    </div>
    <div class="filters">
      <label class="filter"><span class="label">Chain</span><select id="chainFilter"><option value="">All</option></select></label>
      <label class="filter"><span class="label">Protocol</span><select id="protocolFilter"><option value="">All</option></select></label>
      <label class="filter"><span class="label">Platform</span><select id="platformFilter"><option value="">All</option></select></label>
      <label class="filter"><span class="label">Event</span><input id="eventFilter" placeholder="Event id"></label>
      <label class="filter"><span class="label">Min Edge</span><input id="edgeFilter" type="number" step="0.1" placeholder="bps"></label>
      <label class="filter"><span class="label">Quality</span><select id="qualityFilter"><option value="">All</option></select></label>
      <label class="filter"><span class="label">Status</span><select id="statusFilter"><option value="">All</option></select></label>
    </div>
    <section>
      <h2>On-chain Opportunities</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Symbol</th>
              <th>Route</th>
              <th class="num">Buy</th>
              <th class="num">Sell</th>
              <th class="num">Net bps</th>
              <th class="num">Expected bps</th>
              <th class="num">Confidence</th>
              <th class="num">Best Size</th>
              <th>Quality</th>
              <th>Status</th>
              <th class="num">Profit</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody id="opportunities"></tbody>
        </table>
      </div>
    </section>
    <section>
      <h2>Prediction Market Signals</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Event</th>
              <th>Kind</th>
              <th class="num">Net bps</th>
              <th class="num">Expected bps</th>
              <th class="num">Confidence</th>
              <th class="num">Best Size</th>
              <th>Quality</th>
              <th>Status</th>
              <th class="num">Profit</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody id="predictionOpportunities"></tbody>
        </table>
      </div>
    </section>
    <section>
      <h2>Latest On-chain Quotes</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Market</th>
              <th>Symbol</th>
              <th class="num">Bid</th>
              <th class="num">Ask</th>
              <th class="num">Depth USD</th>
              <th class="num">Fee bps</th>
              <th>Quality</th>
              <th class="num">Latency ms</th>
            </tr>
          </thead>
          <tbody id="quoteRows"></tbody>
        </table>
      </div>
    </section>
    <section>
      <h2>Latest Prediction Quotes</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Platform</th>
              <th>Event</th>
              <th>Outcome</th>
              <th class="num">Bid</th>
              <th class="num">Ask</th>
              <th class="num">Depth USD</th>
              <th class="num">Fee bps</th>
              <th>Quality</th>
              <th class="num">Latency ms</th>
            </tr>
          </thead>
          <tbody id="predictionQuoteRows"></tbody>
        </table>
      </div>
    </section>
  </main>
  <script>
    const fmt = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
    const money = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 2 });
    let latestSnapshot = { opportunities: [], prediction_opportunities: [], quotes: [], prediction_quotes: [] };

    function setText(id, value) {
      document.getElementById(id).textContent = value;
    }

    function price(value) {
      if (value >= 1000) return fmt.format(value);
      if (value >= 1) return value.toFixed(4);
      return value.toFixed(8);
    }

    function filterValue(id) {
      return document.getElementById(id).value.trim().toLowerCase();
    }

    function passesFilters(item, type) {
      const chain = filterValue("chainFilter");
      const protocol = filterValue("protocolFilter");
      const platform = filterValue("platformFilter");
      const event = filterValue("eventFilter");
      const quality = filterValue("qualityFilter");
      const status = filterValue("statusFilter");
      const minEdge = Number(document.getElementById("edgeFilter").value || "-Infinity");
      const edge = type === "prediction" ? item.net_edge_bps : item.net_spread_bps;
      if (edge < minEdge) return false;
      if (quality && item.data_quality !== quality) return false;
      if (status && item.lifecycle_status !== status) return false;
      if (event && !(item.event_id || "").toLowerCase().includes(event)) return false;
      if (chain && type === "onchain") {
        const chains = [item.buy_quote?.chain, item.sell_quote?.chain].map(x => (x || "").toLowerCase());
        if (!chains.includes(chain)) return false;
      }
      if (protocol && type === "onchain") {
        const protocols = [item.buy_quote?.protocol, item.sell_quote?.protocol].map(x => (x || "").toLowerCase());
        if (!protocols.includes(protocol)) return false;
      }
      if (platform && type === "prediction") {
        const platforms = (item.legs || []).map(x => (x.platform || "").toLowerCase());
        if (!platforms.includes(platform)) return false;
      }
      return true;
    }

    function optionSet(values) {
      return [...new Set(values.filter(Boolean).map(x => String(x).toLowerCase()))].sort();
    }

    function syncOptions(id, values) {
      const el = document.getElementById(id);
      const current = el.value;
      el.innerHTML = "<option value=''>All</option>" + optionSet(values).map(value => `<option value="${value}">${value}</option>`).join("");
      el.value = optionSet(values).includes(current) ? current : "";
    }

    function updateFilterOptions(snapshot) {
      syncOptions("chainFilter", snapshot.quotes.map(item => item.chain));
      syncOptions("protocolFilter", snapshot.quotes.map(item => item.protocol));
      syncOptions("platformFilter", snapshot.prediction_quotes.map(item => item.platform));
      syncOptions("qualityFilter", [
        ...snapshot.quotes.map(item => item.data_quality),
        ...snapshot.prediction_quotes.map(item => item.data_quality),
        ...snapshot.opportunities.map(item => item.data_quality),
        ...snapshot.prediction_opportunities.map(item => item.data_quality)
      ]);
      syncOptions("statusFilter", [
        ...snapshot.opportunities.map(item => item.lifecycle_status),
        ...snapshot.prediction_opportunities.map(item => item.lifecycle_status)
      ]);
    }

    function renderOpportunities(items) {
      const body = document.getElementById("opportunities");
      body.innerHTML = "";
      items = items.filter(item => passesFilters(item, "onchain"));
      if (!items.length) {
        body.innerHTML = "<tr><td colspan='12' class='muted'>No actionable spread above threshold.</td></tr>";
        return;
      }
      for (const item of items) {
        const row = document.createElement("tr");
        const confClass = item.confidence >= 0.75 ? "good" : item.confidence >= 0.6 ? "warn" : "bad";
        row.innerHTML = `
          <td>${item.symbol}</td>
          <td>${item.buy_market} -> ${item.sell_market}</td>
          <td class="num">${price(item.buy_price)}</td>
          <td class="num">${price(item.sell_price)}</td>
          <td class="num good">${item.net_spread_bps.toFixed(2)}</td>
          <td class="num">${item.expected_net_spread_bps.toFixed(2)}</td>
          <td class="num ${confClass}">${Math.round(item.confidence * 100)}%</td>
          <td class="num">${money.format(item.best_notional_usd || item.max_notional_usd)}</td>
          <td>${item.data_quality}</td>
          <td>${item.lifecycle_status}</td>
          <td class="num good">${money.format(item.estimated_profit_usd)}</td>
          <td class="action">${item.action}</td>
        `;
        body.appendChild(row);
      }
    }

    function renderPredictionOpportunities(items) {
      const body = document.getElementById("predictionOpportunities");
      body.innerHTML = "";
      items = items.filter(item => passesFilters(item, "prediction"));
      if (!items.length) {
        body.innerHTML = "<tr><td colspan='10' class='muted'>No prediction market edge above threshold.</td></tr>";
        return;
      }
      for (const item of items) {
        const row = document.createElement("tr");
        const confClass = item.confidence >= 0.75 ? "good" : item.confidence >= 0.6 ? "warn" : "bad";
        row.innerHTML = `
          <td>${item.event_id}</td>
          <td>${item.kind}</td>
          <td class="num good">${item.net_edge_bps.toFixed(2)}</td>
          <td class="num">${item.expected_net_edge_bps.toFixed(2)}</td>
          <td class="num ${confClass}">${Math.round(item.confidence * 100)}%</td>
          <td class="num">${money.format(item.best_notional_usd || item.max_notional_usd)}</td>
          <td>${item.data_quality}</td>
          <td>${item.lifecycle_status}</td>
          <td class="num good">${money.format(item.estimated_profit_usd)}</td>
          <td class="action">${item.action}</td>
        `;
        body.appendChild(row);
      }
    }

    function renderQuotes(items) {
      const body = document.getElementById("quoteRows");
      body.innerHTML = "";
      for (const item of items) {
        const row = document.createElement("tr");
        row.innerHTML = `
          <td>${item.market}</td>
          <td>${item.symbol}</td>
          <td class="num">${price(item.bid)}</td>
          <td class="num">${price(item.ask)}</td>
          <td class="num">${money.format(item.min_depth_usd)}</td>
          <td class="num">${item.fee_bps.toFixed(2)}</td>
          <td>${item.data_quality}</td>
          <td class="num">${item.latency_ms}</td>
        `;
        body.appendChild(row);
      }
    }

    function renderPredictionQuotes(items) {
      const body = document.getElementById("predictionQuoteRows");
      body.innerHTML = "";
      for (const item of items) {
        const row = document.createElement("tr");
        row.innerHTML = `
          <td>${item.platform}</td>
          <td>${item.event_id}</td>
          <td>${item.outcome}</td>
          <td class="num">${item.bid.toFixed(4)}</td>
          <td class="num">${item.ask.toFixed(4)}</td>
          <td class="num">${money.format(item.min_depth_usd)}</td>
          <td class="num">${item.fee_bps.toFixed(2)}</td>
          <td>${item.data_quality}</td>
          <td class="num">${item.latency_ms}</td>
        `;
        body.appendChild(row);
      }
    }

    async function refresh() {
      const [statusRes, snapshotRes] = await Promise.all([
        fetch("/api/status", { cache: "no-store" }),
        fetch("/api/snapshot", { cache: "no-store" })
      ]);
      const status = await statusRes.json();
      const snapshot = await snapshotRes.json();
      latestSnapshot = snapshot;
      updateFilterOptions(snapshot);
      setText("running", status.running ? "Yes" : "No");
      setText("ticks", status.ticks);
      setText("quotes", status.quote_count + status.prediction_quote_count);
      setText("liveOpps", status.opportunity_count);
      setText("storedOpps", status.stored_opportunities + status.stored_prediction_opportunities);
      setText("updated", `Last tick ${status.last_observed_at}`);
      renderOpportunities(snapshot.opportunities);
      renderPredictionOpportunities(snapshot.prediction_opportunities);
      renderQuotes(snapshot.quotes);
      renderPredictionQuotes(snapshot.prediction_quotes);
    }

    document.getElementById("refresh").addEventListener("click", refresh);
    for (const id of ["chainFilter", "protocolFilter", "platformFilter", "eventFilter", "edgeFilter", "qualityFilter", "statusFilter"]) {
      document.getElementById(id).addEventListener("input", () => {
        renderOpportunities(latestSnapshot.opportunities);
        renderPredictionOpportunities(latestSnapshot.prediction_opportunities);
      });
    }
    refresh();
    setInterval(refresh, 2000);
  </script>
</body>
</html>
"""
