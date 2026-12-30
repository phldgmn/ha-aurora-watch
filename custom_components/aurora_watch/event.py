"""The event entity for own automations."""

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import EVENT_TYPES
from .coordinator import AuroraConfigEntry
from .entity import AuroraEntity
from .model.machine import Message


class AuroraEvent(AuroraEntity, EventEntity):
    _attr_event_types = EVENT_TYPES

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        listeners = self.coordinator.event_listeners
        listeners.append(self._on_message)
        self.async_on_remove(lambda: listeners.remove(self._on_message))

    @property
    def available(self) -> bool:
        return True

    @callback
    def _on_message(self, message: Message) -> None:
        self._trigger_event(message.kind, message.data)
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AuroraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([AuroraEvent(entry.runtime_data, "watch")])
