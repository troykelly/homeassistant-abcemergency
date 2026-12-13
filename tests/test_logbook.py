"""Native Activity rows for containment transitions (issue #151).

Every test sets up the integration against the real Home Assistant recorder and
logbook, feeds it synthetic API responses, and reads the rows back through the
``logbook/get_events`` websocket command that Activity itself uses.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Generator
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.db_schema import EventData, Events, EventTypes
from homeassistant.components.recorder.util import session_scope
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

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


@pytest.mark.parametrize("instance_type", [INSTANCE_TYPE_PERSON, INSTANCE_TYPE_ZONE])
async def test_recorder_never_holds_person_coordinates(
    hass: HomeAssistant, recorder_mock: Recorder, feed: Feed, instance_type: str
) -> None:
    """A stored event outlives entity purge and entry removal, so it must be safe."""
    # Digits that no synthetic incident shares
    position = (-33.8712345, 151.2054321)
    if instance_type == INSTANCE_TYPE_PERSON:
        hass.states.async_set(
            "person.alex", "not_home", {"latitude": position[0], "longitude": position[1]}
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
        entry = _zone_entry(hass, position=position)
    live: list[Event] = []
    for name in ("entered", "inside", "exited"):
        hass.bus.async_listen(f"abc_emergency_{name}_polygon", live.append)
    hass.bus.async_listen("abc_emergency_containment_severity_changed", live.append)
    new: list[Event] = []
    hass.bus.async_listen("abc_emergency_new_incident", new.append)
    await _setup(hass, entry)
    for incidents in (
        [_nearby(_incident("A", ADVICE, "Lane Cove Road"))],
        [_nearby(_incident("A", WATCH, "Lane Cove Road"))],
        [],
    ):
        feed.incidents = incidents
        await _poll(hass, entry)

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.services.async_call(
        "recorder",
        "purge_entities",
        {"entity_globs": ["*.*"], "keep_days": 0},
        blocking=True,
    )
    await async_wait_recording_done(hass)
    stored = await recorder_mock.async_add_executor_job(_stored_events, hass)

    transitions = {event.event_type for event in live}
    assert len(transitions) == 4
    assert transitions <= {event_type for event_type, _data in stored}
    expected = (None, None) if instance_type == INSTANCE_TYPE_PERSON else position
    for event in live:
        assert (event.data["monitored_latitude"], event.data["monitored_longitude"]) == expected
    if instance_type == INSTANCE_TYPE_PERSON:
        recorded = " ".join(data for _event_type, data in stored)
        assert "8712345" not in recorded
        assert "2054321" not in recorded
    # Exact distance and bearing to a known incident point give the position back.
    assert len(new) == 1
    for event_type, data in stored:
        if event_type.startswith("abc_emergency_new_"):
            payload = json.loads(data)
            exact = instance_type == INSTANCE_TYPE_ZONE
            assert (payload["bearing"] is not None) is exact
            # The incident is 2 to 8 km away; a person gets only its band.
            assert (payload["distance_km"] in (1.0, 5.0)) is not exact
            assert payload["direction"]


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
    cards = yaml.safe_load(text.split("```yaml\n", 1)[1].split("```", 1)[0])["cards"]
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
