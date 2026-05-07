from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class RuntimeConfig:
    poll_interval_seconds: float = 2.0
    min_net_spread_bps: float = 5.0
    max_position_usd: float = 1000.0
    quote_sizes_usd: tuple[float, ...] = (100.0, 250.0, 500.0, 1000.0, 1500.0)
    min_data_quality: str = "top_of_book"
    event_mappings_path: str = ""
    history_window: int = 60
    db_path: str = "data/opportunities.sqlite3"
    dedupe_window_seconds: float = 30.0
    latency_penalty_bps_per_second: float = 1.0
    stale_quote_seconds: float = 10.0

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "RuntimeConfig":
        data = data or {}
        return cls(
            poll_interval_seconds=float(data.get("poll_interval_seconds", cls.poll_interval_seconds)),
            min_net_spread_bps=float(data.get("min_net_spread_bps", cls.min_net_spread_bps)),
            max_position_usd=float(data.get("max_position_usd", cls.max_position_usd)),
            quote_sizes_usd=tuple(
                float(size) for size in data.get("quote_sizes_usd", cls.quote_sizes_usd)
            ),
            min_data_quality=str(data.get("min_data_quality", cls.min_data_quality)),
            event_mappings_path=str(data.get("event_mappings_path", "")),
            history_window=int(data.get("history_window", cls.history_window)),
            db_path=str(data.get("db_path", cls.db_path)),
            dedupe_window_seconds=float(
                data.get("dedupe_window_seconds", cls.dedupe_window_seconds)
            ),
            latency_penalty_bps_per_second=float(
                data.get(
                    "latency_penalty_bps_per_second",
                    cls.latency_penalty_bps_per_second,
                )
            ),
            stale_quote_seconds=float(data.get("stale_quote_seconds", cls.stale_quote_seconds)),
        )


@dataclass(frozen=True)
class RiskConfig:
    min_confidence: float = 0.5
    min_depth_usd: float = 100.0

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "RiskConfig":
        data = data or {}
        return cls(
            min_confidence=float(data.get("min_confidence", cls.min_confidence)),
            min_depth_usd=float(data.get("min_depth_usd", cls.min_depth_usd)),
        )


@dataclass(frozen=True)
class MarketConfig:
    name: str
    symbols: tuple[str, ...]
    source: dict[str, Any]
    venue_type: str = "spot"
    chain: str = ""
    protocol: str = ""
    fee_bps: float = 0.0
    slippage_bps: float = 0.0
    latency_ms: int = 0
    gas_cost_usd: float = 0.0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MarketConfig":
        required = ("name", "symbols", "source")
        missing = [field_name for field_name in required if field_name not in data]
        if missing:
            raise ValueError(f"market config missing required fields: {', '.join(missing)}")
        symbols = tuple(str(symbol) for symbol in data["symbols"])
        if not symbols:
            raise ValueError(f"market {data['name']} must define at least one symbol")
        source = dict(data["source"])
        if "type" not in source:
            raise ValueError(f"market {data['name']} source must define type")
        return cls(
            name=str(data["name"]),
            venue_type=str(data.get("venue_type", "spot")),
            chain=str(data.get("chain", "")),
            protocol=str(data.get("protocol", "")),
            fee_bps=float(data.get("fee_bps", 0.0)),
            slippage_bps=float(data.get("slippage_bps", 0.0)),
            latency_ms=int(data.get("latency_ms", 0)),
            gas_cost_usd=float(data.get("gas_cost_usd", 0.0)),
            symbols=symbols,
            source=source,
        )


@dataclass(frozen=True)
class PredictionMarketConfig:
    name: str
    source: dict[str, Any]
    fee_bps: float = 0.0
    slippage_bps: float = 0.0
    latency_ms: int = 0
    url: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PredictionMarketConfig":
        required = ("name", "source")
        missing = [field_name for field_name in required if field_name not in data]
        if missing:
            raise ValueError(
                f"prediction market config missing required fields: {', '.join(missing)}"
            )
        source = dict(data["source"])
        if "type" not in source:
            raise ValueError(f"prediction market {data['name']} source must define type")
        return cls(
            name=str(data["name"]),
            fee_bps=float(data.get("fee_bps", 0.0)),
            slippage_bps=float(data.get("slippage_bps", 0.0)),
            latency_ms=int(data.get("latency_ms", 0)),
            url=str(data.get("url", "")),
            source=source,
        )


@dataclass(frozen=True)
class EventMapping:
    event_id: str
    platforms: dict[str, dict[str, Any]]
    outcome_mappings: dict[str, dict[str, str]]
    settlement_summary: str
    expiration_time: str
    risk_level: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EventMapping":
        required = (
            "event_id",
            "platforms",
            "outcome_mappings",
            "settlement_summary",
            "expiration_time",
            "risk_level",
        )
        missing = [field_name for field_name in required if field_name not in data]
        if missing:
            raise ValueError(f"event mapping missing required fields: {', '.join(missing)}")
        platforms = data["platforms"]
        outcomes = data["outcome_mappings"]
        if not isinstance(platforms, dict) or len(platforms) < 2:
            raise ValueError(f"event mapping {data['event_id']} must map at least two platforms")
        if not isinstance(outcomes, dict) or not outcomes:
            raise ValueError(f"event mapping {data['event_id']} must define outcome_mappings")
        return cls(
            event_id=str(data["event_id"]),
            platforms={str(key): dict(value) for key, value in platforms.items()},
            outcome_mappings={
                str(platform): {str(k).upper(): str(v).upper() for k, v in mapping.items()}
                for platform, mapping in outcomes.items()
            },
            settlement_summary=str(data["settlement_summary"]),
            expiration_time=str(data["expiration_time"]),
            risk_level=str(data["risk_level"]),
        )


@dataclass(frozen=True)
class AppConfig:
    runtime: RuntimeConfig = field(default_factory=RuntimeConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    markets: tuple[MarketConfig, ...] = ()
    prediction_markets: tuple[PredictionMarketConfig, ...] = ()
    event_mappings: tuple[EventMapping, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppConfig":
        markets = tuple(MarketConfig.from_dict(item) for item in data.get("markets", []))
        prediction_markets = tuple(
            PredictionMarketConfig.from_dict(item) for item in data.get("prediction_markets", [])
        )
        if len(markets) < 2 and len(prediction_markets) < 1:
            raise ValueError(
                "configure at least two on-chain markets or one prediction market source"
            )
        names = [market.name for market in markets]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"duplicate market names: {', '.join(duplicates)}")
        prediction_names = [market.name for market in prediction_markets]
        prediction_duplicates = sorted(
            {name for name in prediction_names if prediction_names.count(name) > 1}
        )
        if prediction_duplicates:
            raise ValueError(
                f"duplicate prediction market names: {', '.join(prediction_duplicates)}"
            )
        return cls(
            runtime=RuntimeConfig.from_dict(data.get("runtime")),
            risk=RiskConfig.from_dict(data.get("risk")),
            markets=markets,
            prediction_markets=prediction_markets,
            event_mappings=tuple(
                EventMapping.from_dict(item) for item in data.get("event_mappings", [])
            ),
        )


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    runtime = data.get("runtime") or {}
    mappings_path = str(runtime.get("event_mappings_path", ""))
    if mappings_path and "event_mappings" not in data:
        resolved = Path(mappings_path)
        if not resolved.is_absolute():
            resolved = config_path.parent / resolved
        with resolved.open("r", encoding="utf-8") as fh:
            mapping_data = json.load(fh)
        data["event_mappings"] = (
            mapping_data.get("event_mappings", mapping_data)
            if isinstance(mapping_data, dict)
            else mapping_data
        )
    return AppConfig.from_dict(data)
