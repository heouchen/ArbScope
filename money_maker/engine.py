from __future__ import annotations

import threading
from dataclasses import replace
from datetime import UTC, datetime
from typing import Callable

from .adapters import MarketDataProvider, build_provider
from .config import AppConfig
from .detectors import CrossMarketArbitrageDetector
from .models import MonitorSnapshot, Opportunity, Quote
from .models import PredictionMarketOpportunity, PredictionMarketQuote, data_quality_at_least
from .prediction import SpreadPredictor
from .prediction_markets import (
    PredictionMarketArbitrageDetector,
    PredictionMarketDataProvider,
    build_prediction_provider,
)
from .storage import OpportunityStore


SnapshotCallback = Callable[[MonitorSnapshot], None]


class ArbitrageMonitor:
    def __init__(self, config: AppConfig, store: OpportunityStore | None = None) -> None:
        self.config = config
        self.providers: list[MarketDataProvider] = [build_provider(market) for market in config.markets]
        self.prediction_providers: list[PredictionMarketDataProvider] = [
            build_prediction_provider(market) for market in config.prediction_markets
        ]
        self.predictor = SpreadPredictor(
            window=config.runtime.history_window,
            threshold_bps=config.runtime.min_net_spread_bps,
        )
        self.prediction_predictor = SpreadPredictor(
            window=config.runtime.history_window,
            threshold_bps=config.runtime.min_net_spread_bps,
        )
        self.detector = CrossMarketArbitrageDetector(
            runtime=config.runtime,
            risk=config.risk,
            predictor=self.predictor,
        )
        self.prediction_detector = PredictionMarketArbitrageDetector(
            runtime=config.runtime,
            risk=config.risk,
            predictor=self.prediction_predictor,
            event_mappings=config.event_mappings,
        )
        self.store = store or OpportunityStore(
            config.runtime.db_path,
            dedupe_window_seconds=config.runtime.dedupe_window_seconds,
        )
        self._snapshot = MonitorSnapshot(
            observed_at=datetime.now(tz=UTC),
            quotes=(),
            opportunities=(),
            prediction_quotes=(),
            prediction_opportunities=(),
            errors=(),
        )
        self._snapshot_lock = threading.Lock()
        self._ticks = 0
        self._opportunity_state: dict[str, Opportunity] = {}
        self._prediction_opportunity_state: dict[str, PredictionMarketOpportunity] = {}

    @property
    def ticks(self) -> int:
        return self._ticks

    def latest_snapshot(self) -> MonitorSnapshot:
        with self._snapshot_lock:
            return self._snapshot

    def tick(self) -> MonitorSnapshot:
        observed_at = datetime.now(tz=UTC)
        quotes: list[Quote] = []
        errors: list[str] = []
        for provider in self.providers:
            try:
                quotes.extend(provider.fetch_quotes())
            except Exception as exc:
                errors.append(f"{provider.market.name}: {exc}")

        prediction_quotes = []
        for provider in self.prediction_providers:
            try:
                prediction_quotes.extend(provider.fetch_quotes())
            except Exception as exc:
                errors.append(f"{provider.market.name}: {exc}")

        fresh_quotes = self._filter_usable_quotes(quotes, observed_at)
        fresh_prediction_quotes = self._filter_usable_prediction_quotes(
            self._apply_event_mappings(prediction_quotes),
            observed_at,
        )
        opportunities = self.detector.detect(fresh_quotes, observed_at)
        prediction_opportunities = self.prediction_detector.detect(
            fresh_prediction_quotes,
            observed_at,
        )
        opportunities = self._apply_lifecycle(opportunities, observed_at)
        prediction_opportunities = self._apply_prediction_lifecycle(
            prediction_opportunities,
            observed_at,
        )
        self.store.save_opportunities(opportunities)
        self.store.save_prediction_opportunities(prediction_opportunities)
        snapshot = MonitorSnapshot(
            observed_at=observed_at,
            quotes=tuple(fresh_quotes),
            opportunities=tuple(opportunities),
            prediction_quotes=tuple(fresh_prediction_quotes),
            prediction_opportunities=tuple(prediction_opportunities),
            errors=tuple(errors),
        )
        with self._snapshot_lock:
            self._snapshot = snapshot
            self._ticks += 1
        return snapshot

    def run(
        self,
        stop_event: threading.Event | None = None,
        callback: SnapshotCallback | None = None,
        max_ticks: int | None = None,
    ) -> None:
        stop_event = stop_event or threading.Event()
        ticks = 0
        while not stop_event.is_set():
            snapshot = self.tick()
            ticks += 1
            if callback:
                callback(snapshot)
            if max_ticks is not None and ticks >= max_ticks:
                break
            stop_event.wait(self.config.runtime.poll_interval_seconds)

    def _filter_usable_quotes(self, quotes: list[Quote], observed_at: datetime) -> list[Quote]:
        max_age = self.config.runtime.stale_quote_seconds
        usable: list[Quote] = []
        for quote in quotes:
            quality = quote.data_quality
            if (observed_at - quote.observed_at).total_seconds() > max_age:
                quality = "stale"
            quote = replace(quote, data_quality=quality)
            if data_quality_at_least(quote.data_quality, self.config.runtime.min_data_quality):
                usable.append(quote)
        return usable

    def _filter_usable_prediction_quotes(
        self, quotes: list[PredictionMarketQuote], observed_at: datetime
    ) -> list[PredictionMarketQuote]:
        max_age = self.config.runtime.stale_quote_seconds
        usable: list[PredictionMarketQuote] = []
        for quote in quotes:
            quality = quote.data_quality
            if (observed_at - quote.observed_at).total_seconds() > max_age:
                quality = "stale"
            quote = replace(quote, data_quality=quality)
            if data_quality_at_least(quote.data_quality, self.config.runtime.min_data_quality):
                usable.append(quote)
        return usable

    def _apply_event_mappings(
        self, quotes: list[PredictionMarketQuote]
    ) -> list[PredictionMarketQuote]:
        if not self.config.event_mappings:
            return quotes
        mapped: list[PredictionMarketQuote] = []
        for quote in quotes:
            mapped.append(self._map_quote(quote))
        return mapped

    def _map_quote(self, quote: PredictionMarketQuote) -> PredictionMarketQuote:
        for mapping in self.config.event_mappings:
            platform_meta = mapping.platforms.get(quote.platform)
            if not platform_meta:
                continue
            ids = {
                str(platform_meta.get("market_id", "")),
                str(platform_meta.get("ticker", "")),
                str(platform_meta.get("slug", "")),
                mapping.event_id,
            }
            ids.discard("")
            if quote.event_id not in ids and quote.market_id not in ids:
                continue
            outcome = mapping.outcome_mappings.get(quote.platform, {}).get(
                quote.outcome.upper(),
                quote.outcome.upper(),
            )
            return replace(quote, event_id=mapping.event_id, outcome=outcome)
        return quote

    def _apply_lifecycle(
        self, opportunities: list[Opportunity], observed_at: datetime
    ) -> list[Opportunity]:
        current: dict[str, Opportunity] = {}
        enriched: list[Opportunity] = []
        for opportunity in opportunities:
            previous = self._opportunity_state.get(opportunity.signature)
            if previous is None:
                updated = replace(
                    opportunity,
                    lifecycle_status="new",
                    first_seen_at=observed_at,
                    last_seen_at=observed_at,
                    peak_edge_bps=opportunity.net_spread_bps,
                )
            else:
                status = (
                    "weakening"
                    if opportunity.net_spread_bps < previous.net_spread_bps
                    else "active"
                )
                updated = replace(
                    opportunity,
                    lifecycle_status=status,
                    first_seen_at=previous.first_seen_at,
                    last_seen_at=observed_at,
                    peak_edge_bps=max(previous.peak_edge_bps, opportunity.net_spread_bps),
                )
            current[updated.signature] = updated
            enriched.append(updated)
        for signature, previous in self._opportunity_state.items():
            if signature not in current and previous.lifecycle_status != "gone":
                gone = replace(
                    previous,
                    lifecycle_status="gone",
                    last_seen_at=observed_at,
                    observed_at=observed_at,
                    estimated_profit_usd=0.0,
                )
                current[signature] = gone
                enriched.append(gone)
        self._opportunity_state = current
        return enriched

    def _apply_prediction_lifecycle(
        self,
        opportunities: list[PredictionMarketOpportunity],
        observed_at: datetime,
    ) -> list[PredictionMarketOpportunity]:
        current: dict[str, PredictionMarketOpportunity] = {}
        enriched: list[PredictionMarketOpportunity] = []
        for opportunity in opportunities:
            previous = self._prediction_opportunity_state.get(opportunity.signature)
            if previous is None:
                updated = replace(
                    opportunity,
                    lifecycle_status="new",
                    first_seen_at=observed_at,
                    last_seen_at=observed_at,
                    peak_edge_bps=opportunity.net_edge_bps,
                )
            else:
                status = (
                    "weakening"
                    if opportunity.net_edge_bps < previous.net_edge_bps
                    else "active"
                )
                updated = replace(
                    opportunity,
                    lifecycle_status=status,
                    first_seen_at=previous.first_seen_at,
                    last_seen_at=observed_at,
                    peak_edge_bps=max(previous.peak_edge_bps, opportunity.net_edge_bps),
                )
            current[updated.signature] = updated
            enriched.append(updated)
        for signature, previous in self._prediction_opportunity_state.items():
            if signature not in current and previous.lifecycle_status != "gone":
                gone = replace(
                    previous,
                    lifecycle_status="gone",
                    last_seen_at=observed_at,
                    observed_at=observed_at,
                    estimated_profit_usd=0.0,
                )
                current[signature] = gone
                enriched.append(gone)
        self._prediction_opportunity_state = current
        return enriched


class MonitorService:
    def __init__(self, monitor: ArbitrageMonitor) -> None:
        self.monitor = monitor
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self.monitor.run, args=(self.stop_event,), daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)

    def status(self) -> dict[str, object]:
        thread_alive = bool(self.thread and self.thread.is_alive())
        snapshot = self.monitor.latest_snapshot()
        return {
            "running": thread_alive,
            "ticks": self.monitor.ticks,
            "last_observed_at": snapshot.to_dict()["observed_at"],
            "quote_count": len(snapshot.quotes),
            "prediction_quote_count": len(snapshot.prediction_quotes),
            "opportunity_count": len(snapshot.opportunities)
            + len(snapshot.prediction_opportunities),
            "onchain_opportunity_count": len(snapshot.opportunities),
            "prediction_opportunity_count": len(snapshot.prediction_opportunities),
            "stored_opportunities": self.monitor.store.count(),
            "stored_prediction_opportunities": self.monitor.store.count_prediction(),
        }


def format_console_snapshot(snapshot: MonitorSnapshot) -> str:
    if snapshot.errors:
        errors = "; ".join(snapshot.errors)
    else:
        errors = "none"
    lines = [
        f"[{snapshot.to_dict()['observed_at']}] onchain_quotes={len(snapshot.quotes)} "
        f"prediction_quotes={len(snapshot.prediction_quotes)} "
        f"onchain_opportunities={len(snapshot.opportunities)} "
        f"prediction_opportunities={len(snapshot.prediction_opportunities)} errors={errors}"
    ]
    for opp in snapshot.opportunities[:10]:
        lines.append(
            "  "
            f"{opp.symbol}: buy {opp.buy_market} @{opp.buy_price:.8g}, "
            f"sell {opp.sell_market} @{opp.sell_price:.8g}, "
            f"net={opp.net_spread_bps:.2f} bps, "
            f"status={opp.lifecycle_status}, quality={opp.data_quality}, "
            f"size=${opp.best_notional_usd:.2f}, "
            f"expected={opp.expected_net_spread_bps:.2f} bps, "
            f"confidence={opp.confidence:.0%}, "
            f"profit=${opp.estimated_profit_usd:.2f}"
        )
    for opp in snapshot.prediction_opportunities[:10]:
        lines.append(
            "  "
            f"{opp.event_id}: {opp.kind}, "
            f"net={opp.net_edge_bps:.2f} bps, "
            f"status={opp.lifecycle_status}, quality={opp.data_quality}, "
            f"size=${opp.best_notional_usd:.2f}, "
            f"expected={opp.expected_net_edge_bps:.2f} bps, "
            f"confidence={opp.confidence:.0%}, "
            f"profit=${opp.estimated_profit_usd:.2f}; "
            f"{opp.action}"
        )
    return "\n".join(lines)
