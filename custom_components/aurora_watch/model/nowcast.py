"""Live evidence: magnetometers, solar wind, OVATION."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from .const import Constants
from .geomag import KM_PER_DEG, elevation

R_MAX_AGE = timedelta(minutes=15)
# role: (ideal magnetic latitude offset from home, accepted range)
_ROLES = {
    "overhead": (0.0, -1.5, 1.0),
    "north": (2.1, 1.0, 3.3),
    "far": (4.5, 3.3, 6.0),
    "south": (-2.3, -4.0, -1.5),
}


@dataclass(frozen=True)
class Station:
    code: str
    mlat: float
    value: float
    lower: float
    upper: float
    time: datetime


@dataclass(frozen=True)
class Magnetics:
    fresh: bool = False
    strength: str | None = None  # "strong", "moderate" or None
    elevation: float | None = None  # where to look, degrees above north
    ratio: float | None = None  # activity against the limit, 1.0 = reached
    time: datetime | None = None
    reduced: bool = False  # the overhead station is missing
    stations: tuple = ()  # per assigned station: what it read and how it counted


def assign_roles(stations: list[Station], home: float) -> dict[str, Station]:
    roles = {}
    for role, (ideal, low, high) in _ROLES.items():
        near = [s for s in stations if low < s.mlat - home <= high]
        if near:
            roles[role] = min(near, key=lambda s: abs(s.mlat - home - ideal))
    return roles


def magnetics(
    stations: list[Station], home: float, horizon: float, now: datetime
) -> Magnetics:
    roles = assign_roles(stations, home)
    reduced = "overhead" not in roles or now - roles["overhead"].time > R_MAX_AGE
    strong, moderate, ratios, times, details = [], [], [], [], []
    for role, station in roles.items():
        offset = station.mlat - home
        height = elevation(max(offset, 0.0) * KM_PER_DEG)
        level = None
        if now - station.time > R_MAX_AGE:
            use = "stale"
        elif role == "south" and not reduced:
            use = "not_needed"
        # half a degree of tolerance: the far station sits right at 10 degrees
        elif role in ("north", "far") and height < horizon - 0.5:
            use = "below_horizon"
        else:
            use = "used"
            times.append(station.time)
            if role in ("overhead", "south"):
                limit = station.lower
                if station.value > station.upper:
                    level = "strong"
                elif station.value > station.lower:
                    level = "moderate"
            else:
                limit = station.upper
                if station.value > station.upper:
                    level = "strong" if role == "north" else "moderate"
            if level:
                (strong if level == "strong" else moderate).append(height)
            ratios.append(station.value / limit)
        details.append(
            {
                "station": station.code,
                "role": role,
                "magnetic_latitude": round(station.mlat, 1),
                "value": station.value,
                "lower_limit": station.lower,
                "upper_limit": station.upper,
                "time": station.time.isoformat(),
                "use": use,
                "level": level,
            }
        )
    if not times:
        return Magnetics(reduced=reduced, stations=tuple(details))
    hits = strong or moderate
    return Magnetics(
        True,
        "strong" if strong else "moderate" if moderate else None,
        max(hits) if hits else None,
        max(ratios),
        max(times),
        reduced,
        tuple(details),
    )


def wind_south(
    rows: list, now: datetime, constants: Constants = Constants()
) -> bool | None:
    """Bz southward for the last 15 minutes at Earth. Rows are (arrival, bz)."""
    recent = [bz for t, bz in rows if now - timedelta(minutes=15) < t <= now]
    if len(recent) < 10:
        return None
    return all(bz <= constants.bz_south for bz in recent)


def wind_ahead(rows: list, now: datetime, constants: Constants = Constants()) -> bool:
    """A sustained southward run is about to arrive."""
    run = 0
    for t, bz in rows:
        if t < now - timedelta(minutes=5):
            continue
        run = run + 1 if bz <= constants.bz_south else 0
        if run >= 15:
            return True
    return False


def moderate_ok(
    needed: int, streak: int, south: bool | None, oval: bool | None
) -> bool:
    """Enough extra signs for moderate activity?"""
    if needed <= 0:
        return True
    if (south is None or oval is None) and streak < 2:
        return False
    return max(streak - 1, 0) + bool(south) + bool(oval) >= needed
