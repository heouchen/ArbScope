from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Any

from .models import Opportunity, PredictionMarketOpportunity, isoformat


class OpportunityStore:
    def __init__(self, db_path: str, dedupe_window_seconds: float = 30.0) -> None:
        self.db_path = Path(db_path)
        self.dedupe_window_seconds = max(0.0, float(dedupe_window_seconds))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS opportunities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    signature TEXT NOT NULL DEFAULT '',
                    dedupe_bucket INTEGER NOT NULL DEFAULT 0,
                    observed_at TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    buy_market TEXT NOT NULL,
                    sell_market TEXT NOT NULL,
                    buy_price REAL NOT NULL,
                    sell_price REAL NOT NULL,
                    gross_spread_bps REAL NOT NULL,
                    net_spread_bps REAL NOT NULL,
                    expected_net_spread_bps REAL NOT NULL,
                    confidence REAL NOT NULL,
                    max_notional_usd REAL NOT NULL,
                    estimated_profit_usd REAL NOT NULL,
                    action TEXT NOT NULL,
                    risk_notes_json TEXT NOT NULL,
                    raw_json TEXT NOT NULL
                )
                """
            )
            self._ensure_columns(
                conn,
                "opportunities",
                {
                    "signature": "TEXT NOT NULL DEFAULT ''",
                    "dedupe_bucket": "INTEGER NOT NULL DEFAULT 0",
                },
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_opportunities_observed
                ON opportunities(observed_at DESC)
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_opportunities_signature_bucket
                ON opportunities(signature, dedupe_bucket)
                WHERE signature != ''
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS prediction_opportunities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    signature TEXT NOT NULL DEFAULT '',
                    dedupe_bucket INTEGER NOT NULL DEFAULT 0,
                    observed_at TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    gross_edge_bps REAL NOT NULL,
                    net_edge_bps REAL NOT NULL,
                    expected_net_edge_bps REAL NOT NULL,
                    confidence REAL NOT NULL,
                    max_notional_usd REAL NOT NULL,
                    estimated_profit_usd REAL NOT NULL,
                    action TEXT NOT NULL,
                    risk_notes_json TEXT NOT NULL,
                    raw_json TEXT NOT NULL
                )
                """
            )
            self._ensure_columns(
                conn,
                "prediction_opportunities",
                {
                    "signature": "TEXT NOT NULL DEFAULT ''",
                    "dedupe_bucket": "INTEGER NOT NULL DEFAULT 0",
                },
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_prediction_opportunities_observed
                ON prediction_opportunities(observed_at DESC)
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_prediction_opportunities_signature_bucket
                ON prediction_opportunities(signature, dedupe_bucket)
                WHERE signature != ''
                """
            )

    def _ensure_columns(
        self,
        conn: sqlite3.Connection,
        table: str,
        columns: dict[str, str],
    ) -> None:
        existing = {
            str(row["name"])
            for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for name, definition in columns.items():
            if name not in existing:
                try:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                except sqlite3.OperationalError as exc:
                    if "duplicate column name" not in str(exc).lower():
                        raise

    def save_opportunities(self, opportunities: list[Opportunity]) -> None:
        if not opportunities:
            return
        rows = [
            (
                opp.signature,
                self._dedupe_bucket(opp.observed_at),
                isoformat(opp.observed_at),
                opp.kind,
                opp.symbol,
                opp.buy_market,
                opp.sell_market,
                opp.buy_price,
                opp.sell_price,
                opp.gross_spread_bps,
                opp.net_spread_bps,
                opp.expected_net_spread_bps,
                opp.confidence,
                opp.max_notional_usd,
                opp.estimated_profit_usd,
                opp.action,
                json.dumps(list(opp.risk_notes), separators=(",", ":")),
                json.dumps(opp.to_dict(), separators=(",", ":")),
            )
            for opp in opportunities
        ]
        with self.lock, self._connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO opportunities (
                    signature, dedupe_bucket, observed_at, kind, symbol, buy_market, sell_market,
                    buy_price, sell_price, gross_spread_bps, net_spread_bps,
                    expected_net_spread_bps, confidence, max_notional_usd,
                    estimated_profit_usd, action, risk_notes_json, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

    def recent_opportunities(self, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT raw_json
                FROM opportunities
                ORDER BY observed_at DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [json.loads(row["raw_json"]) for row in rows]

    def opportunity_history(self, signature: str, limit: int = 100) -> dict[str, list[dict[str, Any]]]:
        limit = max(1, min(int(limit), 1000))
        with self.lock, self._connect() as conn:
            onchain_rows = conn.execute(
                """
                SELECT raw_json
                FROM opportunities
                WHERE signature = ?
                ORDER BY observed_at ASC, id ASC
                LIMIT ?
                """,
                (signature, limit),
            ).fetchall()
            prediction_rows = conn.execute(
                """
                SELECT raw_json
                FROM prediction_opportunities
                WHERE signature = ?
                ORDER BY observed_at ASC, id ASC
                LIMIT ?
                """,
                (signature, limit),
            ).fetchall()
        return {
            "opportunities": [json.loads(row["raw_json"]) for row in onchain_rows],
            "prediction_opportunities": [
                json.loads(row["raw_json"]) for row in prediction_rows
            ],
        }

    def count(self) -> int:
        with self.lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS count FROM opportunities").fetchone()
        return int(row["count"])

    def save_prediction_opportunities(
        self, opportunities: list[PredictionMarketOpportunity]
    ) -> None:
        if not opportunities:
            return
        rows = [
            (
                opp.signature,
                self._dedupe_bucket(opp.observed_at),
                isoformat(opp.observed_at),
                opp.kind,
                opp.event_id,
                opp.question,
                opp.gross_edge_bps,
                opp.net_edge_bps,
                opp.expected_net_edge_bps,
                opp.confidence,
                opp.max_notional_usd,
                opp.estimated_profit_usd,
                opp.action,
                json.dumps(list(opp.risk_notes), separators=(",", ":")),
                json.dumps(opp.to_dict(), separators=(",", ":")),
            )
            for opp in opportunities
        ]
        with self.lock, self._connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO prediction_opportunities (
                    signature, dedupe_bucket, observed_at, kind, event_id, question,
                    gross_edge_bps, net_edge_bps, expected_net_edge_bps, confidence,
                    max_notional_usd, estimated_profit_usd, action, risk_notes_json, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

    def recent_prediction_opportunities(self, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT raw_json
                FROM prediction_opportunities
                ORDER BY observed_at DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [json.loads(row["raw_json"]) for row in rows]

    def count_prediction(self) -> int:
        with self.lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM prediction_opportunities"
            ).fetchone()
        return int(row["count"])

    def _dedupe_bucket(self, observed_at) -> int:
        if self.dedupe_window_seconds <= 0:
            return int(observed_at.timestamp() * 1000)
        return int(observed_at.timestamp() // self.dedupe_window_seconds)
