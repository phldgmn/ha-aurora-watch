"""Feedback buttons and the per-recipient test message."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import notify
from .coordinator import AuroraConfigEntry
from .entity import AuroraEntity, recipients


class Feedback(AuroraEntity, ButtonEntity):
    def __init__(self, coordinator, key: str, answer: str) -> None:
        super().__init__(coordinator, key)
        self._answer = answer

    async def async_press(self) -> None:
        await self.coordinator.async_feedback(self._answer)


class TestMessage(AuroraEntity, ButtonEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_press(self) -> None:
        conf = {**self.recipient.data, "title": self.recipient.title}
        await notify.async_send_test(self.hass, self.recipient.subentry_id, conf)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AuroraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            Feedback(coordinator, "seen", "seen"),
            Feedback(coordinator, "not_seen", "nothing"),
        ]
    )
    for sub in recipients(coordinator):
        async_add_entities(
            [TestMessage(coordinator, "send_test", sub)],
            config_subentry_id=sub.subentry_id,
        )
