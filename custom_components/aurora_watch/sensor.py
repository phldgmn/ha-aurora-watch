"""Chance, activity and clear sky sensors, and the diagnostics behind them."""

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import AuroraConfigEntry
from .entity import AuroraEntity, recipients
from .model.engine import PLACE
from .model.forecast import Window, confidence_label, tier
from .model.machine import BLOCKERS


def _percent(value: float | None) -> int | None:
    return None if value is None else round(value * 100)


def _local(value) -> str:
    return dt_util.as_local(value).isoformat()


def _window_attributes(window: Window | None) -> dict:
    if window is None:
        return {}
    return {
        "tier": tier(window.chance),
        "best_window_start": _local(window.start),
        "best_window_end": _local(window.end),
        "weakest_factor": window.weakest,
        "chance_if_clear": _percent(window.potential),
        "factors": {k: _percent(v) for k, v in window.factors.items()},
    }


class _Measurement(AuroraEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT


class ChanceTonight(_Measurement):
    _attr_native_unit_of_measurement = PERCENTAGE
    _unrecorded_attributes = frozenset({"hourly"})

    @property
    def native_value(self):
        window = self.coordinator.data.tonight
        return _percent(window.chance) if window else None

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data
        return {
            **_window_attributes(data.tonight),
            "confidence": confidence_label(data.confidence),
            "state": data.phases.get(PLACE),
            "hourly": [
                {
                    "time": _local(h.start),
                    "chance": _percent(h.chance),
                    "activity": _percent(h.activity),
                    "darkness": _percent(h.darkness),
                    "moon": _percent(h.moon),
                    "clear_sky": _percent(h.clear),
                }
                for h in data.hours
            ],
        }


class ChanceBeforeBedtime(_Measurement):
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def _window(self) -> Window | None:
        return self.coordinator.data.before_bed.get(self.recipient.subentry_id)

    @property
    def native_value(self):
        return _percent(self._window.chance) if self._window else None

    @property
    def extra_state_attributes(self):
        return {
            **_window_attributes(self._window),
            "state": self.coordinator.data.phases.get(self.recipient.subentry_id),
        }


class ActivityNow(_Measurement):
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"stations"})

    @property
    def native_value(self):
        ratio = self.coordinator.data.magnetics.ratio
        return None if ratio is None else round(ratio, 2)

    @property
    def extra_state_attributes(self):
        mag = self.coordinator.data.magnetics
        return {
            "strength": mag.strength,
            "reduced_confidence": mag.reduced,
            "reading_time": _local(mag.time) if mag.time else None,
            "stations": list(mag.stations),
        }


class ClearSky(_Measurement):
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        return _percent(self.coordinator.data.clear)

    @property
    def extra_state_attributes(self):
        inputs = self.coordinator.data.inputs
        layers = inputs["cloud_low_medium_high"]
        low, medium, high = map(_percent, layers or (None, None, None))
        return {
            "low_cloud": low,
            "medium_cloud": medium,
            "high_cloud": high,
            "second_opinion_cloud": _percent(inputs["cloud_second_opinion"]),
            "disagreement": _percent(inputs["cloud_disagreement"]),
        }


class _Input(_Measurement):
    """One value the decisions are based on, kept for its history."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC


class KpForecast(_Input):
    @property
    def native_value(self):
        return self.coordinator.data.inputs["kp"]

    @property
    def extra_state_attributes(self):
        inputs = self.coordinator.data.inputs
        return {"kp_for_half_chance": inputs["kp_for_half_chance"]}


class SolarWindBz(_Input):
    _attr_native_unit_of_measurement = "nT"

    @property
    def native_value(self):
        return self.coordinator.data.inputs["bz"]

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data
        report = data.reports[PLACE]
        return {
            "south_limit": data.inputs["bz_south_limit"],
            "south_for_15_minutes": report["bz_south"],
            "south_arriving": report["solar_wind_ahead"],
        }


class Ovation(_Input):
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        return self.coordinator.data.inputs["ovation"]

    @property
    def extra_state_attributes(self):
        inputs = self.coordinator.data.inputs
        return {"support_from": inputs["ovation_support_from"]}


class Confidence(_Input):
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        return _percent(self.coordinator.data.confidence)


class AlertStatus(AuroraEntity, SensorEntity):
    """Why "go out now" is or is not being sent, for a recipient or the place."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["ready", *BLOCKERS]

    @property
    def _report(self) -> dict:
        key = self.recipient.subentry_id if self.recipient else PLACE
        return self.coordinator.data.reports[key]

    @property
    def native_value(self):
        return next(iter(self._report["blockers"]), "ready")

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data
        return {
            **self._report,
            "clear_sky": data.clear,
            "activity": data.magnetics.strength,
            "sun_elevation": data.inputs["sun_elevation"],
            "dark_below": data.inputs["dark_below"],
        }


class FailedSources(_Input):
    """Feeds whose last fetch failed; old data stays in use until it expires."""

    @property
    def native_value(self):
        return sum(bool(s["error"]) for s in self.coordinator.sources.values())

    @property
    def extra_state_attributes(self):
        return dict(self.coordinator.sources)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AuroraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            ChanceTonight(coordinator, "chance_tonight"),
            ActivityNow(coordinator, "activity_now"),
            ClearSky(coordinator, "clear_sky"),
            KpForecast(coordinator, "kp_forecast"),
            SolarWindBz(coordinator, "solar_wind_bz"),
            Ovation(coordinator, "ovation"),
            Confidence(coordinator, "confidence"),
            AlertStatus(coordinator, "alert_status"),
            FailedSources(coordinator, "failed_sources"),
        ]
    )
    for sub in recipients(coordinator):
        async_add_entities(
            [
                ChanceBeforeBedtime(coordinator, "chance_before_bedtime", sub),
                AlertStatus(coordinator, "alert_status", sub),
            ],
            config_subentry_id=sub.subentry_id,
        )
