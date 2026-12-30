"""Synthetic nights for the engine."""

import json
from dataclasses import replace
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from custom_components.aurora_watch.model.engine import Engine, Place, Recipient
from custom_components.aurora_watch.model.machine import Rules

TZ = ZoneInfo("Europe/Stockholm")
HOUSE = Place(lat=60.1, lon=13.5, mlat=57.2)
FIXTURES = Path(__file__).parent / "fixtures"
LIMITS = {
    "NUR": (57.5, 60, 120),
    "HAN": (59.3, 63, 140),
    "OUJ": (61.7, 68, 200),
    "TAR": (54.9, 55, 100),
}


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def at(day: str, clock: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=TZ)


def feed(now, kp=5.0, cloud=0.0, r=None, wind=None, oval=None):
    """Feed data as it would look when fetched at `now`."""
    hour = (now - timedelta(days=1)).astimezone(ZoneInfo("UTC"))
    hour = hour.replace(minute=0, second=0, microsecond=0)
    hours = [(hour + timedelta(hours=i)).isoformat() for i in range(72)]
    data = {}
    if kp is not None:
        data |= {"kp": [[h, kp] for h in hours], "kp_time": now.isoformat()}
    if cloud is not None:
        data |= {
            "smhi": {h: [cloud, cloud, cloud] for h in hours},
            "smhi_time": now.isoformat(),
        }
    if r is not None:
        data["stations"] = [
            [code, mlat, r.get(code, 10), low, high, now.isoformat()]
            for code, (mlat, low, high) in LIMITS.items()
        ]
    if wind is not None:
        data["wind"] = [
            [(now + timedelta(minutes=m)).isoformat(), wind] for m in range(-20, 40)
        ]
    if oval is not None:
        data["ovation"] = [now.isoformat(), oval]
    return data


def person(name="p", bedtime=time(23), **rules):
    base = Recipient(name, bedtime=bedtime)
    return replace(base, rules=Rules(**rules))


class Night:
    def __init__(self, *people, place=HOUSE):
        self.engine = Engine(place, TZ)
        self.people = list(people) or [person()]
        self.state = {}

    def tick(self, now, **inputs):
        return self.engine.tick(now, feed(now, **inputs), self.people, self.state)

    def sent(self, now, **inputs):
        """Messages to real recipients."""
        result = self.tick(now, **inputs)
        return [(who, m.kind) for who, m in result.messages if who != "_place"]

    def run(self, start, end, **inputs):
        out, now = [], start
        while now <= end:
            out += [(now.strftime("%H:%M"), *m) for m in self.sent(now, **inputs)]
            now += timedelta(minutes=5)
        return out
