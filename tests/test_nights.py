"""Replayed nights, including the edge cases named in the plan."""

import json
from dataclasses import replace
from datetime import time, timedelta
from itertools import pairwise

from custom_components.aurora_watch.model import replay as replay_module
from custom_components.aurora_watch.model.const import Constants
from custom_components.aurora_watch.model.machine import MESSAGES

from .common import HOUSE, Night, at, feed, person

DAY = "2026-12-30"
STRONG = {"NUR": 150}
MODERATE = {"NUR": 80}


def test_one_brief_per_recipient_at_their_own_time():
    night = Night(person("a"), replace(person("b"), earliest=time(18)))
    sent = night.run(at(DAY, "16:30"), at(DAY, "22:00"))
    assert sent == [("17:00", "a", "brief"), ("18:00", "b", "brief")]


def test_brief_moves_before_an_early_bedtime():
    night = Night(person(bedtime=time(16, 45)))
    assert night.run(at(DAY, "16:00"), at(DAY, "16:40")) == [("16:15", "p", "brief")]


def test_two_recipients_get_their_own_alerts():
    night = Night(
        person("early", bedtime=time(21)),
        person("strict", extra_signs=2, clear_threshold=0.65, brief_threshold=0.45),
    )
    for _ in night.people:
        night.tick(at(DAY, "17:00"), kp=2.0)
    assert night.sent(at(DAY, "20:00"), kp=2.0, r=MODERATE, wind=-8, oval=0) == [
        ("early", "go_now")
    ]
    # second reading plus southward wind are the two signs
    assert night.sent(at(DAY, "20:05"), kp=2.0, r=MODERATE, wind=-8, oval=0) == [
        ("strict", "go_now")
    ]
    # after bedtime only the night owl hears about a strong event
    assert night.sent(at(DAY, "22:00"), kp=2.0, r=STRONG) == [("strict", "go_now")]


def test_moderate_waits_for_a_second_reading():
    night = Night()
    assert night.sent(at(DAY, "20:00"), kp=1.0, r=MODERATE) == []
    assert night.sent(at(DAY, "20:05"), kp=1.0, r=MODERATE) == [("p", "go_now")]


def test_restart_mid_display_sends_nothing_twice():
    night = Night()
    first = night.run(at(DAY, "17:00"), at(DAY, "20:00"), r=STRONG)
    assert [m[2] for m in first] == ["brief", "go_now", "go_now", "go_now"]
    restarted = Night()
    restarted.state = json.loads(json.dumps(night.state))
    assert restarted.sent(at(DAY, "20:05"), r=STRONG) == []


def test_setting_changed_during_a_live_watch():
    night = Night()
    assert night.sent(at(DAY, "20:00"), r=STRONG)[-1] == ("p", "go_now")
    changed = Night(person(brief_threshold=0.2), place=replace(HOUSE, horizon=20))
    changed.state = night.state
    assert changed.sent(at(DAY, "20:05"), r=STRONG) == []


def test_bedtime_after_midnight():
    night = Night(person(bedtime=time(0, 30)))
    night.tick(at(DAY, "17:00"), kp=1.0)
    assert night.sent(at("2026-12-31", "00:00"), kp=1.0, r=STRONG) == [("p", "go_now")]
    assert night.sent(at("2026-12-31", "02:00"), kp=1.0, r=STRONG) == []
    night.state["recipients"]["p"]["wake_me"] = True
    result = night.tick(at("2026-12-31", "02:05"), kp=1.0, r=STRONG)
    alert = next(m for who, m in result.messages if who == "p")
    assert alert.kind == "go_now" and alert.data["critical"]


def test_wake_me_is_strong_only_and_ends_with_the_night():
    night = Night()
    night.tick(at(DAY, "17:00"), kp=1.0)
    night.state["recipients"]["p"]["wake_me"] = True
    assert night.sent(at(DAY, "23:30"), kp=1.0, r=MODERATE, wind=-8, oval=0) == []
    assert night.sent(at(DAY, "23:35"), kp=1.0, r=STRONG) == [("p", "go_now")]
    assert night.sent(at("2026-12-31", "09:00"), kp=1.0) == [("p", "feedback")]
    assert night.state["recipients"]["p"]["wake_me"] is False


def test_all_feeds_down():
    night = Night()
    nothing = {"kp": None, "cloud": None}
    assert night.run(at(DAY, "16:00"), at(DAY, "22:00"), **nothing) == []
    result = night.tick(at(DAY, "22:05"), **nothing)
    assert result.tonight is None and result.clear is None and not result.visible


def test_unknown_cloud_stays_unknown():
    night = Night()
    result = night.tick(at(DAY, "17:00"), cloud=None)
    brief = next(m for who, m in result.messages if who == "p")
    assert brief.data["cloud_unknown"] and result.tonight.chance is None
    # no go_now for moderate activity, but "check the sky" for strong
    assert night.sent(at(DAY, "20:00"), cloud=None, r=MODERATE, wind=-8, oval=0) == []
    result = night.tick(at(DAY, "20:05"), cloud=None, r=STRONG)
    alert = next(m for who, m in result.messages if who == "p")
    assert alert.data["sky_unknown"]


def test_update_needs_two_checks():
    night = Night()
    assert night.sent(at(DAY, "17:00")) == [("p", "brief")]
    # cloud moves in between two checks: nothing until it holds twice
    assert night.sent(at(DAY, "17:10"), cloud=1.0) == []
    assert night.sent(at(DAY, "17:30"), cloud=1.0) == []
    assert night.sent(at(DAY, "18:00"), cloud=1.0) == [("p", "downgrade")]
    assert night.sent(at(DAY, "18:30"), cloud=1.0) == []
    assert night.sent(at(DAY, "19:00")) == []
    assert night.sent(at(DAY, "19:30")) == [("p", "upgrade")]


def test_one_bad_check_is_ignored():
    night = Night()
    night.tick(at(DAY, "17:00"))
    assert night.sent(at(DAY, "17:30"), cloud=1.0) == []
    assert night.run(at(DAY, "18:00"), at(DAY, "19:00")) == []


def test_activity_starting_just_as_cloud_clears():
    night = Night()
    night.tick(at(DAY, "17:00"), cloud=1.0)
    assert night.sent(at(DAY, "20:00"), cloud=1.0, r=STRONG) == []
    assert night.sent(at(DAY, "20:05"), cloud=0.0, r=STRONG) == [("p", "go_now")]


def test_heads_up_only_after_a_brief():
    night = Night()
    night.tick(at(DAY, "17:00"))
    assert night.sent(at(DAY, "20:00"), r={}, wind=-8) == [("p", "heads_up")]
    assert night.sent(at(DAY, "20:05"), r={}, wind=-8) == []
    quiet = Night()
    quiet.tick(at(DAY, "17:00"), kp=1.0)
    assert quiet.sent(at(DAY, "20:00"), kp=1.0, r={}, wind=-8) == []
    # magnetometers down: oval and wind together still warn
    assert quiet.sent(at(DAY, "20:05"), kp=1.0, wind=-8, oval=40) == [("p", "heads_up")]


def test_switching_support_sources_off_breaks_nothing():
    for wind, oval in ((None, 40), (-8, None), (None, None)):
        night = Night(person(messages=frozenset(MESSAGES) - {"brief"}))
        inputs = {"r": MODERATE, "wind": wind, "oval": oval, "kp": 1.0}
        assert night.sent(at(DAY, "20:00"), **inputs) == []
        assert night.sent(at(DAY, "20:05"), **inputs) == [("p", "go_now")]


def test_daylight_saving_change():
    # clocks jump from 02:00 to 03:00 during the night of 27 March 2027
    night = Night(person(bedtime=time(2, 30)))
    sent = night.run(at("2027-03-27", "17:00"), at("2027-03-27", "23:00"))
    assert [m[2] for m in sent] == ["brief"]
    assert sent[0][0] == "19:05" or sent[0][0] < "19:30"
    result = night.tick(at("2027-03-27", "23:30"))
    starts = [h.start for h in result.hours]
    assert all(b - a == timedelta(hours=1) for a, b in pairwise(starts))
    assert night.sent(at("2027-03-28", "03:30"), r=STRONG) == []


def test_no_darkness_in_may():
    night = Night()
    result = night.tick(at("2027-05-20", "23:00"), r=STRONG)
    assert result.off_season and result.messages == []
    assert result.phases["p"] == "off_season"


def test_replay_compares_constants():
    ticks, now = [], at(DAY, "17:00")
    while now <= at(DAY, "18:00"):
        ticks.append({"now": now.isoformat(), "data": feed(now, kp=4.0, cloud=0.0)})
        now += timedelta(minutes=30)
    record = {
        "night": DAY,
        "timezone": "Europe/Stockholm",
        "place": {"lat": 60.1, "lon": 13.5, "mlat": 57.2},
        "ticks": ticks,
    }
    lines = [json.dumps(record), json.dumps({"night": DAY, "feedback": ["seen"]})]
    night = replay_module.load(lines)[0]
    assert night["feedback"] == ["seen"]
    normal = replay_module.replay(night, Constants())
    cautious = replay_module.replay(night, Constants(kp50_offset=3.0))
    assert normal["peak"] > cautious["peak"]
    assert [k for _, k in normal["events"]] == ["brief"]
    assert cautious["events"] == []


def test_no_brief_the_morning_after_a_late_install():
    assert Night().run(at(DAY, "07:05"), at(DAY, "11:55")) == []


def test_wake_me_switched_on_in_the_morning_is_kept_for_the_evening():
    night = Night()
    night.tick(at(DAY, "08:00"))
    night.state["recipients"]["p"]["wake_me"] = True
    night.run(at(DAY, "08:05"), at(DAY, "13:00"))
    assert night.state["recipients"]["p"]["wake_me"]


def test_cloud_file_starting_next_hour_still_covers_now():
    night = Night()
    now = at(DAY, "20:30")
    data = feed(now, r=STRONG)
    data["smhi"] = {h: v for h, v in data["smhi"].items() if h > "2026-12-30T19:30"}
    assert night.engine.tick(now, data, night.people, night.state).clear == 1


def test_reports_name_what_blocks_the_alert():
    def blockers(clock, **inputs):
        night = Night()
        result = night.tick(at(DAY, clock), kp=2.0, **inputs)
        return result.reports["p"]["blockers"]

    assert blockers("15:00", r=STRONG)[0] == "not_dark"
    assert blockers("20:00")[0] == "no_magnetometer"
    assert blockers("20:00", r={}) == ["no_activity"]
    assert blockers("20:00", r=MODERATE) == ["too_few_signs"]
    assert blockers("20:00", r=STRONG, cloud=1.0) == ["cloudy"]
    assert blockers("23:30", r=STRONG) == ["asleep"]
    # a strong event under an unknown sky is sent, then the pause starts
    night = Night()
    sent = night.tick(at(DAY, "20:00"), r=STRONG, cloud=None)
    assert ("p", "go_now") in [(who, m.kind) for who, m in sent.messages]
    assert sent.reports["p"]["blockers"] == ["paused"]
    assert sent.reports["p"]["paused_until"]
    used = {s["station"]: s["use"] for s in sent.magnetics.stations}
    assert used["NUR"] == "used"
