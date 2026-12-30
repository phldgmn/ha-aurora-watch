"""Live rule met, at the balanced setting."""

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AuroraConfigEntry
from .entity import AuroraEntity


class VisibleNow(AuroraEntity, BinarySensorEntity):
    @property
    def is_on(self) -> bool:
        return self.coordinator.data.visible


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AuroraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([VisibleNow(entry.runtime_data, "visible_now")])
