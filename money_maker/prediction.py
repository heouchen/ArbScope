from __future__ import annotations

import math
from collections import defaultdict, deque
from statistics import mean, pstdev

from .models import Prediction


class SpreadPredictor:
    def __init__(self, window: int, threshold_bps: float) -> None:
        self.window = max(5, int(window))
        self.threshold_bps = float(threshold_bps)
        self.history: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=self.window))

    def update(self, key: str, net_spread_bps: float) -> Prediction:
        values = self.history[key]
        values.append(float(net_spread_bps))
        samples = len(values)

        if samples < 3:
            expected = float(net_spread_bps)
            volatility = 0.0
            momentum = 0.0
        else:
            recent = list(values)
            momentum = _linear_slope(recent[-min(12, samples) :])
            volatility = pstdev(recent[-min(20, samples) :])
            expected = float(net_spread_bps) + momentum * 2

        distance = expected - self.threshold_bps
        noise = max(volatility, 1.0)
        persistence = sum(1 for value in values if value >= self.threshold_bps) / samples
        confidence = 0.15 + 0.55 * _sigmoid(distance / noise) + 0.30 * persistence
        confidence = min(0.99, max(0.01, confidence))

        if momentum > 0.25:
            direction = "improving"
        elif momentum < -0.25:
            direction = "fading"
        else:
            direction = "stable"

        return Prediction(
            expected_net_spread_bps=expected,
            confidence=confidence,
            momentum_bps_per_tick=momentum,
            volatility_bps=volatility,
            samples=samples,
            direction=direction,
        )


def _linear_slope(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    x_bar = (len(values) - 1) / 2
    y_bar = mean(values)
    numerator = sum((index - x_bar) * (value - y_bar) for index, value in enumerate(values))
    denominator = sum((index - x_bar) ** 2 for index in range(len(values)))
    if denominator == 0:
        return 0.0
    return numerator / denominator


def _sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-value)
        return 1 / (1 + z)
    z = math.exp(value)
    return z / (1 + z)
