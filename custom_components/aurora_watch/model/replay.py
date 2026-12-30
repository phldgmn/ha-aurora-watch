"""Replay logged nights with two sets of constants."""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from .engine import PLACE, Engine, Place


def replay(record: dict, constants) -> dict:
    """Run one logged night. Returns peak chance and the messages sent."""
    engine = Engine(Place(**record["place"]), ZoneInfo(record["timezone"]), constants)
    state, data, peak, events = {}, {}, 0.0, []
    for tick in record["ticks"]:
        data.update(tick["data"])
        now = datetime.fromisoformat(tick["now"])
        result = engine.tick(now, data, [], state)
        if result.tonight and result.tonight.chance is not None:
            peak = max(peak, result.tonight.chance)
        events += [
            (now.astimezone(engine.tz).strftime("%H:%M"), m.kind)
            for who, m in result.messages
            if who == PLACE
        ]
    return {"night": record["night"], "peak": peak, "events": events}


def load(lines) -> list[dict]:
    """Night records with their feedback merged in."""
    nights, feedback = {}, {}
    for line in lines:
        item = json.loads(line)
        if "ticks" in item:
            nights[item["night"]] = item
        feedback.setdefault(item["night"], []).extend(item.get("feedback", []))
    return [{**n, "feedback": feedback[k]} for k, n in nights.items()]
