"""Message text, notification buttons and delivery."""

from __future__ import annotations

import logging
from datetime import datetime

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from .model.machine import Message

_LOGGER = logging.getLogger(__name__)

ACTION_EVENT = "mobile_app_notification_action"
ACTION_PREFIX = "AURORA"

TEXT = {
    "en": {
        "title": "Aurora Watch",
        "brief": "Aurora possible tonight, {chance}. Best {window}, look north.",
        "upgrade": "Now looking good: {chance}, best {window}.",
        "downgrade": "Lower than before: {chance}, best {window}.",
        "called_off": "Called off. Chance is now {chance}.",
        "activity": "Solar activity is the weak point.",
        "darkness": "Darkness is the weak point.",
        "moon": "Moonlight is the weak point.",
        "clear": "Clouds are the weak point.",
        "cloud_unknown": "Cloud cover is unknown; the figure assumes a clear sky.",
        "after_bedtime": "The good window only starts after your bedtime.",
        "heads_up": "Solar wind has turned favourable, stay dressed.",
        "heads_up_blind": "No magnetometer data, but oval and solar wind look active.",
        "go_now": "Aurora likely now, {look}.",
        "go_unknown": "Strong activity, check the sky. Cloud cover is unknown. {look}.",
        "overhead": "look north and overhead",
        "up": "look north, about {angle}° up",
        "feedback": "Last night's alert: what did you see?",
        "wake": "Wake me if it gets really good",
        "seen": "Seen",
        "nothing": "Clear but nothing",
        "cloudy": "Cloudy",
        "no_look": "Didn't look",
        "test": "Test",
    },
    "de": {
        "title": "Aurora Watch",
        "brief": "Polarlicht heute Nacht möglich, {chance}. Am besten {window}, "
        "nach Norden schauen.",
        "upgrade": "Sieht jetzt gut aus: {chance}, am besten {window}.",
        "downgrade": "Schwächer als zuvor: {chance}, am besten {window}.",
        "called_off": "Abgesagt. Die Chance liegt jetzt bei {chance}.",
        "activity": "Die Sonnenaktivität ist der Schwachpunkt.",
        "darkness": "Die Dunkelheit ist der Schwachpunkt.",
        "moon": "Das Mondlicht ist der Schwachpunkt.",
        "clear": "Die Wolken sind der Schwachpunkt.",
        "cloud_unknown": "Bewölkung unbekannt; der Wert setzt klaren Himmel voraus.",
        "after_bedtime": "Das gute Zeitfenster beginnt erst nach deiner Schlafenszeit.",
        "heads_up": "Der Sonnenwind ist jetzt günstig, bleib angezogen.",
        "heads_up_blind": "Keine Magnetometerdaten, aber Oval und Sonnenwind "
        "wirken aktiv.",
        "go_now": "Polarlicht jetzt wahrscheinlich, {look}.",
        "go_unknown": "Starke Aktivität, schau nach dem Himmel. Bewölkung unbekannt. "
        "{look}.",
        "overhead": "nach Norden und nach oben schauen",
        "up": "nach Norden schauen, etwa {angle}° hoch",
        "feedback": "Alarm von letzter Nacht: Was hast du gesehen?",
        "wake": "Wecken, wenn es richtig gut wird",
        "seen": "Gesehen",
        "nothing": "Klar, aber nichts",
        "cloudy": "Bewölkt",
        "no_look": "Nicht nachgesehen",
        "test": "Test",
    },
}


def render(message: Message, language: str) -> tuple[str, str]:
    text = TEXT.get(language[:2], TEXT["en"])
    kind, data = message.kind, message.data
    values = {}
    if "chance" in data:
        values["chance"] = f"{data['chance']:.0%}"
        start, end = (
            dt_util.as_local(datetime.fromisoformat(data[k])).strftime("%H:%M")
            for k in ("start", "end")
        )
        values["window"] = f"{start}–{end}"
    if kind == "go_now":
        angle = data["elevation"]
        look = (
            text["overhead"]
            if angle is None or angle >= 60
            else text["up"].format(angle=5 * round(angle / 5))
        )
        if data["sky_unknown"]:
            body = text["go_unknown"].format(look=look[0].upper() + look[1:])
        else:
            body = text["go_now"].format(look=look)
    elif kind == "heads_up":
        body = text["heads_up_blind" if data["blind"] else "heads_up"]
    elif kind == "downgrade" and data["called_off"]:
        body = f"{text['called_off'].format(**values)} {text[data['weakest']]}"
    else:
        body = text[kind].format(**values)
        if kind != "feedback":
            body += f" {text[data['weakest']]}"
            if data["after_bedtime"]:
                body += f" {text['after_bedtime']}"
    return text["title"], body


def _actions(subentry_id: str, conf: dict, message: Message, language: str) -> list:
    text = TEXT.get(language[:2], TEXT["en"])
    if message.kind == "brief" and conf["wake_me"] == "offered":
        keys, suffix = ["wake"], ""
    elif message.kind == "feedback":
        keys, suffix = ["seen", "nothing", "cloudy", "no_look"], message.data["night"]
    else:
        return []
    return [
        {
            "action": f"{ACTION_PREFIX}|{key}|{subentry_id}|{suffix}",
            "title": text[key],
        }
        for key in keys
    ]


def _mobile_service(hass: HomeAssistant, entity_id: str) -> str | None:
    """The notify.mobile_app_* action behind a companion app notify entity.

    Only that action supports buttons and critical sound.
    """
    entity = er.async_get(hass).async_get(entity_id)
    if not entity or entity.platform != "mobile_app" or not entity.config_entry_id:
        return None
    entry = hass.config_entries.async_get_entry(entity.config_entry_id)
    if not entry:
        return None
    service = f"mobile_app_{slugify(entry.data['device_name'])}"
    return service if hass.services.has_service("notify", service) else None


async def async_send(
    hass: HomeAssistant,
    subentry_id: str,
    conf: dict,
    message: Message,
    prefix: str = "",
) -> None:
    language = conf["language"]
    if language == "auto":
        language = hass.config.language
    title, body = render(message, language)
    if prefix:
        body = f"{prefix}: {body}"
    try:
        if service := _mobile_service(hass, conf["notify"]):
            data: dict = {"tag": f"aurora_watch_{message.kind}"}
            if actions := _actions(subentry_id, conf, message, language):
                data["actions"] = actions
            if message.kind == "go_now":
                data.update(ttl=0, priority="high")
                if message.data.get("critical") and conf["critical"]:
                    data["channel"] = "alarm_stream"  # Android
                    data["push"] = {  # iOS
                        "sound": {"name": "default", "critical": 1, "volume": 1.0}
                    }
            await hass.services.async_call(
                "notify",
                service,
                {"title": title, "message": body, "data": data},
                blocking=True,
            )
        else:
            await hass.services.async_call(
                "notify",
                "send_message",
                {"entity_id": conf["notify"], "title": title, "message": body},
                blocking=True,
            )
    except HomeAssistantError, ValueError:
        _LOGGER.exception("Could not notify %s", conf["notify"])


async def async_send_test(hass: HomeAssistant, subentry_id: str, conf: dict) -> None:
    """One sample of every enabled message."""
    now = dt_util.now().replace(hour=21, minute=0, second=0, microsecond=0)
    forecast = {
        "chance": 0.45,
        "start": now.isoformat(),
        "end": now.replace(hour=23).isoformat(),
        "weakest": "clear",
        "after_bedtime": False,
        "called_off": False,
    }
    samples = {
        "brief": [Message("brief", forecast)],
        "update": [Message("upgrade", forecast)],
        "heads_up": [Message("heads_up", {"blind": False})],
        "go_now": [
            Message(
                "go_now",
                {"elevation": 24, "sky_unknown": False, "critical": conf["critical"]},
            )
        ],
    }
    prefix = TEXT.get(
        (hass.config.language if conf["language"] == "auto" else conf["language"])[:2],
        TEXT["en"],
    )["test"]
    for key, messages in samples.items():
        if key in conf["messages"]:
            for message in messages:
                # a test must not hand out a live "wake me" button
                await async_send(
                    hass, subentry_id, {**conf, "wake_me": "never"}, message, prefix
                )
