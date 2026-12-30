"""Magnetic latitude (IGRF-14 field-line trace), magnetic midnight, viewing angle."""

from math import acos, atan2, cos, degrees, hypot, radians, sin, sqrt

from .const import Constants

RE = 6371.2
ALTITUDE = 110.0  # km, height of the aurora
KM_PER_DEG = 111.2
_DATE = 2027.0

# IGRF-14, epoch 2025.0 up to degree 8: n m g h dg dh (nT, nT/year)
_IGRF = """
1 0 -29350.0 0 12.6 0;1 1 -1410.3 4545.5 10.0 -21.5
2 0 -2556.2 0 -11.2 0;2 1 2950.9 -3133.6 -5.3 -27.3;2 2 1648.7 -814.2 -8.3 -11.1
3 0 1360.9 0 -1.5 0;3 1 -2404.2 -56.9 -4.4 3.8;3 2 1243.8 237.6 0.4 -0.2;3 3 453.4 -549.6 -15.6 -3.9
4 0 894.7 0 -1.7 0;4 1 799.6 278.6 -2.3 -1.3;4 2 55.8 -134.0 -5.8 4.1;4 3 -281.1 212.0 5.4 1.6
4 4 12.0 -375.4 -6.8 -4.1
5 0 -232.9 0 0.6 0;5 1 369.0 45.3 1.3 -0.5;5 2 187.2 220.0 0.0 2.1;5 3 -138.7 -122.9 0.7 0.5
5 4 -141.9 42.9 2.3 1.7;5 5 20.9 106.2 1.0 1.9
6 0 64.3 0 -0.2 0;6 1 63.8 -18.4 -0.3 0.3;6 2 76.7 16.8 0.8 -1.6;6 3 -115.7 48.9 1.2 -0.4
6 4 -40.9 -59.8 -0.8 0.8;6 5 14.9 10.9 0.4 0.7;6 6 -60.8 72.8 0.9 0.9
7 0 79.6 0 -0.1 0;7 1 -76.9 -48.9 -0.1 0.6;7 2 -8.8 -14.4 -0.1 0.5;7 3 59.3 -1.0 0.5 -0.7
7 4 15.8 23.5 -0.1 0.0;7 5 2.5 -7.4 -0.8 -0.9;7 6 -11.2 -25.1 -0.8 0.5;7 7 14.3 -2.2 0.9 -0.3
8 0 23.1 0 -0.1 0;8 1 10.9 7.2 0.2 -0.3;8 2 -17.5 -12.6 0.0 0.4;8 3 2.0 11.5 0.4 -0.3
8 4 -21.8 -9.7 -0.1 0.4;8 5 16.9 12.7 0.3 -0.5;8 6 14.9 0.7 0.1 -0.6;8 7 -16.8 -5.2 0.0 0.3
8 8 1.0 3.9 0.3 0.2
"""
_COEFF = {}
for _row in _IGRF.replace("\n", ";").split(";"):
    if _row:
        n, m, g, h, dg, dh = _row.split()
        _COEFF[int(n), int(m)] = (
            float(g) + float(dg) * (_DATE - 2025),
            float(h) + float(dh) * (_DATE - 2025),
        )
_NMAX = 8


def _field(x, y, z):
    """Main field in Earth-centred cartesian coordinates (position in km)."""
    r = sqrt(x * x + y * y + z * z)
    ct = z / r
    st = max(hypot(x, y) / r, 1e-8)
    phi = atan2(y, x)
    # Schmidt semi-normalised Legendre functions and their theta derivatives
    p, dp = {(0, 0): 1.0}, {(0, 0): 0.0}
    for n in range(1, _NMAX + 1):
        for m in range(n + 1):
            if m == n:
                k = 1.0 if n == 1 else sqrt(1 - 0.5 / n)
                p[n, n] = k * st * p[n - 1, n - 1]
                dp[n, n] = k * (st * dp[n - 1, n - 1] + ct * p[n - 1, n - 1])
            else:
                a = (2 * n - 1) / sqrt(n * n - m * m)
                b = sqrt(((n - 1) ** 2 - m * m) / (n * n - m * m))
                p2 = p.get((n - 2, m), 0.0)
                dp2 = dp.get((n - 2, m), 0.0)
                p[n, m] = a * ct * p[n - 1, m] - b * p2
                dp[n, m] = a * (ct * dp[n - 1, m] - st * p[n - 1, m]) - b * dp2
    br = bt = bp = 0.0
    for (n, m), (g, h) in _COEFF.items():
        f = (RE / r) ** (n + 2)
        c, s = cos(m * phi), sin(m * phi)
        br += (n + 1) * f * (g * c + h * s) * p[n, m]
        bt -= f * (g * c + h * s) * dp[n, m]
        bp += f * m * (g * s - h * c) * p[n, m] / st
    cp, sp = cos(phi), sin(phi)
    horizontal = br * st + bt * ct
    return (
        horizontal * cp - bp * sp,
        horizontal * sp + bp * cp,
        br * ct - bt * st,
    )


def _dipole_axis():
    """Unit vector towards the geomagnetic north pole."""
    g10 = _COEFF[1, 0][0]
    g11, h11 = _COEFF[1, 1]
    norm = sqrt(g10 * g10 + g11 * g11 + h11 * h11)
    return (-g11 / norm, -h11 / norm, -g10 / norm)


def _unit(lat, lon):
    lat, lon = radians(lat), radians(lon)
    return (cos(lat) * cos(lon), cos(lat) * sin(lon), sin(lat))


def _dot(a, b):
    return sum(i * j for i, j in zip(a, b, strict=True))


def magnetic_latitude(lat: float, lon: float) -> float:
    """Trace the field line to the magnetic equator and map it back as a dipole."""
    axis = _dipole_axis()
    pos = [RE * i for i in _unit(lat, lon)]
    north = _dot(pos, axis) >= 0
    sign = -1.0 if north else 1.0  # field points down in the north

    def direction(p):
        b = _field(*p)
        norm = sqrt(_dot(b, b))
        return [sign * i / norm for i in b]

    for _ in range(2000):
        step = 0.03 * sqrt(_dot(pos, pos))
        k1 = direction(pos)
        k2 = direction([p + step / 2 * k for p, k in zip(pos, k1, strict=True)])
        k3 = direction([p + step / 2 * k for p, k in zip(pos, k2, strict=True)])
        k4 = direction([p + step * k for p, k in zip(pos, k3, strict=True)])
        new = [
            p + step / 6 * (a + 2 * b + 2 * c + d)
            for p, a, b, c, d in zip(pos, k1, k2, k3, k4, strict=True)
        ]
        before, after = _dot(pos, axis), _dot(new, axis)
        if (before >= 0) != (after >= 0):
            f = before / (before - after)
            cross = [p + f * (q - p) for p, q in zip(pos, new, strict=True)]
            value = degrees(acos(min(1.0, sqrt(RE / sqrt(_dot(cross, cross))))))
            return value if north else -value
        pos = new
    raise ValueError(f"field line from {lat},{lon} does not close")


def hours_from_magnetic_midnight(lat, lon, sun_lat, sun_lon) -> float:
    """Distance in hours from magnetic local midnight (centred dipole)."""
    m = _dipole_axis()
    y = (-m[1], m[0], 0.0)
    norm = hypot(y[0], y[1])
    y = (y[0] / norm, y[1] / norm, 0.0)
    x = (y[1] * m[2], -y[0] * m[2], y[0] * m[1] - y[1] * m[0])
    point, sun = _unit(lat, lon), _unit(sun_lat, sun_lon)
    diff = atan2(_dot(point, y), _dot(point, x)) - atan2(_dot(sun, y), _dot(sun, x))
    mlt = (12 + degrees(diff) / 15) % 24
    return min(mlt, 24 - mlt)


def elevation(distance_km: float, altitude: float = ALTITUDE) -> float:
    """Height above the horizon of a point at `altitude`, `distance_km` away."""
    theta = abs(distance_km) / RE
    if theta < 1e-9:
        return 90.0
    top = RE + altitude
    return degrees(atan2(top * cos(theta) - RE, top * sin(theta)))


def distance_for_elevation(angle: float, altitude: float = ALTITUDE) -> float:
    """Ground distance at which the aurora appears `angle` degrees high."""
    angle = radians(angle)
    return RE * (acos(RE * cos(angle) / (RE + altitude)) - angle)


def kp50(mlat: float, horizon: float, constants: Constants = Constants()) -> float:
    """Kp that gives a 50 % naked-eye chance above the given northern horizon."""
    edge_mlat = mlat + distance_for_elevation(horizon) / KM_PER_DEG
    return (
        constants.edge_kp0 - edge_mlat
    ) / constants.edge_deg_per_kp + constants.kp50_offset


def max_view_distance(horizon: float) -> float:
    return distance_for_elevation(max(horizon, 0.0))
