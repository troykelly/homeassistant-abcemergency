"""Shipped tiered and family blueprints render only the selected record (issue #130).

Blueprints are loaded with Home Assistant's YAML loader, inputs substituted with
entities of a real integration setup, and run as automations. The ``mobile_app``
device action is replaced by a captured ``test.notify`` call with the same
title and message templates.
"""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import yaml
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.trace.util import async_get_trace, async_list_traces
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, ServiceCall, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.json import ExtendedJSONEncoder
from homeassistant.setup import async_setup_component
from homeassistant.util import yaml as yaml_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.abcemergency import sensor
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.helpers import calculate_distance
from custom_components.abcemergency.warning_levels import official_warning_url

from .test_notification_incident import _RADII, HOME_LAT, HOME_LON, _emergency, _response

BLUEPRINTS = Path(__file__).parents[1] / "blueprints/automation"

FIRE_LAT = HOME_LAT + 0.009  # ~1 km
FLOOD_LAT = HOME_LAT + 0.072  # ~8 km
RED_LAT = HOME_LAT + 0.6  # ~67 km, outside every default radius but storm/heat/quake

MINOR_FIRE = _emergency(
    "AUREMER-FIRE", "Minor grass fire Kirribilli", "Bushfire", "minor", "", FIRE_LAT
)
EXTREME_FLOOD = _emergency(
    "AUREMER-FLOOD", "Flash flooding Chatswood", "Flood", "extreme", "Emergency", FLOOD_LAT
)
ADVICE_FLOOD = _emergency(
    "AUREMER-ADV", "Flood Advice Neutral Bay", "Flood", "moderate", "Advice", FIRE_LAT
)
WATCH_FIRE = _emergency(
    "AUREMER-WATCH", "Watch and Act Lane Cove", "Bushfire", "severe", "Watch and Act", FLOOD_LAT
)
UNTIERED_EXTREME = _emergency(
    "AUREMER-HZ", "Storm hazard Hornsby", "Storm", "extreme", "", FIRE_LAT
)
CONTAINING_RED = _emergency(
    "AUREMER-RED",
    "Blue Mountains fire",
    "Bushfire",
    "extreme",
    "Emergency",
    RED_LAT,
    polygon_half_size=0.1,
)
BLANK_RED = _emergency("AUREMER-BLANK", "", "Bushfire", "extreme", "Emergency", FLOOD_LAT)

# None keeps the blueprint's own (shipped) mode; "single" is Home Assistant's default.
SHIPPED_MODE = None
MODES = ["single", SHIPPED_MODE]


def _km(latitude: float) -> str:
    return f"{round(calculate_distance(HOME_LAT, HOME_LON, latitude, HOME_LON), 1)} km"


def _capture_device_notify(node: Any) -> Any:
    if isinstance(node, list):
        return [_capture_device_notify(item) for item in node]
    if isinstance(node, dict):
        if node.get("domain") == "mobile_app" and node.get("type") == "notify":
            return {
                "action": "test.notify",
                "data": {
                    "title": node.get("title", ""),
                    "message": node["message"],
                    **node.get("data", {}),
                },
            }
        return {key: _capture_device_notify(value) for key, value in node.items()}
    return node


def _automation_from_blueprint(
    name: str, inputs: dict[str, Any], mode: str | None
) -> dict[str, Any]:
    blueprint = yaml_util.load_yaml_dict(BLUEPRINTS / name)
    for key, spec in blueprint["blueprint"]["input"].items():
        if key not in inputs and "default" in spec:
            inputs[key] = spec["default"]
    config = yaml_util.substitute(blueprint, inputs)
    config.pop("blueprint")
    config["id"] = name
    config["alias"] = name
    if mode is not None:
        config["mode"] = mode
    return dict(_capture_device_notify(config))


def _entity(hass: HomeAssistant, entry: MockConfigEntry, platform: str, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}")
    assert entity_id is not None
    return entity_id


@pytest.fixture
def zone_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Home",
            CONF_LATITUDE: HOME_LAT,
            CONF_LONGITUDE: HOME_LON,
            **_RADII,
        },
        unique_id="blueprint_zone_home",
        entry_id="blueprint_zone",
        version=3,
    )


@pytest.fixture
def person_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: "person.dad",
            CONF_PERSON_NAME: "Dad",
            **_RADII,
        },
        unique_id="blueprint_person_dad",
        entry_id="blueprint_person",
        version=3,
    )


class _Feed:
    def __init__(self, hass: HomeAssistant, entry: MockConfigEntry, client: Any) -> None:
        self.hass = hass
        self.entry = entry
        self.client = client

    async def poll(
        self,
        response: dict[str, Any],
        *,
        advance: timedelta = timedelta(0),
        freezer: FrozenDateTimeFactory | None = None,
    ) -> None:
        if freezer and advance:
            freezer.tick(advance)
        self.client.async_get_emergencies_by_state = AsyncMock(return_value=response)
        await self.hass.data[DOMAIN][self.entry.entry_id].async_refresh()
        await self.hass.async_block_till_done()


async def _start(
    hass: HomeAssistant, entry: MockConfigEntry, client: Any, first: dict[str, Any]
) -> _Feed:
    entry.add_to_hass(hass)
    client.async_get_emergencies_by_state = AsyncMock(return_value=first)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return _Feed(hass, entry, client)


async def _setup_tiered(
    hass: HomeAssistant, entry: MockConfigEntry, mode: str | None
) -> list[ServiceCall]:
    calls = async_mock_service(hass, "test", "notify")
    config = _automation_from_blueprint(
        "abc_emergency_tiered_notifications.yaml",
        {
            "advice_sensor": _entity(hass, entry, "binary_sensor", "advice"),
            "watch_and_act_sensor": _entity(hass, entry, "binary_sensor", "watch_and_act"),
            "emergency_warning_sensor": _entity(hass, entry, "binary_sensor", "emergency_warning"),
            "nearest_incident_sensor": _entity(hass, entry, "sensor", "nearest_incident"),
            "notify_device": "test-device",
        },
        mode,
    )
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    return calls


async def _setup_family(
    hass: HomeAssistant, entry: MockConfigEntry, mode: str | None, *, official_only: bool
) -> list[ServiceCall]:
    calls = async_mock_service(hass, "test", "notify")
    config = _automation_from_blueprint(
        "abc_emergency_family_safety.yaml",
        {
            "family_member_alert_sensor": _entity(hass, entry, "binary_sensor", "active_alert"),
            "family_member_nearest_sensor": _entity(hass, entry, "sensor", "nearest_incident"),
            "family_member_name": "Dad",
            "notify_device": "test-device",
            "only_warn_for_warnings": official_only,
            "warning_sensor": _entity(hass, entry, "binary_sensor", "advice"),
        },
        mode,
    )
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    return calls


def _messages(calls: list[ServiceCall]) -> list[tuple[str, str]]:
    return [(c.data["title"], " ".join(c.data["message"].split())) for c in calls]


def _actions(call: ServiceCall) -> list[dict[str, str]]:
    return list(call.data.get("actions") or [])


# ------------------------------- tiered ------------------------------------


@pytest.mark.parametrize("mode", MODES)
async def test_tiered_red_names_emergency_not_nearest_minor(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """Issue acceptance: minor fire then red flood -> red names the flood and its distance."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response(MINOR_FIRE))
        calls = await _setup_tiered(hass, zone_entry, mode)
        await feed.poll(_response(MINOR_FIRE, EXTREME_FLOOD))

    assert len(calls) == 1, _messages(calls)
    title, message = _messages(calls)[0]
    assert title == "EMERGENCY WARNING"
    assert "Emergency Warning" in message
    assert "Flash flooding Chatswood" in message
    assert _km(FLOOD_LAT) in message
    assert "Minor grass fire" not in message


async def test_tiered_notification_opens_exact_warning_for_two_different_incidents(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Each alert's action opens that incident's own validated ABC warning page.

    Issue #140 acceptance: generate two alerts and verify each opens its own
    ABC detail page, built from the feed's ``to`` path, not a shared or
    synthesized URL.
    """
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_tiered(hass, zone_entry, None)
        await feed.poll(_response(WATCH_FIRE))
        await feed.poll(_response(WATCH_FIRE, EXTREME_FLOOD))

    assert len(calls) == 2, calls
    watch_actions = _actions(calls[0])
    red_actions = _actions(calls[1])
    assert watch_actions == [
        {
            "action": "URI",
            "title": "Open ABC warning",
            "uri": "https://www.abc.net.au/emergency/warning/AUREMER-WATCH",
        }
    ]
    assert red_actions == [
        {
            "action": "URI",
            "title": "Open ABC warning",
            "uri": "https://www.abc.net.au/emergency/warning/AUREMER-FLOOD",
        }
    ]
    assert watch_actions[0]["uri"] != red_actions[0]["uri"]


async def test_tiered_notification_omits_action_for_missing_or_unsafe_link(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """A missing or unsafe warning link omits the action; it never suppresses the alert."""
    no_link = dict(WATCH_FIRE)
    no_link["to"] = "/undefined"
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_tiered(hass, zone_entry, None)
        await feed.poll(_response(no_link))

    assert len(calls) == 1, calls
    assert _actions(calls[0]) == []
    assert "Watch and Act Lane Cove" in calls[0].data["message"]


@pytest.mark.parametrize("mode", MODES)
async def test_tiered_containing_red_outside_radius_beats_nearer_advice(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """A containing red outside the radius is named, marked containing, with its distance."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_tiered(hass, zone_entry, mode)
        await feed.poll(_response(ADVICE_FLOOD, CONTAINING_RED))

    messages = _messages(calls)
    assert len(messages) == 2, messages
    title, message = messages[0]
    assert title == "EMERGENCY WARNING"
    assert "Blue Mountains fire" in message
    assert "includes your location" in message
    assert _km(RED_LAT) in message
    assert "Neutral Bay" not in message
    assert messages[1][0] == "Emergency Advice"
    assert "Flood Advice Neutral Bay" in messages[1][1]
    assert "includes your location" not in messages[1][1]


@pytest.mark.parametrize("mode", MODES)
async def test_tiered_nearby_winner_not_described_as_containing(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_tiered(hass, zone_entry, mode)
        await feed.poll(_response(WATCH_FIRE))

    assert len(calls) == 1, _messages(calls)
    title, message = _messages(calls)[0]
    assert title == "WATCH AND ACT"
    assert "Watch and Act Lane Cove" in message
    assert "includes your location" not in message
    assert _km(FLOOD_LAT) in message


@pytest.mark.parametrize("mode", MODES)
async def test_tiered_untiered_extreme_sends_no_tier_notification(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_tiered(hass, zone_entry, mode)
        await feed.poll(_response(UNTIERED_EXTREME))

    assert (
        hass.states.get(_entity(hass, zone_entry, "binary_sensor", "emergency_warning")).state
        == "off"
    )  # type: ignore[union-attr]
    assert calls == []


@pytest.mark.parametrize("mode", MODES)
async def test_tiered_escalation_while_active_notifies_higher_tier_once(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """Advice active, then Watch and Act arrives: one new notification at the new tier."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_tiered(hass, zone_entry, mode)
        await feed.poll(_response(ADVICE_FLOOD))
        await feed.poll(_response(ADVICE_FLOOD, WATCH_FIRE))
        await feed.poll(_response(ADVICE_FLOOD, WATCH_FIRE))

    titles = [title for title, _ in _messages(calls)]
    assert titles == ["Emergency Advice", "WATCH AND ACT"], _messages(calls)
    assert "Watch and Act Lane Cove" in _messages(calls)[1][1]


@pytest.mark.parametrize("mode", MODES)
async def test_tiered_blank_headline_uses_id_and_names_tier(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_tiered(hass, zone_entry, mode)
        await feed.poll(_response(MINOR_FIRE, BLANK_RED))

    assert len(calls) == 1, _messages(calls)
    title, message = _messages(calls)[0]
    assert title == "EMERGENCY WARNING"
    assert "Emergency Warning" in message
    assert "AUREMER-BLANK" in message
    assert "Minor grass fire" not in message


# ------------------------------- family ------------------------------------


@pytest.mark.parametrize("mode", MODES)
async def test_family_official_only_notifies_once_for_first_advice(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """Issue acceptance: minor -> minor + Advice notifies once; an unchanged poll does not repeat."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response(MINOR_FIRE))
        calls = await _setup_family(hass, zone_entry, mode, official_only=True)
        await feed.poll(_response(MINOR_FIRE, ADVICE_FLOOD))
        await feed.poll(_response(MINOR_FIRE, ADVICE_FLOOD))

    assert len(calls) == 1, _messages(calls)
    _, message = _messages(calls)[0]
    assert "Advice" in message
    assert "Flood Advice Neutral Bay" in message
    assert "Minor grass fire" not in message


@pytest.mark.parametrize("mode", MODES)
async def test_family_escalation_and_containing_red(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """Escalation while active renders the new containing red, never a lower tier."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response(ADVICE_FLOOD))
        calls = await _setup_family(hass, zone_entry, mode, official_only=False)
        await feed.poll(_response(ADVICE_FLOOD, CONTAINING_RED))

    assert len(calls) == 1, _messages(calls)
    title, message = _messages(calls)[0]
    assert "Emergency Warning" in title
    assert "Blue Mountains fire" in message
    assert "includes Dad's location" in message
    assert _km(RED_LAT) in message
    assert "Neutral Bay" not in message


@pytest.mark.parametrize("mode", MODES)
async def test_family_missing_official_warning_leaves_untiered_hazard(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """Official warning removal can notify remaining hazard once, without tier text."""
    active_without_tier = dict(UNTIERED_EXTREME)
    active_without_tier["alertLevelInfoPrepared"] = {
        "text": "",
        "level": "extreme",
        "style": "extreme",
    }
    active_without_tier["eventAlertType"] = "Warning"
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode, official_only=False)
        await feed.poll(_response(EXTREME_FLOOD, active_without_tier))
        assert len(calls) == 1
        calls.clear()
        await feed.poll(_response(active_without_tier))

    assert len(calls) == 1, _messages(calls)
    title, message = _messages(calls)[0]
    assert title == "Emergency Near Dad"
    assert "Storm hazard Hornsby" in message
    assert "No official warning level" in message
    assert "Emergency Warning" not in message


@pytest.mark.parametrize("mode", MODES)
async def test_family_untiered_hazard_after_tiered_alert_is_not_duplicated(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """A selection downgraded by a remaining warning still renders that hazard."""
    active_without_tier = dict(UNTIERED_EXTREME)
    active_without_tier["eventAlertType"] = "Warning"
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode, official_only=False)
        await feed.poll(_response(ADVICE_FLOOD))
        assert len(calls) == 1
        calls.clear()
        await feed.poll(_response(active_without_tier))
        assert len(calls) == 1
        first_message = calls[0].data["message"]
        calls.clear()
        await feed.poll(_response(active_without_tier))

    assert calls == [], _messages(calls)
    assert "Storm hazard Hornsby" in first_message
    assert "No official warning level" in first_message


@pytest.mark.parametrize("mode", MODES)
async def test_family_state_trigger_ignores_attribute_only_updates(
    hass: HomeAssistant,
    zone_entry: MockConfigEntry,
    mode: str | None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Age and distance attribute changes do not retrigger selected-incident notices."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode, official_only=False)
        await feed.poll(_response(UNTIERED_EXTREME))
        assert len(calls) == 1
        calls.clear()
        await feed.poll(_response(UNTIERED_EXTREME), advance=timedelta(seconds=61), freezer=freezer)

    assert calls == [], _messages(calls)


@pytest.mark.parametrize("mode", MODES)
async def test_family_cleared_selected_incident_does_not_notify_unknown(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """Clearing the selected record is not a new incident notification."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode, official_only=False)
        await feed.poll(_response(UNTIERED_EXTREME))
        assert len(calls) == 1
        calls.clear()
        await feed.poll(_response())
        assert calls == []
        await feed.poll(_response(UNTIERED_EXTREME))

    assert len(calls) == 1, _messages(calls)
    assert "Storm hazard Hornsby" in calls[0].data["message"]


@pytest.mark.parametrize("mode", MODES)
async def test_family_outage_selected_sensor_does_not_notify_unknown(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """A real feed failure makes nearest incident unavailable and sends no alert."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode, official_only=False)
        await feed.poll(_response(UNTIERED_EXTREME))
        assert len(calls) == 1
        calls.clear()
        client_class.return_value.async_get_emergencies_by_state = AsyncMock(
            side_effect=ABCEmergencyConnectionError("feed unavailable")
        )
        await feed.hass.data[DOMAIN][zone_entry.entry_id].async_refresh()
        await hass.async_block_till_done()
        nearest = _entity(hass, zone_entry, "sensor", "nearest_incident")
        state = hass.states.get(nearest)
        assert state is not None and state.state == "unavailable"

    assert calls == [], _messages(calls)


@pytest.mark.parametrize("mode", MODES)
async def test_family_person_gps_loss_nearest_sensor_unavailable_and_no_alert(
    hass: HomeAssistant, person_entry: MockConfigEntry, mode: str | None
) -> None:
    """A real person location loss invalidates stale nearest sensor state."""
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, person_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, person_entry, mode, official_only=False)
        await feed.poll(_response(UNTIERED_EXTREME))
        assert len(calls) == 1
        calls.clear()
        hass.states.async_set("person.dad", "unknown", {})
        await feed.hass.data[DOMAIN][person_entry.entry_id].async_refresh()
        await hass.async_block_till_done()
        nearest = _entity(hass, person_entry, "sensor", "nearest_incident")
        state = hass.states.get(nearest)
        assert state is not None and state.state == "unavailable"

    assert calls == [], _messages(calls)


@pytest.mark.parametrize("mode", MODES)
async def test_family_warning_cleared_to_no_incident_does_not_notify_again(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """A cleared selected warning is not a second alert or an unknown hazard."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode, official_only=False)
        await feed.poll(_response(ADVICE_FLOOD))
        assert len(calls) == 1
        calls.clear()
        await feed.poll(_response())
        assert calls == []
        await feed.poll(_response(ADVICE_FLOOD))

    assert len(calls) == 1, _messages(calls)
    assert "Flood Advice Neutral Bay" in calls[0].data["message"]


@pytest.mark.parametrize("mode", MODES)
async def test_family_warning_recovery_notifies_new_selection(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """A real incident appearing after a clear is eligible for one notification."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode, official_only=False)
        await feed.poll(_response(ADVICE_FLOOD))
        assert len(calls) == 1
        calls.clear()
        await feed.poll(_response())
        assert calls == []
        await feed.poll(_response(UNTIERED_EXTREME))
        assert len(calls) == 1
        message = calls[0].data["message"]
        calls.clear()
        await feed.poll(_response(UNTIERED_EXTREME))

    assert calls == []
    assert "Storm hazard Hornsby" in message


@pytest.mark.parametrize("mode", MODES)
async def test_family_waits_until_selected_record_exists(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """A fast alert-state update cannot render a blank selected incident."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode, official_only=False)
        alert_sensor = _entity(hass, zone_entry, "binary_sensor", "active_alert")
        nearest_sensor = _entity(hass, zone_entry, "sensor", "nearest_incident")
        nearest = hass.states.get(nearest_sensor)
        assert nearest is not None

        # Simulate HA updating the aggregate alert entity before nearest-incident attrs.
        hass.states.async_set(alert_sensor, "on")
        await hass.async_block_till_done()
        assert calls == []

        await feed.poll(_response(UNTIERED_EXTREME))

    assert len(calls) == 1, _messages(calls)
    assert "Storm hazard Hornsby" in _messages(calls)[0][1]


@pytest.mark.parametrize("mode", MODES)
async def test_family_untiered_extreme_is_a_hazard_not_a_warning(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode, official_only=False)
        await feed.poll(_response(UNTIERED_EXTREME))

    assert (
        hass.states.get(_entity(hass, zone_entry, "binary_sensor", "emergency_warning")).state
        == "off"
    )  # type: ignore[union-attr]
    assert len(calls) == 1, _messages(calls)
    title, message = _messages(calls)[0]
    assert "Storm hazard Hornsby" in message
    assert "No official warning level" in message
    for tier in ("Emergency Warning", "Watch and Act", "Advice"):
        assert tier not in title
        assert tier not in message
    for clear in ("all clear", "all-clear", "safe"):
        assert clear not in message.lower()


@pytest.mark.parametrize("mode", MODES)
async def test_family_official_only_ignores_untiered_extreme(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode, official_only=True)
        await feed.poll(_response(UNTIERED_EXTREME))

    assert calls == []


@pytest.mark.parametrize("mode", MODES)
async def test_family_person_instance_renders_record(
    hass: HomeAssistant, person_entry: MockConfigEntry, mode: str | None
) -> None:
    """The family blueprint targets person instances; they render the same record."""
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, person_entry, client_class.return_value, _response(MINOR_FIRE))
        calls = await _setup_family(hass, person_entry, mode, official_only=True)
        await feed.poll(_response(MINOR_FIRE, BLANK_RED))

    assert len(calls) == 1, _messages(calls)
    title, message = _messages(calls)[0]
    assert "Emergency Warning" in title
    assert "AUREMER-BLANK" in message
    assert _km(FLOOD_LAT) in message
    assert "includes Dad's location" not in message


# ------------------------------ containment --------------------------------

CONTAINMENT_BLUEPRINT = "abc_emergency_inside_emergency_warning.yaml"


def _with_instructions(record: dict[str, Any], instructions: str) -> dict[str, Any]:
    """Return a copy of an emergencySearch record carrying source instructions."""
    copied = dict(record)
    copied["cardBody"] = {**record["cardBody"], "instructions": instructions}
    return copied


def _warning_url(record: dict[str, Any]) -> str:
    """Match the normalized official warning link exposed by the integration."""
    warning_url = official_warning_url(record["to"])
    assert warning_url is not None
    return warning_url


async def _setup_containment(hass: HomeAssistant, entry: MockConfigEntry) -> list[ServiceCall]:
    calls = async_mock_service(hass, "test", "notify")
    config = _automation_from_blueprint(
        CONTAINMENT_BLUEPRINT,
        {
            "inside_emergency_warning_sensor": _entity(
                hass, entry, "binary_sensor", "inside_emergency_warning"
            ),
            "notify_device": "test-device",
        },
        None,
    )
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    return calls


async def _containment_message(
    hass: HomeAssistant, entry: MockConfigEntry, red: dict[str, Any]
) -> tuple[list[tuple[str, str]], list[ServiceCall]]:
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, entry, client_class.return_value, _response())
        calls = await _setup_containment(hass, entry)
        await feed.poll(_response(red))
    return _messages(calls), calls


def _assert_critical_notification(calls: list[ServiceCall], warning: dict[str, Any]) -> None:
    """Assert the recorded mobile payload links to the source warning with critical settings."""
    assert len(calls) == 1
    data = calls[0].data
    assert data["actions"] == [
        {
            "action": "URI",
            "title": "Open official ABC warning",
            "uri": _warning_url(warning),
        }
    ]
    assert data["priority"] == "critical"
    assert data["ttl"] == 0
    assert data["channel"] == "alarm_stream"
    assert data["push"]["sound"]["critical"] == 1
    assert data["push"]["sound"]["volume"] == 1.0


async def test_containment_evacuate_source_is_relayed_verbatim(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Official evacuation wording from the source is relayed, not invented."""
    red = _with_instructions(CONTAINING_RED, "Evacuate now via the northern route.")
    messages, calls = await _containment_message(hass, zone_entry, red)

    assert len(calls) == 1, messages
    title, message = messages[0]
    assert title == "Emergency Warning"
    assert "Blue Mountains fire" in message
    assert "AUREMER-RED" in message
    assert "Evacuate now via the northern route." in message
    _assert_critical_notification(calls, red)


async def test_containment_shelter_source_is_relayed_without_evacuation(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """A shelter warning relays shelter wording and never says evacuate."""
    red = _with_instructions(CONTAINING_RED, "Shelter indoors. Keep doors and windows closed.")
    messages, calls = await _containment_message(hass, zone_entry, red)

    assert len(calls) == 1, messages
    _, message = messages[0]
    assert "Shelter indoors. Keep doors and windows closed." in message
    assert "evacuate" not in message.lower()
    _assert_critical_notification(calls, red)


async def test_containment_missing_instructions_directs_to_official_warning(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Without source instructions the alert points to the official warning only."""
    messages, calls = await _containment_message(hass, zone_entry, CONTAINING_RED)

    assert len(calls) == 1, messages
    _, message = messages[0]
    assert "Blue Mountains fire" in message
    assert "AUREMER-RED" in message
    assert "Check the official ABC Emergency warning for protective actions." in message
    assert "evacuate" not in message.lower()
    assert "shelter" not in message.lower()
    _assert_critical_notification(calls, CONTAINING_RED)


async def test_slow_sensor_platform_still_publishes_before_binary_sensors(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Platform setup timing must not decide which entity is written first."""
    original_setup = sensor.async_setup_entry

    async def slow_setup(
        hass: HomeAssistant, entry: MockConfigEntry, add_entities: AddEntitiesCallback
    ) -> None:
        await asyncio.sleep(0.05)
        await original_setup(hass, entry, add_entities)

    with (
        patch.object(sensor, "async_setup_entry", slow_setup),
        patch("custom_components.abcemergency.ABCEmergencyClient") as client_class,
    ):
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        nearest = _entity(hass, zone_entry, "sensor", "nearest_incident")
        alert = _entity(hass, zone_entry, "binary_sensor", "active_alert")
        seen: list[object] = []

        @callback
        def capture(event: Event[EventStateChangedData]) -> None:
            """Read the sensor at the moment the alert turns on."""
            new_state = event.data["new_state"]
            if event.data["entity_id"] == alert and new_state and new_state.state == "on":
                state = hass.states.get(nearest)
                assert state is not None
                seen.append(state.attributes.get("notification_incident"))

        hass.bus.async_listen("state_changed", capture)
        await feed.poll(_response(UNTIERED_EXTREME))

    assert len(seen) == 1
    assert isinstance(seen[0], dict)
    assert seen[0]["headline"] == "Storm hazard Hornsby"


async def test_trace_control_keeps_the_same_person_alert(
    hass: HomeAssistant,
    person_entry: MockConfigEntry,
) -> None:
    """Compare the guide's zero setting with an explicit trace opt-in."""
    guide = Path(__file__).parents[1] / "docs/recorder-history.md"
    text = guide.read_text(encoding="utf-8")
    assert "## Automation traces" in text
    section = text.split("## Automation traces", 1)[1].split("\n## ", 1)[0]
    fragment = yaml.safe_load(section.split("```yaml", 1)[1].split("```", 1)[0])
    assert fragment == {"trace": {"stored_traces": 0}}
    entry = person_entry
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    calls = async_mock_service(hass, "test", "notify")
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        feed = await _start(hass, entry, client.return_value, _response())
        config = _automation_from_blueprint(
            "abc_emergency_tiered_notifications.yaml",
            {
                "advice_sensor": _entity(hass, entry, "binary_sensor", "advice"),
                "watch_and_act_sensor": _entity(hass, entry, "binary_sensor", "watch_and_act"),
                "emergency_warning_sensor": _entity(
                    hass, entry, "binary_sensor", "emergency_warning"
                ),
                "nearest_incident_sensor": _entity(hass, entry, "sensor", "nearest_incident"),
                "notify_device": "test-device",
            },
            None,
        )
        ordinary = {**config, "id": "ordinary", "alias": "Ordinary", "trace": {"stored_traces": 1}}
        private = {**config, "id": "private", "alias": "Private", **fragment}
        assert await async_setup_component(hass, "automation", {"automation": [ordinary, private]})
        await hass.async_block_till_done()
        await feed.poll(_response(EXTREME_FLOOD))
    assert len(calls) == 2
    assert {call.context.id for call in calls} == {
        state.context.id
        for state in hass.states.async_all("automation")
        if state.entity_id in {"automation.ordinary", "automation.private"}
    }
    assert calls[0].context.id != calls[1].context.id
    assert calls[0].data == calls[1].data
    assert "Chatswood" in calls[0].data["message"]
    assert not await async_list_traces(hass, "automation", "automation.private")
    traces = await async_list_traces(hass, "automation", "automation.ordinary")
    assert traces
    record = await async_get_trace(hass, "automation.ordinary", traces[0]["run_id"])
    steps = json.loads(json.dumps(record["trace"], cls=ExtendedJSONEncoder))
    state = steps["trigger/0"][0]["changed_variables"]["trigger"]["to_state"]
    assert state["attributes"]["notification_incident"]["distance_km"] > 0


async def test_family_trace_default_and_override(
    hass: HomeAssistant, person_entry: MockConfigEntry
) -> None:
    """Only an explicit opt-in retains the same Person alert's distance."""
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    calls = async_mock_service(hass, "test", "notify")
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        feed = await _start(hass, person_entry, client.return_value, _response())
        name = "abc_emergency_family_safety.yaml"
        path = f"synthetic/{name}"
        destination = Path(hass.config.path("blueprints", "automation", path))
        destination.parent.mkdir(parents=True, exist_ok=True)
        blueprint = yaml_util.load_yaml_dict(BLUEPRINTS / name)
        blueprint["action"] = _capture_device_notify(blueprint["action"])
        destination.write_text(yaml_util.dump(blueprint), encoding="utf-8")
        reference = {
            "path": path,
            "input": {
                "family_member_alert_sensor": _entity(
                    hass, person_entry, "binary_sensor", "active_alert"
                ),
                "family_member_nearest_sensor": _entity(
                    hass, person_entry, "sensor", "nearest_incident"
                ),
                "family_member_name": "Dad",
                "notify_device": "test-device",
                "only_warn_for_warnings": True,
                "warning_sensor": _entity(hass, person_entry, "binary_sensor", "advice"),
            },
        }
        private = {"id": "private", "alias": "Private", "use_blueprint": reference}
        debug = {
            "id": "debug",
            "alias": "Debug",
            "use_blueprint": reference,
            "trace": {"stored_traces": 1},
        }
        assert await async_setup_component(hass, "automation", {"automation": [private, debug]})
        await hass.async_block_till_done()
        await feed.poll(_response(EXTREME_FLOOD))
        await feed.poll(_response(EXTREME_FLOOD))

    assert len(calls) == 2
    assert {call.context.id for call in calls} == {
        state.context.id for state in hass.states.async_all("automation")
    }
    assert calls[0].context.id != calls[1].context.id
    assert calls[0].data == calls[1].data
    title, message = _messages(calls)[0]
    assert "Emergency Warning" in title
    assert "Chatswood" in message and _km(FLOOD_LAT) in message
    (trace,) = await async_list_traces(hass, "automation", "automation.debug")
    record = await async_get_trace(hass, "automation.debug", trace["run_id"])
    steps = json.loads(json.dumps(record["trace"], cls=ExtendedJSONEncoder))
    state = steps["trigger/0"][0]["changed_variables"]["trigger"]["to_state"]
    assert state["attributes"]["notification_incident"]["distance_km"] > 0
    assert not await async_list_traces(hass, "automation", "automation.private")


async def test_family_inside_trace_default_and_override(
    hass: HomeAssistant, person_entry: MockConfigEntry
) -> None:
    """Both copies notify on containment; only the override retains incident data."""
    incident_id = "AUREMER-276"
    headline = "Synthetic flood containment warning"
    incident = _emergency(
        incident_id, headline, "Flood", "moderate", "Advice", HOME_LAT, polygon_half_size=0.01
    )
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    calls = async_mock_service(hass, "test", "notify")
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        feed = await _start(hass, person_entry, client.return_value, _response())
        entity_id = _entity(hass, person_entry, "binary_sensor", "inside_polygon")
        initial = hass.states.get(entity_id)
        assert initial is not None and initial.state == "off"

        name = "abc_emergency_family_inside_zone.yaml"
        path = f"synthetic/{name}"
        destination = Path(hass.config.path("blueprints", "automation", path))
        destination.parent.mkdir(parents=True, exist_ok=True)
        blueprint = yaml_util.load_yaml_dict(BLUEPRINTS / name)
        blueprint["action"] = _capture_device_notify(blueprint["action"])
        destination.write_text(yaml_util.dump(blueprint), encoding="utf-8")
        reference = {
            "path": path,
            "input": {"family_member_sensor": entity_id, "notify_device": "test-device"},
        }
        private = {"id": "private", "alias": "Private", "use_blueprint": reference}
        debug = {
            "id": "debug",
            "alias": "Debug",
            "use_blueprint": reference,
            "trace": {"stored_traces": 1},
        }
        assert await async_setup_component(hass, "automation", {"automation": [private, debug]})
        await hass.async_block_till_done()
        assert not calls
        await feed.poll(_response(incident))

    current = hass.states.get(entity_id)
    assert current is not None and current.state == "on"
    assert len(calls) == 2
    assert {call.context.id for call in calls} == {
        state.context.id for state in hass.states.async_all("automation")
    }
    assert calls[0].context.id != calls[1].context.id
    assert calls[0].data == calls[1].data
    title, message = _messages(calls)[0]
    member = "Dad Inside Emergency Zone"
    assert title.strip() == f"Family Member in Emergency Zone: {member}"
    assert message == f"{member} has entered an emergency zone. {headline} (Advice)"
    assert calls[0].data["priority"] == "normal"

    (trace,) = await async_list_traces(hass, "automation", "automation.debug")
    record = await async_get_trace(hass, "automation.debug", trace["run_id"])
    steps = json.loads(json.dumps(record["trace"], cls=ExtendedJSONEncoder))
    trigger = steps["trigger/0"][0]["changed_variables"]["trigger"]
    assert trigger["from_state"]["state"] == "off"
    assert trigger["to_state"]["state"] == "on"
    (retained,) = trigger["to_state"]["attributes"]["incidents"]
    assert retained["id"] == incident_id
    assert retained["headline"] == headline
    assert not await async_list_traces(hass, "automation", "automation.private")


@pytest.mark.parametrize(
    ("before", "after", "index", "branch", "title", "message", "data"),
    [
        (31, 29, 0, "far", "Emergency Approaching", "Test fire is now 29km away", {}),
        (
            16,
            14,
            1,
            "medium",
            "EMERGENCY CLOSE BY",
            "Test fire is now only 14km away!",
            {"priority": "high"},
        ),
        (
            6,
            4,
            2,
            "close",
            "IMMEDIATE DANGER",
            "Test fire is only 4km away! Consider evacuating!",
            {"priority": "critical", "channel": "alarm_stream"},
        ),
    ],
)
async def test_distance_trace_default_and_override(
    hass: HomeAssistant,
    person_entry: MockConfigEntry,
    before: int,
    after: int,
    index: int,
    branch: str,
    title: str,
    message: str,
    data: dict[str, str],
) -> None:
    """Only the trace opt-in retains both Person distances across a threshold."""
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        await _start(hass, person_entry, client.return_value, _response())
        nearest = _entity(hass, person_entry, "sensor", "nearest_incident")
        hass.states.async_set(nearest, str(before), {"headline": "Test fire", "direction": "NE"})
        name = "abc_emergency_distance_escalation.yaml"
        path = f"synthetic/{name}"
        destination = Path(hass.config.path("blueprints", "automation", path))
        destination.parent.mkdir(parents=True, exist_ok=True)
        blueprint = yaml_util.load_yaml_dict(BLUEPRINTS / name)
        blueprint["action"] = _capture_device_notify(blueprint["action"])
        destination.write_text(yaml_util.dump(blueprint), encoding="utf-8")
        reference = {
            "path": path,
            "input": {"nearest_incident_sensor": nearest, "notify_device": "test-device"},
        }
        private = {"id": "private", "alias": "Private", "use_blueprint": reference}
        debug = {
            "id": "debug",
            "alias": "Debug",
            "use_blueprint": reference,
            "trace": {"stored_traces": 1},
        }
        calls = async_mock_service(hass, "test", "notify")
        assert await async_setup_component(hass, "automation", {"automation": [private, debug]})
        await hass.async_block_till_done()
        assert not calls
        hass.states.async_set(nearest, str(after), {"headline": "Test fire", "direction": "E"})
        await hass.async_block_till_done()

    assert len(calls) == 2
    assert {call.context.id for call in calls} == {
        state.context.id for state in hass.states.async_all("automation")
    }
    assert calls[0].context.id != calls[1].context.id
    expected = {"title": title, "message": message, **data}
    assert calls[0].data == calls[1].data == expected
    (trace,) = await async_list_traces(hass, "automation", "automation.debug")
    record = await async_get_trace(hass, "automation.debug", trace["run_id"])
    steps = json.loads(json.dumps(record["trace"], cls=ExtendedJSONEncoder))
    trigger = steps[f"trigger/{index}"][0]["changed_variables"]["trigger"]
    assert trigger["id"] == branch
    for key, distance, direction in (("from_state", before, "NE"), ("to_state", after, "E")):
        assert trigger[key]["entity_id"] == nearest
        assert trigger[key]["state"] == str(distance)
        assert trigger[key]["attributes"]["direction"] == direction
    assert not await async_list_traces(hass, "automation", "automation.private")
