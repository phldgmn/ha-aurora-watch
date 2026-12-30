"""The integration inside Home Assistant, fed with the recorded samples."""

import json
import re

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import ExtendedJSONEncoder
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_mock_service,
)

from custom_components.aurora_watch.const import DOMAIN
from custom_components.aurora_watch.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .common import fixture

PLACE_INPUT = {
    "name": "Aurora",
    "location": {"latitude": 60.1, "longitude": 13.5},
    "angle": 10,
    "advanced": {},
}


@pytest.fixture(autouse=True)
def enable(enable_custom_integrations):
    pass


@pytest.fixture
def web(aioclient_mock):
    for pattern, name in (
        ("noaa-planetary", "kp"),
        ("smhi", "smhi"),
        ("r_index", "r_index"),
        ("solar-wind", "solar_wind"),
        ("ovation", "ovation"),
        ("ensemble", "ensemble"),
    ):
        aioclient_mock.get(re.compile(f".*{pattern}.*"), json=fixture(name))
    return aioclient_mock


async def _add_place(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], PLACE_INPUT
    )
    assert result["step_id"] == "confirm"
    assert result["description_placeholders"] == {"mlat": "57.2", "kp": "3.3"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"angle": 10}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


async def _add_recipient(hass, entry, advanced=None):
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "recipient"), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Phil", "notify": "notify.phone", "advanced": advanced or {}},
    )
    await hass.async_block_till_done()
    return result


@pytest.mark.freeze_time("2026-12-30T17:05:00+00:00")
async def test_setup_entities_recipient_and_wake_me(hass, web, hass_storage):
    await hass.config.async_set_time_zone("Europe/Stockholm")
    sent = async_mock_service(hass, "notify", "send_message")
    entry = await _add_place(hass)

    for entity_id in (
        "sensor.aurora_chance_tonight",
        "sensor.aurora_activity_now",
        "sensor.aurora_clear_sky",
        "binary_sensor.aurora_visible_now",
        "event.aurora_watch",
        "button.aurora_seen",
        "button.aurora_not_seen",
    ):
        assert hass.states.get(entity_id), entity_id

    result = await _add_recipient(hass, entry)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get("sensor.aurora_phil_chance_before_bedtime")
    subentry_id = next(iter(entry.subentries))

    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": "button.aurora_phil_send_test_message"},
        blocking=True,
    )
    assert len(sent) == 4
    assert (
        sent[-1].data["message"] == "Test: Aurora likely now, look north, about 25° up."
    )

    switch = "switch.aurora_phil_wake_me_tonight"
    assert hass.states.get(switch).state == "off"
    hass.bus.async_fire(
        "mobile_app_notification_action", {"action": f"AURORA|wake|{subentry_id}|"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(switch).state == "on"

    # the state survives a reload (and so a restart)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(switch).state == "on"

    registry = er.async_get(hass)
    assert registry.async_get(switch).config_subentry_id == subentry_id

    # the diagnostics explain the decision and keep private data out
    status = hass.states.get("sensor.aurora_phil_alert_status")
    assert status.state == status.attributes["blockers"][0]
    assert hass.states.get("sensor.aurora_alert_status")
    assert hass.states.get("sensor.aurora_failed_data_sources").state == "0"
    dump = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(dump, cls=ExtendedJSONEncoder)  # as HA writes the download
    assert "notify.phone" not in text and "13.5" not in str(dump["place"])
    assert dump["result"]["reports"][subentry_id]["blockers"]


async def test_impossible_brief_window_is_rejected(hass, web):
    entry = await _add_place(hass)
    result = await _add_recipient(
        hass, entry, {"brief_earliest": "21:00:00", "brief_latest": "18:00:00"}
    )
    assert result["errors"] == {"base": "brief_window"}


@pytest.mark.freeze_time("2026-12-30T16:05:00+00:00")
async def test_brief_reaches_the_phone_once(hass, web, hass_storage):
    await hass.config.async_set_time_zone("Europe/Stockholm")
    sent = async_mock_service(hass, "notify", "send_message")
    clear = fixture("smhi")
    for step in clear["timeSeries"]:
        for key in step["data"]:
            if "cloud_area" in key:
                step["data"][key] = 0
    web.clear_requests()
    web.get(re.compile(".*noaa-planetary.*"), json=fixture("kp"))
    web.get(re.compile(".*smhi.*"), json=clear)
    events = async_capture_events(hass, "state_changed")
    entry = await _add_place(hass)
    await _add_recipient(hass, entry, {"brief_earliest": "17:00:00"})
    await hass.async_block_till_done(wait_background_tasks=True)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    briefs = [c.data["message"] for c in sent]
    assert len(briefs) == 1 and briefs[0].startswith("Aurora possible tonight")
    assert any(
        e.data["entity_id"] == "event.aurora_watch"
        and e.data["new_state"].attributes.get("event_type") == "brief"
        for e in events
    )


async def test_reconfigure_applies_without_restart(hass, web):
    entry = await _add_place(hass)
    await _add_recipient(hass, entry)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**PLACE_INPUT, "angle": 20}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"angle": 20}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.runtime_data.place.horizon == 20

    subentry_id = next(iter(entry.subentries))
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "recipient"),
        context={"source": "reconfigure", "subentry_id": subentry_id},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "name": "Phil",
            "notify": "notify.phone",
            "bedtime": "22:00:00",
            "advanced": {},
        },
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.runtime_data.recipients()[0][0].bedtime.hour == 22
