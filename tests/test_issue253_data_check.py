"""The Data Check entity says if the last check read all the data (#253, #485).

Every case loads real config entries. Only the ABC client is synthetic. After
each step the status is compared with the entities that already exist.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Generator
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import (
    CONF_LATITUDE,
    CONF_LONGITUDE,
    EVENT_HOMEASSISTANT_START,
    EntityCategory,
    Platform,
)
from homeassistant.core import (
    CoreState,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import (
    AddEntitiesCallback,
    EntityPlatform,
    async_get_platforms,
)
from homeassistant.helpers.translation import async_get_translations
from homeassistant.loader import DATA_CUSTOM_COMPONENTS
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_test_home_assistant,
)

from custom_components.abcemergency import binary_sensor, sensor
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
from custom_components.abcemergency.coverage_status import Coverage
from custom_components.abcemergency.data_check import current_data_check
from custom_components.abcemergency.diagnostics import async_get_config_entry_diagnostics
from custom_components.abcemergency.exceptions import (
    ABCEmergencyAPIError,
    ABCEmergencyConnectionError,
)

SYDNEY = (-33.8688, 151.2093)
ALBURY = (-36.0737, 146.9135)
AUCKLAND = (-36.8485, 174.7633)
PERSON = "person.alex"
KINDS = (INSTANCE_TYPE_STATE, INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON)
COUNTS = (
    "incidents_total",
    "incidents_nearby",
    "bushfires",
    "floods",
    "storms",
    "emergency_warnings",
    "watch_and_acts",
    "advices",
)
BASE_STATES = ["starting", "complete", "incomplete", "failed", "stale"]
ROOT = Path(__file__).parents[1] / "custom_components" / "abcemergency"

type Row = dict[str, object]


def _emergency(
    emergency_id: str = "SYN-1", at: tuple[float, float] = SYDNEY, text: str = "Advice"
) -> Row:
    level = {"Advice": "moderate", "Emergency": "extreme"}[text]
    return {
        "id": emergency_id,
        "headline": "Synthetic fire",
        "to": f"/emergency/warning/{emergency_id}",
        "alertLevelInfoPrepared": {"text": text, "level": level, "style": level},
        "emergencyTimestampPrepared": {
            "date": "2026-01-27T05:00:00+00:00",
            "formattedTime": "4:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": "2026-01-27T05:00:00+00:00",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bushfire", "size": "1 ha", "status": "Going", "source": "x"},
        "geometry": {
            "type": "GeometryCollection",
            "geometries": [{"type": "Point", "coordinates": [at[1], at[0]]}],
        },
    }


def _response(*rows: Row) -> Row:
    return {
        "emergencies": list(rows),
        "features": [],
        "mapBound": [[140.0, -38.0], [154.0, -28.0]],
        "stateName": "nsw",
        "incidentsNumber": len(rows),
        "stateCount": len(rows),
    }


# A record with no identifier cannot be read.
MALFORMED = _emergency("")


class Feed:
    """Synthetic answers by state code. An exception is raised, a gate is awaited."""

    def __init__(self) -> None:
        self.answers: dict[str, Row | Exception] = {}
        self.gate: asyncio.Event | None = None
        self.calls = 0

    async def fetch(self, state: str) -> Row:
        self.calls += 1
        answer = self.answers.get(state, _response() | {"stateName": state})
        if self.gate is not None:
            await self.gate.wait()
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def feed() -> Generator[Feed]:
    """Patch the ABC client with a synthetic feed."""
    synthetic = Feed()
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = AsyncMock(side_effect=synthetic.fetch)
        yield synthetic


def _entry(kind: str, *, state: str = "nsw", at: tuple[float, float] = SYDNEY) -> MockConfigEntry:
    data: dict[str, object] = {CONF_INSTANCE_TYPE: kind}
    if kind == INSTANCE_TYPE_STATE:
        data[CONF_STATE] = state
    elif kind == INSTANCE_TYPE_ZONE:
        data |= {CONF_ZONE_NAME: "Home", CONF_LATITUDE: at[0], CONF_LONGITUDE: at[1]}
    else:
        data |= {CONF_PERSON_ENTITY_ID: PERSON, CONF_PERSON_NAME: "Alex"}
    return MockConfigEntry(domain=DOMAIN, version=3, title=f"ABC {kind} {state}", data=data)


def _place(hass: HomeAssistant, at: tuple[float, float] | None) -> None:
    attributes = {} if at is None else {"latitude": at[0], "longitude": at[1]}
    hass.states.async_set(PERSON, "not_home", attributes)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()


def _find(hass: HomeAssistant, entry: MockConfigEntry, key: str, domain: str = "sensor") -> State:
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{key}")
    assert entity_id is not None, key
    state: State | None = hass.states.get(entity_id)
    assert state is not None, key
    return state


def _status(hass: HomeAssistant, entry: MockConfigEntry) -> tuple[str, object]:
    """Return the status and reason, after comparing them with the other entities."""
    status = _find(hass, entry, "data_check")
    result = (status.state, status.attributes.get("reason"))
    if entry.state is not ConfigEntryState.LOADED or status.state == "stale":
        return result
    located = entry.data[CONF_INSTANCE_TYPE] != INSTANCE_TYPE_STATE
    counts = [
        _find(hass, entry, key).state for key in COUNTS if located or key != "incidents_nearby"
    ]
    alerts = [
        state.state
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if item.domain == "binary_sensor" and (state := hass.states.get(item.entity_id))
    ]
    assert len(alerts) == (8 if located else 4)
    if status.state == "complete":
        assert all(count.isdecimal() for count in counts)
        assert set(alerts) <= {"on", "off"}
    else:
        assert "0" not in counts
        assert "off" not in alerts
    if status.state in ("failed", "location_not_checked") and result[1] != "outside_area":
        assert set(counts) | set(alerts) == {"unavailable"}
    if located:
        warning = _find(hass, entry, "warning_state").attributes
        both = warning["feed_complete"] and warning["location_available"]
        assert both is (status.state == "complete")
        if result[1] in ("no_location", "location_changed"):
            assert warning["location_available"] is False
        if status.state == "incomplete" or result[1] == "outside_area":
            assert (warning["location_available"], warning["feed_complete"]) == (True, False)
    return result


@pytest.mark.parametrize("kind", KINDS)
async def test_complete_empty_and_with_warnings(hass: HomeAssistant, feed: Feed, kind: str) -> None:
    """The status is the same with and without warnings: it is not about risk."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    await _setup(hass, entry)
    assert _status(hass, entry) == ("complete", None)
    assert _find(hass, entry, "incidents_total").state == "0"

    feed.answers["nsw"] = _response(_emergency(text="Emergency"))
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "metadata",
    [{"stateCount": 9}, {"incidentsNumber": 9}, {"stateName": "vic"}, {}, {"stateName": "nsw"}],
)
async def test_unverified_response_cannot_clear_warnings(
    hass: HomeAssistant, feed: Feed, kind: str, metadata: Row
) -> None:
    """Neither first load nor a later gap can prove a negative (#253, #485)."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    changes = async_capture_events(hass, "abc_emergency_containment_severity_changed")

    contradiction = metadata if metadata not in ({}, {"stateName": "nsw"}) else {"stateCount": 9}

    def unverified(*cards: Row) -> Row:
        response = _response(*cards)
        if metadata == contradiction:
            return response | metadata
        return {key: response[key] for key in ("emergencies", "features")} | metadata

    feed.answers["nsw"] = _response() | contradiction
    await _setup(hass, entry)
    assert _status(hass, entry) == ("incomplete", None)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data.feed_incomplete
    assert coordinator.data.last_successful_feed_check is None
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "unavailable"

    feed.answers["nsw"] = _response(_emergency(text="Emergency")) | contradiction
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("incomplete", None)
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"

    card = _emergency(text="Emergency")
    card["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[151, -33], [152, -33], [152, -34], [151, -34], [151, -33]]],
    }
    feed.answers["nsw"] = _response(card)
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)
    checked = coordinator.data.last_successful_feed_check
    assert checked is not None
    if kind != INSTANCE_TYPE_STATE:
        assert _find(hass, entry, "inside_emergency_warning", "binary_sensor").state == "on"
    lower = dict(card, alertLevelInfoPrepared={"text": "Advice", "level": "moderate"})
    feed.answers["nsw"] = unverified(lower)
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("incomplete", None)
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
    feed.answers["nsw"] = unverified()
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("incomplete", None)
    assert coordinator.data.last_successful_feed_check == checked
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
    assert not exits and not changes
    await _refresh(hass, entry)
    assert coordinator.data.last_successful_feed_check == checked
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
    assert not exits and not changes

    feed.answers["nsw"] = _response()
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)
    assert coordinator.data.last_successful_feed_check > checked
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "off"
    assert _find(hass, entry, "incidents_total").state == "0"
    assert len(exits) == int(kind != INSTANCE_TYPE_STATE)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("metadata", "first_complete"),
    [
        pytest.param(
            {"stateName": "nsw", "stateCount": 9, "incidentsNumber": 1}, False, id="count-mismatch"
        ),
        pytest.param({"stateName": "vic"}, False, id="wrong-scope"),
        pytest.param({"stateCount": None}, False, id="invalid-count"),
        pytest.param({"stateName": "nsw"}, False, id="partial-scope"),
        pytest.param({"stateCount": 1}, False, id="partial-count"),
        pytest.param({"incidentsNumber": 9}, False, id="wrong-total"),
        pytest.param(
            {"stateName": "nsw", "stateCount": 1, "incidentsNumber": 1}, True, id="verified"
        ),
    ],
)
async def test_scope_metadata_history_blocks_metadata_free_clear(
    hass: HomeAssistant, feed: Feed, kind: str, metadata: Row, first_complete: bool
) -> None:
    """Only verified coverage can clear an observed warning after metadata appears."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    card = _emergency(text="Emergency")
    card["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[151, -33], [152, -33], [152, -34], [151, -34], [151, -33]]],
    }
    feed.answers["nsw"] = {"emergencies": [card], "features": []} | metadata
    await _setup(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    checked = coordinator.data.last_successful_feed_check
    assert _find(hass, entry, "data_check").state == (
        "complete" if first_complete else "incomplete"
    )
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
    if kind != INSTANCE_TYPE_STATE:
        assert _find(hass, entry, "inside_emergency_warning", "binary_sensor").state == "on"

    feed.answers["nsw"] = {"emergencies": [], "features": []}
    for _ in range(2):
        await _refresh(hass, entry)
        assert coordinator.data.last_successful_feed_check == checked
        assert coordinator.data.feed_incomplete
        assert _status(hass, entry) == ("incomplete", None)
        assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
        assert not exits

    feed.answers["nsw"] = _response()
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)
    assert coordinator.data.last_successful_feed_check is not None
    assert checked is None or coordinator.data.last_successful_feed_check > checked
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "off"
    assert len(exits) == int(kind != INSTANCE_TYPE_STATE)


@pytest.mark.parametrize("kind", KINDS)
async def test_missing_scope_after_reload(hass: HomeAssistant, feed: Feed, kind: str) -> None:
    """A new coordinator must not treat a downgraded feed as legacy (#253, #485)."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    card = _emergency(text="Emergency")
    card["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[151, -33], [152, -33], [152, -34], [151, -34], [151, -33]]],
    }
    feed.answers["nsw"] = _response(card)
    await _setup(hass, entry)
    previous = hass.data[DOMAIN][entry.entry_id]
    checked = previous.data.last_successful_feed_check
    assert checked is not None
    assert _status(hass, entry) == ("complete", None)
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
    feed.answers["nsw"] = {"emergencies": [], "features": [], "incidentsNumber": 0}
    await _refresh(hass, entry)
    assert previous.data.last_successful_feed_check == checked
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
    assert _status(hass, entry) == ("incomplete", None)

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    current = hass.data[DOMAIN][entry.entry_id]
    assert current is not previous
    assert _status(hass, entry) == ("incomplete", None)
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "unavailable"
    assert _find(hass, entry, "incidents_total").state == "unknown"
    assert current.data.last_successful_feed_check is None
    assert current.data.feed_incomplete
    assert not exits

    feed.answers["nsw"] = _response()
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)
    assert current.data.last_successful_feed_check > checked
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "off"


@pytest.mark.parametrize("kind", KINDS)
async def test_scope_only_checkpoint_on_restart(
    hass: HomeAssistant, feed: Feed, kind: str, hass_storage: dict[str, object]
) -> None:
    """Even an empty search can establish the contract without any new IDs."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    key = f"{DOMAIN}_seen_incidents_{entry.entry_id}"
    legacy = {"emergencies": [], "features": [], "incidentsNumber": 0}
    feed.answers["nsw"] = legacy
    await _setup(hass, entry)
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "off"
    feed.answers["nsw"] = _response()
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    saved = hass_storage[key]
    assert isinstance(saved, dict) and saved["data"]["scope_required"] == []
    # Simulate cold setup with only the persisted history and no live coordinator.
    hass.set_state(CoreState.starting)
    feed.answers["nsw"] = legacy
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _status(hass, entry) == ("incomplete", None)
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "unavailable"


@pytest.mark.parametrize("kind", KINDS)
async def test_scope_contract_survives_core_stop(
    hass: HomeAssistant, feed: Feed, kind: str
) -> None:
    """A normal Core stop must retain the feed contract without unloading the entry."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    card = _emergency(text="Emergency")
    card["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[151, -33], [152, -33], [152, -34], [151, -34], [151, -33]]],
    }
    feed.answers["nsw"] = _response(card)
    await _setup(hass, entry)
    assert _status(hass, entry) == ("complete", None)
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
    assert hass.data[DOMAIN][entry.entry_id].data.last_successful_feed_check is not None
    await hass.async_stop()
    assert entry.state is ConfigEntryState.LOADED

    feed.answers["nsw"] = {"emergencies": [], "features": []}
    async with async_test_home_assistant(initial_state=CoreState.starting) as restarted:
        restarted.data.pop(DATA_CUSTOM_COMPONENTS)
        _place(restarted, SYDNEY)
        cold_entry = MockConfigEntry(
            domain=DOMAIN,
            version=entry.version,
            title=entry.title,
            data=dict(entry.data),
            entry_id=entry.entry_id,
        )
        exits = async_capture_events(restarted, "abc_emergency_exited_polygon")
        await _setup(restarted, cold_entry)
        try:
            data = restarted.data[DOMAIN][entry.entry_id].data
            assert (
                _find(restarted, cold_entry, "emergency_warning", "binary_sensor").state
                == "unavailable"
            )
            assert _status(restarted, cold_entry) == ("incomplete", None)
            assert _find(restarted, cold_entry, "incidents_total").state == "unknown"
            assert data.last_successful_feed_check is None
            assert data.feed_incomplete
            assert not exits
        finally:
            restarted.set_state(CoreState.running)
            await restarted.async_stop()


@pytest.mark.parametrize("kind", KINDS)
async def test_absent_scope_metadata_preserves_existing_entity_contract(
    hass: HomeAssistant, feed: Feed, kind: str
) -> None:
    """Missing optional metadata is not evidence that records were omitted."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    feed.answers["nsw"] = {"emergencies": [], "features": []}
    await _setup(hass, entry)
    assert _find(hass, entry, "data_check").state == "incomplete"
    assert not hass.data[DOMAIN][entry.entry_id].data.feed_incomplete
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "off"
    assert _find(hass, entry, "incidents_total").state == "0"


async def test_state_entry_with_every_alert_on_still_reports_its_check(
    hass: HomeAssistant, feed: Feed
) -> None:
    """#485: with all four alerts on, only this entity can show a complete check."""
    entry = _entry(INSTANCE_TYPE_STATE)
    feed.answers["nsw"] = _response(_emergency(text="Emergency"))
    await _setup(hass, entry)
    alerts = ("active_alert", "emergency_warning", "watch_and_act", "advice")
    assert {_find(hass, entry, key, "binary_sensor").state for key in alerts} == {"on"}
    assert _status(hass, entry) == ("complete", None)

    feed.answers["nsw"] = _response(_emergency(text="Emergency"), MALFORMED)
    await _refresh(hass, entry)
    assert {_find(hass, entry, key, "binary_sensor").state for key in alerts} == {"on"}
    assert _status(hass, entry) == ("incomplete", None)


@pytest.mark.parametrize(
    "metadata",
    [
        {"stateName": "vic", "stateCount": 25},
        {"stateName": "vic", "stateCount": 1},
        {"stateName": "nsw", "stateCount": 25},
        {"stateName": "nsw"},
        {"stateCount": 1},
        {"stateName": "nsw", "stateCount": True},
        {"stateName": "nsw", "stateCount": 1, "incidentsNumber": False},
        {"stateName": "nsw", "stateCount": 1, "incidentsNumber": 2},
        {"stateName": "nsw", "stateCount": 1, "incidentsNumber": None},
    ],
)
async def test_state_check_needs_matching_scope_and_count(
    hass: HomeAssistant, feed: Feed, metadata: Row
) -> None:
    """The same warning remains visible with and without proof of coverage."""
    entry = _entry(INSTANCE_TYPE_STATE)
    response = _response(_emergency(text="Emergency"))
    feed.answers["nsw"] = response
    await _setup(hass, entry)
    assert _status(hass, entry) == ("complete", None)

    unverified = {
        key: value for key, value in response.items() if key not in {"stateName", "stateCount"}
    }
    feed.answers["nsw"] = unverified | metadata
    await _refresh(hass, entry)
    alerts = ("active_alert", "emergency_warning", "watch_and_act", "advice")
    assert {_find(hass, entry, key, "binary_sensor").state for key in alerts} == {"on"}
    assert _find(hass, entry, "data_check").state == "incomplete"


@pytest.mark.parametrize("kind", KINDS)
async def test_advisory_zero_search_count(hass: HomeAssistant, feed: Feed, kind: str) -> None:
    """#500: valid cards beat an advisory zero, but not missing or malformed cards."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    response = _response(_emergency(text="Emergency")) | {"incidentsNumber": 0}
    feed.answers["nsw"] = response
    await _setup(hass, entry)

    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert _status(hass, entry) == ("complete", None)
    assert not coordinator.data.feed_incomplete
    checked = coordinator.data.last_successful_feed_check
    assert checked is not None
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"

    for partial in (
        response | {"stateCount": 2},
        response | {"stateCount": 0},
        response | {"emergencies": [MALFORMED, _emergency("SYN-2")]},
        response | {"emergencies": []},
    ):
        feed.answers["nsw"] = partial
        await _refresh(hass, entry)
        assert _status(hass, entry) == ("incomplete", None)
        assert coordinator.data.feed_incomplete
        assert coordinator.data.last_successful_feed_check == checked
        assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"

    feed.answers["nsw"] = _response()
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)
    assert not coordinator.data.feed_incomplete
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "off"


@pytest.mark.parametrize("kind", [INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON])
async def test_location_check_needs_matching_state_scope(
    hass: HomeAssistant, feed: Feed, kind: str
) -> None:
    """An unrelated response cannot prove coverage for a location either."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    response = _response(_emergency(text="Emergency"))
    feed.answers["nsw"] = response | {"stateName": "vic", "stateCount": 25}
    await _setup(hass, entry)
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
    assert _find(hass, entry, "data_check").state == "incomplete"

    feed.answers["nsw"] = response
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)


@pytest.mark.parametrize("legacy_state", ["nsw", "vic"])
async def test_mixed_border_contracts(hass: HomeAssistant, feed: Feed, legacy_state: str) -> None:
    """A verified neighbour must not make a legacy search authoritative or disable it."""
    entry = _entry(INSTANCE_TYPE_ZONE, at=ALBURY)
    legacy = {"emergencies": [], "features": [], "incidentsNumber": 0}
    feed.answers[legacy_state] = legacy
    await _setup(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert _find(hass, entry, "data_check").state == "incomplete"
    assert _find(hass, entry, "incidents_total").state == "0"
    assert not coordinator.data.feed_incomplete
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "off"
    checked = coordinator.data.last_successful_feed_check
    assert checked is not None
    feed.answers["vic" if legacy_state == "nsw" else "nsw"] = legacy
    await _refresh(hass, entry)
    assert coordinator.data.feed_incomplete
    assert coordinator.data.last_successful_feed_check == checked
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "unavailable"


async def test_state_count_excludes_border_cards(hass: HomeAssistant, feed: Feed) -> None:
    """A matching raw count does not prove how many cards belong to NSW."""
    entry = _entry(INSTANCE_TYPE_STATE)
    response = _response(_emergency("NSW", text="Emergency"), _emergency("VIC"))
    features = [
        {
            "type": "Feature",
            "id": key,
            "properties": {"id": key, "state": key.lower()},
            "geometry": {"type": "Point", "coordinates": [151.0, -33.0]},
        }
        for key in ("NSW", "VIC")
    ]
    response["features"] = features
    feed.answers["nsw"] = response
    await _setup(hass, entry)
    assert _find(hass, entry, "incidents_total").state == "1"
    assert _find(hass, entry, "data_check").state == "incomplete"
    feed.answers["nsw"] = response | {"stateCount": 1}
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)

    coordinator = hass.data[DOMAIN][entry.entry_id]
    checked = coordinator.data.last_successful_feed_check
    assert checked is not None
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"

    border_only = response | {
        "emergencies": [_emergency("VIC")],
        "features": features[1:],
        "incidentsNumber": 0,
        "stateCount": 0,
    }
    for incomplete in (
        border_only | {"features": []},
        border_only | {"emergencies": [_emergency("VIC"), MALFORMED]},
        border_only | {"stateCount": False},
        border_only | {"stateCount": 1},
        border_only | {"incidentsNumber": 2},
        {key: value for key, value in border_only.items() if key != "stateCount"},
    ):
        feed.answers["nsw"] = incomplete
        await _refresh(hass, entry)
        assert _status(hass, entry) == ("incomplete", None)
        assert coordinator.data.last_successful_feed_check == checked
        assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"

    feed.answers["nsw"] = border_only
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)
    assert not coordinator.data.feed_incomplete
    assert coordinator.data.last_successful_feed_check is not None
    assert coordinator.data.last_successful_feed_check > checked
    assert _find(hass, entry, "incidents_total").state == "0"
    assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "off"


@pytest.mark.parametrize("kind", KINDS)
async def test_malformed_record_failure_and_recovery(
    hass: HomeAssistant, feed: Feed, kind: str
) -> None:
    """A gap, a total failure after success and a recovery are told apart."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    feed.answers["nsw"] = _response(_emergency())
    await _setup(hass, entry)
    assert _status(hass, entry) == ("complete", None)

    feed.answers["nsw"] = _response(_emergency(), MALFORMED)
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("incomplete", None)
    assert _find(hass, entry, "active_alert", "binary_sensor").state == "on"

    feed.answers["nsw"] = ABCEmergencyConnectionError("raw upstream text")
    for _ in range(2):
        await _refresh(hass, entry)
        assert _status(hass, entry) == ("failed", None)
    status = _find(hass, entry, "data_check")
    assert "raw upstream" not in json.dumps(dict(status.attributes))

    feed.answers["nsw"] = _response()
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)


@pytest.mark.parametrize("kind", [INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON])
async def test_one_of_two_states_fails_with_a_real_warning(
    hass: HomeAssistant, feed: Feed, kind: str
) -> None:
    """Near a border the warning stays, and the check is not called complete."""
    _place(hass, ALBURY)
    entry = _entry(kind, at=ALBURY)
    feed.answers = {
        "nsw": _response(_emergency(at=ALBURY)),
        "vic": ABCEmergencyAPIError("no", status=500),
    }
    await _setup(hass, entry)
    assert _status(hass, entry) == ("incomplete", None)
    assert _find(hass, entry, "advices").state == "1"


async def test_state_entries_report_only_their_own_feed(hass: HomeAssistant, feed: Feed) -> None:
    """Two entries keep different results. No status names the other state."""
    nsw, vic = _entry(INSTANCE_TYPE_STATE), _entry(INSTANCE_TYPE_STATE, state="vic")
    await _setup(hass, nsw)
    await _setup(hass, vic)
    feed.answers["vic"] = _response(MALFORMED)
    for entry in (nsw, vic):
        await _refresh(hass, entry)
    assert (_status(hass, nsw), _status(hass, vic)) == (("complete", None), ("incomplete", None))
    feed.answers["vic"] = ABCEmergencyAPIError("no", status=500)
    for entry in (nsw, vic):
        await _refresh(hass, entry)
    assert (_status(hass, nsw), _status(hass, vic)) == (("complete", None), ("failed", None))


async def test_person_without_a_position_and_outside_the_area(
    hass: HomeAssistant, feed: Feed
) -> None:
    """Both cases share one state. Only the live reason tells them apart."""
    _place(hass, SYDNEY)
    entry = _entry(INSTANCE_TYPE_PERSON)
    await _setup(hass, entry)
    assert _status(hass, entry) == ("complete", None)

    calls = feed.calls
    _place(hass, None)
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("location_not_checked", "no_location")
    _place(hass, AUCKLAND)
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("location_not_checked", "outside_area")
    assert feed.calls == calls

    _place(hass, SYDNEY)
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)


async def test_missing_person_is_a_location_problem(
    hass: HomeAssistant, feed: Feed, freezer: FrozenDateTimeFactory
) -> None:
    """A removed person needs a different action from a network failure."""
    _place(hass, SYDNEY)
    entry = _entry(INSTANCE_TYPE_PERSON)
    await _setup(hass, entry)
    feed.answers["nsw"] = ABCEmergencyConnectionError("no")
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("failed", None)
    # Core does not announce a second failure in a row. The next look finds it.
    hass.states.async_remove(PERSON)
    await _refresh(hass, entry)
    freezer.tick(61)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _status(hass, entry) == ("location_not_checked", "no_location")


async def test_person_who_moves_during_a_check_has_a_position(
    hass: HomeAssistant, feed: Feed
) -> None:
    """A check that a move made useless is not described as a lost position."""
    _place(hass, SYDNEY)
    entry = _entry(INSTANCE_TYPE_PERSON)
    await _setup(hass, entry)
    feed.gate = asyncio.Event()
    refresh = asyncio.create_task(hass.data[DOMAIN][entry.entry_id].async_refresh())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    _place(hass, (-33.9, 151.1))
    feed.gate.set()
    await refresh
    await hass.async_block_till_done()
    assert _status(hass, entry) == ("location_not_checked", "location_changed")
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)


@pytest.mark.parametrize("kind", KINDS)
async def test_starting_then_first_failure_then_recovery(
    hass: HomeAssistant, feed: Feed, kind: str
) -> None:
    """The status exists before any other entity, and a retry does not flap."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    entry.add_to_hass(hass)
    feed.gate = asyncio.Event()
    feed.answers["nsw"] = ABCEmergencyConnectionError("no")
    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    while not feed.calls:
        await asyncio.sleep(0)
    starting = _find(hass, entry, "data_check")
    assert starting.state == "starting"
    assert "restored" not in starting.attributes
    seen: list[str] = []

    @callback
    def record(event: Event[EventStateChangedData]) -> None:
        new = event.data["new_state"]
        if event.data["entity_id"] == starting.entity_id:
            seen.append("removed" if new is None else new.state)

    hass.bus.async_listen("state_changed", record)
    feed.gate.set()
    assert not await setup
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert _status(hass, entry) == ("failed", None)
    assert "restored" not in _find(hass, entry, "data_check").attributes

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert seen == ["failed"]

    feed.answers["nsw"] = _response()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _status(hass, entry) == ("complete", None)
    assert "restored" not in _find(hass, entry, "data_check").attributes
    assert _find(hass, entry, "data_check").entity_id == starting.entity_id
    assert "removed" not in seen and "unavailable" not in seen


async def test_person_missing_at_startup(hass: HomeAssistant, feed: Feed) -> None:
    """The first check fails for a location reason, not a network reason."""
    entry = _entry(INSTANCE_TYPE_PERSON)
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert _status(hass, entry) == ("location_not_checked", "no_location")


async def test_unexpected_setup_error_does_not_stay_on_starting(
    hass: HomeAssistant, feed: Feed
) -> None:
    """An error before the first check must not look like a check in progress."""
    entry = _entry(INSTANCE_TYPE_ZONE)
    with patch(
        "custom_components.abcemergency.ABCEmergencyCoordinator.async_load_seen_incidents",
        side_effect=RuntimeError("synthetic"),
    ):
        await _setup(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert _status(hass, entry) == ("failed", None)


@pytest.mark.parametrize("kind", KINDS)
async def test_reload_and_restart(hass: HomeAssistant, feed: Feed, kind: str) -> None:
    """A reload starts again: an old result is never shown as the current one."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    await _setup(hass, entry)
    entity_id = _find(hass, entry, "data_check").entity_id
    seen: list[str] = []

    @callback
    def record(event: Event[EventStateChangedData]) -> None:
        new = event.data["new_state"]
        if event.data["entity_id"] == entity_id and (not seen or (new and seen[-1] != new.state)):
            seen.append("removed" if new is None else new.state)

    hass.bus.async_listen("state_changed", record)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert seen == ["unavailable", "starting", "complete"]
    assert _status(hass, entry) == ("complete", None)

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state is not None and state.state == "unavailable"


@pytest.mark.parametrize("kind", KINDS)
async def test_home_assistant_restart(hass: HomeAssistant, feed: Feed, kind: str) -> None:
    """Core writes "unavailable" for idle registry rows at start, but not over this one."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    await _setup(hass, entry)
    status_id = _find(hass, entry, "data_check").entity_id
    total_id = _find(hass, entry, "incidents_total").entity_id
    # After a restart the registry is there, and no state is.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    for entity_id in (status_id, total_id):
        hass.states.async_remove(entity_id)
    hass.set_state(CoreState.starting)
    er._async_setup_entity_restore(hass, er.async_get(hass))
    feed.gate = asyncio.Event()
    calls = feed.calls
    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    while feed.calls == calls:
        await asyncio.sleep(0)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_START)
    await asyncio.sleep(0)
    total, status = hass.states.get(total_id), hass.states.get(status_id)
    assert total is not None and total.state == "unavailable"
    assert status is not None and status.state == "starting"
    feed.gate.set()
    assert await setup
    hass.set_state(CoreState.running)
    await hass.async_block_till_done()
    assert _status(hass, entry) == ("complete", None)


async def test_no_check_for_a_long_time_without_polling(
    hass: HomeAssistant, feed: Feed, freezer: FrozenDateTimeFactory
) -> None:
    """With polling switched off, an old complete check stops counting."""
    entry = _entry(INSTANCE_TYPE_ZONE)
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, pref_disable_polling=True)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    calls = feed.calls

    async def wait(seconds: int) -> None:
        freezer.tick(seconds)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    await wait(590)
    assert _status(hass, entry) == ("complete", None)
    await wait(70)
    assert _status(hass, entry) == ("stale", None)
    assert feed.calls == calls
    # A failed check is still a check: it says more than its age.
    feed.answers["nsw"] = ABCEmergencyConnectionError("no")
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("failed", None)
    await wait(660)
    assert _status(hass, entry) == ("stale", None)
    feed.answers["nsw"] = _response()
    await _refresh(hass, entry)
    assert _status(hass, entry) == ("complete", None)


async def test_repeated_failures_are_not_stale(
    hass: HomeAssistant, feed: Feed, freezer: FrozenDateTimeFactory
) -> None:
    """Checks that run and fail for an hour are failures, not missing checks."""
    entry = _entry(INSTANCE_TYPE_STATE)
    await _setup(hass, entry)
    feed.answers["nsw"] = ABCEmergencyConnectionError("no")
    for _ in range(14):
        freezer.tick(timedelta(minutes=5, seconds=2))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert _status(hass, entry) == ("failed", None)


@pytest.mark.parametrize("clock", ["wall", "monotonic"])
async def test_either_clock_can_show_a_gap(
    hass: HomeAssistant, feed: Feed, freezer: FrozenDateTimeFactory, clock: str
) -> None:
    """A sleeping host stops one clock, and setting the time back stops the other."""
    entry = _entry(INSTANCE_TYPE_ZONE)
    with patch("custom_components.abcemergency.coordinator.monotonic", return_value=100.0) as ticks:
        await _setup(hass, entry)
        coordinator = hass.data[DOMAIN][entry.entry_id]
        assert coordinator.check_overdue is False
        if clock == "wall":
            freezer.tick(601)
        else:
            freezer.move_to("2020-01-01")
            assert coordinator.check_overdue is False
            ticks.return_value = 701.0
        assert coordinator.check_overdue is True


async def test_time_spent_saving_counts_towards_the_age(
    hass: HomeAssistant, feed: Feed, freezer: FrozenDateTimeFactory
) -> None:
    """The age starts when the data was read, not when a slow disk let it through."""
    entry = _entry(INSTANCE_TYPE_ZONE)
    await _setup(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]

    async def slow_save() -> None:
        freezer.tick(700)

    with patch.object(coordinator, "_save_seen_incidents", slow_save):
        await _refresh(hass, entry)
    assert _status(hass, entry) == ("stale", None)


async def test_overlapping_refreshes_end_on_the_last_result(
    hass: HomeAssistant, feed: Feed
) -> None:
    """A slow complete check cannot replace the failure that follows it."""
    entry = _entry(INSTANCE_TYPE_ZONE)
    await _setup(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    feed.gate = asyncio.Event()
    feed.answers["nsw"] = _response(MALFORMED)
    calls = feed.calls
    first = asyncio.create_task(coordinator.async_refresh())
    while feed.calls == calls:
        await asyncio.sleep(0)
    feed.answers["nsw"] = ABCEmergencyConnectionError("no")
    second = asyncio.create_task(coordinator.async_refresh())
    await asyncio.sleep(0)
    # A check in progress does not change the result of the last one.
    assert _status(hass, entry) == ("complete", None)
    feed.gate.set()
    await first
    assert _find(hass, entry, "data_check").state == "incomplete"
    await second
    await hass.async_block_till_done()
    assert _status(hass, entry) == ("failed", None)


@pytest.mark.parametrize(
    "failure", ["markers", "timeout", "late_add", "slow_success", "cold_import"]
)
async def test_interrupted_platform_forwarding_failure(
    hass: HomeAssistant, feed: Feed, failure: str
) -> None:
    """Only actual pending forwarding prevents replacement (#502)."""
    entry = _entry(INSTANCE_TYPE_STATE)
    entry.add_to_hass(hass)
    release, reached = asyncio.Event(), asyncio.Event()
    release_add, add_reached = asyncio.Event(), asyncio.Event()
    setup_binary = binary_sensor.async_setup_entry
    add_entities = EntityPlatform.async_add_entities
    forward = hass.config_entries.async_forward_entry_setups

    async def hold_binary(
        core: HomeAssistant, target: ConfigEntry, add: AddEntitiesCallback
    ) -> None:
        reached.set()
        await release.wait()
        await setup_binary(core, target, add)

    async def fail_forward(target: ConfigEntry, domains: list[Platform]) -> None:
        if failure == "markers":
            raise RuntimeError("synthetic forwarding failure")
        if failure == "cold_import":
            reached.set()
            await release.wait()
        if failure == "slow_success":
            await asyncio.sleep(0.35)
        await forward(target, domains)

    async def hold_add(platform: EntityPlatform, *args: object, **kwargs: object) -> None:
        if (
            failure == "late_add"
            and platform.config_entry is entry
            and platform.domain == "binary_sensor"
        ):
            add_reached.set()
            await release_add.wait()
        await add_entities(platform, *args, **kwargs)

    try:
        if failure == "slow_success":
            # Import delay exceeds the inner deadline but the hook itself does not.
            with (
                patch.object(hass.config_entries, "async_forward_entry_setups", fail_forward),
                patch("homeassistant.helpers.entity_platform.SLOW_SETUP_MAX_WAIT", 0.25),
            ):
                assert await hass.config_entries.async_setup(entry.entry_id)
            return
        if failure in ("timeout", "late_add"):
            with (
                patch.object(binary_sensor, "async_setup_entry", hold_binary),
                patch.object(EntityPlatform, "async_add_entities", hold_add),
                patch("homeassistant.helpers.entity_platform.SLOW_SETUP_MAX_WAIT", 0.25),
            ):
                assert not await hass.config_entries.async_setup(entry.entry_id)
                assert reached.is_set()
                owner = hass.data[DOMAIN][entry.entry_id]
                assert not await hass.config_entries.async_reload(entry.entry_id)
                assert hass.data[DOMAIN][entry.entry_id] is owner
                if failure == "late_add":
                    release.set()
                    async with asyncio.timeout(10):
                        await add_reached.wait()
                    assert not await hass.config_entries.async_reload(entry.entry_id)
                    assert hass.data[DOMAIN][entry.entry_id] is owner
                    release_add.set()
        else:
            with patch.object(hass.config_entries, "async_forward_entry_setups", fail_forward):
                if failure == "cold_import":
                    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
                    async with asyncio.timeout(10):
                        await reached.wait()
                    setup.cancel()
                    await asyncio.gather(setup, return_exceptions=True)
                    release.set()
                    await hass.async_block_till_done()
                else:
                    assert not await hass.config_entries.async_setup(entry.entry_id)
        owner = hass.data[DOMAIN][entry.entry_id]
        assert entry.state is ConfigEntryState.SETUP_ERROR
        release.set()
        await hass.async_block_till_done()
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert hass.data[DOMAIN][entry.entry_id] is not owner
        assert _status(hass, entry) == ("complete", None)
    finally:
        release.set()
        release_add.set()
        await hass.async_block_till_done()
        if entry.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entry.entry_id)
        elif (owner := hass.data[DOMAIN].get(entry.entry_id)) is not None:
            await owner.async_shutdown()


@pytest.mark.parametrize(
    "check",
    [
        "status",
        "warning",
        "pending",
        "reload",
        "unload",
        "missing",
        "foreign",
        "disabled",
        "toggle",
    ],
)
async def test_interrupted_platform_setup(
    hass: HomeAssistant,
    feed: Feed,
    hass_storage: dict[str, object],
    check: str,
) -> None:
    """A cancelled setup must not clear a warning or orphan platforms on reload (#502)."""
    sibling = _entry(INSTANCE_TYPE_STATE, state="tas")
    await _setup(hass, sibling)
    sibling_owner = hass.data[DOMAIN][sibling.entry_id]
    entry = _entry(INSTANCE_TYPE_STATE)
    entry.add_to_hass(hass)
    if check == "disabled":
        disabled = er.async_get(hass).async_get_or_create(
            "binary_sensor",
            DOMAIN,
            f"{entry.entry_id}_emergency_warning",
            config_entry=entry,
            disabled_by=er.RegistryEntryDisabler.USER,
        )
        assert disabled.disabled
    history_key = f"{DOMAIN}_seen_incidents_{entry.entry_id}"
    saved_history = {"prior-warning": "2999-01-01T00:00:00+00:00"}
    hass_storage[history_key] = {
        "version": 2,
        "minor_version": 1,
        "key": history_key,
        "data": {"seen_incidents": saved_history},
    }
    feed.answers["nsw"] = _response(_emergency(text="Emergency"))
    started, release = asyncio.Event(), asyncio.Event()
    held_platform = sensor if check == "toggle" else binary_sensor
    setup_platform = held_platform.async_setup_entry

    async def hold_after_add(
        core: HomeAssistant, target: ConfigEntry, add: AddEntitiesCallback
    ) -> None:
        await setup_platform(core, target, add)
        if target is entry and not started.is_set():
            started.set()
            await release.wait()

    def registered() -> dict[str, str]:
        return {
            item.unique_id: item.entity_id
            for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        }

    def devices() -> set[str]:
        return {
            device.id
            for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        }

    with patch.object(held_platform, "async_setup_entry", hold_after_add):
        setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
        try:
            async with asyncio.timeout(10):
                await started.wait()
                while not (
                    (warning := registered().get(f"{entry.entry_id}_emergency_warning"))
                    and (check == "disabled" or hass.states.get(warning))
                    and (check_id := registered().get(f"{entry.entry_id}_data_check"))
                    and hass.states.get(check_id)
                ):
                    await asyncio.sleep(0)
            if check != "disabled":
                assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
            before = registered()
            before_devices = devices()
            owner = hass.data[DOMAIN][entry.entry_id]
            setup.cancel()
            # Minimum Core consumes the cancellation; current Core propagates it.
            await asyncio.gather(setup, return_exceptions=True)
            assert entry.state is ConfigEntryState.SETUP_ERROR
            if check == "pending":
                async with asyncio.timeout(10):
                    reloaded = await hass.config_entries.async_reload(entry.entry_id)
                assert hass.data[DOMAIN][entry.entry_id] is owner
                assert not reloaded
                return
            release.set()
            await hass.async_block_till_done()
            if check == "status":
                assert _find(hass, entry, "data_check").state == "failed"
                diagnostics = await async_get_config_entry_diagnostics(hass, entry)
                assert diagnostics["last_refresh_succeeded"] is False
                assert diagnostics["coverage_reason"] == "setup_interrupted"
                assert diagnostics["counts_basis"] != "latest_check"
                listener = Mock()
                with patch.object(owner, "_schedule_refresh") as schedule:
                    unsubscribe = owner.async_add_listener(listener)
                    owner.async_update_listeners()
                    listener.assert_not_called()
                    unsubscribe()
                    schedule.assert_not_called()
                return
            feed.answers["nsw"] = _response()
            if check == "warning":
                await _refresh(hass, entry)
                assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "on"
                return
            if check == "unload":
                with patch.object(
                    hass.config_entries, "async_unload_platforms", return_value=False
                ):
                    assert not await hass.config_entries.async_reload(entry.entry_id)
                assert hass.data[DOMAIN][entry.entry_id] is owner
                assert registered() == before
                return
            if check in ("missing", "foreign"):
                forward = hass.config_entries.async_forward_entry_setups

                async def partial_forward(target: ConfigEntry, domains: list[Platform]) -> None:
                    if Platform.BINARY_SENSOR in domains and check == "missing":
                        return
                    await forward(target, domains)
                    if Platform.BINARY_SENSOR in domains:
                        platform = next(
                            p
                            for p in async_get_platforms(hass, DOMAIN)
                            if p.config_entry is entry
                            and p.domain == "binary_sensor"
                            and p.entities
                        )
                        entity = next(iter(platform.entities.values()))
                        entity.coordinator = owner

                with patch.object(
                    hass.config_entries, "async_forward_entry_setups", partial_forward
                ):
                    assert not await hass.config_entries.async_reload(entry.entry_id)
                assert entry.state is ConfigEntryState.SETUP_ERROR
                assert hass.data[DOMAIN][entry.entry_id].setup_interrupted
                assert _find(hass, entry, "data_check").state == "failed"
                return
            if check == "toggle":
                assert await hass.config_entries.async_set_disabled_by(
                    entry.entry_id, ConfigEntryDisabler.USER
                )
                assert entry.state is ConfigEntryState.NOT_LOADED
                assert await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
            else:
                assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            assert entry.state is ConfigEntryState.LOADED
            assert hass.config_entries.async_get_entry(entry.entry_id) is entry
            assert registered() == before
            assert devices() == before_devices
            replacement = hass.data[DOMAIN][entry.entry_id]
            assert replacement is not owner
            stored = hass_storage[history_key]
            assert (
                isinstance(stored, dict)
                and stored["data"]["seen_incidents"].items() >= saved_history.items()
            )
            assert hass.data[DOMAIN][sibling.entry_id] is sibling_owner
            assert _status(hass, sibling) == ("complete", None)
            assert {
                loaded_platform.domain
                for loaded_platform in async_get_platforms(hass, DOMAIN)
                if loaded_platform.config_entry is entry
                and loaded_platform.entities
                and all(
                    getattr(entity, "coordinator", None) is replacement
                    for entity in loaded_platform.entities.values()
                )
            } >= {"sensor", "binary_sensor"}
            assert _find(hass, entry, "data_check").state == "complete"
            if check == "disabled":
                assert hass.states.get(disabled.entity_id) is None
                return
            assert _find(hass, entry, "emergency_warning", "binary_sensor").state == "off"
        finally:
            release.set()
            if not setup.done():
                setup.cancel()
                await asyncio.gather(setup, return_exceptions=True)
            await hass.async_block_till_done()
            for loaded in (entry, sibling):
                if loaded.state is ConfigEntryState.LOADED:
                    await hass.config_entries.async_unload(loaded.entry_id)
            if entry.entry_id in hass.data[DOMAIN]:
                await hass.data[DOMAIN][entry.entry_id].async_shutdown()


async def test_cancelled_check_keeps_agreeing(hass: HomeAssistant, feed: Feed) -> None:
    """Core versions differ on a cancelled check. The status follows the entities."""
    entry = _entry(INSTANCE_TYPE_ZONE)
    await _setup(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    feed.gate = asyncio.Event()
    refresh = asyncio.create_task(coordinator.async_refresh())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    refresh.cancel()
    with pytest.raises(asyncio.CancelledError):
        await refresh
    await hass.async_block_till_done()
    expected = "complete" if coordinator.last_update_success else "failed"
    assert _status(hass, entry) == (expected, None)


async def test_unchanged_checks_write_nothing(
    hass: HomeAssistant, feed: Feed, freezer: FrozenDateTimeFactory
) -> None:
    """A day of equal checks adds no state changes, so no history rows."""
    entry = _entry(INSTANCE_TYPE_STATE)
    await _setup(hass, entry)
    entity_id = _find(hass, entry, "data_check").entity_id
    events: list[object] = []

    @callback
    def record(event: Event[EventStateChangedData]) -> None:
        if event.data["entity_id"] == entity_id:
            events.append(event)

    hass.bus.async_listen("state_changed", record)
    calls = feed.calls
    for _ in range(60):
        freezer.tick(61)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert feed.calls > calls
    assert not events


@pytest.mark.parametrize("kind", KINDS)
async def test_registry_entry_and_options(hass: HomeAssistant, feed: Feed, kind: str) -> None:
    """It is a diagnostic enum. Only a Person can have the location state."""
    _place(hass, SYDNEY)
    entry = _entry(kind)
    await _setup(hass, entry)
    status = _find(hass, entry, "data_check")
    item = er.async_get(hass).async_get(status.entity_id)
    assert item is not None
    assert item.entity_category is EntityCategory.DIAGNOSTIC
    assert (item.unique_id, item.translation_key) == (f"{entry.entry_id}_data_check", "data_check")
    assert item.original_name == "Data Check"
    assert status.entity_id.endswith("_data_check")
    assert status.attributes["device_class"] == "enum"
    expected = [*BASE_STATES]
    if kind == INSTANCE_TYPE_PERSON:
        expected.append("location_not_checked")
    assert status.attributes["options"] == expected
    assert set(status.attributes) == {"options", "device_class", "icon", "friendly_name"}


async def _start_retrying(hass: HomeAssistant, feed: Feed) -> tuple[MockConfigEntry, str]:
    feed.answers["nsw"] = ABCEmergencyConnectionError("no")
    entry = _entry(INSTANCE_TYPE_ZONE)
    await _setup(hass, entry)
    return entry, _find(hass, entry, "data_check").entity_id


async def test_rename_before_the_first_check_succeeds(hass: HomeAssistant, feed: Feed) -> None:
    """There is no Entity yet to follow the registry, so the module must."""
    entry, old = await _start_retrying(hass, feed)
    registry = er.async_get(hass)
    registry.async_update_entity(old, new_entity_id="sensor.my_check", name="My check")
    await hass.async_block_till_done()
    assert hass.states.get(old) is None
    state = hass.states.get("sensor.my_check")
    assert state is not None and state.state == "failed"
    assert state.attributes["friendly_name"] == "My check"
    feed.answers.clear()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _status(hass, entry) == ("complete", None)
    # Loaded: Core owns the entity now, and a rename still works.
    registry.async_update_entity("sensor.my_check", new_entity_id=old)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.my_check") is None
    assert _status(hass, entry) == ("complete", None)


@pytest.mark.parametrize("how", ["entity", "entry", "removed"])
async def test_disable_or_remove_before_the_first_check_succeeds(
    hass: HomeAssistant, feed: Feed, how: str
) -> None:
    """No old status may stay behind when nothing will check again."""
    entry, entity_id = await _start_retrying(hass, feed)
    if how == "entity":
        er.async_get(hass).async_update_entity(entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    elif how == "entry":
        await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    else:
        await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id) is None
    if how == "entity":
        feed.answers.clear()
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        assert hass.states.get(entity_id) is None


async def test_enabling_an_entry_again_does_not_show_its_old_failure(
    hass: HomeAssistant, feed: Feed
) -> None:
    """A failure from before the entry was disabled is not a current result."""
    entry, entity_id = await _start_retrying(hass, feed)
    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    seen: list[str] = []

    @callback
    def record(event: Event[EventStateChangedData]) -> None:
        new = event.data["new_state"]
        if event.data["entity_id"] == entity_id and new is not None:
            seen.append(new.state)

    hass.bus.async_listen("state_changed", record)
    feed.answers.clear()
    await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    await hass.async_block_till_done()
    assert set(seen) == {"starting", "complete"}


@pytest.mark.parametrize("fails", [False, True])
async def test_registry_row_deleted_during_the_first_check(
    hass: HomeAssistant, feed: Feed, fails: bool
) -> None:
    """The first check goes on, and nothing writes a state without an owner."""
    entry = _entry(INSTANCE_TYPE_ZONE)
    entry.add_to_hass(hass)
    feed.gate = asyncio.Event()
    if fails:
        feed.answers["nsw"] = ABCEmergencyConnectionError("no")
    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    while not feed.calls:
        await asyncio.sleep(0)
    entity_id = _find(hass, entry, "data_check").entity_id
    er.async_get(hass).async_remove(entity_id)
    feed.gate.set()
    assert await setup is not fails
    await hass.async_block_till_done()
    if fails:
        assert hass.states.get(entity_id) is None
    else:
        assert _status(hass, entry) == ("complete", None)


async def test_unknown_coverage_code_is_not_a_good_result(hass: HomeAssistant, feed: Feed) -> None:
    """A code that a later change adds must not read as "all data read"."""
    entry = _entry(INSTANCE_TYPE_ZONE)
    await _setup(hass, entry)
    with patch(
        "custom_components.abcemergency.data_check.assess_coverage",
        return_value=Coverage("new_code", "new_code", None),
    ):
        assert current_data_check(hass.data[DOMAIN][entry.entry_id]).state == "failed"


async def test_words(hass: HomeAssistant) -> None:
    """Every state and reason has text, and none of it can promise safety."""
    source = json.loads((ROOT / "strings.json").read_text())
    assert source == json.loads((ROOT / "translations" / "en.json").read_text())
    words = source["entity"]["sensor"]["data_check"]
    assert set(words["state"]) == {*BASE_STATES, "location_not_checked"}
    assert set(words["state_attributes"]["reason"]["state"]) == {
        "no_location",
        "location_changed",
        "outside_area",
    }
    text = json.dumps(words).lower()
    for word in ("safe", "clear", "no warning", "covered", "ok", "protected"):
        assert word not in text
    loaded = await async_get_translations(hass, "en", "entity", [DOMAIN])
    prefix = f"component.{DOMAIN}.entity.sensor.data_check"
    assert loaded[f"{prefix}.name"] == "Data Check"
    assert loaded[f"{prefix}.state.complete"] == "All data read"
    assert loaded[f"{prefix}.state.incomplete"] == "Feed check incomplete"


def _documented(path: str, heading: str) -> str:
    text = (Path(__file__).parents[1] / "docs" / path).read_text()
    return text.split(heading, 1)[1].split("\n#### ", 1)[0].split("\n### ", 1)[0]


@pytest.mark.parametrize(
    ("path", "heading"),
    [("entities.md", "#### data_check"), ("troubleshooting.md", "### What Data Check tells you")],
)
def test_each_status_is_documented(path: str, heading: str) -> None:
    """Both guides use the exact text that people see."""
    words = json.loads((ROOT / "strings.json").read_text())["entity"]["sensor"]["data_check"]
    section = _documented(path, heading)
    reasons: dict[str, str] = words["state_attributes"]["reason"]["state"]
    for label in (*words["state"].values(), *reasons.values()):
        assert label in section, label
