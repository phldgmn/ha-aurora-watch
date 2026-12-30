"""Hourly chance, best two-hour window, tiers."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import pairwise
from math import exp

from .const import Constants

TIERS = (
    (0.70, "excellent"),
    (0.50, "good"),
    (0.30, "worth_watching"),
    (0.15, "slight"),
)
_HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class Hour:
    start: datetime
    activity: float
    darkness: float
    moon: float
    clear: float | None

    @property
    def chance(self) -> float | None:
        if self.clear is None:
            return None
        return self.activity * self.darkness * self.moon * self.clear

    @property
    def potential(self) -> float:
        """Chance if the sky were clear."""
        return self.activity * self.darkness * self.moon


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime
    chance: float | None  # None when cloud is unknown
    potential: float
    weakest: str
    factors: dict = field(default_factory=dict)  # window means, 0..1


def activity(kp: float, kp50: float, constants: Constants = Constants()) -> float:
    """Visibility curve averaged over a normal spread around the forecast Kp."""
    total = weights = 0.0
    for i in range(-40, 41):
        z = i / 10
        weight = exp(-z * z / 2)
        value = kp + z * constants.kp_sigma
        total += weight / (1 + exp(-(value - kp50) / constants.visibility_width))
        weights += weight
    return total / weights


def time_of_night(hours: float, constants: Constants = Constants()) -> float:
    span = constants.tod_low_hours - constants.tod_full_hours
    part = min(max((hours - constants.tod_full_hours) / span, 0.0), 1.0)
    return 1 - part * (1 - constants.tod_low)


def darkness(sun_elevation: float) -> float:
    return min(max((-6 - sun_elevation) / 6, 0.0), 1.0)


def moon_factor(
    elevation: float,
    illumination: float,
    activity_value: float,
    constants: Constants = Constants(),
) -> float:
    """Moonlight hides faint aurora, not bright aurora."""
    height = max(elevation, 0.0) / 90
    return 1 - constants.moon_max * illumination * height**0.5 * (1 - activity_value)


def best_window(hours: list[Hour]) -> Window | None:
    """Best two-hour average. Hourly chances are not multiplied together."""
    if not hours:
        return None
    pairs = [[a, b] for a, b in pairwise(hours) if b.start - a.start == _HOUR] or [
        [h] for h in hours
    ]
    known = [p for p in pairs if all(h.chance is not None for h in p)]

    def mean(group, attr):
        return sum(getattr(h, attr) for h in group) / len(group)

    best = max(
        known or pairs, key=lambda p: mean(p, "chance" if known else "potential")
    )
    factors = {name: mean(best, name) for name in ("activity", "darkness", "moon")}
    if known:
        factors["clear"] = mean(best, "clear")
    return Window(
        best[0].start,
        best[-1].start + _HOUR,
        mean(best, "chance") if known else None,
        mean(best, "potential"),
        min(factors, key=factors.get) if known else "cloud_unknown",
        factors,
    )


def tier(chance: float | None) -> str:
    if chance is None:
        return "unknown"
    return next((name for limit, name in TIERS if chance >= limit), "none")


def level(chance: float, threshold: float) -> int:
    """Message level: 0 is below the recipient's threshold."""
    bounds = {threshold, *(limit for limit, _ in TIERS[:3] if limit > threshold)}
    return sum(chance >= bound for bound in bounds)


def confidence_label(value: float) -> str:
    return "high" if value >= 0.75 else "medium" if value >= 0.5 else "low"
