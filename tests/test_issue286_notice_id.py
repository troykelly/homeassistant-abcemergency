"""``notification_incident.notice_id`` in real Home Assistant (issue #286).

The number changes only for a new tiered warning, level or covering area. It
says nothing about whether a notification was delivered. No live ABC traffic.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder, get_instance
from homeassistant.components.recorder.db_schema import States, StatesMeta
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import func, select

from custom_components.abcemergency.const import CONF_RADIUS_OTHER, DOMAIN
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.helpers import get_states_for_radius

from .test_blueprint_notifications import (
    FIRE_LAT,
    FLOOD_LAT,
    _entity,
    _start,
    person_entry,
    zone_entry,
)
from .test_notification_incident import HOME_LAT, HOME_LON, _emergency, _response

__all__ = ["person_entry", "zone_entry"]

RecorderContext = Callable[[HomeAssistant], AbstractAsyncContextManager[Recorder]]

A = _emergency("RED-A", "Fire A", "Bushfire", "extreme", "Emergency", FLOOD_LAT)
B = _emergency("RED-B", "Fire B", "Bushfire", "extreme", "Emergency", FIRE_LAT)
A_COVERING = _emergency(
    "RED-A", "Fire A", "Bushfire", "extreme", "Emergency", FLOOD_LAT, polygon_half_size=0.01
)
B_COVERING = _emergency(
    "RED-B", "Fire B", "Bushfire", "extreme", "Emergency", FIRE_LAT, polygon_half_size=0.01
)
A_WATCH = _emergency("RED-A", "Fire A", "Bushfire", "severe", "Watch and Act", FLOOD_LAT)
UNTIERED = _emergency("HZ", "Hazard", "Storm", "extreme", "", FIRE_LAT)
# A radius wide enough to query two states, so one of them can fail alone.
WIDE_RADIUS_KM = 200
STATES = get_states_for_radius(HOME_LAT, HOME_LON, WIDE_RADIUS_KM)


@pytest.fixture
def recorder_db_url(tmp_path: Path) -> str:
    """Use an on-disk SQLite database."""
    return f"sqlite:///{tmp_path / 'recorder.db'}"


@pytest.fixture
def client() -> Iterator[MagicMock]:
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        yield client_class.return_value


@pytest.fixture
def wide_entry(zone_entry: MockConfigEntry) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={**zone_entry.data, CONF_RADIUS_OTHER: WIDE_RADIUS_KM},
        unique_id="notice_zone_wide",
        entry_id="notice_wide",
        version=3,
    )


def _notice(hass: HomeAssistant, entry: MockConfigEntry) -> tuple[str, int | None] | None:
    """Return (selected ID, notice number) from the published sensor state."""
    state = hass.states.get(_entity(hass, entry, "sensor", "nearest_incident"))
    assert state is not None
    record = state.attributes.get("notification_incident")
    return None if record is None else (record["id"], record["notice_id"])


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry, fetch: AsyncMock) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator._client.async_get_emergencies_by_state = fetch
    await coordinator.async_refresh()
    await hass.async_block_till_done()


async def _poll(
    hass: HomeAssistant, entry: MockConfigEntry, *records: dict[str, Any]
) -> tuple[str, int | None] | None:
    await _refresh(hass, entry, AsyncMock(return_value=_response(*records)))
    return _notice(hass, entry)


async def _partial(
    hass: HomeAssistant, entry: MockConfigEntry, *records: dict[str, Any]
) -> tuple[str, int | None] | None:
    """One state fails; the others return the given records."""
    assert len(STATES) > 1

    async def fetch(state: str) -> dict[str, Any]:
        if state == STATES[-1]:
            raise ABCEmergencyConnectionError("down")
        return _response(*records)

    await _refresh(hass, entry, AsyncMock(side_effect=fetch))
    return _notice(hass, entry)


async def test_a_new_number_for_a_second_warning_and_none_for_a_known_one(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())

    assert await _poll(hass, zone_entry, A) == ("RED-A", 1)
    assert await _poll(hass, zone_entry, A) == ("RED-A", 1)
    assert await _poll(hass, zone_entry, A, B) == ("RED-B", 2)
    assert await _poll(hass, zone_entry, A) == ("RED-A", None)
    assert await _poll(hass, zone_entry) is None
    assert await _poll(hass, zone_entry, A) == ("RED-A", 3)


async def test_covering_area_and_level_changes_are_new(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())

    assert await _poll(hass, zone_entry, A) == ("RED-A", 1)
    assert await _poll(hass, zone_entry, A_COVERING) == ("RED-A", 2)
    assert await _poll(hass, zone_entry, A) == ("RED-A", 2)
    assert await _poll(hass, zone_entry, A_COVERING) == ("RED-A", 3)
    assert await _poll(hass, zone_entry, A_WATCH) == ("RED-A", 4)


async def test_notice_consumer_can_distinguish_same_tier_selection_and_recovery(
    hass: HomeAssistant, wide_entry: MockConfigEntry, client: MagicMock
) -> None:
    """Verify the published numbers a notice consumer can compare."""
    await _start(hass, wide_entry, client, _response())
    selections = [
        await _poll(hass, wide_entry, A),
        await _poll(hass, wide_entry, A),
        await _poll(hass, wide_entry, A, B),
        await _poll(hass, wide_entry, A, B),
        await _poll(hass, wide_entry, A, B_COVERING),
        await _partial(hass, wide_entry, A, B_COVERING),
    ]
    assert selections == [
        ("RED-A", 1),
        ("RED-A", 1),
        ("RED-B", 2),
        ("RED-B", 2),
        ("RED-B", 3),
        ("RED-B", 3),
    ]
    await _refresh(hass, wide_entry, AsyncMock(side_effect=ABCEmergencyConnectionError("down")))
    assert _notice(hass, wide_entry) is None
    assert await _poll(hass, wide_entry, A, B_COVERING) == ("RED-B", None)


async def test_untiered_incident_has_no_number(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())

    assert await _poll(hass, zone_entry, UNTIERED) == ("HZ", None)


async def test_outage_recovery_and_reload(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    assert await _poll(hass, zone_entry, A) == ("RED-A", 1)

    down = AsyncMock(side_effect=ABCEmergencyConnectionError("down"))
    await _refresh(hass, zone_entry, down)
    assert await _poll(hass, zone_entry, A) == ("RED-A", None)
    await _refresh(hass, zone_entry, down)
    assert await _poll(hass, zone_entry, B) == ("RED-B", 2)

    client.async_get_emergencies_by_state = AsyncMock(return_value=_response(B))
    assert await hass.config_entries.async_reload(zone_entry.entry_id)
    await hass.async_block_till_done()
    assert _notice(hass, zone_entry) == ("RED-B", 1)


async def test_partial_feed_forgets_nothing_and_reports_no_reduction(
    hass: HomeAssistant, wide_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, wide_entry, client, _response())
    assert await _poll(hass, wide_entry, A_WATCH) == ("RED-A", 1)
    assert await _partial(hass, wide_entry, A) == ("RED-A", 2)
    assert await _partial(hass, wide_entry, A_WATCH) == ("RED-A", None)
    assert await _partial(hass, wide_entry) is None
    assert await _poll(hass, wide_entry, A) == ("RED-A", None)


async def test_person_location_loss_keeps_what_is_known(
    hass: HomeAssistant, person_entry: MockConfigEntry, client: MagicMock
) -> None:
    home = {"latitude": HOME_LAT, "longitude": HOME_LON}
    hass.states.async_set("person.dad", "home", home)
    await _start(hass, person_entry, client, _response())
    assert await _poll(hass, person_entry, A) == ("RED-A", 1)

    hass.states.async_set("person.dad", "unknown", {})
    await _poll(hass, person_entry, A)
    hass.states.async_set("person.dad", "home", home)
    assert await _poll(hass, person_entry, A) == ("RED-A", None)


async def test_each_entry_counts_its_own_warnings(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    other = MockConfigEntry(
        domain=DOMAIN,
        data={**zone_entry.data, "zone_name": "Work"},
        unique_id="notice_zone_work",
        entry_id="notice_work",
        version=3,
    )
    await _start(hass, zone_entry, client, _response())
    await _start(hass, other, client, _response())

    assert await _poll(hass, zone_entry, A) == ("RED-A", 1)
    assert await _poll(hass, zone_entry, B) == ("RED-B", 2)
    assert await _poll(hass, other, B) == ("RED-B", 1)


async def test_cancelled_refresh_adds_no_recorder_row_while_the_entity_stays_available(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
    zone_entry: MockConfigEntry,
    client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Core 2024.12 keeps the state on a cancel; newer Core publishes unavailable."""
    freezer.move_to(datetime.now(UTC))  # warning ages must not add rows
    async with async_test_recorder(hass):
        await _start(hass, zone_entry, client, _response())
        entity_id = _entity(hass, zone_entry, "sensor", "nearest_incident")
        assert await _poll(hass, zone_entry, A) == ("RED-A", 1)
        rows_before = await _recorded_rows(hass, entity_id)
        published: list[str] = []

        @callback
        def capture(event: Event[EventStateChangedData]) -> None:
            new_state = event.data["new_state"]
            if event.data["entity_id"] == entity_id and new_state:
                published.append(new_state.state)

        hass.bus.async_listen("state_changed", capture)
        await _cancel_active_refresh(hass, zone_entry, client)
        stayed_available = STATE_UNAVAILABLE not in published
        after = await _poll(hass, zone_entry, A)
        again = await _poll(hass, zone_entry, A)
        added = await _recorded_rows(hass, entity_id) - rows_before

    # Exactly the rows a changed availability needs, and none for the number.
    assert added == (0 if stayed_available else 2), published
    assert after == again == ("RED-A", 1 if stayed_available else None)


async def _cancel_active_refresh(
    hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock
) -> None:
    """Cancel a refresh while its feed request is in flight."""
    started = asyncio.Event()
    release = asyncio.Event()

    async def held(state: str) -> dict[str, Any]:
        started.set()
        await release.wait()
        return _response(A)

    client.async_get_emergencies_by_state = AsyncMock(side_effect=held)
    task = hass.async_create_task(hass.data[DOMAIN][entry.entry_id].async_refresh())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    await hass.async_block_till_done()


async def _recorded_rows(hass: HomeAssistant, entity_id: str) -> int:
    """Count the state rows Recorder wrote to SQLite for one entity."""
    await async_wait_recording_done(hass)
    recorder = get_instance(hass)

    def count() -> int:
        with recorder.get_session() as session:
            query = select(func.count(States.state_id)).join(
                StatesMeta, States.metadata_id == StatesMeta.metadata_id
            )
            return int(session.execute(query.where(StatesMeta.entity_id == entity_id)).scalar_one())

    return await recorder.async_add_executor_job(count)


async def test_sensor_freshness_does_not_describe_the_selected_record(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    """A 2019 warning is selected while a nearer fresh hazard reads as current."""
    old = "2019-12-31T12:00:00+11:00"
    stale = _emergency("RED-OLD", "Old fire", "Bushfire", "extreme", "Emergency", FLOOD_LAT)
    stale["emergencyTimestampPrepared"].update(date=old, updatedTime=old)
    await _start(hass, zone_entry, client, _response())

    assert await _poll(hass, zone_entry, stale, UNTIERED) == ("RED-OLD", 1)

    state = hass.states.get(_entity(hass, zone_entry, "sensor", "nearest_incident"))
    assert state is not None
    # The entity attributes belong to the nearest incident, not the selected one.
    assert state.attributes["headline"] == "Hazard"
    assert state.attributes["warning_freshness"] == "current"
    assert "warning_freshness" not in state.attributes["notification_incident"]
    incidents = hass.states.get(_entity(hass, zone_entry, "sensor", "incidents_total"))
    assert incidents is not None
    by_id = {item["id"]: item for item in incidents.attributes["incidents"]}
    assert by_id["RED-OLD"]["warning_freshness"] != "current"


def test_notice_id_docs_do_not_point_at_the_nearest_incident_freshness() -> None:
    text = (Path(__file__).parents[1] / "docs/entities.md").read_text()
    start = text.index("`notice_id` lets")
    section = text[start : text.index("**Example attributes:**", start)]

    assert "Check `warning_freshness`" not in section
    assert "`notification_incident` has no freshness field" in section
    assert "Do not read it as current" in section


def test_tiered_notification_limits_are_visible_before_import_and_copying() -> None:
    root = Path(__file__).parents[1]
    guide = (root / "docs/automations.md").read_text()
    importer = guide.split("### Proximity Blueprints", 1)[1].split("### Containment", 1)[0]
    tiered = guide.split("## Tiered Notifications by Warning Level", 1)[1].split("```yaml", 1)[0]
    entities = (root / "docs/entities.md").read_text().split("`notice_id` lets", 1)[1]
    entities = entities.split("**Example attributes:**", 1)[0]
    readme = (
        (root / "README.md").read_text().split("### Tiered Notifications by Warning Level", 1)[1]
    )
    for section in (importer, entities, readme.split("```yaml", 1)[0]):
        assert "#tiered-notifications-by-warning-level" in section
    assert importer.index("same tier") < importer.index("abc_emergency_tiered_notifications.yaml")
    for phrase in ("starts covering", "total outage", "without a new `notice_id`"):
        assert phrase in tiered
        assert phrase in entities
    assert "`use_blueprint.path`" in tiered
    assert "Keep your other warnings enabled" in tiered
