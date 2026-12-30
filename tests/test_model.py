"""Location, Kp and chance tables of the plan, and the feed parsers."""

from datetime import UTC, date, datetime, timedelta

import pytest

from custom_components.aurora_watch.model import feeds, forecast, geomag, nowcast, sky
from custom_components.aurora_watch.model.engine import Engine

from .common import HOUSE, TZ, fixture

NOW = datetime(2026, 12, 30, 13, 5, tzinfo=UTC)


@pytest.mark.parametrize(
    ("lat", "lon", "expected"),
    [
        (60.1, 13.5, 57.2),
        (60.5, 24.65, 57.5),  # Nurmijärvi
        (62.25, 26.6, 59.3),  # Hankasalmi
        (64.52, 27.23, 61.7),  # Oulujärvi
    ],
)
def test_magnetic_latitude(lat, lon, expected):
    assert geomag.magnetic_latitude(lat, lon) == pytest.approx(expected, abs=0.25)


@pytest.mark.parametrize(("angle", "kp"), [(5, 2.2), (10, 3.3), (20, 4.3), (30, 4.7)])
def test_kp_for_horizon(angle, kp):
    assert geomag.kp50(57.2, angle) == pytest.approx(kp, abs=0.07)


@pytest.mark.parametrize(("km", "angle"), [(0, 90), (200, 28), (300, 19), (500, 10)])
def test_viewing_angle(km, angle):
    assert geomag.elevation(km) == pytest.approx(angle, abs=0.5)


@pytest.mark.parametrize(
    ("kp", "percent", "tier"),
    [
        (2.3, 18, "slight"),
        (3, 29, "slight"),
        (4, 48, "worth_watching"),
        (5, 61, "good"),
    ],
)
def test_chance_table(kp, percent, tier):
    chance = forecast.activity(kp, 3.3) * 0.7
    assert chance * 100 == pytest.approx(percent, abs=1)
    assert forecast.tier(chance) == tier


def test_cloud_points():
    assert sky.cloud_distances(10) == pytest.approx((6, 17, 45), abs=0.6)


def test_high_cloud_blocks_less_and_unknown_stays_unknown():
    assert sky.clear_sky([0, 0, 1], None)[0] == pytest.approx(0.6)
    assert sky.clear_sky(None, None)[0] is None
    assert sky.clear_sky(None, 0.25)[0] == 0.75
    assert sky.clear_sky([0, 0, 0], 1.0) == (0.5, 1.0)


def test_best_window_is_an_average_not_a_product():
    start = datetime(2026, 12, 30, 18, tzinfo=UTC)
    hours = [
        forecast.Hour(start + timedelta(hours=i), 1, 1, 1, c)
        for i, c in enumerate([0.2, 0.8, 0.6, 0.1])
    ]
    window = forecast.best_window(hours)
    assert window.chance == pytest.approx(0.7)
    assert window.start == start + timedelta(hours=1)
    assert window.weakest == "clear"


@pytest.mark.parametrize(
    ("day", "off"),
    [
        (date(2027, 5, 5), False),
        (date(2027, 5, 15), True),
        (date(2027, 7, 28), True),
        (date(2027, 8, 6), False),
    ],
)
def test_dark_season(day, off):
    assert Engine(HOUSE, TZ).night_info(day)[1] is off


def test_parsers_read_recorded_feeds():
    kp = feeds.kp(fixture("kp"), NOW)
    assert len(kp["kp"]) > 10
    smhi = feeds.smhi([fixture("smhi")] * 3)
    assert smhi["smhi"]["2026-12-30T13:00:00+00:00"] == [1.0, 0.0, 0.0]
    stations = {r[0]: r for r in feeds.r_index(fixture("r_index"))}
    assert stations["NUR"][4:6] == (60, 120)  # limits come from the feed
    assert feeds.solar_wind(fixture("solar_wind"), NOW)
    when, best = feeds.ovation(fixture("ovation"), 60.1, 13.5, 10)
    assert when == "2026-12-30T12:57:00+00:00" and best >= 0
    assert feeds.ensemble(fixture("ensemble"))


def test_stale_feeds_are_detected_by_their_own_timestamp():
    assert feeds.solar_wind(fixture("solar_wind"), NOW + timedelta(hours=1)) is None
    engine = Engine(HOUSE, TZ)
    data = feeds.kp(fixture("kp"), NOW) | feeds.smhi([fixture("smhi")] * 3)
    data["ovation"] = feeds.ovation(fixture("ovation"), 60.1, 13.5, 10)
    later = engine._fresh(data, NOW + timedelta(hours=18))
    assert later["kp"] is None and later["smhi"] is None and later["ovation"] is None


def test_hankasalmi_and_tartu_stand_in_for_nurmijarvi():
    def station(code, mlat, value):
        return nowcast.Station(code, mlat, value, 60, 120, NOW)

    mag = nowcast.magnetics(
        [station("HAN", 59.3, 10), station("TAR", 54.9, 130)], 57.2, 10, NOW
    )
    assert mag.strength == "strong" and mag.reduced


def test_stations_below_the_horizon_are_ignored():
    stations = [
        nowcast.Station("NUR", 57.5, 10, 60, 120, NOW),
        nowcast.Station("OUJ", 61.7, 500, 68, 200, NOW),
    ]
    assert nowcast.magnetics(stations, 57.2, 10, NOW).strength == "moderate"
    assert nowcast.magnetics(stations, 57.2, 20, NOW).strength is None
