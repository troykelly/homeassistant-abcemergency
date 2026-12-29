"""Run the shipped light blueprint and documented all-clear in Home Assistant (#295)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from shutil import copyfile
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
import yaml
from homeassistant.components.light import DATA_COMPONENT, ColorMode, LightEntity
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.config_validation import SCRIPT_SCHEMA
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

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

from .test_docs_automations_scripts_unavailable_alert import _automation, _yaml_blocks
from .test_history_store_real import _record_new_incidents, _stored_ids
from .test_notification_incident import _RADII, _emergency, _response

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from homeassistant.core import HomeAssistant, ServiceCall

    from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator

_ROOT = Path(__file__).resolve().parents[1]
_PERSON = "person.synthetic_location"
_LIGHT = "light.synthetic_warning"
_FIX = {"latitude": -37.1036, "longitude": 144.1163}


@pytest.fixture
def hass_storage() -> dict[str, object]:
    """Use the real Home Assistant Store in the scenario's temporary directory."""
    return {}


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

    async def load_level_example(self, tracked: str = _PERSON) -> None:
        """Bind the light and the two registered sensors in the copied example."""
        registry = er.async_get(self.hass)
        for platform, key in (
            ("sensor", "highest_alert_level"),
            ("binary_sensor", "emergency_warning"),
        ):
            registry.async_update_entity(
                self.entity(platform, key), new_entity_id=f"{platform}.abc_emergency_home_{key}"
            )
        await self.hass.async_block_till_done()
        automation = _automation("abc_emergency_lights_color")
        for branch in automation["action"][0]["choose"]:
            for step in branch["sequence"]:
                if "target" in step:
                    assert step["target"]["entity_id"] == "light.status_lamp"
                    step["target"]["entity_id"] = _LIGHT
                if "value_template" in step:
                    step["value_template"] = step["value_template"].replace(
                        "REPLACE_LOCATION_SOURCE", tracked
                    )
        assert await async_setup_component(self.hass, "automation", {"automation": [automation]})
        await self.hass.async_block_till_done()

    async def load_automations(
        self, *, flash: bool = False, count: int = 1, tracked: str = _PERSON
    ) -> None:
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
        guard = next(step for step in clear["action"] if step.get("condition") == "template")
        guard["value_template"] = guard["value_template"].replace(
            "REPLACE_LOCATION_SOURCE", tracked
        )
        for platform, suffix, key in (
            ("sensor", "highest_alert_level", "highest_alert_level"),
            ("binary_sensor", "emergency_warning", "emergency_warning"),
            ("binary_sensor", "inside_emergency_zone", "inside_polygon"),
        ):
            original = f"{platform}.abc_emergency_home_{suffix}"
            assert guard["value_template"].count(original) == 1
            guard["value_template"] = guard["value_template"].replace(
                original, self.entity(platform, key)
            )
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
    hass: HomeAssistant,
    enable_custom_integrations: None,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> AsyncIterator[_Scenario]:
    """Only the feed and the downstream light/notification services are synthetic."""
    hass.config.config_dir = str(tmp_path)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE, CONF_ZONE_NAME: "Synthetic", **_FIX, **_RADII}
        if getattr(request, "param", None) == "zone"
        else {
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


@pytest.mark.parametrize("phase", ["before", "fetch", "undo", "write"])
@pytest.mark.parametrize("clear", [True, False])
async def test_reconfigured_person_rejects_old_poll(
    scenario: _Scenario, phase: str, clear: bool
) -> None:
    """A new target must not inherit new sightings or clears from the old one."""
    await scenario.load_automations()
    await scenario.show_warning()
    hass = scenario.hass
    entry = hass.config_entries.async_get_entry(scenario.entry_id)
    assert entry is not None
    hass.states.async_set("person.second", "home", _FIX)
    path = Path(scenario.coordinator._store.path)
    before = path.read_bytes()
    fired = _record_new_incidents(hass)
    extra = _emergency(
        "AUREMER-reconfigured", "Second warning", "Flood", "moderate", "Advice", _FIX["latitude"]
    )
    feed = _response() if clear else _response_at_fix()
    if not clear:
        cards = feed["emergencies"]
        assert isinstance(cards, list)
        extra["geometry"] = {"type": "Point", "coordinates": [_FIX["longitude"], _FIX["latitude"]]}
        cards.append(extra)
    original = dict(entry.data)
    changed = False

    @callback
    def switch() -> None:
        nonlocal changed
        changed = True
        assert hass.config_entries.async_update_entry(
            entry, data={**original, CONF_PERSON_ENTITY_ID: "person.second"}
        )
        if phase == "undo":
            assert hass.config_entries.async_update_entry(entry, data=original)

    async def fetch(_state: str) -> dict[str, object]:
        if phase in {"fetch", "undo"} and not changed:
            switch()
        return feed

    total = scenario.entity("sensor", "incidents_total")

    @callback
    def on_write(event: Event) -> None:
        if event.data["entity_id"] == total and not changed:
            switch()

    with patch.object(hass.config_entries, "async_reload", return_value=True):
        if phase == "write":
            hass.bus.async_listen(EVENT_STATE_CHANGED, on_write)
        if phase == "before":
            switch()
        request = scenario.client.async_get_emergencies_by_state
        request.reset_mock()
        request.side_effect = fetch
        await scenario.poll(feed)
        assert changed
        if phase == "before":
            request.assert_not_awaited()
        scenario.assert_no_clear()
        assert not fired
        assert path.read_bytes() == before
        assert not scenario.coordinator.data.location_available
        assert scenario.coordinator.data.feed_incomplete
        assert scenario.coordinator.data.total_count == 1
        request.side_effect = None
        request.return_value = _response_at_fix()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.data[DOMAIN][entry.entry_id].data.location_available
    assert scenario.state("binary_sensor", "active_alert") == "on"


def _change_person_on_write(
    scenario: _Scenario, *, change: str, platform: str = "sensor", key: str = "incidents_total"
) -> list[str]:
    changed: list[str] = []
    entity = scenario.entity(platform, key)

    @callback
    def invalidate(event: Event) -> None:
        if event.data["entity_id"] != entity or changed:
            return
        changed.append(event.data["new_state"].state)
        if change == "move":
            scenario.hass.states.async_set(_PERSON, "home", {**_FIX, "latitude": -37.10361})
        else:
            scenario.hass.states.async_set(_PERSON, "unknown", _FIX)
        if change == "aba":
            scenario.hass.states.async_set(_PERSON, "home", _FIX)

    scenario.hass.bus.async_listen(EVENT_STATE_CHANGED, invalidate)
    return changed


@pytest.mark.parametrize("change", ["loss", "move", "aba"])
async def test_source_change_in_state_callback_does_not_clear(
    scenario: _Scenario, change: str
) -> None:
    """An earlier state callback can invalidate a would-be clear in the same stack."""
    await scenario.load_automations()
    await scenario.show_warning()
    changed = _change_person_on_write(scenario, change=change)

    await scenario.poll(_response())

    assert changed == ["0"]
    scenario.assert_no_clear()
    rejected = scenario.coordinator.data
    assert rejected.highest_alert_level == "extreme"
    assert rejected.total_count == 1
    assert rejected.feed_incomplete
    assert not rejected.location_available

    scenario.hass.states.async_set(_PERSON, "home", _FIX)
    await scenario.poll(_response_at_fix())
    assert scenario.state("sensor", "highest_alert_level") == "extreme"
    assert scenario.state("binary_sensor", "active_alert") == "on"
    scenario.assert_no_clear()


async def test_source_change_in_state_callback_does_not_consume_new_incident(
    scenario: _Scenario,
) -> None:
    """Neither dispatch nor real Store may accept a candidate invalidated by a write."""
    await scenario.load_automations()
    await scenario.show_warning()
    fired = _record_new_incidents(scenario.hass)
    path = Path(scenario.coordinator._store.path)
    stored_before = _stored_ids(path)
    warning = _response_at_fix()["emergencies"]
    assert isinstance(warning, list)
    lon, lat = _FIX["longitude"], _FIX["latitude"]
    extra = {
        **warning[0],
        "id": "AUREMER-listener-new",
        "geometry": {
            "type": "GeometryCollection",
            "geometries": [
                warning[0]["geometry"],
                {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [lon - 0.01, lat - 0.01],
                            [lon + 0.01, lat - 0.01],
                            [lon + 0.01, lat + 0.01],
                            [lon - 0.01, lat + 0.01],
                            [lon - 0.01, lat - 0.01],
                        ]
                    ],
                },
            ],
        },
    }
    entered: list[str] = []

    @callback
    def record_entry(event: Event) -> None:
        entered.append(event.data["incident_id"])

    scenario.hass.bus.async_listen("abc_emergency_entered_polygon", record_entry)
    changed = _change_person_on_write(scenario, change="aba")

    await scenario.poll(_response(*warning, extra))

    assert changed == ["2"]
    assert (fired, entered, _stored_ids(path)) == ([], [], stored_before)
    assert not scenario.coordinator.data.location_available

    await scenario.poll(_response(*warning, extra))
    assert fired == ["AUREMER-listener-new"]
    assert entered == fired
    assert scenario.coordinator.data.notification_incident is not None
    assert scenario.coordinator.data.notification_incident.id == "AUREMER-listener-new"
    assert scenario.coordinator.data.notification_incident.notice_id is not None
    assert _stored_ids(path) == stored_before | {"AUREMER-listener-new"}


@pytest.mark.parametrize(
    ("platform", "key", "transient"),
    [("sensor", "highest_alert_level", "none"), ("binary_sensor", "active_alert", "off")],
)
async def test_callback_on_clear_write_does_not_dispatch(
    scenario: _Scenario, platform: str, key: str, transient: str
) -> None:
    """The exact clear write can invalidate itself before its action runs."""
    await scenario.load_automations()
    await scenario.show_warning()
    changed = _change_person_on_write(scenario, change="aba", platform=platform, key=key)
    await scenario.poll(_response())
    assert changed == [transient]
    scenario.assert_no_clear()


@pytest.mark.parametrize(
    "replacement", [None, "inside_emergency_warning", "inside_watch_and_act", "inside_advice"]
)
async def test_no_clear_notice_while_a_distant_incident_covers_person(
    scenario: _Scenario, replacement: str | None
) -> None:
    """A different hazard can still cover the person when a nearby warning ends."""
    await scenario.load_automations()
    await scenario.show_warning()
    original = scenario.entity("binary_sensor", "inside_polygon")
    if replacement:
        registry = er.async_get(scenario.hass)
        registry.async_update_entity(original, new_entity_id="binary_sensor.moved_inside")
        await scenario.hass.async_block_till_done()
        registry.async_update_entity(
            scenario.entity("binary_sensor", replacement), new_entity_id=original
        )
        await scenario.hass.async_block_till_done()
    hazard = _emergency("covering", "Large area", "Flood", "extreme", "", -35.0)
    hazard["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [144.1, -35.0]},
            {
                "type": "Polygon",
                "coordinates": [[[143, -38], [145, -38], [145, -34], [143, -34], [143, -38]]],
            },
        ],
    }
    await scenario.poll(_response(hazard), drain=False)
    assert scenario.coordinator.data.nearby_count == 0
    assert scenario.state("sensor", "warning_state") == "inside"
    assert scenario.state("binary_sensor", "inside_polygon") == "on"
    assert scenario.coordinator.data.containing_incidents[0].official_warning_tier is None
    # The covering hazard keeps Active Alert on, so the notice is not triggered (#278).
    assert scenario.state("binary_sensor", "active_alert") == "on"
    if replacement:
        assert scenario.entity("binary_sensor", replacement) == original
        assert scenario.state("binary_sensor", replacement) == "off"
        assert scenario.state("sensor", "highest_alert_level") == "unknown"
        assert scenario.state("binary_sensor", "emergency_warning") == "off"
        # Force the trigger, then a contradictory level during the delay, so that
        # only the notice's own containment check can suppress it.
        scenario.hass.states.async_set(scenario.entity("binary_sensor", "active_alert"), "off")
        scenario.hass.states.async_set(scenario.entity("sensor", "highest_alert_level"), "none")
    await scenario.hass.async_block_till_done()
    assert not scenario.notices


@pytest.mark.parametrize("count", [None, False, "0", 1])
async def test_clear_requires_consistent_containment_count(
    scenario: _Scenario, count: object
) -> None:
    await scenario.load_automations()
    await scenario.show_warning()
    await scenario.poll(_response(), drain=False)
    scenario.hass.states.async_set(
        scenario.entity("binary_sensor", "inside_polygon"),
        "off",
        {} if count is None else {"containing_count": count},
    )
    await scenario.hass.async_block_till_done()
    assert not scenario.notices


@pytest.mark.parametrize("inside", ["on", "unavailable", "unknown", "missing"])
async def test_clear_notice_needs_explicit_outside(scenario: _Scenario, inside: str) -> None:
    await scenario.load_automations()
    await scenario.show_warning()
    hass = scenario.hass
    polygon = scenario.entity("binary_sensor", "inside_polygon")
    if inside == "missing":
        hass.states.async_remove(polygon)
    else:
        hass.states.async_set(polygon, inside)
    hass.states.async_set(scenario.entity("binary_sensor", "emergency_warning"), "off")
    hass.states.async_set(scenario.entity("sensor", "highest_alert_level"), "none")
    hass.states.async_set(scenario.entity("binary_sensor", "active_alert"), "off")
    await hass.async_block_till_done()
    assert not scenario.notices


async def test_same_tier_replacement_keeps_household_alert_active(scenario: _Scenario) -> None:
    """A → B at the same tier must still announce entry to B while C persists (#307)."""
    await scenario.load_automations()
    lon, lat = _FIX["longitude"], _FIX["latitude"]
    ring = [[lon - 0.01, lat - 0.01], [lon + 0.01, lat - 0.01], [lon, lat + 0.01]]

    def warning(key: str) -> dict[str, object]:
        row = _emergency(key, f"Synthetic {key}", "Flood", "extreme", "Emergency", lat)
        row["geometry"] = {
            "type": "GeometryCollection",
            "geometries": [
                {"type": "Point", "coordinates": [lon, lat]},
                {"type": "Polygon", "coordinates": [[*ring, ring[0]]]},
            ],
        }
        return row

    entered: list[str] = []
    exited: list[str] = []

    @callback
    def record(event: Event) -> None:
        target = entered if event.event_type == "abc_emergency_entered_polygon" else exited
        target.append(event.data["incident_id"])

    scenario.hass.bus.async_listen("abc_emergency_entered_polygon", record)
    scenario.hass.bus.async_listen("abc_emergency_exited_polygon", record)
    first, second, ongoing = (warning(key) for key in ("A", "B", "C"))
    await scenario.poll(_response(first, ongoing))
    assert sorted(entered) == ["A", "C"]
    assert scenario.light_calls[-1].data["color_name"] == "red"
    scenario.assert_no_clear()
    entered.clear()
    scenario.light_calls.clear()

    for feed in (_response(ongoing, second), _response(second, ongoing), _response(second)):
        await scenario.poll(feed)
        assert entered == ["B"]
        assert scenario.state("sensor", "highest_alert_level") == "extreme"
        assert scenario.state("binary_sensor", "active_alert") == "on"
        assert scenario.state("binary_sensor", "emergency_warning") == "on"
        scenario.assert_no_clear()
        assert not scenario.light_calls
    assert exited == ["A", "C"]

    await scenario.poll(_response())
    assert exited == ["A", "C", "B"]
    assert [call.service for call in scenario.light_calls] == ["turn_off"]
    assert [notice.data["title"] for notice in scenario.notices] == ["All Clear"]


async def test_confirmed_clear_supersedes_running_pulse(scenario: _Scenario) -> None:
    """A real clear turns the light off, without any later pulse switching it on."""
    await scenario.poll(_response_at_fix())
    await scenario.load_automations(flash=True, count=2)
    emergency = scenario.entity("binary_sensor", "emergency_warning")
    scenario.hass.states.async_set(emergency, "off")
    scenario.hass.states.async_set(emergency, "on")
    await scenario.wait_for_light_calls(1)
    await scenario.poll(_response())
    assert [call.service for call in scenario.light_calls] == ["turn_on", "turn_off"]
    assert [notice.data["title"] for notice in scenario.notices] == ["All Clear"]
    assert not scenario.light_on


@pytest.mark.parametrize("change", ["enter", "lost", "return", "removed", "no_fix", "same"])
@pytest.mark.parametrize("tier", ["Emergency", ""])
@pytest.mark.parametrize("example", [False, True])
async def test_person_fix_during_clear_delay(
    scenario: _Scenario, change: str, tier: str, example: bool
) -> None:
    """A move of 44 metres can enter a polygon without changing the person's state."""
    if example:
        await scenario.load_level_example()
        automation_id = "automation.abc_emergency_warning_level_light_color"
    else:
        await scenario.load_automations()
        automation_id = "automation.abc_emergency_all_clear"
    await scenario.show_warning()
    hass = scenario.hass
    lon, lat = _FIX["longitude"], _FIX["latitude"]
    warning = _emergency("distant", "Synthetic", "Bushfire", "extreme", tier, lat)
    edge = lat + 0.0002
    ring = [[lon - 0.1, edge], [lon + 0.1, edge], [lon + 0.1, lat + 4], [lon - 0.1, lat + 4]]
    warning["geometry"] = {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}
    started = False

    @callback
    def update_fix() -> None:
        if change == "enter":
            hass.states.async_set(_PERSON, "home", {**_FIX, "latitude": lat + 0.0004})
        elif change == "removed":
            hass.states.async_remove(_PERSON)
        elif change == "no_fix":
            hass.states.async_set(_PERSON, "home")
        elif change in ("lost", "return"):
            hass.states.async_set(_PERSON, "unavailable")
            if change == "return":
                hass.states.async_set(_PERSON, "home", _FIX)

    @callback
    def on_start(event: Event) -> None:
        nonlocal started
        if (
            not started
            and event.data["entity_id"] == automation_id
            and event.data["new_state"].attributes.get("current")
        ):
            started = True
            hass.loop.call_soon(update_fix)

    remove = hass.bus.async_listen(EVENT_STATE_CHANGED, on_start)
    await scenario.poll(_response(warning))
    remove()
    assert started
    if example:
        assert [call.service for call in scenario.light_calls] == (
            ["turn_off"] if change == "same" else []
        )
    if change == "enter":
        await scenario.poll(_response(warning))
        assert scenario.state("binary_sensor", "inside_polygon") == "on"
    assert [n.data["title"] for n in scenario.notices] == (
        ["All Clear"] if change == "same" and not example else []
    )


@pytest.mark.parametrize(
    "scenario,tracked",
    [("person", "REPLACE_LOCATION_SOURCE"), ("person", "person.missing"), ("zone", "fixed_zone")],
    indirect=["scenario"],
)
async def test_clear_requires_location_choice(scenario: _Scenario, tracked: str) -> None:
    await scenario.load_automations(tracked=tracked)
    await scenario.show_warning()
    await scenario.poll(_response())
    assert bool(scenario.notices) == (tracked == "fixed_zone")
    assert _automation("abc_emergency_all_clear")["trace"] == {"stored_traces": 0}


@pytest.mark.parametrize("after", ["unknown", "unavailable", "severe", "attributes", "aba"])
async def test_action_rechecks_after_clear_started(scenario: _Scenario, after: str) -> None:
    """Replace or update the trigger state after HA starts the action, before its effect."""
    await scenario.load_automations()
    await scenario.show_warning()
    hass = scenario.hass
    level = scenario.entity("sensor", "highest_alert_level")
    active = scenario.entity("binary_sensor", "active_alert")
    emergency = scenario.entity("binary_sensor", "emergency_warning")
    started: set[str] = set()

    @callback
    def revise(event: Event) -> None:
        entity_id = event.data["entity_id"]
        if entity_id not in {
            "automation.synthetic_warning_light",
            "automation.abc_emergency_all_clear",
        }:
            return
        new_state = event.data["new_state"]
        if not new_state.attributes.get("current") or entity_id in started:
            return
        started.add(entity_id)
        if after == "aba":
            target, clear = (
                (level, "none") if entity_id.endswith("warning_light") else (active, "off")
            )

            @callback
            def replace_clear() -> None:
                hass.states.async_set(target, "unknown")
                hass.states.async_set(target, clear)

            hass.loop.call_soon(replace_clear)
            return
        if entity_id == "automation.synthetic_warning_light":
            hass.loop.call_soon(
                hass.states.async_set,
                level,
                "none" if after == "attributes" else after,
                {"test": 1},
            )
        else:
            new_alert = "off" if after == "attributes" else "on" if after == "severe" else after
            hass.loop.call_soon(hass.states.async_set, active, new_alert, {"test": 1})

    hass.bus.async_listen(EVENT_STATE_CHANGED, revise)
    hass.states.async_set(emergency, "off")
    hass.states.async_set(level, "none")
    hass.states.async_set(active, "off")
    await hass.async_block_till_done()
    assert started == {"automation.synthetic_warning_light", "automation.abc_emergency_all_clear"}
    if after in {"attributes", "aba"}:
        assert [call.service for call in scenario.light_calls] == ["turn_off"]
        assert [notice.data["title"] for notice in scenario.notices] == (
            [] if after == "aba" else ["All Clear"]
        )
    else:
        scenario.assert_no_clear()
        if after == "severe":
            assert [call.data["rgb_color"] for call in scenario.light_calls] == [[255, 165, 0]]


@pytest.mark.parametrize("flash", [False, True])
@pytest.mark.parametrize("level_first", [False, True])
async def test_overlapping_emergency_triggers_keep_light_on(
    scenario: _Scenario, flash: bool, level_first: bool
) -> None:
    """Order-independent red even when an in-flight light service must yield."""
    await scenario.load_automations(flash=flash)
    hass = scenario.hass
    level = scenario.entity("sensor", "highest_alert_level")
    emergency = scenario.entity("binary_sensor", "emergency_warning")
    pending = asyncio.Event()
    release = asyncio.Event()

    async def hold_first_call(call: ServiceCall) -> None:
        if not pending.is_set():
            pending.set()
            await release.wait()
        scenario.light_on = True
        scenario.light_calls.append(call)

    hass.services.async_register("light", "turn_on", hold_first_call)
    first, second = ((level, "extreme"), (emergency, "on"))
    if not level_first:
        first, second = second, first
    try:
        hass.states.async_set(scenario.entity("binary_sensor", "active_alert"), "on")
        hass.states.async_set(*first)
        if flash or level_first:
            async with asyncio.timeout(5):
                await pending.wait()
        hass.states.async_set(*second)
    finally:
        release.set()
    await hass.async_block_till_done()
    scenario.assert_no_clear()
    assert all(call.data["color_name"] == "red" for call in scenario.light_calls)
    expected = 128 if flash and level_first else 255
    assert scenario.light_calls[-1].data["brightness"] == expected


async def test_level_attributes_do_not_interrupt_emergency_pulse(scenario: _Scenario) -> None:
    await scenario.poll(_response_at_fix())
    await scenario.load_automations(flash=True)
    hass = scenario.hass
    emergency = scenario.entity("binary_sensor", "emergency_warning")
    level = scenario.entity("sensor", "highest_alert_level")
    hass.states.async_set(emergency, "off")
    hass.states.async_set(emergency, "on")
    await scenario.wait_for_light_calls(1)
    hass.states.async_set(level, "extreme", {"test": 1})
    await hass.async_block_till_done()
    assert [call.data["brightness"] for call in scenario.light_calls] == [255, 128, 128]
    scenario.assert_no_clear()


@pytest.mark.parametrize("emergency", ["on", "unknown", "unavailable", "off"])
async def test_light_clear_requires_live_emergency_sensor_off(
    scenario: _Scenario, emergency: str
) -> None:
    await scenario.load_automations()
    await scenario.show_warning()
    scenario.hass.states.async_set(scenario.entity("binary_sensor", "emergency_warning"), emergency)
    scenario.hass.states.async_set(scenario.entity("sensor", "highest_alert_level"), "none")
    await scenario.hass.async_block_till_done()
    assert [call.service for call in scenario.light_calls] == (
        ["turn_off"] if emergency == "off" else []
    )
    assert scenario.light_on == (emergency != "off")


@pytest.mark.parametrize(
    ("level", "emergency"),
    [
        ("none", "on"),
        ("none", "unavailable"),
        ("unknown", "off"),
        ("severe", "off"),
        ("none", "off"),
    ],
)
async def test_notification_requires_corroborated_clear(
    scenario: _Scenario, level: str, emergency: str
) -> None:
    await scenario.load_automations()
    await scenario.show_warning()
    hass = scenario.hass
    hass.states.async_set(scenario.entity("binary_sensor", "emergency_warning"), emergency)
    hass.states.async_set(scenario.entity("sensor", "highest_alert_level"), level)
    hass.states.async_set(scenario.entity("binary_sensor", "active_alert"), "off")
    await hass.async_block_till_done()
    assert [notice.data["title"] for notice in scenario.notices] == (
        ["All Clear"] if (level, emergency) == ("none", "off") else []
    )


@pytest.mark.parametrize(
    ("platform", "key", "quiet"),
    [
        ("binary_sensor", "inside_polygon", "off"),
        ("binary_sensor", "emergency_warning", "off"),
        ("sensor", "highest_alert_level", "none"),
    ],
)
async def test_other_person_cannot_corroborate_clear(
    scenario: _Scenario, platform: str, key: str, quiet: str
) -> None:
    """A guard initially correct at load can be reassigned to another Person."""
    hass = scenario.hass
    other = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: "person.second",
            CONF_PERSON_NAME: "Second",
            **_RADII,
        },
        unique_id="second_person",
        version=3,
    )
    other.add_to_hass(hass)
    hass.states.async_set("person.second", "home", _FIX)
    assert await hass.config_entries.async_setup(other.entry_id)
    await scenario.load_automations()
    registry = er.async_get(hass)
    original = scenario.entity(platform, key)
    second = registry.async_get_entity_id(platform, DOMAIN, f"{other.entry_id}_{key}")
    assert second is not None
    registry.async_update_entity(original, new_entity_id=f"{platform}.moved_guard")
    await hass.async_block_till_done()
    registry.async_update_entity(second, new_entity_id=original)
    await hass.async_block_till_done()
    assert hass.states.get(original).state == quiet
    assert registry.async_get(original).config_entry_id == other.entry_id
    hass.states.async_set(f"{platform}.moved_guard", "severe" if platform == "sensor" else "on")
    active = scenario.entity("binary_sensor", "active_alert")
    hass.states.async_set(active, "on")
    hass.states.async_set(active, "off")
    await hass.async_block_till_done()
    assert not scenario.notices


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
    assert [call.data["brightness"] for call in scenario.light_calls][-3:] == [255, 128, 128]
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


@pytest.mark.parametrize("example", [False, True])
async def test_light_does_not_clear_on_another_persons_quiet_poll(
    scenario: _Scenario, example: bool
) -> None:
    """The level entity ID can change owners while the first person remains covered."""
    hass = scenario.hass
    other = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: "person.other",
            CONF_PERSON_NAME: "Other",
            **_RADII,
        },
        unique_id="other_person",
        version=3,
    )
    other.add_to_hass(hass)
    hass.states.async_set("person.other", "home", _FIX)
    assert await hass.config_entries.async_setup(other.entry_id)
    level = scenario.entity("sensor", "highest_alert_level")
    registry = er.async_get(hass)
    if example:
        await scenario.load_level_example()
        level = "sensor.abc_emergency_home_highest_alert_level"
    else:
        await scenario.load_automations()
    row = _emergency(
        "distant", "Synthetic", "Bushfire", "severe", "Watch and Act", _FIX["latitude"]
    )
    row["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[144, -37], [145, -37], [145, -41], [144, -41], [144, -37]]],
    }
    await scenario.poll(_response(row))
    assert scenario.state("binary_sensor", "inside_polygon") == "on"
    assert scenario.state("binary_sensor", "emergency_warning") == "off"
    assert scenario.light_on
    scenario.light_calls.clear()
    second = registry.async_get_entity_id("sensor", DOMAIN, f"{other.entry_id}_highest_alert_level")
    assert second is not None
    registry.async_update_entity(level, new_entity_id="sensor.first_person_moved")
    await hass.async_block_till_done()
    registry.async_update_entity(second, new_entity_id=level)
    await hass.async_block_till_done()
    assert hass.states.get(level).state == "none"
    assert scenario.state("sensor", "highest_alert_level") == "severe"
    assert not scenario.light_calls and scenario.light_on


async def test_documented_level_light_rejects_unregistered_pair(hass: HomeAssistant) -> None:
    """Two missing registry owners do not establish a common entry."""
    calls: list[ServiceCall] = []

    @callback
    def capture(call: ServiceCall) -> None:
        calls.append(call)

    hass.services.async_register("light", "turn_off", capture)
    automation = _automation("abc_emergency_lights_color")
    for branch in automation["action"][0]["choose"]:
        for step in branch["sequence"]:
            if "value_template" in step:
                step["value_template"] = step["value_template"].replace(
                    "REPLACE_LOCATION_SOURCE", "fixed_zone"
                )
    assert await async_setup_component(hass, "automation", {"automation": [automation]})
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.abc_emergency_home_emergency_warning", "off")
    hass.states.async_set("sensor.abc_emergency_home_highest_alert_level", "none")
    await hass.async_block_till_done()
    assert not calls


@pytest.mark.parametrize(
    "scenario,tracked",
    [("person", "REPLACE_LOCATION_SOURCE"), ("person", "person.missing"), ("zone", "fixed_zone")],
    indirect=["scenario"],
)
async def test_level_example_location_choice(scenario: _Scenario, tracked: str) -> None:
    await scenario.load_level_example(tracked)
    await scenario.show_warning()
    await scenario.poll(_response())
    assert [call.service for call in scenario.light_calls] == (
        ["turn_off"] if tracked == "fixed_zone" else []
    )
    assert _automation("abc_emergency_lights_color")["trace"] == {"stored_traces": 0}


@pytest.mark.parametrize("emergency", ["on", "unavailable", "off"])
async def test_documented_level_light_requires_corroborated_clear(
    scenario: _Scenario, emergency: str
) -> None:
    """Exercise the copied warning-level automation, not a re-created action."""
    hass = scenario.hass
    await scenario.load_level_example()
    hass.states.async_set("binary_sensor.abc_emergency_home_emergency_warning", emergency)
    hass.states.async_set("sensor.abc_emergency_home_highest_alert_level", "unknown")
    hass.states.async_set("sensor.abc_emergency_home_highest_alert_level", "none")
    await hass.async_block_till_done()
    assert [call.service for call in scenario.light_calls] == (
        ["turn_off"] if emergency == "off" else []
    )


@pytest.mark.parametrize("example", ["lights", "containment", "emergency_mode"])
async def test_documented_pulse_actions_never_turn_off(hass: HomeAssistant, example: str) -> None:
    """Run published pulses and retain #295 coverage for the withdrawn porch actions."""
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
        fixture = Path(__file__).parent / "fixtures" / "withdrawn_mode_pulse.txt"
        actions = yaml.safe_load(fixture.read_text(encoding="utf-8"))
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
