"""Exited Zone blueprint scopes to the monitored entry (issue #138).

The ``abc_emergency_exited_polygon`` event is a bus event: it is not scoped
to a listener by Home Assistant's event bus. Every ABC Emergency config
entry in a household fires the same event type, carrying its own
``config_entry_id`` in the event data. Before this fix the blueprint's
trigger had no filter, so a second entry's exit event would also fire a
household member's automation and tell them -- wrongly -- that *they* had
left a zone.

The blueprint is also a text contract: its default message claimed physical
departure ("You have left ..."), which is wrong whenever the exit is caused
by a shrinking polygon or an expired warning while the monitored point never
moved.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from homeassistant.util import yaml as yaml_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_ZONE,
)

BLUEPRINT_PATH = Path(__file__).parents[1] / "blueprints/automation/abc_emergency_exited_zone.yaml"

HOME_LAT = -33.8688
HOME_LON = 151.2093


def _capture_device_notify(node: Any) -> Any:
    if isinstance(node, list):
        return [_capture_device_notify(item) for item in node]
    if isinstance(node, dict):
        if node.get("domain") == "mobile_app" and node.get("type") == "notify":
            return {
                "action": "test.notify",
                "data": {"title": node.get("title", ""), "message": node["message"]},
            }
        return {key: _capture_device_notify(value) for key, value in node.items()}
    return node


def _automation_from_blueprint(inputs: dict[str, Any]) -> dict[str, Any]:
    blueprint = yaml_util.load_yaml_dict(BLUEPRINT_PATH)
    for key, spec in blueprint["blueprint"]["input"].items():
        if key not in inputs and "default" in spec:
            inputs[key] = spec["default"]
    config = yaml_util.substitute(blueprint, inputs)
    config.pop("blueprint")
    config["id"] = "abc_emergency_exited_zone"
    config["alias"] = "abc_emergency_exited_zone"
    return dict(_capture_device_notify(config))


async def _setup_blueprint(hass: HomeAssistant, entry_id: str) -> list[ServiceCall]:
    calls = async_mock_service(hass, "test", "notify")
    config = _automation_from_blueprint(
        {
            "notify_device": "test-device",
            "monitored_entry": entry_id,
        }
    )
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    return calls


def _fire_exit_event(
    hass: HomeAssistant,
    *,
    config_entry_id: str,
    headline: str = "Flood Advice Neutral Bay",
) -> None:
    hass.bus.async_fire(
        "abc_emergency_exited_polygon",
        {
            "config_entry_id": config_entry_id,
            "instance_name": "Home",
            "headline": headline,
            "event_type": "Flood",
            "alert_level": "moderate",
            "alert_text": "Advice",
        },
    )


@pytest.fixture
def monitored_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Home",
            CONF_LATITUDE: HOME_LAT,
            CONF_LONGITUDE: HOME_LON,
        },
        unique_id="blueprint_zone_home",
        entry_id="blueprint_zone_home",
        version=3,
    )


@pytest.fixture
def other_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Other",
            CONF_LATITUDE: HOME_LAT + 1.0,
            CONF_LONGITUDE: HOME_LON,
        },
        unique_id="blueprint_zone_other",
        entry_id="blueprint_zone_other",
        version=3,
    )


def test_blueprint_declares_monitored_entry_input() -> None:
    """The blueprint must offer a config-entry input to scope the trigger."""
    blueprint = yaml.load(BLUEPRINT_PATH.read_text(), Loader=yaml.BaseLoader)
    inputs = blueprint["blueprint"]["input"]
    assert "monitored_entry" in inputs, (
        "Expected a 'monitored_entry' input selecting the ABC Emergency config "
        "entry this automation should listen to; found: " + ", ".join(inputs)
    )


def test_blueprint_trigger_is_scoped_to_the_monitored_entry() -> None:
    """The event trigger must filter on the monitored entry's config_entry_id.

    Without this filter, every ABC Emergency config entry's exit event
    reaches every instance of this blueprint in the household.
    """
    blueprint = yaml.load(BLUEPRINT_PATH.read_text(), Loader=yaml.BaseLoader)
    triggers = blueprint["trigger"]
    assert len(triggers) == 1
    trigger = triggers[0]
    assert trigger["platform"] == "event"
    assert trigger["event_type"] == "abc_emergency_exited_polygon"
    event_data = trigger.get("event_data")
    assert event_data is not None, (
        "Trigger has no event_data filter: it reacts to every ABC Emergency "
        "config entry's exit event, not just the monitored one"
    )
    assert event_data.get("config_entry_id") == "{{ monitored_entry }}" or "monitored_entry" in str(
        event_data.get("config_entry_id", "")
    )


def test_default_message_does_not_claim_physical_departure() -> None:
    """The default message must not assert the recipient moved."""
    blueprint = yaml.load(BLUEPRINT_PATH.read_text(), Loader=yaml.BaseLoader)
    action = blueprint["action"][0]
    message = action["message"]
    title = action.get("title", "")
    lowered = (title + " " + message).lower()

    forbidden_phrases = [
        "you have left",
        "you've left",
        "you left",
        "you have moved",
        "moved out of the affected area",
    ]
    for phrase in forbidden_phrases:
        assert phrase not in lowered, f"Message still claims physical departure: {phrase!r}"


async def test_only_the_selected_entry_notifies(
    hass: HomeAssistant,
    monitored_entry: MockConfigEntry,
    other_entry: MockConfigEntry,
) -> None:
    """Exits from two different entries: only the selected entry notifies."""
    monitored_entry.add_to_hass(hass)
    other_entry.add_to_hass(hass)
    calls = await _setup_blueprint(hass, monitored_entry.entry_id)

    _fire_exit_event(hass, config_entry_id=other_entry.entry_id, headline="Other household member")
    await hass.async_block_till_done()
    assert calls == [], "Another entry's exit event must not notify this device"

    _fire_exit_event(
        hass, config_entry_id=monitored_entry.entry_id, headline="Flood Advice Neutral Bay"
    )
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert "Flood Advice Neutral Bay" in calls[0].data["message"]


async def test_message_is_accurate_for_stationary_polygon_contraction(
    hass: HomeAssistant, monitored_entry: MockConfigEntry
) -> None:
    """A stationary exit (polygon shrank) must not claim the person moved."""
    monitored_entry.add_to_hass(hass)
    calls = await _setup_blueprint(hass, monitored_entry.entry_id)

    _fire_exit_event(hass, config_entry_id=monitored_entry.entry_id, headline="Containment shrank")
    await hass.async_block_till_done()

    assert len(calls) == 1
    message = calls[0].data["message"].lower()
    assert "you have left" not in message
    assert "you've left" not in message
    assert "containment shrank" in message.lower()
