"""Parse and validate each feed into the compact form the engine consumes."""

from datetime import UTC, datetime, timedelta
from statistics import pstdev

from .geomag import KM_PER_DEG, max_view_distance


def _utc(value: str) -> datetime:
    when = datetime.fromisoformat(value)
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def kp(raw: list, now: datetime) -> dict:
    """NOAA Kp forecast. The file's age is that of its newest observed value."""
    rows = [(_utc(r["time_tag"]), float(r["kp"]), r["observed"]) for r in raw]
    observed = max(t for t, _, kind in rows if kind == "observed")
    return {
        "kp": [[t.isoformat(), v] for t, v, _ in rows if t > now - timedelta(days=1)],
        "kp_time": min(observed + timedelta(hours=3), now).isoformat(),
    }


def _fraction(octas) -> float | None:
    return octas / 8 if isinstance(octas, int | float) and 0 <= octas <= 8 else None


def smhi(points: list[dict]) -> dict:
    """SMHI SNOW1g at the low, medium and high cloud points. Values are eighths."""
    keys = (
        "low_type_cloud_area_fraction",
        "medium_type_cloud_area_fraction",
        "high_type_cloud_area_fraction",
    )
    series = [
        {
            _utc(s["time"]).isoformat(): _fraction(s["data"].get(key))
            for s in raw["timeSeries"]
        }
        for key, raw in zip(keys, points, strict=True)
    ]
    return {
        "smhi": {
            t: layers
            for t in series[0]
            if None not in (layers := [s.get(t) for s in series])
        },
        "smhi_time": min(_utc(p["createdTime"]) for p in points).isoformat(),
    }


def met(forecast: list[dict]) -> dict:
    """Hourly forecast of a Home Assistant weather entity."""
    return {
        _utc(f["datetime"]).isoformat(): f["cloud_coverage"] / 100
        for f in forecast
        if f.get("cloud_coverage") is not None
    }


def ensemble(raw: dict) -> dict:
    """Open-Meteo ensemble: spread of total cloud between members."""
    hourly = raw["hourly"]
    members = [v for k, v in hourly.items() if k.startswith("cloud_cover")]
    out = {}
    for i, stamp in enumerate(hourly["time"]):
        values = [m[i] / 100 for m in members if m[i] is not None]
        if len(values) > 1:
            out[_utc(stamp).isoformat()] = round(pstdev(values), 3)
    return out


def r_index(raw: dict) -> list[tuple]:
    """FMI R-index: (code, lat, lon, value, lower, upper, time)."""
    out = []
    for code, s in raw["data"].items():
        try:
            out.append(
                (
                    code,
                    float(s["Geographic latitude"]),
                    float(s["Geographic longitude"]),
                    float(s["R-index"]),
                    float(s["Limit value lower"]),
                    float(s["Limit value higher"]),
                    _utc(s["Time"]).isoformat(),
                )
            )
        except KeyError, TypeError, ValueError:
            continue  # one broken station must not hide the others
    return out


def solar_wind(raw: list, now: datetime) -> list | None:
    """NOAA propagated solar wind: (arrival at Earth, Bz). None when stale."""
    header, *rows = raw
    measured, bz, arrival = (
        header.index(n) for n in ("time_tag", "bz", "propagated_time_tag")
    )
    good = [r for r in rows if r[bz] is not None and r[arrival]]
    if not good or now - max(_utc(r[measured]) for r in good) > timedelta(minutes=20):
        return None
    return sorted([_utc(r[arrival]).isoformat(), float(r[bz])] for r in good)


def ovation(raw: dict, lat: float, lon: float, horizon: float) -> list:
    """OVATION: (observation time, highest probability within view to the north)."""
    north = lat + max_view_distance(horizon) / KM_PER_DEG
    best = 0.0
    for point_lon, point_lat, value in raw["coordinates"]:
        if (
            lat - 0.5 <= point_lat <= north
            and abs((point_lon - lon + 180) % 360 - 180) <= 10
        ):
            best = max(best, value)
    return [_utc(raw["Observation Time"]).isoformat(), best]
