"""Person positions in stored Recorder events are removed (issue #276).

Releases before the position fields of person events became none wrote exact
positions into the Recorder. Every test writes synthetic events of that shape to
a real Recorder database, then reads the persisted rows back.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Generator
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

import pytest
from homeassistant import loader
from homeassistant.components.recorder import Recorder, get_instance
from homeassistant.components.recorder.db_schema import EventData, Events, EventTypes
from homeassistant.components.recorder.util import session_scope
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_test_home_assistant,
)
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import select, update

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_ZONE,
)

from .test_logbook import Feed

RecorderContext = Callable[[HomeAssistant], AbstractAsyncContextManager[Recorder]]
Payload = dict[str, object]

# Three places where one synthetic person was
POSITIONS = ((-33.8123, 151.1456), (-33.9234, 151.2567), (-33.7345, 151.0678))
NEW_INCIDENT_PLACE = ("latitude", "longitude", "distance_km", "direction", "bearing")
CONTAINMENT_PLACE = ("latitude", "longitude", "monitored_latitude", "monitored_longitude")
PLACE = frozenset(NEW_INCIDENT_PLACE + CONTAINMENT_PLACE)
CONTAINMENT_TYPES = (
    "abc_emergency_entered_polygon",
    "abc_emergency_inside_polygon",
    "abc_emergency_containment_severity_changed",
    "abc_emergency_exited_polygon",
)


class Row(NamedTuple):
    """One persisted event."""

    event_id: int
    event_type: str
    time_fired: float
    shared_data: str


@pytest.fixture
def recorder_db_url(tmp_path: Path) -> str:
    """Use an on-disk SQLite database so events survive a restart."""
    return f"sqlite:///{tmp_path / 'recorder.db'}"


@pytest.fixture
def feed() -> Generator[Feed]:
    """Replace the API client; no request leaves the test."""
    fake = Feed()
    with patch("custom_components.abcemergency.ABCEmergencyClient", return_value=fake):
        yield fake


def _person_entry(name: str, **kwargs: object) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title=f"ABC Emergency ({name})",
        entry_id=f"entry_{name.lower()}",
        unique_id=f"abc_emergency_person_{name.lower()}",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: f"person.{name.lower()}",
            CONF_PERSON_NAME: name,
        },
        **kwargs,
    )


def _zone_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="ABC Emergency (Home)",
        entry_id="entry_home",
        unique_id="abc_emergency_zone_home",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Home",
            "latitude": -33.8688,
            "longitude": 151.2093,
        },
    )


def _legacy_events(entry_id: str, instance_type: str) -> list[tuple[str, Payload]]:
    """Return events in the shape that releases up to v0.4.50 fired."""
    events: list[tuple[str, Payload]] = []
    for number, (latitude, longitude) in enumerate(POSITIONS):
        common: Payload = {
            "config_entry_id": entry_id,
            "instance_type": instance_type,
            "incident_id": f"SYNTHETIC-{number}",
            "headline": "Synthetic Road",
            "alert_level": "moderate",
            "latitude": latitude + 0.01,
            "longitude": longitude + 0.01,
        }
        new_incident = {
            **common,
            "distance_km": 1.4 + number,
            "direction": "NE",
            "bearing": 45 + number,
        }
        # The generic and the typed event share one stored data row
        events.append(("abc_emergency_new_incident", new_incident))
        events.append(("abc_emergency_new_bushfire", new_incident))
        for event_type in CONTAINMENT_TYPES:
            events.append(
                (
                    event_type,
                    {**common, "monitored_latitude": latitude, "monitored_longitude": longitude},
                )
            )
    return events


def _read_rows(hass: HomeAssistant) -> list[Row]:
    with session_scope(hass=hass) as session:
        return [
            Row(*row)
            for row in session.execute(
                select(
                    Events.event_id,
                    EventTypes.event_type,
                    Events.time_fired_ts,
                    EventData.shared_data,
                )
                .join(EventTypes, Events.event_type_id == EventTypes.event_type_id)
                .join(EventData, Events.data_id == EventData.data_id)
                .where(EventData.shared_data.contains("SYNTHETIC"))
                .order_by(Events.event_id)
            ).all()
        ]


def _hashes_match(hass: HomeAssistant) -> bool:
    with session_scope(hass=hass) as session:
        return all(
            stored == EventData.hash_shared_data_bytes(data.encode())
            for data, stored in session.execute(
                select(EventData.shared_data, EventData.hash).where(
                    EventData.shared_data.contains("SYNTHETIC")
                )
            ).all()
        )


async def _rows(hass: HomeAssistant) -> list[Row]:
    await async_wait_recording_done(hass)
    return await get_instance(hass).async_add_executor_job(_read_rows, hass)


async def _fire(hass: HomeAssistant, events: list[tuple[str, Payload]]) -> None:
    for event_type, data in events:
        hass.bus.async_fire(event_type, data)
    await async_wait_recording_done(hass)


def _of(rows: list[Row], entry_id: str) -> list[Row]:
    """Return this integration's events of one entry."""
    return [
        row
        for row in rows
        if row.event_type.startswith("abc_emergency_")
        and json.loads(row.shared_data).get("config_entry_id") == entry_id
    ]


def _assert_minimised(before: list[Row], after: list[Row]) -> None:
    """Every event stays, with the same time; only its position fields are none."""
    assert len(after) == len(before)
    for old, new in zip(before, after, strict=True):
        assert (new.event_id, new.event_type, new.time_fired) == (
            old.event_id,
            old.event_type,
            old.time_fired,
        )
        old_data = json.loads(old.shared_data)
        assert PLACE & old_data.keys()
        assert json.loads(new.shared_data) == {
            key: None if key in PLACE else value for key, value in old_data.items()
        }


def _other_events() -> list[tuple[str, Payload]]:
    """Return events that must stay as they are."""
    unrelated: Payload = {
        "config_entry_id": "entry_alex",
        "instance_type": "person",
        "incident_id": "SYNTHETIC-other-integration",
        "latitude": POSITIONS[0][0],
    }
    return [
        *_legacy_events("entry_home", "zone"),
        *_legacy_events("entry_bo", "person"),
        # Same identifier prefix as the upgraded entry, not the same entry
        *_legacy_events("entry_alex_2", "person"),
        ("another_integration_event", unrelated),
    ]


async def test_upgrade_removes_only_this_persons_stored_positions(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
    hass_storage: dict[str, object],
    feed: Feed,
) -> None:
    """Events stored by an earlier version are minimised when the entry starts."""
    async with async_test_recorder(hass):
        await _fire(hass, _legacy_events("entry_alex", "person") + _other_events())
        before = await _rows(hass)
    await hass.async_stop(force=True)

    async with async_test_home_assistant() as restarted:
        restarted.data.pop(loader.DATA_CUSTOM_COMPONENTS)
        async with async_test_recorder(restarted):
            restarted.states.async_set(
                "person.alex", "not_home", {"latitude": -33.8688, "longitude": 151.2093}
            )
            entry = _person_entry("Alex")
            entry.add_to_hass(restarted)
            assert await restarted.config_entries.async_setup(entry.entry_id)
            await restarted.async_block_till_done()
            after = await _rows(restarted)

            mine = _of(after, "entry_alex")[: len(_of(before, "entry_alex"))]
            _assert_minimised(_of(before, "entry_alex"), mine)
            stored = "".join(row.shared_data for row in _of(after, "entry_alex"))
            for latitude, longitude in POSITIONS:
                for value in (latitude, longitude, latitude + 0.01, longitude + 0.01):
                    assert str(value) not in stored
            untouched = [row for row in before if row not in _of(before, "entry_alex")]
            assert [row for row in after if row in untouched] == untouched
            assert await get_instance(restarted).async_add_executor_job(_hashes_match, restarted)

            # A second start finds nothing more to change
            assert await restarted.config_entries.async_reload(entry.entry_id)
            await restarted.async_block_till_done()
            assert await _rows(restarted) == after
            assert await restarted.config_entries.async_unload(entry.entry_id)
            await async_wait_recording_done(restarted)
        await restarted.async_stop(force=True)
        restarted.import_executor.shutdown()


async def test_removing_a_person_entry_that_never_started_removes_its_positions(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
) -> None:
    """Removal is the last chance to minimise the events of a disabled entry."""
    async with async_test_recorder(hass):
        entry = _person_entry("Alex", disabled_by=ConfigEntryDisabler.USER)
        entry.add_to_hass(hass)
        await _fire(hass, _legacy_events(entry.entry_id, "person") + _other_events())
        before = await _rows(hass)

        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
        after = await _rows(hass)

        _assert_minimised(_of(before, entry.entry_id), _of(after, entry.entry_id))
        for other in ("entry_home", "entry_bo"):
            assert _of(after, other) == _of(before, other)


async def test_zone_entry_start_and_removal_change_no_event(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
    feed: Feed,
) -> None:
    """A configured zone is a place, not a person."""
    async with async_test_recorder(hass):
        await _fire(
            hass,
            _legacy_events("entry_home", "zone") + _legacy_events("entry_alex", "person"),
        )
        before = await _rows(hass)
        entry = _zone_entry()
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()

        assert (await _rows(hass))[: len(before)] == before


async def test_later_events_do_not_reuse_a_minimised_row(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
    feed: Feed,
) -> None:
    """Recorder caches data rows by content; the rewritten row must leave it."""
    async with async_test_recorder(hass):
        events = _legacy_events("entry_alex", "person")[:1]
        await _fire(hass, events)
        hass.states.async_set("person.alex", "not_home", {"latitude": 1.0, "longitude": 2.0})
        entry = _person_entry("Alex")
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        await _fire(hass, events)
        first, second = _of(await _rows(hass), "entry_alex")

        assert json.loads(first.shared_data)["distance_km"] is None
        assert json.loads(second.shared_data) == events[0][1]
        assert await hass.config_entries.async_unload(entry.entry_id)


def _corrupt_one_row(hass: HomeAssistant) -> None:
    with session_scope(hass=hass) as session:
        session.execute(
            update(EventData)
            .where(EventData.shared_data.contains("SYNTHETIC-0"))
            .where(EventData.shared_data.contains("distance_km"))
            .values(shared_data='{"SYNTHETIC entry_alex broken')
        )


async def test_unreadable_row_does_not_stop_the_others(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
    feed: Feed,
) -> None:
    """One damaged row must not leave the rest of the positions in place."""
    async with async_test_recorder(hass):
        await _fire(hass, _legacy_events("entry_alex", "person"))
        await get_instance(hass).async_add_executor_job(_corrupt_one_row, hass)
        hass.states.async_set("person.alex", "not_home", {"latitude": 1.0, "longitude": 2.0})
        entry = _person_entry("Alex")
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        rows = await _rows(hass)
        readable = [r for r in rows if not r.shared_data.endswith("broken")]
        assert len(rows) - len(readable) == 2
        for row in readable:
            data = json.loads(row.shared_data)
            assert all(data[key] is None for key in PLACE & data.keys())
        assert await hass.config_entries.async_unload(entry.entry_id)


def test_guide_states_what_the_rewrite_does_not_erase() -> None:
    """The privacy guide must not promise more than the rewrite does."""
    root = Path(__file__).parents[1]
    guide = " ".join((root / "docs" / "activity-timeline.md").read_text().split())

    assert "Events that an earlier version stored keep the exact values" not in guide
    for statement in (
        "This is not secure erasure",
        "database files and backups",
        "removed before this version",
        "the order can still show which warning was nearer",
        "sets only those fields to none",
        "The warning's ID, headline, type and time remain",
    ):
        assert statement in guide
    changelog = (root / "CHANGELOG.md").read_text()
    assert "Events already in the Recorder keep the old values until they expire" not in changelog
