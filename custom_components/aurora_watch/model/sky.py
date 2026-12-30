"""Sun, moon and cloud along the line of sight. Low-precision almanac formulas."""

from datetime import UTC, datetime
from math import acos, asin, atan2, cos, degrees, radians, sin, tan

from .const import Constants

_J2000 = datetime(2000, 1, 1, 12, tzinfo=UTC)
# Heights (km) used to place the sample points for low, medium and high cloud
CLOUD_HEIGHTS = (1.0, 3.0, 8.0)


def _days(when: datetime) -> float:
    return (when - _J2000).total_seconds() / 86400


def _sin(deg):
    return sin(radians(deg))


def _sun_longitude(n):
    g = 357.528 + 0.9856003 * n
    return 280.460 + 0.9856474 * n + 1.915 * _sin(g) + 0.020 * _sin(2 * g)


def _equatorial(lam, beta, n):
    eps = radians(23.439 - 4e-7 * n)
    lam, beta = radians(lam), radians(beta)
    ra = atan2(sin(lam) * cos(eps) - tan(beta) * sin(eps), cos(lam))
    dec = asin(sin(beta) * cos(eps) + cos(beta) * sin(eps) * sin(lam))
    return degrees(ra), degrees(dec)


def _gmst(n):
    return ((18.697374558 + 24.06570982441908 * n) % 24) * 15


def _altitude(lat, lon, ra, dec, n):
    hour_angle = radians(_gmst(n) + lon - ra)
    lat, dec = radians(lat), radians(dec)
    return degrees(asin(sin(lat) * sin(dec) + cos(lat) * cos(dec) * cos(hour_angle)))


def sun_elevation(when: datetime, lat: float, lon: float) -> float:
    n = _days(when)
    ra, dec = _equatorial(_sun_longitude(n), 0, n)
    return _altitude(lat, lon, ra, dec, n)


def subsolar_point(when: datetime) -> tuple[float, float]:
    n = _days(when)
    ra, dec = _equatorial(_sun_longitude(n), 0, n)
    return dec, (ra - _gmst(n) + 180) % 360 - 180


def moon(when: datetime, lat: float, lon: float) -> tuple[float, float]:
    """Return (elevation in degrees, illuminated fraction)."""
    n = _days(when)
    t = n / 36525
    lam = (
        218.32
        + 481267.881 * t
        + 6.29 * _sin(135.0 + 477198.87 * t)
        - 1.27 * _sin(259.3 - 413335.36 * t)
        + 0.66 * _sin(235.7 + 890534.22 * t)
        + 0.21 * _sin(269.9 + 954397.74 * t)
        - 0.19 * _sin(357.5 + 35999.05 * t)
        - 0.11 * _sin(186.5 + 966404.03 * t)
    )
    beta = (
        5.13 * _sin(93.3 + 483202.02 * t)
        + 0.28 * _sin(228.2 + 960400.89 * t)
        - 0.28 * _sin(318.3 + 6003.15 * t)
        - 0.17 * _sin(217.6 - 407332.21 * t)
    )
    ra, dec = _equatorial(lam, beta, n)
    alt = _altitude(lat, lon, ra, dec, n)
    alt -= 0.95 * cos(radians(alt))  # parallax
    elongation = acos(cos(radians(beta)) * cos(radians(lam - _sun_longitude(n))))
    return alt, (1 - cos(elongation)) / 2


def cloud_distances(horizon: float) -> tuple[float, float, float]:
    """Distances (km) north at which the line of sight passes each cloud layer."""
    angle = tan(radians(max(horizon, 5.0)))
    return tuple(height / angle for height in CLOUD_HEIGHTS)


def clear_sky(
    layers: list | None, total: float | None, constants: Constants = Constants()
) -> tuple[float | None, float]:
    """Blend layered cloud with a total-cloud second opinion.

    `layers` are cloud fractions (low, medium, high), `total` a cloud fraction.
    Returns (chance of clear sky or None if unknown, disagreement).
    """
    main = None
    if layers is not None and None not in layers:
        weights = (
            constants.low_cloud_weight,
            constants.medium_cloud_weight,
            constants.high_cloud_weight,
        )
        main = 1.0
        for cover, weight in zip(layers, weights, strict=True):
            main *= 1 - weight * cover
    second = None if total is None else 1 - total
    if main is None:
        return second, 0.0
    if second is None:
        return main, 0.0
    return (main + second) / 2, abs(main - second)
