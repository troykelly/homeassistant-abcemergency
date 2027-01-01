"""Native Activity rows for containment transitions (issue #151).

Every test sets up the integration against the real Home Assistant recorder and
logbook, feeds it synthetic API responses, and reads the rows back through the
``logbook/get_events`` websocket command that Activity itself uses.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable, Generator
from datetime import datetime, timedelta
from pathlib import Path
from typing import NoReturn
from unittest.mock import patch

import pytest
import yaml
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.db_schema import (
    EventData,
    Events,
    EventTypes,
    States,
    StatesMeta,
)
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.components.recorder.util import session_scope
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_purge_done,
    async_wait_recording_done,
    do_adhoc_statistics,
)
from pytest_homeassistant_custom_component.typing import MockHAClientWebSocket

from custom_components.abcemergency.activity_anchor import async_setup_warning_activity_anchor
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.logbook import async_describe_events

SYDNEY = (-33.8688, 151.2093)
PERTH = (-31.9523, 115.8613)
# Near the border, so one poll searches both ACT and NSW
CANBERRA = (-35.2809, 149.13)
HOME_ROWS = "sensor.abc_emergency_home_warning_activity"
ADVICE = ("Advice", "moderate")
WATCH = ("Watch and Act", "severe")


def _incident(incident_id: str, level: tuple[str, str], headline: str) -> dict[str, object]:
    """Return one synthetic warning whose polygon covers Sydney."""
    text, severity = level
    return {
        "id": incident_id,
        "headline": headline,
        "to": f"/emergency/warning/{incident_id}",
        "alertLevelInfoPrepared": {"text": text, "level": severity, "style": severity},
        "emergencyTimestampPrepared": {
            "date": "2025-12-06T05:34:00+00:00",
            "formattedTime": "4:34:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": "2025-12-06T05:53:02+00:00",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {
            "type": "Bush Fire",
            "size": "5 ha",
            "status": "Out of control",
            "source": "NSW Rural Fire Service",
        },
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[148, -33], [152, -33], [152, -36], [148, -36], [148, -33]]],
        },
    }


def _nearby(incident: dict[str, object]) -> dict[str, object]:
    """Shrink the polygon so that its centre is inside every alert radius."""
    ring = [[151.1, -33.8], [151.3, -33.8], [151.3, -33.9], [151.1, -33.9], [151.1, -33.8]]
    return {**incident, "geometry": {"type": "Polygon", "coordinates": [ring]}}


class Feed:
    """Synthetic ABC API; the NSW search carries the warnings."""

    request_scope = "synthetic"

    def __init__(self) -> None:
        self.incidents: list[dict[str, object]] = []
        self.error = False
        self.failing_states: set[str] = set()

    async def async_get_emergencies_by_state(self, state: str) -> dict[str, object]:
        if self.error or state in self.failing_states:
            raise ABCEmergencyConnectionError("synthetic outage")
        incidents = list(self.incidents) if state == "nsw" else []
        return {
            "emergencies": incidents,
            "features": [],
            "mapBound": [[149.0, -36.0], [153.0, -32.0]],
            "stateName": state,
            "incidentsNumber": len(incidents),
            "stateCount": len(incidents),
        }


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: object, enable_custom_integrations: None
) -> Generator[None]:
    """Start the recorder before ``hass``, which the shared fixture would not."""
    yield


@pytest.fixture
def feed() -> Generator[Feed]:
    """Replace the API client; no request leaves the test."""
    fake = Feed()
    with patch("custom_components.abcemergency.ABCEmergencyClient", return_value=fake):
        yield fake


def _zone_entry(
    hass: HomeAssistant, name: str = "Home", position: tuple[float, float] = SYDNEY
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title=f"ABC Emergency ({name})",
        entry_id=f"entry_{name.lower()}",
        unique_id=f"abc_emergency_zone_{name.lower()}",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: name,
            "latitude": position[0],
            "longitude": position[1],
        },
    )
    entry.add_to_hass(hass)
    return entry


async def _setup(hass: HomeAssistant, *entries: MockConfigEntry) -> None:
    # The test locks have no frontend package; Logbook only registers a panel with it.
    hass.config.components.add("frontend")
    assert await async_setup_component(hass, "logbook", {})
    await hass.async_block_till_done()
    for entry in entries:
        if entry.state is ConfigEntryState.NOT_LOADED:
            assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()


Rows = Callable[..., Awaitable[list[dict[str, object]]]]


@pytest.fixture
def rows(hass: HomeAssistant, hass_ws_client: Callable[..., Awaitable[object]]) -> Rows:
    """Read Activity rows exactly as the frontend does."""
    start = (dt_util.utcnow() - timedelta(minutes=5)).isoformat()

    async def read(*entity_ids: str, device_id: str | None = None) -> list[dict[str, object]]:
        await async_wait_recording_done(hass)
        client = await hass_ws_client(hass)
        message: dict[str, object] = {"type": "logbook/get_events", "start_time": start}
        if entity_ids:
            message["entity_ids"] = list(entity_ids)
        if device_id:
            message["device_ids"] = [device_id]
        await client.send_json_auto_id(message)
        response = await client.receive_json()
        assert response["success"], response
        return [
            row
            for row in response["result"]
            if row.get("domain") == DOMAIN
            or any(part in str(row.get("entity_id")) for part in ("warning_activity", "my_house"))
        ]

    return read


def _messages(found: list[dict[str, object]]) -> list[str]:
    return [str(row["message"]) for row in found]


async def test_entry_severity_and_exit_make_exactly_three_rows(
    hass: HomeAssistant, feed: Feed, rows: Rows
) -> None:
    """Empty, covered, raised, three unchanged polls, clear: three rows."""
    entry = _zone_entry(hass)
    await _setup(hass, entry)
    assert hass.states.get(HOME_ROWS).state == "Event log"
    assert await rows(HOME_ROWS) == []

    feed.incidents = [_incident("A", ADVICE, "Lane Cove Road")]
    await _poll(hass, entry)
    feed.incidents = [_incident("A", WATCH, "Lane Cove Road")]
    await _poll(hass, entry)
    for _ in range(3):
        await _poll(hass, entry)
    feed.incidents = []
    await _poll(hass, entry)

    found = await rows(HOME_ROWS)
    assert _messages(found) == [
        "Advice · Bushfire. Warning area now covers Home: Lane Cove Road",
        "Watch and Act · Bushfire. Warning raised for Home: Lane Cove Road, from Advice",
        "Watch and Act · Bushfire. Warning area no longer covers Home: Lane Cove Road. "
        "The incident may still be active.",
    ]
    assert [row["icon"] for row in found] == [
        "mdi:map-marker-alert",
        "mdi:arrow-up-bold-circle",
        "mdi:map-marker-off",
    ]
    assert {(row["name"], row["entity_id"]) for row in found} == {("ABC Emergency", HOME_ROWS)}
    # The unfiltered Activity page shows the same three and no anchor state row.
    assert _messages(await rows()) == _messages(found)


async def test_simultaneous_incidents_stay_with_their_entry(
    hass: HomeAssistant, feed: Feed, rows: Rows
) -> None:
    """Two incidents in one poll both appear, once for each covered entry."""
    home, office = _zone_entry(hass), _zone_entry(hass, "Office")
    await _setup(hass, home, office)

    feed.incidents = [_incident("A", ADVICE, "First Road"), _incident("B", WATCH, "Second Road")]
    await _poll(hass, home)
    await _poll(hass, office)

    for name in ("home", "office"):
        anchor = f"sensor.abc_emergency_{name}_warning_activity"
        found = _messages(await rows(anchor))
        assert len(found) == 2, found
        assert all(f"covers {name.title()}:" in message for message in found)
        assert {message.rsplit(": ", 1)[1] for message in found} == {"First Road", "Second Road"}
    assert len(await rows()) == 4


async def test_outage_and_partial_feed_make_no_exit(
    hass: HomeAssistant, feed: Feed, rows: Rows
) -> None:
    """A failed or incomplete poll is not evidence that coverage ended."""
    entry = _zone_entry(hass, position=CANBERRA)
    await _setup(hass, entry)
    feed.incidents = [_incident("A", ADVICE, "Lane Cove Road")]
    await _poll(hass, entry)

    feed.error = True
    await _poll(hass, entry)
    feed.error = False
    await _poll(hass, entry)
    feed.incidents = []
    feed.failing_states = {"act"}
    await _poll(hass, entry)

    assert hass.data[DOMAIN][entry.entry_id].data.feed_incomplete
    assert len(await rows(HOME_ROWS)) == 1


async def test_gps_loss_makes_no_exit_row(hass: HomeAssistant, feed: Feed, rows: Rows) -> None:
    """Lost coordinates are not a departure; a real move is."""

    def locate(position: tuple[float, float] | None) -> None:
        attrs = {"latitude": position[0], "longitude": position[1]} if position else {}
        hass.states.async_set("person.alex", "not_home", attrs)

    locate(SYDNEY)
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="ABC Emergency (Alex)",
        unique_id="abc_emergency_person_alex",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: "person.alex",
            CONF_PERSON_NAME: "Alex",
        },
    )
    entry.add_to_hass(hass)
    await _setup(hass, entry)
    anchor = "sensor.abc_emergency_alex_warning_activity"
    feed.incidents = [_incident("A", ADVICE, "Lane Cove Road")]
    await _poll(hass, entry)

    locate(None)
    await _poll(hass, entry)
    assert len(await rows(anchor)) == 1
    locate(SYDNEY)
    await _poll(hass, entry)
    assert len(await rows(anchor)) == 1

    locate(PERTH)
    await _poll(hass, entry)
    found = _messages(await rows(anchor))
    assert len(found) == 2, found
    assert "no longer covers Alex" in found[1]
    assert str(PERTH[0]) not in " ".join(found)


def _stored_events(hass: HomeAssistant) -> list[tuple[str, str]]:
    """Return every integration event exactly as the Recorder database holds it."""
    with session_scope(hass=hass, read_only=True) as session:
        query = (
            session.query(EventTypes.event_type, EventData.shared_data)
            .select_from(Events)
            .join(EventTypes, Events.event_type_id == EventTypes.event_type_id)
            .join(EventData, Events.data_id == EventData.data_id)
            .filter(EventTypes.event_type.like("abc_emergency_%"))
        )
        return [(event_type, data) for event_type, data in query]


# Every event field that depends on where the monitored point is, or on a place
# that the event's own existence ties to that point.
POSITION_FIELDS = (
    "monitored_latitude",
    "monitored_longitude",
    "latitude",
    "longitude",
    "distance_km",
    "direction",
    "bearing",
)


def _patch_at(incident_id: str, east: float, north: float) -> dict[str, object]:
    """Return a warning covering both test positions, centred away from them."""
    ring = [
        [151.0 + east, -34.0 + north],
        [151.4 + east, -34.0 + north],
        [151.4 + east, -33.7 + north],
        [151.0 + east, -33.7 + north],
        [151.0 + east, -34.0 + north],
    ]
    incident = _incident(incident_id, ADVICE, f"Road {incident_id}")
    return {**incident, "geometry": {"type": "Polygon", "coordinates": [ring]}}


async def _run_transitions(hass: HomeAssistant, feed: Feed, entry: MockConfigEntry) -> list[Event]:
    """Enter, raise and leave three warnings; return the events as published."""
    live: list[Event] = []

    @callback
    def capture(event: Event) -> None:
        """Keep the publish order; a plain function would run in a thread."""
        live.append(event)

    for name in (
        "new_incident",
        "new_bushfire",
        "entered_polygon",
        "inside_polygon",
        "containment_severity_changed",
        "exited_polygon",
    ):
        hass.bus.async_listen(f"abc_emergency_{name}", capture)
    await _setup(hass, entry)
    places = (("A", 0.04, 0.03), ("B", -0.05, -0.02), ("C", 0.02, -0.04))
    warnings = [_patch_at(*place) for place in places]
    raised = [
        {**w, "alertLevelInfoPrepared": _incident("x", WATCH, "x")["alertLevelInfoPrepared"]}
        for w in warnings
    ]
    for incidents in (warnings, raised, []):
        feed.incidents = incidents
        await _poll(hass, entry)
    return live


def _documented_position_fields() -> dict[str, set[str]]:
    """Return the position fields that the privacy table names per event kind."""
    text = (Path(__file__).parents[1] / "docs" / "activity-timeline.md").read_text()
    return {
        kind: set(re.findall(r"`(\w+)`", fields))
        for kind, fields in re.findall(r"^\| (New incident|Containment) \| (.*) \|$", text, re.M)
    }


def _comparable(payload: dict[str, object]) -> str:
    return json.dumps(payload, sort_keys=True, default=str)


async def test_person_events_do_not_depend_on_the_position(
    hass: HomeAssistant, recorder_mock: Recorder, feed: Feed
) -> None:
    """Two positions with the same coverage must leave identical stored events.

    The Recorder keeps events after entity purge and entry removal, so any
    difference here is information about where a person was.
    """
    runs: list[list[str]] = []
    stored_runs: list[list[str]] = []
    # Far apart enough to reorder the warnings by distance
    for position in ((-33.8301234, 151.1609876), (-33.9012345, 151.2498765)):
        hass.states.async_set(
            "person.alex", "not_home", {"latitude": position[0], "longitude": position[1]}
        )
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            title="ABC Emergency (Alex)",
            entry_id="entry_alex",
            unique_id="abc_emergency_person_alex",
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                CONF_PERSON_ENTITY_ID: "person.alex",
                CONF_PERSON_NAME: "Alex",
            },
        )
        entry.add_to_hass(hass)
        live = await _run_transitions(hass, feed, entry)
        assert await hass.config_entries.async_remove(entry.entry_id)
        await hass.services.async_call(
            "recorder",
            "purge_entities",
            {"entity_globs": ["*.*"], "keep_days": 0},
            blocking=True,
        )
        await async_wait_recording_done(hass)

        assert len({event.event_type for event in live}) == 6
        documented = _documented_position_fields()
        for event in live:
            assert event.data["entity_id"] == "sensor.abc_emergency_alex_warning_activity"
            present = {key: event.data[key] for key in POSITION_FIELDS if key in event.data}
            kind = "New incident" if "_new_" in event.event_type else "Containment"
            assert set(present) == documented[kind], event.event_type
            assert set(present.values()) == {None}, (event.event_type, present)
        runs.append([f"{event.event_type} {_comparable(dict(event.data))}" for event in live])
        stored = await recorder_mock.async_add_executor_job(_stored_events, hass)
        stored_runs.append([f"{name} {_comparable(json.loads(data))}" for name, data in stored])

    assert runs[0] == runs[1]
    # The second read holds both runs; its new half must repeat the first.
    first, both = sorted(stored_runs[0]), sorted(stored_runs[1])
    assert both == sorted(first * 2)
    assert {row.split(" ", 1)[0] for row in first} == {event.event_type for event in live}


async def test_person_sighting_keeps_one_anchor_across_inline_rename(
    hass: HomeAssistant, feed: Feed, recorder_mock: Recorder
) -> None:
    """An inline listener cannot split one sighting across two filter keys."""
    hass.states.async_set(
        "person.alex", "not_home", {"latitude": SYDNEY[0], "longitude": SYDNEY[1]}
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="ABC Emergency (Alex)",
        unique_id="abc_emergency_person_alex",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: "person.alex",
            CONF_PERSON_NAME: "Alex",
        },
    )
    entry.add_to_hass(hass)
    await _setup(hass, entry)
    original = "sensor.abc_emergency_alex_warning_activity"
    renamed = "sensor.renamed_activity"
    pairs: list[tuple[str, str]] = []

    @callback
    def capture(event: Event) -> None:
        pairs.append((event.event_type, event.data["entity_id"]))
        if len(pairs) == 1:
            er.async_get(hass).async_update_entity(original, new_entity_id=renamed)

    names = ("abc_emergency_new_incident", "abc_emergency_new_bushfire")
    for name in names:
        hass.bus.async_listen(name, capture)
    feed.incidents = [_nearby(_incident(key, ADVICE, "Road")) for key in ("A", "B")]
    await _poll(hass, entry)
    await async_wait_recording_done(hass)
    assert pairs == [(name, anchor) for anchor in (original, renamed) for name in names]
    stored = await recorder_mock.async_add_executor_job(_stored_events, hass)
    assert sorted(
        (name, json.loads(data)["entity_id"]) for name, data in stored if name in names
    ) == sorted(pairs)


async def test_zone_events_keep_their_position_fields(hass: HomeAssistant, feed: Feed) -> None:
    """A configured zone is not a person; its events do not change."""
    live = await _run_transitions(hass, feed, _zone_entry(hass))

    for event in live:
        if "_new_" in event.event_type:
            assert "entity_id" not in event.data
        for key in POSITION_FIELDS:
            if key in event.data:
                assert event.data[key] is not None, (event.event_type, key)
    assert {event.data["bearing"] for event in live if "bearing" in event.data}


async def test_reload_and_unload_add_no_rows(hass: HomeAssistant, feed: Feed, rows: Rows) -> None:
    """Restarting the entry neither repeats a transition nor records the anchor."""
    entry = _zone_entry(hass)
    await _setup(hass, entry)
    feed.incidents = [_incident("A", ADVICE, "Lane Cove Road")]
    await _poll(hass, entry)
    before = await rows()

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await _poll(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert await rows() == before
    assert len(await rows(HOME_ROWS)) == 1
    assert hass.states.get(HOME_ROWS).state == "Event log"


async def test_poll_in_flight_at_unload_adds_no_row(
    hass: HomeAssistant, feed: Feed, rows: Rows
) -> None:
    """A response that arrives during shutdown of the entry records nothing."""
    entry = _zone_entry(hass)
    await _setup(hass, entry)
    started, release = asyncio.Event(), asyncio.Event()
    respond = feed.async_get_emergencies_by_state

    async def slow(state: str) -> dict[str, object]:
        started.set()
        await release.wait()
        return await respond(state)

    feed.async_get_emergencies_by_state = slow
    feed.incidents = [_incident("A", ADVICE, "Lane Cove Road")]
    poll = hass.async_create_task(hass.data[DOMAIN][entry.entry_id].async_refresh())
    await started.wait()
    assert await hass.config_entries.async_unload(entry.entry_id)
    release.set()
    await poll
    await hass.async_block_till_done()

    assert await rows() == []


async def test_entity_rename_moves_the_anchor_and_new_rows(
    hass: HomeAssistant, feed: Feed, rows: Rows
) -> None:
    """New rows follow a renamed anchor; stored rows link to the new id."""
    entry = _zone_entry(hass)
    await _setup(hass, entry)
    feed.incidents = [_incident("A", ADVICE, "Lane Cove Road")]
    await _poll(hass, entry)

    renamed = "sensor.my_house_activity"
    er.async_get(hass).async_update_entity(HOME_ROWS, new_entity_id=renamed, name="My house")
    await hass.async_block_till_done()
    assert hass.states.get(HOME_ROWS) is None
    assert hass.states.get(renamed).attributes["friendly_name"] == "My house"

    feed.incidents = []
    await _poll(hass, entry)

    assert ["no longer covers" in m for m in _messages(await rows(renamed))] == [True]
    everything = await rows()
    assert len(everything) == 2
    assert {row["entity_id"] for row in everything} == {renamed}
    # Documented limit: no filter lists the row recorded before the rename
    assert await rows(HOME_ROWS) == []
    device_id = er.async_get(hass).async_get(renamed).device_id
    assert "now covers" not in " ".join(_messages(await rows(device_id=device_id)))


async def test_reconfigured_zone_name_keeps_the_anchor(
    hass: HomeAssistant, feed: Feed, rows: Rows
) -> None:
    """Renaming the place changes the wording, not the entity id."""
    entry = _zone_entry(hass)
    await _setup(hass, entry)
    hass.config_entries.async_update_entry(
        entry, title="ABC Emergency (Cabin)", data={**entry.data, CONF_ZONE_NAME: "Cabin"}
    )
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    feed.incidents = [_incident("A", ADVICE, "Lane Cove Road")]
    await _poll(hass, entry)

    assert hass.states.get(HOME_ROWS).attributes["friendly_name"] == (
        "ABC Emergency (Cabin) Warning activity"
    )
    assert "covers Cabin:" in _messages(await rows(HOME_ROWS))[0]


async def test_disabled_anchor_gets_no_state_or_link(
    hass: HomeAssistant, feed: Feed, rows: Rows
) -> None:
    """A disabled anchor stays gone, and the transition is still recorded."""
    entry = _zone_entry(hass)
    await _setup(hass, entry)
    registry = er.async_get(hass)
    registry.async_update_entity(HOME_ROWS, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    assert hass.states.get(HOME_ROWS) is None

    feed.incidents = [_incident("A", ADVICE, "Lane Cove Road")]
    await _poll(hass, entry)
    assert [row.get("entity_id") for row in await rows()] == [None]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(HOME_ROWS) is None

    registry.async_update_entity(HOME_ROWS, disabled_by=None)
    await hass.async_block_till_done()
    assert hass.states.get(HOME_ROWS).state == "Event log"


async def test_disabled_and_removed_entries_leave_no_anchor_state(
    hass: HomeAssistant, feed: Feed
) -> None:
    """The anchor state has no Entity object, so the integration removes it."""
    home, office = _zone_entry(hass), _zone_entry(hass, "Office")
    await _setup(hass, home, office)

    await hass.config_entries.async_set_disabled_by(home.entry_id, ConfigEntryDisabler.USER)
    await hass.config_entries.async_remove(office.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(HOME_ROWS) is None
    assert hass.states.get("sensor.abc_emergency_office_warning_activity") is None


async def test_anchor_is_part_of_the_entry_device(hass: HomeAssistant, feed: Feed) -> None:
    """The anchor sits on the same named device as the other entities."""
    entry = _zone_entry(hass)
    await _setup(hass, entry)

    registry = er.async_get(hass)
    anchor = registry.async_get(HOME_ROWS)
    assert anchor.unique_id == "entry_home_warning_activity"
    device = dr.async_get(hass).async_get(anchor.device_id)
    assert device.name == "ABC Emergency (Home)"
    assert device.manufacturer == "Australian Broadcasting Corporation"
    assert registry.async_get("sensor.abc_emergency_home_total_incidents").device_id == device.id


async def test_anchor_device_does_not_unpack_device_info(hass: HomeAssistant) -> None:
    """Core 2026.12 deprecates ``**device_info``; the anchor passes the fields itself."""

    class NoUnpack:
        """Like Core 2026.12's DeviceInfo, a mapping only through deprecated keys()."""

        def __init__(self, **fields: object) -> None:
            self.fields = fields

        def keys(self) -> NoReturn:
            raise AssertionError("DeviceInfo was unpacked")

    entry = _zone_entry(hass)
    with patch("custom_components.abcemergency.device.DeviceInfo", NoUnpack):
        async_setup_warning_activity_anchor(hass, entry)

    anchor = er.async_get(hass).async_get(HOME_ROWS)
    assert anchor is not None and anchor.device_id is not None
    device = dr.async_get(hass).async_get(anchor.device_id)
    assert device is not None
    assert device.identifiers == {(DOMAIN, entry.entry_id)}
    if hasattr(device, "config_entry_id"):
        assert device.config_entry_id == entry.entry_id
    else:
        assert device.config_entries == {entry.entry_id}
    assert (device.name, device.manufacturer, device.model) == (
        "ABC Emergency (Home)",
        "Australian Broadcasting Corporation",
        "Emergency Data Feed",
    )
    assert device.entry_type is dr.DeviceEntryType.SERVICE
    assert device.configuration_url == "https://www.abc.net.au/emergency"
    assert er.async_get(hass).async_get(HOME_ROWS).device_id == device.id


async def test_state_entry_has_no_anchor(hass: HomeAssistant, feed: Feed) -> None:
    """A whole state has no monitored place, so it has no timeline."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="ABC Emergency (New South Wales)",
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
    )
    entry.add_to_hass(hass)
    await _setup(hass, entry)

    assert not [s for s in hass.states.async_entity_ids() if "warning_activity" in s]


def _describe(hass: HomeAssistant, event_type: str, data: dict[str, object]) -> dict[str, str]:
    callbacks: dict[str, Callable[[Event], dict[str, str]]] = {}
    async_describe_events(
        hass, lambda _domain, name, describe: callbacks.__setitem__(name, describe)
    )
    assert "abc_emergency_inside_polygon" not in callbacks
    return callbacks[event_type](Event(event_type, data))


@pytest.mark.parametrize(
    ("previous", "new", "escalated", "verb", "icon"),
    [
        ("extreme", "moderate", False, "lowered", "mdi:arrow-down-bold-circle"),
        ("minor", "unknown", False, "changed", "mdi:swap-vertical-bold"),
    ],
)
async def test_severity_wording(
    hass: HomeAssistant, previous: str, new: str, escalated: bool, verb: str, icon: str
) -> None:
    """Only a higher or lower level is called raised or lowered."""
    row = _describe(
        hass,
        "abc_emergency_containment_severity_changed",
        {"previous_alert_level": previous, "new_alert_level": new, "escalated": escalated},
    )

    assert f"Warning {verb} for" in row["message"]
    assert row["icon"] == icon


async def test_feed_text_is_plain_and_urls_are_left_out(hass: HomeAssistant) -> None:
    """Rows carry no markup or link; older payloads still read sensibly."""
    row = _describe(
        hass,
        "abc_emergency_entered_polygon",
        {
            "instance_name": "Home",
            "headline": "<b>Lane</b>\n&lt;i&gt;Cove&lt;/i&gt;",
            "alert_text": "",
            "warning_url": "https://www.abc.net.au/emergency/warning/1",
            "monitored_latitude": SYDNEY[0],
        },
    )

    assert row == {
        "name": "ABC Emergency",
        "message": "Information · Incident. Warning area now covers Home: Lane Cove",
        "icon": "mdi:map-marker-alert",
    }


def _recipe_cards() -> list[dict[str, object]]:
    """Return the cards exactly as the documentation publishes them."""
    text = (Path(__file__).parents[1] / "docs" / "activity-timeline.md").read_text()
    block = text.split("## Dashboard card", 1)[1].split("```yaml\n", 1)[1].split("```", 1)[0]
    cards = yaml.safe_load(block)["cards"]
    return cards


async def test_dashboard_recipe_uses_the_created_entities(hass: HomeAssistant, feed: Feed) -> None:
    """The documented cards target real entities and never claim an all-clear."""
    covering, history, _caveat = _recipe_cards()
    entry = _zone_entry(hass)
    await _setup(hass, entry)
    sensor = "binary_sensor.abc_emergency_home_inside_emergency_zone"

    assert history["target"]["entity_id"] == [HOME_ROWS]
    assert hass.states.get(sensor) is not None

    def render() -> str:
        return Template(covering["content"], hass).async_render(parse_result=False)

    assert "No warning area covered Home" in render()
    feed.incidents = [_incident("A", ADVICE, "Lane [Cove] Road")]
    await _poll(hass, entry)
    assert "Advice · Bushfire**: Lane (Cove) Road" in render()
    assert "(https://www.abc.net.au/emergency" in render()
    hass.states.async_set(sensor, "unavailable")
    assert "Coverage of Home is unknown" in render()


async def test_dashboard_card_qualifies_a_retained_warning(hass: HomeAssistant, feed: Feed) -> None:
    """With a partial feed, a kept warning is never shown as current."""
    entry = _zone_entry(hass, position=CANBERRA)
    await _setup(hass, entry)
    covering = _recipe_cards()[0]["content"]

    def render() -> str:
        return Template(covering, hass).async_render(parse_result=False)

    warning = _incident("A", ADVICE, "Lane Cove Road")
    warning["emergencyTimestampPrepared"]["updatedTime"] = dt_util.utcnow().isoformat()
    feed.incidents = [warning]
    await _poll(hass, entry)
    complete = render()
    assert "Lane Cove Road (current)" in complete
    assert "incomplete" not in complete
    assert "current validity unknown" not in complete

    feed.incidents = []
    feed.failing_states = {"act"}
    await _poll(hass, entry)
    partial = render()
    assert "Lane Cove Road (current validity unknown)" in partial
    assert "(current)" not in partial
    assert "Feed incomplete" in partial
    assert "may miss others" in partial

    # Without the state sensor, completeness cannot be confirmed
    hass.states.async_remove("sensor.abc_emergency_home_warning_state")
    assert "Feed incomplete" in render()


@pytest.mark.parametrize(
    ("instance_type", "distance", "expected"),
    [("person", None, True), ("zone", 10.0, True), ("zone", 40.0, False), ("state", None, False)],
)
async def test_documented_distance_filter_never_drops_an_unknown_person_distance(
    hass: HomeAssistant, instance_type: str, distance: float | None, expected: bool
) -> None:
    """A withheld distance must not silently silence a person's alerts."""
    text = (Path(__file__).parents[1] / "docs" / "automations.md").read_text()
    block = text.split("id: abc_emergency_new_incident_close", 1)[1].split("```", 1)[0]
    condition = yaml.safe_load("  - id: x" + block)[0]["condition"][0]["value_template"]
    data = {"instance_type": instance_type, "distance_km": distance}

    rendered = Template(condition, hass).async_render({"trigger": {"event": {"data": data}}})

    assert rendered is expected


def _documented_event_automations() -> list[tuple[str, dict[str, object]]]:
    """Return each published automation that triggers on an integration event."""
    root = Path(__file__).parents[1]
    found: list[tuple[str, dict[str, object]]] = []
    for name in (
        "README.md",
        "docs/automations.md",
        "docs/containment-safety.md",
        "docs/entities.md",
    ):
        for block in re.findall(r"```yaml\n(.*?)```", (root / name).read_text(), re.S):
            if "event_type: abc_emergency_" not in block or "action:" not in block:
                continue
            parsed = yaml.load(block, Loader=_AnyTagLoader)
            if isinstance(parsed, dict):
                parsed = parsed.get("automation", parsed)
            for item in parsed if isinstance(parsed, list) else [parsed]:
                found.append((f"{name}: {item.get('alias')}", item))
    return found


class _AnyTagLoader(yaml.SafeLoader):
    """Read examples that use Home Assistant tags such as !input."""


_AnyTagLoader.add_multi_constructor("!", lambda loader, suffix, node: None)


def test_documented_event_automations_queue_simultaneous_events() -> None:
    """The default "single" mode runs only the first warning of a poll."""
    automations = _documented_event_automations()

    assert len(automations) >= 20
    unsafe = [
        label
        for label, item in automations
        if item.get("mode") != "queued" or item.get("max", 10) < 100
    ]
    assert unsafe == []


@pytest.mark.parametrize("instance_type", [INSTANCE_TYPE_PERSON, INSTANCE_TYPE_ZONE])
async def test_documented_distance_automation_notifies_each_warning(
    hass: HomeAssistant, feed: Feed, instance_type: str
) -> None:
    """Twelve warnings, well within the queue limit, make twelve notifications."""
    if instance_type == INSTANCE_TYPE_PERSON:
        hass.states.async_set(
            "person.alex", "not_home", {"latitude": SYDNEY[0], "longitude": SYDNEY[1]}
        )
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            title="ABC Emergency (Alex)",
            unique_id="abc_emergency_person_alex",
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                CONF_PERSON_ENTITY_ID: "person.alex",
                CONF_PERSON_NAME: "Alex",
            },
        )
        entry.add_to_hass(hass)
    else:
        entry = _zone_entry(hass)
    sent: list[tuple[str, str]] = []

    async def notify(call: ServiceCall) -> None:
        # A real notification takes time; events keep arriving meanwhile
        await asyncio.sleep(0.01)
        sent.append((call.data["title"], call.data["message"]))

    hass.services.async_register("notify", "mobile_app_your_phone", notify)
    await _setup(hass, entry)
    example = next(
        item
        for _label, item in _documented_event_automations()
        if item.get("id") == "abc_emergency_new_incident_close"
    )
    assert await async_setup_component(hass, "automation", {"automation": [example]})
    await hass.async_block_till_done()

    # One headline already ends with a full stop
    feed.incidents = [
        _nearby(_incident(f"W{n:02}", ADVICE, f"Road {n:02}" + ("." if n == 0 else "")))
        for n in range(12)
    ]
    await _poll(hass, entry)
    await hass.async_block_till_done()

    sent.sort(key=lambda item: item[1])
    assert len(sent) == 12
    for number, (title, message) in enumerate(sent):
        # Compare the whole rendered sentence, so no spacing defect can hide
        if instance_type == INSTANCE_TYPE_PERSON:
            # Nothing verified this warning as near, so nothing may say so
            assert title == "INCIDENT: Bushfire"
            assert message == (
                f"Road {number:02}. Distance not given for a person. It can be near or far."
            )
        else:
            assert title == "NEARBY: Bushfire"
            assert re.fullmatch(rf"Road {number:02}\. Only \d+\.\dkm away!", message), repr(message)


def test_event_blueprints_queue_simultaneous_events() -> None:
    """Shipped blueprints queue the warnings of a poll, up to the limit."""
    blueprints = Path(__file__).parents[1] / "blueprints" / "automation"
    triggered = {
        path.name: yaml.load(path.read_text(), Loader=_AnyTagLoader)
        for path in blueprints.glob("*.yaml")
        if "event_type: abc_emergency_" in path.read_text()
    }

    assert len(triggered) >= 4
    unsafe = [
        name
        for name, item in triggered.items()
        if item.get("mode") != "queued" or item.get("max", 10) < 100
    ]
    assert unsafe == []


# The limit must travel with each copied example, so it sits inside the YAML.
QUEUE_WARNING = (
    "# Not every warning is certain to run: Home Assistant refuses runs above max,\n"
    "# and waiting runs are lost at a restart. Check the warning entities too."
)


def _queued_block_identities(block: str) -> tuple[str, ...]:
    """Identify each automation in a block by ID, falling back to its alias."""
    parsed: object = yaml.load(block, Loader=_AnyTagLoader)
    assert isinstance(parsed, dict)
    automations = parsed["automation"]
    assert isinstance(automations, list)
    identities: list[str] = []
    for automation in automations:
        assert isinstance(automation, dict)
        identity = automation.get("id", automation.get("alias"))
        assert isinstance(identity, str)
        identities.append(identity)
    return tuple(sorted(identities))


def test_each_queued_example_states_the_queue_limits() -> None:
    """A copied example or blueprint must not read as lossless."""
    root = Path(__file__).parents[1]
    expected: dict[str, list[tuple[str, ...]]] = {
        "README.md": [("New Emergency Incident",)],
        "docs/automations.md": [
            ("abc_emergency_entered_polygon", "abc_emergency_exited_polygon"),
            ("abc_emergency_entered_watch_and_act",),
            ("abc_emergency_severity_deescalation", "abc_emergency_severity_escalation"),
            ("abc_emergency_containment_comprehensive",),
            ("abc_emergency_new_incident",),
            ("abc_emergency_new_bushfire", "abc_emergency_new_flood", "abc_emergency_new_storm"),
            ("abc_emergency_new_incident_home_only",),
            ("abc_emergency_new_incident_close",),
            ("abc_emergency_serious_incident",),
        ],
        "docs/containment-safety.md": [
            ("abc_emergency_entered_zone",),
            ("abc_emergency_exited_zone",),
            ("abc_emergency_severity_escalated",),
            ("abc_emergency_severity_deescalated",),
            ("abc_emergency_containment_handler",),
            ("abc_emergency_hvac_shutdown",),
        ],
        "docs/entities.md": [("Emergency Escalated While Inside",)],
    }
    queued: dict[str, str] = {}
    for name, identities in expected.items():
        blocks = re.findall(r"```yaml\n(.*?)```", (root / name).read_text(), re.S)
        actual: list[tuple[str, ...]] = []
        for index, block in enumerate(blocks):
            assert "abc_emergency_dad_entered_zone" not in block, name
            # Reject withdrawn standalone reminders regardless of their queue mode.
            assert not re.search(r"event_type:[ \t]*['\"]?abc_emergency_inside_polygon\b", block), (
                name
            )
            if "event_type: abc_emergency_" in block and "mode: queued" in block:
                actual.append(_queued_block_identities(block))
                queued[f"{name}: YAML block {index + 1}"] = block
        assert sorted(actual) == sorted(identities), name

    blueprint_names: list[str] = []
    for path in (root / "blueprints" / "automation").glob("*.yaml"):
        block = path.read_text()
        assert "abc_emergency_dad_entered_zone" not in block, path.name
        if "event_type: abc_emergency_" in block and "mode: queued" in block:
            blueprint_names.append(path.name)
            queued[path.name] = block
    assert sorted(blueprint_names) == [
        "abc_emergency_entered_zone.yaml",
        "abc_emergency_exited_zone.yaml",
        "abc_emergency_periodic_zone_reminder.yaml",
        "abc_emergency_severity_escalation.yaml",
    ]

    # Keep the same queue checks on the withdrawn #154 copy too.
    historical_path = root / "tests/fixtures/withdrawn_dad_entered.txt"
    historical = historical_path.read_text()
    assert "id: abc_emergency_dad_entered_zone" in historical
    assert "event_type: abc_emergency_entered_polygon" in historical
    assert "mode: queued" in historical
    queued[historical_path.name] = historical
    for label, block in queued.items():
        lines = "\n".join(line.strip() for line in block.splitlines())
        assert QUEUE_WARNING in lines, label


def test_queue_guidance_makes_no_delivery_promise() -> None:
    """The guide names both ways a queued warning is lost."""
    root = Path(__file__).parents[1]
    guide = (root / "docs" / "automations.md").read_text()
    section = " ".join(
        guide.split("### Several events at once", 1)[1].split("\n### ", 1)[0].split()
    )

    assert "not a delivery guarantee" in section
    assert "refuses each new run while 100 are running or waiting" in section
    assert "restart" in section and "turned off" in section and "reload" in section
    assert "no longer drop" not in (root / "CHANGELOG.md").read_text()


@pytest.mark.parametrize(("turn_off", "expected"), [(False, 100), (True, 0)])
async def test_queued_example_is_not_lossless(
    hass: HomeAssistant, turn_off: bool, expected: int
) -> None:
    """The documented queue refuses overflow and loses what waits when stopped."""
    release = asyncio.Event()
    sent: list[str] = []

    async def notify(call: ServiceCall) -> None:
        await release.wait()
        sent.append(call.data["message"])

    hass.services.async_register("notify", "mobile_app_your_phone", notify)
    example = next(
        item
        for _label, item in _documented_event_automations()
        if item.get("id") == "abc_emergency_new_incident_close"
    )
    assert await async_setup_component(hass, "automation", {"automation": [example]})
    await hass.async_block_till_done()

    for number in range(105):
        hass.bus.async_fire(
            "abc_emergency_new_incident",
            {"instance_type": "person", "distance_km": None, "headline": str(number)},
        )
    # Let every trigger join the queue while the first notification is still busy
    for _ in range(10):
        await asyncio.sleep(0)
    if turn_off:
        await hass.services.async_call(
            "automation", "turn_off", {"entity_id": "all"}, blocking=True
        )
    release.set()
    await hass.async_block_till_done()

    assert len(sent) == expected


def _documented_recorder_filter(index: int = 0) -> dict[str, object]:
    """Read a Recorder example exactly as published."""
    text = (Path(__file__).parents[1] / "docs" / "activity-timeline.md").read_text()
    blocks = [b for b in re.findall(r"```yaml\n(.*?)```", text, re.S) if b.startswith("recorder:")]
    return yaml.safe_load(blocks[index])["recorder"]


def _custom_recorder_filter(index: int, keep_anchor: bool) -> dict[str, object]:
    """Adapt the examples to test custom anchor and unrelated-entity choices."""
    config = _documented_recorder_filter(index)
    anchor = "sensor.abc_emergency_alex_warning_activity"
    entities = config["include"]["entities"]
    if index == 1:
        # An installation-specific entity alongside the zone examples.
        entities.append("sensor.unrelated")
    if keep_anchor and anchor not in entities:
        entities.append(anchor)
    elif not keep_anchor and anchor in entities:
        entities.remove(anchor)
        if not entities:
            del config["include"]
    return config


def _recorded_entity_ids(hass: HomeAssistant) -> set[str]:
    with session_scope(hass=hass, read_only=True) as session:
        return {
            row[0]
            for row in session.query(StatesMeta.entity_id).join(
                States, States.metadata_id == StatesMeta.metadata_id
            )
        }


@pytest.mark.parametrize(
    ("recorder_config", "rows_survive", "as_published_zone_allowlist"),
    [
        (_documented_recorder_filter(), True, False),
        (_custom_recorder_filter(0, keep_anchor=False), False, False),
        (_custom_recorder_filter(1, keep_anchor=True), True, False),
        (_custom_recorder_filter(1, keep_anchor=False), False, False),
        (_documented_recorder_filter(1), False, True),
    ],
    ids=[
        "published-exclude-keeps-anchor",
        "custom-exclude-anchor",
        "custom-allowlist-keeps-anchor",
        "custom-allowlist-no-person-anchor",
        "published-zone-only-allowlist",
    ],
)
async def test_documented_recorder_filter_keeps_activity_only_with_the_anchor(
    hass: HomeAssistant,
    recorder_mock: Recorder,
    feed: Feed,
    rows: Rows,
    rows_survive: bool,
    as_published_zone_allowlist: bool,
) -> None:
    """Recorder drops an event whose entity_id it does not record."""
    hass.states.async_set(
        "person.alex", "not_home", {"latitude": SYDNEY[0], "longitude": SYDNEY[1]}
    )
    hass.states.async_set("sensor.unrelated", "1")
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="ABC Emergency (Alex)",
        unique_id="abc_emergency_person_alex",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: "person.alex",
            CONF_PERSON_NAME: "Alex",
        },
    )
    entry.add_to_hass(hass)
    zone = _zone_entry(hass)
    await _setup(hass, entry, zone)
    sightings: list[Event] = []

    @callback
    def capture(event: Event) -> None:
        if event.data["config_entry_id"] == entry.entry_id:
            sightings.append(event)

    for suffix in ("incident", "bushfire", "bush_fire"):
        hass.bus.async_listen(f"abc_emergency_new_{suffix}", capture)
    hass.states.async_set("sensor.unrelated", "2")
    feed.incidents = [_nearby(_incident("A", ADVICE, "Lane Cove Road"))]
    if as_published_zone_allowlist:
        spaced_label = _nearby(_incident("B", ADVICE, "Second Road"))
        # Only the feed label differs; cardBody.type is unchanged.
        spaced_label["eventLabelPrepared"] = {"icon": "fire", "labelText": "Bush Fire"}
        feed.incidents.append(spaced_label)
    await _poll(hass, entry)
    await _poll(hass, zone)
    anchor = "sensor.abc_emergency_alex_warning_activity"

    found = await rows(anchor)
    recorded = await recorder_mock.async_add_executor_job(_recorded_entity_ids, hass)

    assert len(found) == (1 if rows_survive else 0)
    assert len(sightings) == 2 * len(feed.incidents)
    assert all(event.data.get("entity_id") == anchor for event in sightings)
    persisted = await recorder_mock.async_add_executor_job(_stored_events, hass)
    person_events = [
        (kind, payload)
        for kind, data in persisted
        if (payload := json.loads(data)).get("instance_type") == "person"
    ]
    if rows_survive:
        assert all(payload["entity_id"] == anchor for _, payload in person_events)
        assert sorted(kind for kind, _ in person_events if "_new_" in kind) == sorted(
            event.event_type for event in sightings
        )
    else:
        assert person_events == []
    # Nothing that locates the person is recorded, and other entities still are
    live = {e for e in hass.states.async_entity_ids() if "alex" in e and e != anchor}
    assert {e.split(".")[0] for e in live} >= {"person", "sensor", "binary_sensor", "geo_location"}
    assert {e for e in recorded if "alex" in e} == ({anchor} if rows_survive else set())
    zone_nearest = "sensor.abc_emergency_home_nearest_incident"
    assert ("sensor.unrelated" in recorded) is not as_published_zone_allowlist
    if as_published_zone_allowlist:
        assert hass.states.get(anchor).state == "Event log"
        assert {entity_id for entity_id in recorded if ".abc_emergency_home_" in entity_id} == {
            zone_nearest,
            HOME_ROWS,
        }
        assert len(await rows(HOME_ROWS)) == 2
        # A disabled anchor cannot provide a link. The live events must still fire,
        # and Recorder will keep the unlinked sightings even with this allowlist.
        er.async_get(hass).async_update_entity(anchor, disabled_by=er.RegistryEntryDisabler.USER)
        await hass.async_block_till_done()
        feed.incidents = [_nearby(_incident("C", ADVICE, "Third Road"))]
        other = _nearby(_incident("D", ADVICE, "Fourth Road"))
        other["eventLabelPrepared"] = {"icon": "fire", "labelText": "Bush Fire"}
        feed.incidents.append(other)
        await _poll(hass, entry)
        await async_wait_recording_done(hass)
        assert len(sightings) == 8
        assert all("entity_id" not in event.data for event in sightings[4:])
        persisted = await recorder_mock.async_add_executor_job(_stored_events, hass)
        observations = [
            (event_type, payload)
            for event_type, data in persisted
            if event_type.startswith("abc_emergency_new_")
            and (payload := json.loads(data)).get("instance_type") == "person"
        ]
        assert len(observations) == 4
        assert {(event_type, payload["event_type"]) for event_type, payload in observations} == {
            ("abc_emergency_new_incident", "Bushfire"),
            ("abc_emergency_new_bushfire", "Bushfire"),
            ("abc_emergency_new_incident", "Bush Fire"),
            ("abc_emergency_new_bush_fire", "Bush Fire"),
        }
        assert all("entity_id" not in payload for _, payload in observations)

        guide = (Path(__file__).parents[1] / "docs" / "activity-timeline.md").read_text()
        privacy_guide = guide.split("### Keep a person's history out of the Recorder", 1)[1]
        assert all(f"`{event_type}`" in privacy_guide for event_type, _ in observations)
    hour = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    for number in range(12):
        do_adhoc_statistics(hass, start=hour + timedelta(minutes=5 * number))
    await async_wait_recording_done(hass)
    for period in ("5minute", "hour"):
        assert (
            await recorder_mock.async_add_executor_job(_statistic_rows, hass, hour, period, live)
            == set()
        )
        if as_published_zone_allowlist:
            assert await recorder_mock.async_add_executor_job(
                _statistic_rows, hass, hour, period, {zone_nearest}
            ) == {zone_nearest}


def test_privacy_guidance_discloses_long_term_statistics() -> None:
    """Exclusion and purge must not read as deleting statistics already kept."""
    text = (Path(__file__).parents[1] / "docs" / "activity-timeline.md").read_text()
    section = " ".join(
        text.split("### Long-term statistics stay until you delete them", 1)[-1]
        .split("\n## ", 1)[0]
        .split()
    )

    assert "never deletes long-term statistics" in section
    assert "stops new sensor samples" in section
    assert "five-minute" in section and "hourly" in section
    assert "no new statistics are made" not in " ".join(text.split())
    assert "Delete selected statistics" in section
    assert "sensor.abc_emergency_alex_nearest_incident" in section
    assert "backups" in section and "cannot be undone" in section
    recorder_guide = (Path(__file__).parents[1] / "docs" / "recorder-history.md").read_text()
    assert "Home Assistant Core 2026.2.3 and 2026.10.4" in recorder_guide
    assert "Long-term statistics are not removed by normal retention" in recorder_guide
    assert "short-term statistics can be removed by Recorder purge" in recorder_guide
    assert "long-term statistics stop for every" not in " ".join(text.split())


def _statistic_rows(hass: HomeAssistant, start: datetime, period: str, ids: set[str]) -> set[str]:
    """Return which of these entities have statistics of this period."""
    return set(statistics_during_period(hass, start, None, ids, period, None, {"mean"}))


async def test_purge_keeps_long_term_statistics_until_they_are_cleared(
    hass: HomeAssistant,
    recorder_mock: Recorder,
    feed: Feed,
    freezer: FrozenDateTimeFactory,
    hass_ws_client: Callable[..., Awaitable[MockHAClientWebSocket]],
) -> None:
    """Only the statistics deletion removes a person's recorded distances."""
    hass.states.async_set(
        "person.alex", "not_home", {"latitude": SYDNEY[0], "longitude": SYDNEY[1]}
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="ABC Emergency (Alex)",
        unique_id="abc_emergency_person_alex",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: "person.alex",
            CONF_PERSON_NAME: "Alex",
        },
    )
    entry.add_to_hass(hass)
    feed.incidents = [_nearby(_incident("A", ADVICE, "Lane Cove Road"))]
    await _setup(hass, entry)
    await async_wait_recording_done(hass)
    hour = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    for number in range(12):
        do_adhoc_statistics(hass, start=hour + timedelta(minutes=5 * number))
    await async_wait_recording_done(hass)

    sensors = {e for e in hass.states.async_entity_ids("sensor") if "alex" in e}

    async def rows_of(period: str) -> set[str]:
        return await recorder_mock.async_add_executor_job(
            _statistic_rows, hass, hour, period, sensors
        )

    # Sign in before the clock moves past the access token
    client = await hass_ws_client(hass)

    kept = await rows_of("hour")
    assert "sensor.abc_emergency_alex_nearest_incident" in kept
    assert await rows_of("5minute") == kept

    freezer.move_to(hour + timedelta(hours=2))
    for action, data in (
        ("purge_entities", {"entity_globs": ["*.*"], "keep_days": 0}),
        ("purge", {"keep_days": 0}),
    ):
        await hass.services.async_call("recorder", action, data, blocking=True)
        await async_wait_purge_done(hass)

    assert await rows_of("5minute") == set()
    assert await rows_of("hour") == kept

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert await rows_of("hour") == kept

    await client.send_json_auto_id(
        {"type": "recorder/clear_statistics", "statistic_ids": sorted(kept)}
    )
    assert (await client.receive_json())["success"]
    await async_wait_recording_done(hass)

    assert await rows_of("hour") == set()
