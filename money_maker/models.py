from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


def utc_now() -> datetime:
    return datetime.now(tz=UTC)


def isoformat(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


DATA_QUALITY_ORDER = {
    "simulated": 0,
    "stale": 1,
    "partial": 2,
    "top_of_book": 3,
    "orderbook_depth": 4,
}


def normalize_data_quality(value: str) -> str:
    normalized = str(value or "partial").lower()
    if normalized not in DATA_QUALITY_ORDER:
        raise ValueError(f"unsupported data_quality: {value}")
    return normalized


def min_data_quality(*values: str) -> str:
    if not values:
        return "partial"
    return min((normalize_data_quality(value) for value in values), key=DATA_QUALITY_ORDER.get)


def data_quality_at_least(value: str, minimum: str) -> bool:
    return DATA_QUALITY_ORDER[normalize_data_quality(value)] >= DATA_QUALITY_ORDER[
        normalize_data_quality(minimum)
    ]


@dataclass(frozen=True)
class Quote:
    market: str
    symbol: str
    bid: float
    ask: float
    bid_size: float
    ask_size: float
    fee_bps: float
    slippage_bps: float
    latency_ms: int
    venue_type: str = "spot"
    chain: str = ""
    protocol: str = ""
    gas_cost_usd: float = 0.0
    data_quality: str = "top_of_book"
    bid_levels: tuple[tuple[float, float], ...] = ()
    ask_levels: tuple[tuple[float, float], ...] = ()
    observed_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if self.bid <= 0 or self.ask <= 0:
            raise ValueError(f"{self.market} {self.symbol} quote prices must be positive")
        if self.bid > self.ask:
            raise ValueError(f"{self.market} {self.symbol} bid cannot exceed ask")
        if self.bid_size < 0 or self.ask_size < 0:
            raise ValueError(f"{self.market} {self.symbol} sizes cannot be negative")
        normalize_data_quality(self.data_quality)
        for price, size in (*self.bid_levels, *self.ask_levels):
            if price <= 0:
                raise ValueError(f"{self.market} {self.symbol} level prices must be positive")
            if size < 0:
                raise ValueError(f"{self.market} {self.symbol} level sizes cannot be negative")

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2

    @property
    def min_depth_usd(self) -> float:
        return min(self.bid_size * self.bid, self.ask_size * self.ask)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["observed_at"] = isoformat(self.observed_at)
        data["mid"] = self.mid
        data["min_depth_usd"] = self.min_depth_usd
        return data


@dataclass(frozen=True)
class Prediction:
    expected_net_spread_bps: float
    confidence: float
    momentum_bps_per_tick: float
    volatility_bps: float
    samples: int
    direction: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Opportunity:
    kind: str
    symbol: str
    buy_market: str
    sell_market: str
    buy_price: float
    sell_price: float
    gross_spread_bps: float
    net_spread_bps: float
    expected_net_spread_bps: float
    confidence: float
    max_notional_usd: float
    best_notional_usd: float
    max_profitable_notional_usd: float
    profit_curve: tuple[dict[str, float | bool], ...]
    data_quality: str
    source_latency_ms: int
    lifecycle_status: str
    first_seen_at: datetime
    last_seen_at: datetime
    peak_edge_bps: float
    estimated_profit_usd: float
    observed_at: datetime
    action: str
    risk_notes: tuple[str, ...]
    buy_quote: Quote
    sell_quote: Quote

    @property
    def signature(self) -> str:
        return "|".join(
            (
                self.kind,
                self.symbol,
                self.buy_market,
                self.sell_market,
            )
        )

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["signature"] = self.signature
        data["observed_at"] = isoformat(self.observed_at)
        data["first_seen_at"] = isoformat(self.first_seen_at)
        data["last_seen_at"] = isoformat(self.last_seen_at)
        data["risk_notes"] = list(self.risk_notes)
        data["profit_curve"] = list(self.profit_curve)
        data["buy_quote"] = self.buy_quote.to_dict()
        data["sell_quote"] = self.sell_quote.to_dict()
        return data


@dataclass(frozen=True)
class PredictionMarketQuote:
    platform: str
    event_id: str
    question: str
    outcome: str
    bid: float
    ask: float
    bid_size: float
    ask_size: float
    fee_bps: float
    slippage_bps: float
    latency_ms: int
    url: str = ""
    outcome_count: int = 2
    market_id: str = ""
    outcome_id: str = ""
    data_quality: str = "top_of_book"
    bid_levels: tuple[tuple[float, float], ...] = ()
    ask_levels: tuple[tuple[float, float], ...] = ()
    observed_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not 0 <= self.bid <= 1 or not 0 <= self.ask <= 1:
            raise ValueError(f"{self.platform} {self.event_id} prices must be in [0, 1]")
        if self.bid > self.ask:
            raise ValueError(f"{self.platform} {self.event_id} bid cannot exceed ask")
        if self.bid_size < 0 or self.ask_size < 0:
            raise ValueError(f"{self.platform} {self.event_id} sizes cannot be negative")
        if self.outcome_count < 2:
            raise ValueError(f"{self.platform} {self.event_id} outcome_count must be >= 2")
        normalize_data_quality(self.data_quality)
        for price, size in (*self.bid_levels, *self.ask_levels):
            if not 0 <= price <= 1:
                raise ValueError(f"{self.platform} {self.event_id} level prices must be in [0, 1]")
            if size < 0:
                raise ValueError(f"{self.platform} {self.event_id} level sizes cannot be negative")

    @property
    def position_key(self) -> str:
        return f"{self.event_id}:{self.outcome.upper()}"

    @property
    def min_depth_usd(self) -> float:
        return min(self.bid_size * self.bid, self.ask_size * self.ask)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["observed_at"] = isoformat(self.observed_at)
        data["position_key"] = self.position_key
        data["min_depth_usd"] = self.min_depth_usd
        return data


@dataclass(frozen=True)
class PredictionMarketOpportunity:
    kind: str
    event_id: str
    question: str
    gross_edge_bps: float
    net_edge_bps: float
    expected_net_edge_bps: float
    confidence: float
    max_notional_usd: float
    best_notional_usd: float
    max_profitable_notional_usd: float
    profit_curve: tuple[dict[str, float | bool], ...]
    data_quality: str
    source_latency_ms: int
    lifecycle_status: str
    first_seen_at: datetime
    last_seen_at: datetime
    peak_edge_bps: float
    estimated_profit_usd: float
    observed_at: datetime
    action: str
    risk_notes: tuple[str, ...]
    legs: tuple[PredictionMarketQuote, ...]

    @property
    def signature(self) -> str:
        legs = "|".join(
            f"{leg.outcome}:{leg.platform}" for leg in sorted(self.legs, key=_leg_sort_key)
        )
        return f"{self.kind}|{self.event_id}|{legs}"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["signature"] = self.signature
        data["observed_at"] = isoformat(self.observed_at)
        data["first_seen_at"] = isoformat(self.first_seen_at)
        data["last_seen_at"] = isoformat(self.last_seen_at)
        data["risk_notes"] = list(self.risk_notes)
        data["profit_curve"] = list(self.profit_curve)
        data["legs"] = [leg.to_dict() for leg in self.legs]
        return data


@dataclass(frozen=True)
class MonitorSnapshot:
    observed_at: datetime
    quotes: tuple[Quote, ...]
    opportunities: tuple[Opportunity, ...]
    prediction_quotes: tuple[PredictionMarketQuote, ...] = ()
    prediction_opportunities: tuple[PredictionMarketOpportunity, ...] = ()
    errors: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "observed_at": isoformat(self.observed_at),
            "quotes": [quote.to_dict() for quote in self.quotes],
            "opportunities": [opp.to_dict() for opp in self.opportunities],
            "prediction_quotes": [quote.to_dict() for quote in self.prediction_quotes],
            "prediction_opportunities": [
                opp.to_dict() for opp in self.prediction_opportunities
            ],
            "errors": list(self.errors),
        }


def _leg_sort_key(leg: PredictionMarketQuote) -> tuple[str, str]:
    return leg.outcome, leg.platform
