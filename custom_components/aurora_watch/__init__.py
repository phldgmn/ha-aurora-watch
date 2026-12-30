"""Aurora Watch."""

from homeassistant.core import Event, HomeAssistant, callback

from .const import FEEDBACK, PLATFORMS
from .coordinator import AuroraConfigEntry, AuroraCoordinator
from .notify import ACTION_EVENT, ACTION_PREFIX


async def async_setup_entry(hass: HomeAssistant, entry: AuroraConfigEntry) -> bool:
    coordinator = AuroraCoordinator(hass, entry)
    await coordinator.async_load()
    entry.runtime_data = coordinator

    @callback
    def on_action(event: Event) -> None:
        parts = str(event.data.get("action", "")).split("|")
        if len(parts) != 4 or parts[0] != ACTION_PREFIX:
            return
        _, key, subentry_id, night = parts
        if subentry_id not in entry.subentries:
            return
        if key == "wake":
            entry.async_create_task(
                hass, coordinator.async_set_wake_me(subentry_id, True)
            )
        elif key in FEEDBACK:
            entry.async_create_task(hass, coordinator.async_feedback(key, night))

    entry.async_on_unload(hass.bus.async_listen(ACTION_EVENT, on_action))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # after the platforms, so that the event entity hears the first messages
    await coordinator.async_refresh()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: AuroraConfigEntry) -> None:
    """Settings and recipients apply without a restart."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AuroraConfigEntry) -> bool:
    await entry.runtime_data.async_save()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
