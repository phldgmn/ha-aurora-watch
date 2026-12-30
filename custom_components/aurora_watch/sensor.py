"""Chance, activity and clear sky sensors."""

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import AuroraConfigEntry
from .entity import AuroraEntity, recipients
from .model.engine import PLACE
from .model.forecast import Window, confidence_label, tier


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
        }


class ClearSky(_Measurement):
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        return _percent(self.coordinator.data.clear)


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
        ]
    )
    for sub in recipients(coordinator):
        async_add_entities(
            [ChanceBeforeBedtime(coordinator, "chance_before_bedtime", sub)],
            config_subentry_id=sub.subentry_id,
        )
