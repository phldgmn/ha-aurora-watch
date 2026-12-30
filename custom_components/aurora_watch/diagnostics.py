"""The download on the integration page: inputs, decisions and state."""

from dataclasses import asdict

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_NAME
from homeassistant.core import HomeAssistant

from .const import LOG_PATH
from .coordinator import AuroraConfigEntry

REDACT = {
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_NAME,
    LOG_PATH,
    "notify",
    "person",
    "bedtime_entity",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AuroraConfigEntry
) -> dict:
    coordinator = entry.runtime_data
    result = asdict(coordinator.data)
    # the message texts are not needed to follow a decision
    del result["messages"]
    return {
        "place": async_redact_data(dict(entry.data), REDACT),
        "recipients": {
            key: async_redact_data(dict(sub.data), REDACT)
            for key, sub in entry.subentries.items()
        },
        "result": result,
        "state": coordinator.state,
        "sources": coordinator.sources,
        "feeds": coordinator.feeds,
    }
