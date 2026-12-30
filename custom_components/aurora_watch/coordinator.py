"""Fetch the feeds, run the engine, send messages, keep state and the night log."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from datetime import datetime, time, timedelta
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util.json import json_loads

from . import notify
from .const import (
    ANGLE,
    DARKNESS,
    DOMAIN,
    LOG_PATH,
    MLAT,
    MOON,
    OVATION,
    RECIPIENT,
    SOLAR_WIND,
    WEATHER,
)
from .model import feeds, geomag, machine, sky
from .model.engine import PLACE, Engine, Place, Recipient, Result, night_of

_LOGGER = logging.getLogger(__name__)

KP_URL = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json"
SMHI_URL = (
    "https://opendata-download-metfcst.smhi.se/api/category/snow1g/version/1"
    "/geotype/point/lon/{lon:.4f}/lat/{lat:.4f}/data.json"
)
RINDEX_URL = "https://space.fmi.fi/MIRACLE/RWC/data/r_index_latest_en.json"
WIND_URL = (
    "https://services.swpc.noaa.gov/products/geospace/propagated-solar-wind-1-hour.json"
)
OVATION_URL = "https://services.swpc.noaa.gov/json/ovation_aurora_latest.json"
ENSEMBLE_URL = (
    "https://ensemble-api.open-meteo.com/v1/ensemble?latitude={lat:.4f}"
    "&longitude={lon:.4f}&hourly=cloud_cover&models=icon_seamless&forecast_days=3"
)

TICK = timedelta(minutes=5)
type AuroraConfigEntry = ConfigEntry[AuroraCoordinator]


def _clock(value: str | None) -> time | None:
    return None if not value else time.fromisoformat(value)


class AuroraCoordinator(DataUpdateCoordinator[Result]):
    def __init__(self, hass: HomeAssistant, entry: AuroraConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=TICK
        )
        conf = entry.data
        self.place = Place(
            lat=conf[CONF_LATITUDE],
            lon=conf[CONF_LONGITUDE],
            mlat=conf[MLAT],
            horizon=conf[ANGLE],
            darkness=conf[DARKNESS],
            moon=conf[MOON],
        )
        self.engine = Engine(self.place, dt_util.get_default_time_zone())
        self.store: Store[dict] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.state: dict = {}
        self.record: dict | None = None
        self.feeds: dict = {}
        self.sources: dict[str, dict] = {}  # last fetch per feed
        self.event_listeners: list[Callable[[machine.Message], None]] = []
        self._due: dict[str, datetime] = {}
        self._mlats: dict[str, float] = {}
        self._watching = False
        self._logged: dict = {}
        self.log_file = (
            Path(conf.get(LOG_PATH) or hass.config.path(DOMAIN))
            / f"nights_{entry.entry_id}.jsonl"
        )

    async def async_load(self) -> None:
        stored = await self.store.async_load() or {}
        self.state = stored.get("engine", {})
        self.record = stored.get("record")

    def _stored(self) -> dict:
        return {"engine": self.state, "record": self.record}

    async def async_save(self) -> None:
        await self.store.async_save(self._stored())

    # --- feeds -----------------------------------------------------------

    def _is_due(self, key: str, now: datetime, every: timedelta) -> bool:
        if now < self._due.get(key, now):
            return False
        # a little slack so that timer jitter does not skip a cycle
        self._due[key] = now + every - timedelta(seconds=30)
        return True

    async def _get(self, url: str):
        async with asyncio.timeout(30):
            response = await async_get_clientsession(self.hass).get(url)
            response.raise_for_status()
            body = await response.read()
        return await self.hass.async_add_executor_job(json_loads, body)

    async def _kp(self, now):
        self.feeds.update(feeds.kp(await self._get(KP_URL), now))

    async def _smhi(self, now):
        lat, lon = self.place.lat, self.place.lon
        points = await asyncio.gather(
            *(
                self._get(SMHI_URL.format(lat=lat + d / geomag.KM_PER_DEG, lon=lon))
                for d in sky.cloud_distances(self.place.horizon)
            )
        )
        self.feeds.update(feeds.smhi(points))

    async def _met(self, now):
        entity = self.config_entry.data[WEATHER]
        self.feeds.pop("met", None)
        response = await self.hass.services.async_call(
            "weather",
            "get_forecasts",
            {"entity_id": entity, "type": "hourly"},
            blocking=True,
            return_response=True,
        )
        self.feeds["met"] = feeds.met(response[entity]["forecast"])

    async def _ensemble(self, now):
        raw = await self._get(
            ENSEMBLE_URL.format(lat=self.place.lat, lon=self.place.lon)
        )
        self.feeds["ensemble"] = feeds.ensemble(raw)

    async def _stations(self, now):
        rows = feeds.r_index(await self._get(RINDEX_URL))
        missing = [r for r in rows if r[0] not in self._mlats]
        if missing:
            self._mlats.update(
                await self.hass.async_add_executor_job(
                    lambda: {
                        r[0]: geomag.magnetic_latitude(r[1], r[2]) for r in missing
                    }
                )
            )
        self.feeds["stations"] = [
            [code, self._mlats[code], value, lower, upper, when]
            for code, _, _, value, lower, upper, when in rows
        ]

    async def _wind(self, now):
        self.feeds["wind"] = feeds.solar_wind(await self._get(WIND_URL), now)

    async def _ovation(self, now):
        raw = await self._get(OVATION_URL)
        self.feeds["ovation"] = await self.hass.async_add_executor_job(
            feeds.ovation, raw, self.place.lat, self.place.lon, self.place.horizon
        )

    async def _fetch(self, now: datetime) -> None:
        conf = self.config_entry.data
        night = night_of(now.astimezone(self.engine.tz))
        if self.engine.night_info(night)[1]:  # off season
            return
        slow = [
            ("kp", timedelta(hours=1), self._kp),
            ("smhi", timedelta(minutes=30), self._smhi),
            ("ensemble", timedelta(hours=6), self._ensemble),
        ]
        if conf.get(WEATHER):
            slow.append(("met", timedelta(minutes=30), self._met))
        if sky.sun_elevation(now, self.place.lat, self.place.lon) < -4:
            slow.append(("stations", TICK, self._stations))
            if conf[SOLAR_WIND]:
                slow.append(("wind", TICK, self._wind))
            if conf[OVATION] and self._watching:
                slow.append(("ovation", timedelta(minutes=10), self._ovation))
        jobs = {k: job for k, every, job in slow if self._is_due(k, now, every)}
        results = await asyncio.gather(
            *(job(now) for job in jobs.values()), return_exceptions=True
        )
        for key, result in zip(jobs, results, strict=True):
            error = None
            if isinstance(result, Exception):
                # no message text: request errors carry the URL with the position
                status = getattr(result, "status", "")
                error = f"{type(result).__name__} {status}".strip()
            self.sources[key] = {"fetched": now.isoformat(), "error": error}
            if isinstance(result, Exception):
                # old data stays; the engine judges its age by its own timestamp
                _LOGGER.warning("Could not update %s: %r", key, result)

    # --- recipients ------------------------------------------------------

    def recipients(self) -> list[tuple[Recipient, dict]]:
        out = []
        for sub in self.config_entry.subentries.values():
            if sub.subentry_type != RECIPIENT:
                continue
            conf = sub.data
            balance = machine.BALANCES.get(conf["balance"]) or (
                conf["brief_threshold"] / 100,
                conf["clear_threshold"] / 100,
                int(conf["extra_signs"]),
            )
            bedtime = conf["bedtime"]
            weekend = conf.get("bedtime_weekend")
            if helper := conf.get("bedtime_entity"):
                state = self.hass.states.get(helper)
                try:
                    bedtime = time.fromisoformat(state.state).isoformat()
                    weekend = None
                except AttributeError, ValueError:
                    _LOGGER.warning("%s has no time, using %s", helper, bedtime)
            person = conf.get("person")
            out.append(
                (
                    Recipient(
                        id=sub.subentry_id,
                        rules=machine.Rules(
                            *balance,
                            messages=frozenset(conf["messages"]),
                            pause=timedelta(minutes=conf["pause"]),
                            wake_me=conf["wake_me"],
                        ),
                        bedtime=_clock(bedtime),
                        bedtime_weekend=_clock(weekend),
                        quiet_until=_clock(conf["quiet_until"]),
                        earliest=_clock(conf["brief_earliest"]),
                        latest=_clock(conf["brief_latest"]),
                        delay=timedelta(minutes=conf["brief_delay"]),
                        home=not person or self.hass.states.is_state(person, "home"),
                    ),
                    {**conf, "title": sub.title},
                )
            )
        return out

    def recipient_state(self, subentry_id: str) -> dict:
        return self.state.setdefault("recipients", {}).setdefault(subentry_id, {})

    async def async_set_wake_me(self, subentry_id: str, on: bool) -> None:
        self.recipient_state(subentry_id)["wake_me"] = on
        await self.async_save()
        await self.async_request_refresh()

    # --- update ----------------------------------------------------------

    async def _async_update_data(self) -> Result:
        now = dt_util.utcnow()
        await self._fetch(now)
        people = self.recipients()
        result = self.engine.tick(now, self.feeds, [p for p, _ in people], self.state)
        self._watching = result.watching
        self._log(now, result)
        if result.messages:
            # persist before sending, so a restart can never repeat a message
            await self.async_save()
        configs = {p.id: conf for p, conf in people}
        for who, message in result.messages:
            if who == PLACE:
                for listener in self.event_listeners:
                    listener(message)
                continue
            self.config_entry.async_create_background_task(
                self.hass,
                notify.async_send(self.hass, who, configs[who], message),
                f"{DOMAIN}_notify",
            )
        if self.record and self._morning(now, result):
            record, self.record = self.record, None
            await self._async_append(record)
            await self.async_save()
        # not written while running (SD card), only if Home Assistant stops
        self.store.async_delay_save(self._stored, 3600)
        return result

    # --- night log -------------------------------------------------------

    def _morning(self, now: datetime, result: Result) -> bool:
        if self.record["night"] != result.night:
            return True
        local = now.astimezone(self.engine.tz)
        return (
            local.hour < 12
            and sky.sun_elevation(now, self.place.lat, self.place.lon) > 0
        )

    def _log(self, now: datetime, result: Result) -> None:
        """Buffer one compact record per night; it is written once, in the morning."""
        sun = sky.sun_elevation(now, self.place.lat, self.place.lon)
        if result.off_season or sun > 0:
            return
        if self.record is None or self.record["night"] != result.night:
            if self.record:
                self.config_entry.async_create_task(
                    self.hass, self._async_append(self.record)
                )
            place = self.place
            self.record = {
                "night": result.night,
                "timezone": str(self.engine.tz),
                "place": {
                    "lat": place.lat,
                    "lon": place.lon,
                    "mlat": place.mlat,
                    "horizon": place.horizon,
                    "darkness": place.darkness,
                    "moon": place.moon,
                },
                "ticks": [],
                "events": [],
                "feedback": [],
            }
            self._logged = {}
        changed = {k: v for k, v in self.feeds.items() if self._logged.get(k) != v}
        changed |= {k: None for k in self._logged if k not in self.feeds}
        self._logged = dict(self.feeds)
        self.record["ticks"].append({"now": now.isoformat(), "data": changed})
        self.record["events"] += [
            [now.isoformat(), who, m.kind] for who, m in result.messages
        ]

    async def _async_append(self, item: dict) -> None:
        line = json.dumps(item, separators=(",", ":")) + "\n"

        def write() -> None:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.log_file.open("a", encoding="utf-8") as file:
                file.write(line)

        try:
            await self.hass.async_add_executor_job(write)
        except OSError:
            _LOGGER.exception("Could not write the night log %s", self.log_file)

    async def async_feedback(self, answer: str, night: str | None = None) -> None:
        night = night or night_of(dt_util.now()).isoformat()
        if self.record and self.record["night"] == night:
            self.record["feedback"].append(answer)
            await self.async_save()
        else:
            await self._async_append({"night": night, "feedback": [answer]})
