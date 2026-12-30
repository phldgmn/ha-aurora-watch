"""Set up places, and recipients as sub-entries."""

from __future__ import annotations

from datetime import time
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_LATITUDE, CONF_LOCATION, CONF_LONGITUDE, CONF_NAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector as sel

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
from .model import geomag
from .model.machine import MESSAGES

ADVANCED = "advanced"


def _number(low: float, high: float, unit: str | None = None, step: float = 1):
    config = sel.NumberSelectorConfig(
        min=low, max=high, step=step, mode=sel.NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return sel.NumberSelector(config)


def _select(key: str, options: list[str], multiple: bool = False):
    return sel.SelectSelector(
        sel.SelectSelectorConfig(
            options=options, translation_key=key, multiple=multiple
        )
    )


def _entity(domain: str):
    return sel.EntitySelector(sel.EntitySelectorConfig(domain=domain))


def _place_schema(home: dict) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default="Aurora"): sel.TextSelector(),
            vol.Required(CONF_LOCATION, default=home): sel.LocationSelector(),
            vol.Required(ANGLE, default=10): _number(0, 45, "°"),
            vol.Optional(WEATHER): _entity("weather"),
            vol.Required(ADVANCED): section(
                vol.Schema(
                    {
                        vol.Required(DARKNESS, default=10): _number(6, 16, "°"),
                        vol.Required(MOON, default=True): sel.BooleanSelector(),
                        vol.Required(SOLAR_WIND, default=True): sel.BooleanSelector(),
                        vol.Required(OVATION, default=True): sel.BooleanSelector(),
                        vol.Optional(LOG_PATH): sel.TextSelector(),
                    }
                ),
                {"collapsed": True},
            ),
        }
    )


class AuroraConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry):
        return {RECIPIENT: RecipientFlow}

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        return await self._place("user", user_input)

    async def async_step_reconfigure(self, user_input=None) -> ConfigFlowResult:
        return await self._place("reconfigure", user_input)

    async def _place(self, step: str, user_input) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**user_input, **user_input[ADVANCED]}
            del data[ADVANCED]
            location = data.pop(CONF_LOCATION)
            data[CONF_LATITUDE] = location[CONF_LATITUDE]
            data[CONF_LONGITUDE] = location[CONF_LONGITUDE]
            path = data.get(LOG_PATH)
            if path and not self.hass.config.is_allowed_path(path):
                errors["base"] = "path_not_allowed"
            else:
                try:
                    data[MLAT] = round(
                        await self.hass.async_add_executor_job(
                            geomag.magnetic_latitude,
                            data[CONF_LATITUDE],
                            data[CONF_LONGITUDE],
                        ),
                        2,
                    )
                except ValueError:
                    errors["base"] = "no_magnetic_latitude"
            if not errors:
                self._data = data
                return await self.async_step_confirm()

        schema = _place_schema(
            {
                CONF_LATITUDE: self.hass.config.latitude,
                CONF_LONGITUDE: self.hass.config.longitude,
            }
        )
        suggested = user_input
        if suggested is None and step == "reconfigure":
            old = self._get_reconfigure_entry().data
            suggested = {
                **old,
                CONF_LOCATION: {k: old[k] for k in (CONF_LATITUDE, CONF_LONGITUDE)},
                ADVANCED: dict(old),
            }
        if suggested:
            schema = self.add_suggested_values_to_schema(schema, suggested)
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors)

    async def async_step_confirm(self, user_input=None) -> ConfigFlowResult:
        """Show what the chosen angle means before saving."""
        data = self._data
        if user_input is not None:
            if user_input[ANGLE] == data[ANGLE]:
                title = data[CONF_NAME]
                if self.source == "reconfigure":
                    return self.async_update_and_abort(
                        self._get_reconfigure_entry(), title=title, data=data
                    )
                return self.async_create_entry(title=title, data=data)
            data[ANGLE] = user_input[ANGLE]
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema(
                {vol.Required(ANGLE, default=data[ANGLE]): _number(0, 45, "°")}
            ),
            description_placeholders={
                "mlat": f"{data[MLAT]:.1f}",
                "kp": f"{geomag.kp50(data[MLAT], data[ANGLE]):.1f}",
            },
        )


def _recipient_schema() -> vol.Schema:
    time_ = sel.TimeSelector
    return vol.Schema(
        {
            vol.Required(CONF_NAME): sel.TextSelector(),
            vol.Required("notify"): _entity("notify"),
            vol.Required("messages", default=list(MESSAGES)): _select(
                "messages", list(MESSAGES), multiple=True
            ),
            vol.Required("balance", default="balanced"): _select(
                "balance", ["fewer_alarms", "balanced", "fewer_misses", "custom"]
            ),
            vol.Required("bedtime", default="23:00:00"): time_(),
            vol.Required("wake_me", default="offered"): _select(
                "wake_me", ["offered", "never", "always"]
            ),
            vol.Optional("person"): _entity("person"),
            vol.Required("language", default="auto"): _select(
                "language", ["auto", "en", "de"]
            ),
            vol.Required(ADVANCED): section(
                vol.Schema(
                    {
                        vol.Optional("bedtime_weekend"): time_(),
                        vol.Optional("bedtime_entity"): _entity("input_datetime"),
                        vol.Required("quiet_until", default="07:00:00"): time_(),
                        vol.Required("brief_earliest", default="17:00:00"): time_(),
                        vol.Required("brief_latest", default="20:30:00"): time_(),
                        vol.Required("brief_delay", default=30): _number(0, 180, "min"),
                        vol.Required("critical", default=False): sel.BooleanSelector(),
                        vol.Required("pause", default=90): _number(15, 240, "min"),
                        vol.Required("brief_threshold", default=30): _number(
                            5, 95, "%"
                        ),
                        vol.Required("clear_threshold", default=50): _number(
                            5, 95, "%"
                        ),
                        vol.Required("extra_signs", default=1): _number(0, 2),
                    }
                ),
                {"collapsed": True},
            ),
        }
    )


class RecipientFlow(ConfigSubentryFlow):
    async def async_step_user(self, user_input=None) -> SubentryFlowResult:
        return self._form("user", user_input)

    async def async_step_reconfigure(self, user_input=None) -> SubentryFlowResult:
        return self._form("reconfigure", user_input)

    def _form(self, step: str, user_input) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**user_input, **user_input[ADVANCED]}
            del data[ADVANCED]
            title = data.pop(CONF_NAME)
            earliest, latest = (
                time.fromisoformat(data[k]) for k in ("brief_earliest", "brief_latest")
            )
            if earliest.hour < 12 or earliest >= latest:
                errors["base"] = "brief_window"
            elif step == "reconfigure":
                return self.async_update_and_abort(
                    self._get_entry(),
                    self._get_reconfigure_subentry(),
                    title=title,
                    data=data,
                )
            else:
                return self.async_create_entry(title=title, data=data)

        suggested = user_input
        if suggested is None and step == "reconfigure":
            sub = self._get_reconfigure_subentry()
            suggested = {**sub.data, CONF_NAME: sub.title, ADVANCED: dict(sub.data)}
        schema = _recipient_schema()
        if suggested:
            schema = self.add_suggested_values_to_schema(schema, suggested)
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors)
