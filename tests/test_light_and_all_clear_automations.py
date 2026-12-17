"""Run the shipped light blueprint and documented all-clear in Home Assistant (#295)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from shutil import copyfile
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.light import DATA_COMPONENT, ColorMode, LightEntity
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.config_validation import SCRIPT_SCHEMA
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

from .test_docs_automations_scripts_unavailable_alert import _automation, _script, _yaml_blocks
from .test_notification_incident import _RADII, _emergency, _response

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from homeassistant.core import HomeAssistant, ServiceCall

    from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator

_ROOT = Path(__file__).resolve().parents[1]
_PERSON = "person.synthetic_location"
_LIGHT = "light.synthetic_warning"
_FIX = {"latitude": -37.1036, "longitude": 144.1163}


def _response_at_fix(level: str = "extreme", text: str = "Emergency") -> dict[str, object]:
    record = _emergency("AUREMER-synthetic", "Synthetic warning", "Bushfire", level, text, -37.1036)
    record["geometry"] = {"type": "Point", "coordinates": [_FIX["longitude"], _FIX["latitude"]]}
    return _response(record)


@dataclass
class _Scenario:
    hass: HomeAssistant
    coordinator: ABCEmergencyCoordinator
    client: MagicMock
    entry_id: str
    light_calls: list[ServiceCall]
    notices: list[ServiceCall]
    light_on: bool = False
    light_changed: asyncio.Event = field(default_factory=asyncio.Event)

    def entity(self, platform: str, key: str) -> str:
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id(platform, DOMAIN, f"{self.entry_id}_{key}")
        assert entity_id is not None
        return entity_id

    def state(self, platform: str, key: str) -> str:
        state = self.hass.states.get(self.entity(platform, key))
        assert state is not None
        return state.state

    async def load_automations(self, *, flash: bool = False, count: int = 1) -> None:
        blueprint = "synthetic/abc_emergency_light_alert.yaml"
        destination = Path(self.hass.config.path("blueprints", "automation", blueprint))
        destination.parent.mkdir(parents=True, exist_ok=True)
        copyfile(_ROOT / "blueprints/automation/abc_emergency_light_alert.yaml", destination)
        # Substitute only the documented instance ID; leave its trigger, actions and mode intact.
        clear = _automation("abc_emergency_all_clear")
        triggers = clear["trigger"]
        assert isinstance(triggers, list) and len(triggers) == 1
        assert triggers[0]["entity_id"] == "binary_sensor.abc_emergency_home_active_alert"
        triggers[0]["entity_id"] = self.entity("binary_sensor", "active_alert")
        light = {
            "id": "synthetic_light_alert",
            "alias": "Synthetic warning light",
            "use_blueprint": {
                "path": blueprint,
                "input": {
                    "highest_alert_sensor": self.entity("sensor", "highest_alert_level"),
                    "emergency_warning_sensor": self.entity("binary_sensor", "emergency_warning"),
                    "alert_light": _LIGHT,
                    "flash_on_emergency": flash,
                    "flash_count": count,
                },
            },
        }
        assert await async_setup_component(self.hass, "automation", {"automation": [light, clear]})
        await self.hass.async_block_till_done()
        assert self.hass.states.get("automation.synthetic_warning_light").state == "on"
        assert self.hass.states.get("automation.abc_emergency_all_clear").state == "on"

    async def poll(self, response: dict[str, object], *, drain: bool = True) -> None:
        self.client.async_get_emergencies_by_state.return_value = response
        await self.coordinator.async_refresh()
        if drain:
            await self.hass.async_block_till_done()

    async def wait_for_light_calls(self, count: int) -> None:
        # Do not drain HA's pending tasks while the real flash script is delayed.
        async with asyncio.timeout(5):
            while len(self.light_calls) < count:
                self.light_changed.clear()
                await self.light_changed.wait()

    async def show_warning(self) -> None:
        await self.poll(_response_at_fix())
        assert self.state("sensor", "highest_alert_level") == "extreme"
        assert self.state("binary_sensor", "active_alert") == "on"
        assert len(self.light_calls) == 1
        assert self.light_calls[0].service == "turn_on"
        assert self.light_calls[0].data["entity_id"] == [_LIGHT]
        assert self.light_calls[0].data["color_name"] == "red"
        assert self.light_on
        assert not self.notices
        self.light_calls.clear()

    def assert_no_clear(self) -> None:
        clears = [call.data for call in self.light_calls if call.service == "turn_off"]
        notifications = [call.data for call in self.notices]
        assert (clears, notifications) == ([], [])
        assert self.light_on
        assert self.state("sensor", "highest_alert_level") != "none"
        assert self.state("binary_sensor", "active_alert") != "off"


@pytest.fixture
async def scenario(
    hass: HomeAssistant, enable_custom_integrations: None
) -> AsyncIterator[_Scenario]:
    """Only the feed and the downstream light/notification services are synthetic."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: _PERSON,
            CONF_PERSON_NAME: "Synthetic location",
            **_RADII,
        },
        unique_id="synthetic_light_person",
        version=3,
    )
    entry.add_to_hass(hass)
    hass.states.async_set(_PERSON, "home", _FIX)
    with patch("custom_components.abcemergency.ABCEmergencyClient", autospec=True) as client_class:
        client = client_class.return_value
        client.async_get_emergencies_by_state.return_value = _response()
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        run = _Scenario(hass, hass.data[DOMAIN][entry.entry_id], client, entry.entry_id, [], [])

        @callback
        def capture_light(call: ServiceCall) -> None:
            assert call.data["entity_id"] == [_LIGHT]
            run.light_on = call.service == "turn_on"
            run.light_calls.append(call)
            run.light_changed.set()

        @callback
        def capture_notify(call: ServiceCall) -> None:
            run.notices.append(call)

        hass.services.async_register("light", "turn_on", capture_light)
        hass.services.async_register("light", "turn_off", capture_light)
        hass.services.async_register("notify", "mobile_app_your_phone", capture_notify)
        yield run


@pytest.mark.parametrize("change", ["unknown", "unavailable", "move", "aba"])
async def test_source_change_during_fetch_does_not_clear(scenario: _Scenario, change: str) -> None:
    """A consumed but invalidated empty feed must not send a physical clear command."""
    await scenario.load_automations()
    await scenario.show_warning()
    started = asyncio.Event()
    release = asyncio.Event()

    async def blocked_fetch(_state: str) -> dict[str, object]:
        started.set()
        await release.wait()
        return _response()

    scenario.client.async_get_emergencies_by_state.side_effect = blocked_fetch
    poll = scenario.hass.async_create_task(scenario.coordinator.async_refresh())
    async with asyncio.timeout(5):
        await started.wait()
    if change == "move":
        scenario.hass.states.async_set(_PERSON, "home", {**_FIX, "latitude": -37.10361})
    else:
        scenario.hass.states.async_set(_PERSON, "unknown" if change == "aba" else change, _FIX)
        if change == "aba":
            scenario.hass.states.async_set(_PERSON, "home", _FIX)
    release.set()
    await poll
    await scenario.hass.async_block_till_done()

    scenario.assert_no_clear()
    assert scenario.coordinator.data.feed_incomplete
    assert not scenario.coordinator.data.location_available
    scenario.client.async_get_emergencies_by_state.side_effect = None
    scenario.hass.states.async_set(_PERSON, "home", _FIX)
    await scenario.poll(_response_at_fix())
    assert scenario.state("binary_sensor", "active_alert") == "on"
    assert scenario.state("sensor", "highest_alert_level") == "extreme"
    scenario.assert_no_clear()


async def test_partial_then_confirmed_empty_feed(scenario: _Scenario) -> None:
    """An absent state feed is not a clear; a complete empty poll takes the clear path."""
    await scenario.load_automations()
    await scenario.show_warning()
    requested: set[str] = set()

    async def partial(state: str) -> dict[str, object]:
        requested.add(state)
        if state == "vic":
            raise ABCEmergencyConnectionError("Synthetic missing state")
        return _response()

    scenario.client.async_get_emergencies_by_state.side_effect = partial
    await scenario.poll(_response())
    assert "vic" in requested and len(requested) >= 2
    assert scenario.coordinator.data.feed_incomplete
    scenario.assert_no_clear()
    assert scenario.state("binary_sensor", "active_alert") == "on"
    scenario.client.async_get_emergencies_by_state.side_effect = None

    await scenario.poll(_response())
    assert scenario.coordinator.data.feed_complete
    assert scenario.state("sensor", "highest_alert_level") == "none"
    assert scenario.state("binary_sensor", "active_alert") == "off"
    assert not scenario.light_on
    assert [call.service for call in scenario.light_calls] == ["turn_off"]
    assert len(scenario.notices) == 1
    assert scenario.notices[0].data["title"] == "All Clear"

    await scenario.poll(_response())
    assert [call.service for call in scenario.light_calls] == ["turn_off"]
    assert len(scenario.notices) == 1


@pytest.mark.parametrize("positive_first", [True, False])
async def test_duplicate_warning_records_do_not_clear(
    scenario: _Scenario, positive_first: bool
) -> None:
    """Conflicting duplicate rows cannot turn an existing warning into a clear."""
    await scenario.load_automations()
    await scenario.show_warning()
    warning = _response_at_fix()["emergencies"]
    assert isinstance(warning, list)
    far = _emergency("AUREMER-synthetic", "Conflicting location", "Bushfire", "minor", "", 0)
    rows = [warning[0], far] if positive_first else [far, warning[0]]
    await scenario.poll(_response(*rows))

    assert scenario.coordinator.data.ambiguous_ids
    scenario.assert_no_clear()


@pytest.mark.parametrize("interruption", ["none", "gps_loss", "cancel"])
async def test_emergency_pulse_stays_lit(scenario: _Scenario, interruption: str) -> None:
    """A cancellation in the second phase may leave the light dimmer, not off."""
    await scenario.poll(_response_at_fix())
    await scenario.load_automations(flash=True, count=2)
    # Exercise the flash trigger in isolation: the level-change trigger can also
    # send a bright-red command while a warning first arrives.
    emergency = scenario.entity("binary_sensor", "emergency_warning")
    scenario.hass.states.async_set(emergency, "off")
    scenario.hass.states.async_set(emergency, "on")
    await scenario.wait_for_light_calls(1)
    assert scenario.state("sensor", "highest_alert_level") == "extreme"
    assert scenario.state("binary_sensor", "emergency_warning") == "on"
    assert scenario.light_on
    assert not scenario.notices

    await scenario.wait_for_light_calls(2)
    if interruption == "cancel":
        await scenario.hass.services.async_call(
            "automation",
            "turn_off",
            {"entity_id": "automation.synthetic_warning_light"},
            blocking=True,
        )
        await scenario.hass.async_block_till_done()
        assert scenario.state("binary_sensor", "emergency_warning") == "on"
        assert scenario.light_on, "Cancelling the second phase left an active warning light off"
        assert len(scenario.light_calls) == 2
        scenario.assert_no_clear()
        return

    assert scenario.light_on
    if interruption == "gps_loss":
        scenario.hass.states.async_set(_PERSON, "unknown", _FIX)
        await scenario.poll(_response(), drain=False)
        assert scenario.light_on
        assert scenario.coordinator.data.feed_incomplete
        assert not scenario.notices

    await scenario.wait_for_light_calls(5)
    await scenario.hass.async_block_till_done()
    scenario.assert_no_clear()
    assert [call.service for call in scenario.light_calls] == ["turn_on"] * 5
    assert [call.data["color_name"] for call in scenario.light_calls] == ["red"] * 5
    assert [call.data["brightness"] for call in scenario.light_calls] == [255, 128, 255, 128, 128]


async def test_warning_feed_still_illuminates_light_with_pulsing_enabled(
    scenario: _Scenario,
) -> None:
    """Drive both warning triggers with a real positive coordinator update."""
    await scenario.load_automations(flash=True)
    await scenario.poll(_response_at_fix())
    assert scenario.state("binary_sensor", "emergency_warning") == "on"
    scenario.assert_no_clear()
    assert scenario.light_calls
    assert all(call.data["color_name"] == "red" for call in scenario.light_calls)
    scenario.light_calls.clear()

    await scenario.poll(_response())
    assert scenario.state("sensor", "highest_alert_level") == "none"
    assert [call.service for call in scenario.light_calls] == ["turn_off"]
    assert not scenario.light_on


class _SyntheticLight(LightEntity):
    """Record commands after Home Assistant filters unsupported light parameters."""

    _attr_is_on = False
    _attr_should_poll = False
    entity_id = _LIGHT

    def __init__(self, mode: ColorMode) -> None:
        self._attr_supported_color_modes = {mode}
        self._attr_color_mode = mode
        self.parameters: list[dict[str, object]] = []

    async def async_turn_on(self, **kwargs: object) -> None:
        self.parameters.append(kwargs)
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **_kwargs: object) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()


@pytest.mark.parametrize("mode", [ColorMode.ONOFF, ColorMode.BRIGHTNESS, ColorMode.RGB])
async def test_emergency_blueprint_respects_light_capabilities(
    scenario: _Scenario, mode: ColorMode
) -> None:
    """Core sends only supported parameters; basic lights still turn and stay on."""
    hass = scenario.hass
    assert await async_setup_component(hass, "light", {})
    light = _SyntheticLight(mode)
    await hass.data[DATA_COMPONENT].async_add_entities([light])
    await scenario.poll(_response_at_fix())
    await scenario.load_automations(flash=True)
    emergency = scenario.entity("binary_sensor", "emergency_warning")
    hass.states.async_set(emergency, "off")
    hass.states.async_set(emergency, "on")
    await hass.async_block_till_done()
    assert light.is_on
    assert len(light.parameters) == 3
    if mode == ColorMode.ONOFF:
        assert light.parameters == [{}, {}, {}]
    else:
        assert [entry["brightness"] for entry in light.parameters] == [255, 128, 128]
        if mode == ColorMode.RGB:
            assert [entry["rgb_color"] for entry in light.parameters] == [(255, 0, 0)] * 3
        else:
            assert all(set(entry) == {"brightness"} for entry in light.parameters)


@pytest.mark.parametrize("example", ["lights", "containment", "emergency_mode"])
async def test_documented_pulse_actions_never_turn_off(hass: HomeAssistant, example: str) -> None:
    """Run the exact documented lighting actions without the non-light services."""
    if example == "lights":
        actions = _automation("abc_emergency_lights_flash")["action"]
        count, steady, target = 5, 128, "light.living_room"
    elif example == "containment":
        for block in _yaml_blocks("containment-safety.md"):
            if isinstance(block, dict) and "automation" in block:
                for item in block["automation"]:
                    if item.get("id") == "abc_emergency_containment_lights":
                        actions = item["action"]
                        break
                else:
                    continue
                break
        else:
            pytest.fail("Documented containment light automation not found")
        hass.states.async_set("binary_sensor.abc_emergency_home_inside_emergency_warning", "on")
        count, steady, target = 10, 200, "light.living_room"
    else:
        sequence = _script("Emergency Mode On", "emergency_mode_on")["sequence"]
        assert isinstance(sequence, list)
        actions = sequence[1:3]  # Only the porch repeat and steady red action.
        count, steady, target = 3, 255, "light.front_porch"
    assert isinstance(actions, list)
    calls: list[ServiceCall] = []

    @callback
    def capture(call: ServiceCall) -> None:
        calls.append(call)

    hass.services.async_register("light", "turn_on", capture)
    hass.services.async_register("light", "turn_off", capture)
    validated = await async_validate_actions_config(hass, SCRIPT_SCHEMA(actions))
    runner = Script(hass, validated, "Synthetic pulse example", "script")
    async with asyncio.timeout(15):
        await runner.async_run()
    assert [call.service for call in calls] == ["turn_on"] * (2 * count + 1)
    assert all(target in call.data["entity_id"] for call in calls)
    assert [call.data["color_name"] for call in calls] == ["red"] * len(calls)
    assert [call.data["brightness"] for call in calls] == [255, 128] * count + [steady]
