"""Wake me tonight, one per recipient. Resets itself each morning."""

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AuroraConfigEntry
from .entity import AuroraEntity, recipients


class WakeMe(AuroraEntity, SwitchEntity):
    @property
    def is_on(self) -> bool:
        state = self.coordinator.recipient_state(self.recipient.subentry_id)
        return state.get("wake_me", False)

    async def _set(self, on: bool) -> None:
        await self.coordinator.async_set_wake_me(self.recipient.subentry_id, on)
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AuroraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    for sub in recipients(coordinator):
        async_add_entities(
            [WakeMe(coordinator, "wake_me_tonight", sub)],
            config_subentry_id=sub.subentry_id,
        )
