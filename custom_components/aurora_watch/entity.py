"""Shared entity base."""

from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN, RECIPIENT
from .coordinator import AuroraCoordinator


class AuroraEntity(CoordinatorEntity[AuroraCoordinator]):
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(
        self,
        coordinator: AuroraCoordinator,
        key: str,
        recipient: ConfigSubentry | None = None,
    ) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        owner = recipient.subentry_id if recipient else entry.entry_id
        self.recipient = recipient
        self._attr_translation_key = key
        self._attr_unique_id = f"{owner}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, owner)},
            name=f"Aurora {recipient.title}" if recipient else entry.title,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data is not None


def recipients(coordinator: AuroraCoordinator) -> list[ConfigSubentry]:
    return [
        s
        for s in coordinator.config_entry.subentries.values()
        if s.subentry_type == RECIPIENT
    ]
