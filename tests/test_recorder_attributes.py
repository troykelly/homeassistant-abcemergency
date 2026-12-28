"""Recorder persistence regression tests for live ABC Emergency attributes (#251).

The integration runs against a synthetic feed with a real Recorder writing to an
on-disk SQLite database. The same workload runs twice: once with the
integration's Recorder exclusions switched off ("before") and once as shipped
("after"). All reported rows and bytes are read back from the database.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol
from unittest.mock import AsyncMock, patch

import pytest
import yaml
from freezegun.api import FrozenDateTimeFactory
from homeassistant import loader
from homeassistant.components.recorder import Recorder, get_instance, history
from homeassistant.components.recorder.db_schema import (
    EventData,
    Events,
    EventTypes,
    StateAttributes,
    States,
    StatesMeta,
    Statistics,
    StatisticsMeta,
    StatisticsShortTerm,
)
from homeassistant.components.recorder.statistics import compile_statistics
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_test_home_assistant,
)
from sqlalchemy import select

from custom_components.abcemergency.binary_sensor import (
    ABCEmergencyBinarySensor,
    ABCEmergencyPersonBinarySensor,
)
from custom_components.abcemergency.const import (
    CONF_ENTITY_SOURCE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    DOMAIN,
)
from custom_components.abcemergency.geo_location import (
    ABCEmergencyGeolocationEvent,
    ABCEmergencyPersonGeolocationEvent,
)
from custom_components.abcemergency.sensor import ABCEmergencyPersonSensor, ABCEmergencySensor


class RecorderContext(Protocol):
    def __call__(
        self, hass: HomeAssistant, config: dict[str, object] | None = None
    ) -> AbstractAsyncContextManager[Recorder]: ...


def test_person_recorder_documentation_matches_exclusions_and_remaining_risk() -> None:
    """Person privacy docs must distinguish filtered attrs from retained states."""
    docs = Path(__file__).parents[1] / "docs"
    recorder = (docs / "recorder-history.md").read_text()
    activity = (docs / "activity-timeline.md").read_text()
    configuration = (docs / "configuration.md").read_text()

    assert "Person-only direction and nearest-distance attributes" in recorder
    assert "Person nearest incident history" in recorder
    assert "Person marker links" in recorder
    assert "`headline`, `contains_point`" in recorder
    assert "native marker states and nearest-distance sensor states remain recorded" in recorder
    assert "preserves the `warning_activity` anchor" in recorder
    assert "omits direction and nearest-distance attributes" in activity
    assert "Recorder history details" in activity
    assert "doesn't track or store history" not in configuration
    assert "Activity and Recorder history privacy" in configuration


SOURCE = "abc_emergency_home"
SMALL_ID = "SYNTHETIC-SMALL"
# Large enough that its GeoJSON alone exceeds Recorder's 16,384 byte limit.
LARGE_ID = "SYNTHETIC-LARGE"
SMALL_GEO = "geo_location.abc_emergency_home_synthetic_small"
LARGE_GEO = "geo_location.abc_emergency_home_synthetic_large"
EXCLUDED = {
    "geo_location": {"geojson", "warning_age_seconds", "warning_age_text"},
    "sensor": {"incidents", "notification_incident", "warning_age_seconds", "warning_age_text"},
    "binary_sensor": {"incidents"},
}


@dataclass
class Stored:
    """What Recorder persisted for the integration's entities."""

    state_rows: int
    attribute_rows: int
    attribute_bytes: int


@pytest.fixture
def recorder_db_url(tmp_path: Path) -> str:
    """Use an on-disk SQLite database so history survives a restart."""
    return f"sqlite:///{tmp_path / 'recorder.db'}"


def _emergency(incident_id: str, vertices: int, level: str, updated: str) -> dict[str, object]:
    """Build a synthetic feed card whose polygon contains the monitored point."""
    edge = [[151.0 + index / 100_000, -34.5] for index in range(vertices - 4)]
    ring = [[150.0, -34.5], *edge, [153.0, -34.5], [153.0, -33.0], [150.0, -33.0]]
    text = {"extreme": "Emergency", "severe": "Watch and Act"}[level]
    return {
        "id": incident_id,
        "headline": f"Synthetic warning {incident_id}",
        "to": f"/emergency/warning/{incident_id}",
        "alertLevelInfoPrepared": {"text": text, "level": level},
        "emergencyTimestampPrepared": {"date": updated, "updatedTime": updated},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {
            "type": "Bush Fire",
            "status": "Active",
            "source": "Synthetic",
            "instructions": "Synthetic instruction text. " * 20,
        },
        "geometry": {
            "type": "GeometryCollection",
            "geometries": [
                {"type": "Point", "coordinates": [151.2093, -33.8688]},
                {"type": "Polygon", "coordinates": [[*ring, ring[0]]]},
            ],
        },
    }


def _feed(updated: str, small_level: str) -> dict[str, object]:
    """Build a synthetic search response."""
    return {
        "emergencies": [
            _emergency(SMALL_ID, 360, small_level, updated),
            _emergency(LARGE_ID, 1200, "severe", updated),
        ],
        "features": [],
        "mapBound": [[150, -35], [154, -33]],
        "stateName": "nsw",
        "incidentsNumber": 2,
        "stateCount": 2,
    }


def _entity_ids(hass: HomeAssistant) -> list[str]:
    """Return every entity the integration publishes."""
    return sorted(
        state.entity_id
        for state in hass.states.async_all()
        if state.entity_id.split(".")[0] in EXCLUDED and "abc_emergency_home" in state.entity_id
    )


async def _commit(hass: HomeAssistant) -> None:
    """Wait until Recorder has written everything queued so far."""
    await hass.async_block_till_done()
    await hass.async_add_executor_job(get_instance(hass).block_till_done)


def _read_stored(hass: HomeAssistant, entity_ids: list[str]) -> Stored:
    """Count the rows and attribute bytes actually in the database."""
    with get_instance(hass).get_session() as session:
        rows = session.execute(
            select(StateAttributes.attributes_id, StateAttributes.shared_attrs)
            .select_from(States)
            .join(StatesMeta, States.metadata_id == StatesMeta.metadata_id)
            .join(StateAttributes, States.attributes_id == StateAttributes.attributes_id)
            .where(StatesMeta.entity_id.in_(entity_ids))
        ).all()
    unique = {attributes_id: str(attrs) for attributes_id, attrs in rows}
    return Stored(len(rows), len(unique), sum(len(attrs.encode()) for attrs in unique.values()))


def _assert_live_payloads(hass: HomeAssistant) -> None:
    """Assert map and automation consumers still see the complete live attributes."""
    for geo_id, vertices in ((SMALL_GEO, 360), (LARGE_GEO, 1200)):
        geo = hass.states.get(geo_id)
        assert geo is not None
        assert len(geo.attributes["geojson"]["coordinates"][0]) == vertices + 1
        assert "warning_age_seconds" in geo.attributes
        assert "warning_age_text" in geo.attributes
    inside = hass.states.get("binary_sensor.abc_emergency_home_inside_emergency_zone")
    assert inside is not None
    assert len(inside.attributes["incidents"]) == 2
    assert "warning_age_text" in inside.attributes["incidents"][0]
    assert sorted(inside.attributes["containing_entity_ids"]) == [LARGE_GEO, SMALL_GEO]
    total = hass.states.get("sensor.abc_emergency_home_total_incidents")
    assert total is not None
    assert len(total.attributes["incidents"]) == 2


def _stored_states(
    hass: HomeAssistant, entity_ids: list[str]
) -> dict[str, list[tuple[str, dict[str, object]]]]:
    """Read state values and attributes from Recorder's persisted tables."""
    with get_instance(hass).get_session() as session:
        rows = session.execute(
            select(States.state, StatesMeta.entity_id, StateAttributes.shared_attrs)
            .select_from(States)
            .join(StatesMeta, States.metadata_id == StatesMeta.metadata_id)
            .outerjoin(StateAttributes, States.attributes_id == StateAttributes.attributes_id)
            .where(StatesMeta.entity_id.in_(entity_ids))
            .order_by(States.last_updated_ts, States.state_id)
        ).all()
    values: dict[str, list[tuple[str, dict[str, object]]]] = {
        entity_id: [] for entity_id in entity_ids
    }
    for value, entity_id, attributes in rows:
        values[entity_id].append((value, json.loads(attributes or "{}")))
    return values


async def _history(
    hass: HomeAssistant, start: datetime, entity_ids: list[str]
) -> dict[str, list[State]]:
    """Query Recorder history the way the History panel does."""
    result = await get_instance(hass).async_add_executor_job(
        lambda: history.get_significant_states(
            hass,
            start,
            None,
            entity_ids,
            include_start_time_state=False,
            significant_changes_only=False,
        )
    )
    return {
        entity_id: [state for state in states if isinstance(state, State)]
        for entity_id, states in result.items()
    }


def test_audit_requires_exact_id_and_does_not_guess_ownership(tmp_path: Path) -> None:
    """An absent or malformed anchor is not a match, even if it contains the ID."""
    path = tmp_path / "copy.db"
    anchor = "sensor.alex_warning_activity"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE events(event_type_id, data_id);
        CREATE TABLE event_types(event_type_id, event_type);
        CREATE TABLE event_data(data_id, shared_data);
        CREATE TABLE states(metadata_id);
        CREATE TABLE states_meta(metadata_id, entity_id);
        CREATE TABLE statistics(metadata_id);
        CREATE TABLE statistics_short_term(metadata_id);
        CREATE TABLE statistics_meta(id, statistic_id);
        INSERT INTO event_types VALUES (1, 'abc_emergency_new_bushfire'), (2, 'abcXemergency_new');
        INSERT INTO event_types VALUES (3, 'entity_registry_updated');
        INSERT INTO events VALUES (3,1),(3,2),(3,3),(3,4),(3,5),(3,6),(3,7),(3,8),(3,9);
        INSERT INTO events VALUES (1,1),(1,2),(1,3),(1,4),(1,5),(1,6),(2,1),(1,7),(1,1);
    """)
    payloads = [anchor, [anchor], f" {anchor}", "sensor.someone_else", None]
    db.executemany(
        "INSERT INTO event_data VALUES (?, ?)",
        [(i, json.dumps({"entity_id": item})) for i, item in enumerate(payloads, 1)]
        + [
            (6, "invalid"),
            (8, json.dumps({"entity_id": "sensor.new", "old_entity_id": anchor})),
            (9, json.dumps({"entity_id": anchor, "old_entity_id": anchor})),
        ],
    )
    db.commit()
    db.close()
    before = path.read_bytes()
    sql = (Path(__file__).parents[1] / "scripts" / "recorder_counts.sql").read_text()
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        for invalid in (None, "", "sensor.*", ".bad", "sensor.a.b", "sensor.alex or 1=1"):
            assert db.execute(sql, {"entity_id": invalid}).fetchall() == []
        assert db.execute(sql, {"entity_id": anchor}).fetchall() == [(0, 0, 0, 2, 5, 3)]
    finally:
        db.close()
    assert path.read_bytes() == before


def _audit_rows(hass: HomeAssistant, entity_id: str) -> dict[str, int]:
    """Run the published audit with an exact ID against Recorder's SQLite tables."""
    sql = (Path(__file__).parents[1] / "scripts" / "recorder_counts.sql").read_text()
    with get_instance(hass).get_session() as session:
        result = session.connection().exec_driver_sql(sql, {"entity_id": entity_id})
        row = dict(result.mappings().one())
    assert set(row) == {
        "state_rows",
        "short_term_rows",
        "long_term_rows",
        "linked_abc_events",
        "unresolved_abc_events_all_entries",
        "linked_registry_events",
    }
    assert all(type(value) is int and value >= 0 for value in row.values())
    return row


async def test_excluded_distance_can_still_reach_hourly_statistics(
    async_test_recorder: RecorderContext, hass: HomeAssistant
) -> None:
    """A retained pre-filter measurement can still become long-term data."""
    sensor = "sensor.abc_emergency_alex_nearest_incident"
    start = datetime.now(UTC).replace(minute=55, second=0, microsecond=0) + timedelta(hours=1)
    async with async_test_recorder(hass, {"exclude": {"entities": [sensor]}}):
        recorder = get_instance(hass)
        hass.states.async_set(
            sensor, "19.7", {"unit_of_measurement": "km", "state_class": "measurement"}
        )
        await _commit(hass)
        assert recorder.entity_filter and not recorder.entity_filter(sensor)

        def seed_previous_measurement() -> None:
            with recorder.get_session() as session:
                meta = StatisticsMeta(
                    statistic_id=sensor,
                    source="recorder",
                    unit_of_measurement="km",
                    has_mean=True,
                    has_sum=False,
                )
                if hasattr(StatisticsMeta, "mean_type"):
                    from homeassistant.components.recorder.models import StatisticMeanType

                    meta.mean_type = StatisticMeanType.ARITHMETIC
                session.add(meta)
                session.flush()
                session.add(
                    StatisticsShortTerm(
                        metadata_id=meta.id,
                        start_ts=(start - timedelta(minutes=5)).timestamp(),
                        mean=3.5,
                        min=3.5,
                        max=3.5,
                    )
                )
                session.commit()

        await hass.async_add_executor_job(seed_previous_measurement)
        before = await hass.async_add_executor_job(_audit_rows, hass, sensor)
        assert before["state_rows"] == before["long_term_rows"] == 0
        assert before["short_term_rows"] == 1
        assert await hass.async_add_executor_job(compile_statistics, recorder, start, False)
        after = await hass.async_add_executor_job(_audit_rows, hass, sensor)
        assert after == {**before, "long_term_rows": 1}

        def read_mean() -> float:
            with recorder.get_session() as session:
                return session.execute(
                    select(Statistics.mean)
                    .join(StatisticsMeta)
                    .where(StatisticsMeta.statistic_id == sensor)
                ).scalar_one()

        assert await hass.async_add_executor_job(read_mean) == 3.5
        guidance = (Path(__file__).parents[1] / "docs" / "recorder-history.md").read_text()
        assert "Excluding an entity prevents new statistics" not in guidance
        assert "hourly" in guidance and "five-minute" in guidance


async def test_recorder_clear_statistics_removes_matching_metadata_and_rows(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
) -> None:
    """Observe targeted statistics cleanup against Recorder's real database."""
    statistic_id = "sensor.abc_emergency_nearest_incident"
    preserve_id = "sensor.other_nearest_incident"
    async with async_test_recorder(hass):
        recorder = get_instance(hass)

        def seed() -> tuple[int, int, int, int]:
            with recorder.get_session() as session:
                selected = StatisticsMeta(
                    statistic_id=statistic_id,
                    source="recorder",
                    unit_of_measurement="km",
                    has_mean=True,
                    has_sum=True,
                )
                preserve = StatisticsMeta(
                    statistic_id=preserve_id,
                    source="recorder",
                    unit_of_measurement="km",
                    has_mean=True,
                    has_sum=True,
                )
                session.add_all([selected, preserve])
                session.flush()
                for model, meta in (
                    (Statistics, selected),
                    (StatisticsShortTerm, selected),
                    (Statistics, preserve),
                    (StatisticsShortTerm, preserve),
                ):
                    session.add(model(metadata_id=meta.id, start_ts=1.0, state=1.0))
                session.flush()
                session.commit()
                return (
                    selected.id,
                    preserve.id,
                    session.query(Statistics).count(),
                    session.query(StatisticsShortTerm).count(),
                )

        (
            selected_meta_id,
            preserve_meta_id,
            long_before,
            short_before,
        ) = await hass.async_add_executor_job(seed)
        assert (long_before, short_before) == (2, 2)
        before = await hass.async_add_executor_job(_audit_rows, hass, statistic_id)
        assert before["long_term_rows"] == before["short_term_rows"] == 1
        await hass.async_add_executor_job(
            recorder.async_clear_statistics,
            [statistic_id],
        )
        await hass.async_add_executor_job(recorder.block_till_done)

        def inspect_rows() -> tuple[list[str | None], list[str | None], int, int]:
            with recorder.get_session() as session:
                remaining = session.execute(
                    select(StatisticsMeta.id, StatisticsMeta.statistic_id)
                ).all()
                long_rows = session.query(Statistics.metadata_id).all()
                short_rows = session.query(StatisticsShortTerm.metadata_id).all()
            return (
                [stat for _id, stat in remaining],
                [str(_id) for _id, _stat in remaining],
                len(long_rows),
                len(short_rows),
            )

        (
            remaining_ids,
            remaining_meta_id_text,
            long_after,
            short_after,
        ) = await hass.async_add_executor_job(inspect_rows)
        assert statistic_id not in remaining_ids
        assert preserve_id in remaining_ids
        assert str(preserve_meta_id) in remaining_meta_id_text
        # Selected metadata and linked rows are removed. This fixture proves
        # targeted cleanup for both storage models, not retention-based expiry.
        assert (long_after, short_after) == (1, 1)
        assert selected_meta_id != preserve_meta_id
        after = await hass.async_add_executor_job(_audit_rows, hass, statistic_id)
        assert after["long_term_rows"] == after["short_term_rows"] == 0
        assert await hass.async_add_executor_job(_audit_rows, hass, preserve_id) == before


@pytest.mark.parametrize("legacy_links", [True, False], ids=["previous-links", "private-links"])
async def test_person_mode_recorder_exposes_location_derived_states(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
    mock_config_entry_data_person: dict[str, object],
    legacy_links: bool,
) -> None:
    """Record synthetic two-position samples and characterize retained exposure."""
    links = {"nearest_headline", "headline", "containing_entity_ids", "entity_ids"}
    if legacy_links:
        for cls in (ABCEmergencyPersonSensor, ABCEmergencyPersonBinarySensor):
            field = "_Entity__combined_unrecorded_attributes"
            restored = {"entity_ids"} if cls is ABCEmergencyPersonSensor else links - {"entity_ids"}
            monkeypatch.setattr(cls, field, getattr(cls, field) - restored)
    freezer.move_to("2026-01-10 00:00:00+00:00")
    start = datetime.now(UTC)
    sample_times = (start, start + timedelta(minutes=5))
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda latitude, longitude, radius: ["nsw", "qld", "vic", "sa", "wa", "tas", "nt", "act"],
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **mock_config_entry_data_person,
            CONF_PERSON_ENTITY_ID: "person.synthetic",
            CONF_PERSON_NAME: "John",
            CONF_ENTITY_SOURCE: "ABC Emergency (Synthetic Person)",
        },
        title="John",
        unique_id="recorder-277",
        entry_id="recorder_277",
        version=3,
    )
    person_state_id = "sensor.abc_emergency_john_nearest_incident"
    binary_state_id = "binary_sensor.abc_emergency_john_emergency_warning"
    inside_state_id = "binary_sensor.abc_emergency_john_inside_emergency_warning_zone"
    marker_id = "geo_location.abc_emergency_synthetic_person_synthetic_small"
    large_marker_id = "geo_location.abc_emergency_synthetic_person_synthetic_large"

    async with async_test_recorder(hass):
        with patch("custom_components.abcemergency.ABCEmergencyClient") as client_cls:
            fetch = AsyncMock(return_value=_feed(start.isoformat(), "extreme"))
            client_cls.return_value.async_get_emergencies_by_state = fetch
            for latitude, longitude, sample_time in (
                (-33.8688, 151.2093, sample_times[0]),
                (-33.9000, 151.2500, sample_times[1]),
            ):
                freezer.move_to(sample_time)
                hass.states.async_set(
                    "person.synthetic",
                    "home",
                    {"latitude": latitude, "longitude": longitude},
                )
                freezer_time = sample_time.isoformat()
                fetch.return_value = _feed(freezer_time, "extreme")
                if entry.entry_id not in hass.config_entries.async_entry_ids():
                    entry.add_to_hass(hass)
                    assert await hass.config_entries.async_setup(entry.entry_id)
                else:
                    await hass.data[DOMAIN][entry.entry_id].async_refresh()
                await _commit(hass)
            person_entities = [
                state.entity_id
                for state in hass.states.async_all()
                if state.entity_id.startswith("sensor.abc_emergency_john_")
                or state.entity_id.startswith("binary_sensor.abc_emergency_john_")
                or state.entity_id.startswith("geo_location.abc_emergency_synthetic_person_")
            ]
            recorded = await get_instance(hass).async_add_executor_job(
                _stored_states, hass, person_entities
            )
            live_values = {
                person_state_id: hass.states.get(person_state_id).state,
                marker_id: hass.states.get(marker_id).state,
            }
            live_nearest_attributes = dict(hass.states.get(person_state_id).attributes)
            live_marker_attributes = dict(hass.states.get(marker_id).attributes)
            live_large_marker_attributes = dict(hass.states.get(large_marker_id).attributes)
            live_binary_attributes = dict(
                hass.states.get("binary_sensor.abc_emergency_john_emergency_warning").attributes
            )
            registry = er.async_get(hass)
            before_reload = {
                item.unique_id: item.entity_id
                for item in er.async_entries_for_config_entry(registry, entry.entry_id)
            }
            assert await hass.config_entries.async_unload(entry.entry_id)
            await _commit(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
            await _commit(hass)
            after_reload = {
                item.unique_id: item.entity_id
                for item in er.async_entries_for_config_entry(registry, entry.entry_id)
            }
            assert after_reload == before_reload
            assert hass.states.get(person_state_id) is not None
            assert hass.states.get(marker_id) is not None
            assert hass.states.get(inside_state_id) is not None
            assert "nearest_distance_km" in hass.states.get(binary_state_id).attributes
            assert hass.states.get(binary_state_id).attributes["nearest_headline"]
            assert marker_id in hass.states.get(inside_state_id).attributes["containing_entity_ids"]
            assert any(
                marker_id in state.attributes.get("entity_ids", [])
                for state in hass.states.async_all("sensor")
            )
            after = await get_instance(hass).async_add_executor_job(
                _stored_states, hass, person_entities
            )
            assert "direction" in hass.states.get(person_state_id).attributes
            assert "direction" in hass.states.get(marker_id).attributes
            renamed = "geo_location.synthetic_renamed"
            before_rename = await hass.async_add_executor_job(_audit_rows, hass, marker_id)
            assert before_rename["linked_registry_events"] >= 1
            registry.async_update_entity(marker_id, new_entity_id=renamed)
            await _commit(hass)
            old = await hass.async_add_executor_job(_audit_rows, hass, marker_id)
            new = await hass.async_add_executor_job(_audit_rows, hass, renamed)
            assert old["linked_registry_events"] > before_rename["linked_registry_events"]
            assert new["linked_registry_events"] >= 1
            assert await hass.config_entries.async_unload(entry.entry_id)
            await _commit(hass)

    # This documents the unavoidable exposure: live values are unchanged, and
    # Recorder retains the location-dependent native state values in history.
    numeric_sensor_states = {
        state for state, _ in recorded[person_state_id] if state not in {"unknown", "unavailable"}
    }
    numeric_marker_states = {
        state for state, _ in recorded[marker_id] if state not in {"unknown", "unavailable"}
    }
    assert len(numeric_sensor_states) >= 2
    assert len(numeric_marker_states) >= 2
    assert len(recorded[binary_state_id]) >= 1
    person_only_fields = {
        "direction",
        "distance_km",
        "nearest_distance_km",
        "nearest_direction",
    }
    assert person_only_fields.isdisjoint(ABCEmergencySensor._unrecorded_attributes)
    assert person_only_fields <= ABCEmergencyPersonSensor._unrecorded_attributes
    assert person_only_fields.isdisjoint(ABCEmergencyBinarySensor._unrecorded_attributes)
    assert {"nearest_distance_km", "nearest_direction"} <= (
        ABCEmergencyPersonBinarySensor._unrecorded_attributes
    )
    assert "direction" not in ABCEmergencyGeolocationEvent._unrecorded_attributes
    assert "direction" in ABCEmergencyPersonGeolocationEvent._unrecorded_attributes
    assert float(recorded[person_state_id][0][0]) != float(live_values[person_state_id])
    assert live_values[person_state_id] == "5.11381489857886"
    # Person-specific subclasses omit location-derived attributes from Recorder,
    # while the native entity states and live values remain unchanged.
    assert "direction" not in recorded[person_state_id][0][1]
    assert "distance_km" not in recorded[person_state_id][0][1]
    assert "nearest_distance_km" not in recorded[binary_state_id][0][1]
    assert "nearest_direction" not in recorded[binary_state_id][0][1]
    assert "direction" in live_nearest_attributes
    assert "nearest_distance_km" in live_binary_attributes
    warning_state_rows = recorded["sensor.abc_emergency_john_warning_state"]
    assert any("inside_count" in attrs for _, attrs in warning_state_rows)
    assert any("nearby_count" in attrs for _, attrs in warning_state_rows)
    assert any(
        value == "on" and attrs.get("count") == 1 for value, attrs in recorded[inside_state_id]
    )
    for snapshot in (recorded, after):
        if legacy_links:
            assert snapshot[binary_state_id][0][1]["nearest_headline"]
            assert any(
                marker_id in attrs.get("containing_entity_ids", [])
                for _, attrs in snapshot[inside_state_id]
            )
            assert any(
                marker_id in attrs.get("entity_ids", [])
                for key, states in snapshot.items()
                if key.startswith("sensor.")
                for _, attrs in states
            )
        else:
            assert all(
                links.isdisjoint(attrs)
                for key, states in snapshot.items()
                if key.startswith(("binary_sensor.", "sensor."))
                for _, attrs in states
            )
    for entity_id, live_marker_attrs in (
        (marker_id, live_marker_attributes),
        (large_marker_id, live_large_marker_attributes),
    ):
        marker_rows = recorded[entity_id]
        assert len(marker_rows) >= 2
        assert all("direction" not in attrs for _, attrs in marker_rows)
        assert "direction" in live_marker_attrs
        # A single history row must not pair the person's distance with
        # the public incident point. Keep coordinates on the live map.
        assert {"latitude", "longitude"} <= live_marker_attrs.keys()
        assert all({"latitude", "longitude"}.isdisjoint(attrs) for _, attrs in marker_rows)
        assert any("alert_level" in attrs for _, attrs in marker_rows)
        assert all(
            float(state) == round(float(state), 1)
            for state, _ in marker_rows
            if state not in {"unknown", "unavailable"}
        )


@pytest.mark.parametrize("severity", ["extreme", "Synthetic ridge sector 43"])
async def test_nearest_distance_history_does_not_name_person_incident(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
    hass_storage: dict[str, object],
    freezer: FrozenDateTimeFactory,
    mock_config_entry_data_person: dict[str, object],
    mock_config_entry_data_zone: dict[str, object],
    severity: str,
) -> None:
    """Do not save a direct location reference beside the exact Person distance (#276)."""
    protected = {"latitude", "longitude", "direction", "geometry_type", "has_polygon", "geojson"}
    freezer.move_to("2026-01-10 00:00:00+00:00")
    person = MockConfigEntry(
        domain=DOMAIN,
        data={
            **mock_config_entry_data_person,
            CONF_PERSON_ENTITY_ID: "person.synthetic",
            CONF_PERSON_NAME: "Alex",
            CONF_ENTITY_SOURCE: "abc_emergency_alex",
        },
        title="Alex",
        unique_id="nearest-person",
        version=3,
    )
    zone = MockConfigEntry(
        domain=DOMAIN,
        data={**mock_config_entry_data_zone, CONF_ENTITY_SOURCE: SOURCE},
        title="Home",
        unique_id="nearest-zone",
        version=3,
    )
    original = "sensor.abc_emergency_alex_nearest_incident"
    renamed = "sensor.renamed_private_distance"
    fixed = "sensor.abc_emergency_home_nearest_incident"
    marker = "geo_location.abc_emergency_alex_synthetic_small"
    renamed_marker = "geo_location.renamed_private_marker"
    fixed_marker = "geo_location.abc_emergency_home_synthetic_small"
    marker_details = {
        "source",
        "event_type",
        "event_icon",
        "status",
        "size",
        "updated",
        "friendly_name",
        "warning_url",
        "agency",
        "has_polygon",
        "geometry_type",
        "area_description",
        "summary",
        "source_name",
        "source_url",
        "abc_radio_station",
        "abc_radio_url",
    }
    details = {
        "headline",
        "event_type",
        "contains_point",
        "has_polygon",
        "area_description",
        "summary",
        "source_name",
        "source_url",
        "abc_radio_station",
        "abc_radio_url",
    }
    stamp = "2026-01-09T23:59:57.314159+00:00"
    feed = _feed(stamp, "extreme")
    card = _emergency(SMALL_ID, 360, "extreme", stamp)
    card["alertLevelInfoPrepared"]["level"] = severity
    card["eventLabelPrepared"] = {"icon": "district-icon", "labelText": "Synthetic ridge"}
    card["cardBody"] = {
        "status": "Fire at Synthetic pass",
        "size": "Synthetic valley: 42 ha",
        "source": "Synthetic service",
    }
    feed["emergencies"] = [card, _emergency(LARGE_ID, 1200, "severe", stamp)]
    feed["features"] = [
        {
            "id": key,
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [151.2093, -33.8688]},
            "properties": {
                "id": key,
                "areaDesc": "Synthetic district",
                "textSummary": "Synthetic local detail",
                "orgName": "Synthetic service",
                "orgWeb": "https://example.org/synthetic",
                "affectedAbcRegion": {"region": "sydney", "brandName": "Synthetic station"},
            },
        }
        for key in (SMALL_ID, LARGE_ID)
    ]
    async with async_test_recorder(hass):
        with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
            client.return_value.async_get_emergencies_by_state = AsyncMock(return_value=feed)
            hass.states.async_set(
                "person.synthetic", "home", {"latitude": -33.9, "longitude": 151.25}
            )
            for entry in (zone, person):
                entry.add_to_hass(hass)
                assert await hass.config_entries.async_setup(entry.entry_id)
            await _commit(hass)
            for entity_id in (original, fixed):
                assert details <= hass.states.get(entity_id).attributes.keys()
            er.async_get(hass).async_update_entity(original, new_entity_id=renamed)
            for entity_id in (marker, fixed_marker):
                assert all(hass.states.get(entity_id).attributes[k] for k in marker_details)
            er.async_get(hass).async_update_entity(marker, new_entity_id=renamed_marker)
            await _commit(hass)
            freezer.tick(timedelta(minutes=5))
            hass.states.async_set(
                "person.synthetic", "not_home", {"latitude": -33.91, "longitude": 151.26}
            )
            assert await hass.config_entries.async_reload(person.entry_id)
            await _commit(hass)
            assert details <= hass.states.get(renamed).attributes.keys()
            assert all(hass.states.get(renamed_marker).attributes[k] for k in marker_details)
            live = hass.states.get(renamed_marker).attributes
            assert live["source"] == "abc_emergency_alex"
            assert live["event_type"] == "Synthetic ridge"
            assert live["event_icon"] == "district-icon"
            assert live["status"] == "Fire at Synthetic pass"
            assert live["size"] == "Synthetic valley: 42 ha"
            assert live["updated"] == stamp
            markers = await get_instance(hass).async_add_executor_job(
                _stored_states, hass, [marker, renamed_marker, fixed_marker]
            )
            assert any(marker_details <= attrs.keys() for _, attrs in markers[fixed_marker])
            assert markers[renamed_marker]
            marker_rows = markers[marker] + markers[renamed_marker]
            assert (
                len({float(v) for v, _ in marker_rows if v not in {"unknown", "unavailable"}}) >= 2
            )
            assert any("official_warning_tier" in attrs for _, attrs in marker_rows)
            for value, attrs in marker_rows:
                if value not in {"unknown", "unavailable"}:
                    assert attrs["official_warning_tier"] == "Emergency Warning"
                    assert attrs["warning_freshness"] == "current"
                    assert marker_details.isdisjoint(attrs), marker_details & attrs.keys()
                # Core writes registry placeholders without the platform's
                # exclusion list. They can name the incident but have no distance.
                exposed = marker_details & attrs.keys()
                if exposed:
                    assert value == "unavailable"
                    assert exposed == {"friendly_name"}
                    assert attrs["friendly_name"] == f"Synthetic warning {SMALL_ID}"
            assert all(protected.isdisjoint(attrs) for _, attrs in marker_rows)
            recorded = await get_instance(hass).async_add_executor_job(
                _stored_states, hass, [original, renamed, fixed]
            )
            assert any(details <= attrs.keys() for _, attrs in recorded[fixed])
            rows = recorded[original] + recorded[renamed]
            for entity_id in (renamed, renamed_marker, fixed, fixed_marker):
                assert hass.states.get(entity_id).attributes["hazard_severity"] == severity
            for history in (recorded[fixed], markers[fixed_marker]):
                assert any(attrs.get("hazard_severity") == severity for _, attrs in history)
            assert {
                kind: [value for value, attrs in history if "hazard_severity" in attrs]
                for kind, history in (("nearest", rows), ("marker", marker_rows))
            } == {"nearest": [], "marker": []}
            assert (
                len({float(value) for value, _ in rows if value not in {"unknown", "unavailable"}})
                >= 2
            )
            assert any("official_warning_tier" in attrs for _, attrs in rows)
            assert all(details.isdisjoint(attrs) for _, attrs in rows)

            # A neutral entity ID alone does not remove a household label.
            person_binary = "binary_sensor.abc_emergency_alex_emergency_warning"
            zone_binary = "binary_sensor.abc_emergency_home_emergency_warning"
            for entity_id in (renamed, person_binary):
                assert "Alex" in hass.states.get(entity_id).attributes["friendly_name"]
            binary = await get_instance(hass).async_add_executor_job(
                _stored_states, hass, [person_binary, zone_binary]
            )
            for history in (recorded[fixed], binary[zone_binary]):
                assert any("friendly_name" in attrs for _, attrs in history)
            assert any(value == "on" for value, _ in binary[person_binary])
            assert {
                kind: [
                    attrs["friendly_name"]
                    for value, attrs in history
                    if value != "unavailable" and "friendly_name" in attrs
                ]
                for kind, history in (("distance", rows), ("warning", binary[person_binary]))
            } == {"distance": [], "warning": []}

            assert await hass.config_entries.async_unload(person.entry_id)
            assert await hass.config_entries.async_unload(zone.entry_id)
            await _commit(hass)
        await hass.async_stop(force=True)
        freezer.tick(timedelta(minutes=5))
        with patch("custom_components.abcemergency.ABCEmergencyClient", client):
            async with async_test_home_assistant() as restarted:
                restarted.data.pop(loader.DATA_CUSTOM_COMPONENTS)
                async with async_test_recorder(restarted):
                    restarted.states.async_set(
                        "person.synthetic", "not_home", {"latitude": -33.92, "longitude": 151.27}
                    )
                    restored = MockConfigEntry(
                        domain=DOMAIN,
                        data=dict(person.data),
                        title="Alex",
                        unique_id=person.unique_id,
                        entry_id=person.entry_id,
                        version=3,
                    )
                    restored.add_to_hass(restarted)
                    assert await restarted.config_entries.async_setup(restored.entry_id)
                    await _commit(restarted)
                    current = restarted.states.get(marker)
                    assert current is not None
                    assert {
                        "latitude",
                        "longitude",
                        "direction",
                        "geometry_type",
                        "has_polygon",
                    } <= current.attributes.keys()
                    assert float(current.state) > 0
                    history = await get_instance(restarted).async_add_executor_job(
                        _stored_states, restarted, [marker, renamed_marker]
                    )
                    persisted = history[marker] + history[renamed_marker]
                    assert (
                        len({v for v, _ in persisted if v not in {"unknown", "unavailable"}}) >= 3
                    )
                    assert all(protected.isdisjoint(attrs) for _, attrs in persisted)
                    assert await restarted.config_entries.async_unload(restored.entry_id)
                    await _commit(restarted)
                await restarted.async_stop(force=True)


@pytest.mark.parametrize("keep_activity", [True, False], ids=["keep-activity", "include-only"])
async def test_documented_person_recorder_filters(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_config_entry_data_person: dict[str, object],
    mock_config_entry_data_zone: dict[str, object],
    keep_activity: bool,
) -> None:
    """Apply the published YAML to real, loaded entries and read on-disk rows."""
    guide = (Path(__file__).parents[1] / "docs" / "activity-timeline.md").read_text()
    privacy = guide.split("### Keep a person's history out of the Recorder", 1)[1]
    example = privacy.split("```yaml")[1 if keep_activity else 2].split("```", 1)[0]
    config = yaml.safe_load(example)["recorder"]
    person_id = "person.alex"
    tracker_id = "device_tracker.alex_phone"
    nearest = "sensor.abc_emergency_alex_nearest_incident"
    marker = "geo_location.abc_emergency_alex_synthetic_small"
    renamed_nearest = "sensor.alex_warning_distance"
    renamed_marker = "geo_location.alex_warning_marker"
    person_anchor = "sensor.abc_emergency_alex_warning_activity"
    zone_anchor = "sensor.abc_emergency_home_warning_activity"
    zone_nearest = "sensor.abc_emergency_home_nearest_incident"
    freezer.move_to("2026-01-10 00:00:00+00:00")
    entries = (
        MockConfigEntry(
            domain=DOMAIN,
            data={
                **mock_config_entry_data_person,
                CONF_PERSON_ENTITY_ID: person_id,
                CONF_PERSON_NAME: "Alex",
                CONF_ENTITY_SOURCE: "abc_emergency_alex",
            },
            title="Alex",
            unique_id="privacy-alex",
            version=3,
        ),
        MockConfigEntry(
            domain=DOMAIN,
            data={**mock_config_entry_data_zone, CONF_ENTITY_SOURCE: SOURCE},
            title="Home",
            unique_id="privacy-home",
            version=3,
        ),
    )

    def stored_activity_anchors() -> set[str | None]:
        with get_instance(hass).get_session() as session:
            payloads = session.scalars(
                select(EventData.shared_data)
                .select_from(Events)
                .join(EventData, Events.data_id == EventData.data_id)
                .join(EventTypes, Events.event_type_id == EventTypes.event_type_id)
                .where(EventTypes.event_type == "abc_emergency_inside_polygon")
            ).all()
        return {json.loads(payload).get("entity_id") for payload in payloads}

    async with async_test_recorder(hass, config):
        with patch("custom_components.abcemergency.ABCEmergencyClient") as client_cls:
            fetch = AsyncMock(return_value=_feed(datetime.now(UTC).isoformat(), "extreme"))
            client_cls.return_value.async_get_emergencies_by_state = fetch
            for entity_id in (person_id, tracker_id):
                hass.states.async_set(
                    entity_id, "home", {"latitude": -33.8688, "longitude": 151.2093}
                )
            for entry in entries:
                entry.add_to_hass(hass)
                assert await hass.config_entries.async_setup(entry.entry_id)
            await _commit(hass)

            registry = er.async_get(hass)
            assert "Alex" in hass.states.get(person_anchor).attributes["friendly_name"]
            registry.async_update_entity(person_anchor, name="Synthetic household label")
            registry.async_update_entity(nearest, new_entity_id=renamed_nearest)
            registry.async_update_entity(marker, new_entity_id=renamed_marker)
            await _commit(hass)
            freezer.tick(timedelta(minutes=5))
            hass.states.async_set(person_id, "not_home", {"latitude": -33.9, "longitude": 151.25})
            fetch.return_value = _feed(datetime.now(UTC).isoformat(), "severe")
            for entry in entries:
                await hass.data[DOMAIN][entry.entry_id].async_refresh()
            await _commit(hass)

            assert float(hass.states.get(renamed_nearest).state) > 0
            assert float(hass.states.get(renamed_marker).state) > 0
            private_ids = [person_id, tracker_id, nearest, marker, renamed_nearest, renamed_marker]
            private_ids += [
                state.entity_id
                for state in hass.states.async_all()
                if ".abc_emergency_alex_" in state.entity_id and state.entity_id != person_anchor
            ]
            stored = await get_instance(hass).async_add_executor_job(
                _stored_states, hass, [*private_ids, person_anchor, zone_anchor, zone_nearest]
            )
            assert {entity_id for entity_id in private_ids if stored[entity_id]} == set()
            assert bool(stored[person_anchor]) is keep_activity
            assert (
                hass.states.get(person_anchor).attributes["friendly_name"]
                == "Synthetic household label"
            )
            if keep_activity:
                labels = [
                    attrs.get("friendly_name")
                    for state, attrs in stored[person_anchor]
                    if state == "Event log"
                ]
                assert len(labels) >= 2
                assert labels == [None] * len(labels)
            assert any("friendly_name" in attrs for _, attrs in stored[zone_anchor])
            assert stored[zone_anchor]
            assert stored[zone_nearest]
            expected = {zone_anchor, person_anchor} if keep_activity else {zone_anchor}
            for target in (person_anchor, zone_anchor, renamed_marker, zone_nearest):
                counts = await hass.async_add_executor_job(_audit_rows, hass, target)
                assert counts["state_rows"] == len(stored[target])
                assert bool(counts["linked_abc_events"]) is (target in expected)
                assert counts["unresolved_abc_events_all_entries"] == 0
            assert (
                await get_instance(hass).async_add_executor_job(stored_activity_anchors) == expected
            )

            if not keep_activity:
                # Excluding a live anchor is not the same as disabling it.
                registry.async_update_entity(
                    person_anchor, disabled_by=er.RegistryEntryDisabler.USER
                )
                await _commit(hass)
                assert hass.states.get(person_anchor) is None
                freezer.tick(timedelta(minutes=5))
                fetch.return_value = _feed(datetime.now(UTC).isoformat(), "extreme")
                await hass.data[DOMAIN][entries[0].entry_id].async_refresh()
                await _commit(hass)
                assert await get_instance(hass).async_add_executor_job(stored_activity_anchors) == {
                    zone_anchor,
                    None,
                }
                counts = await hass.async_add_executor_job(_audit_rows, hass, person_anchor)
                assert counts["unresolved_abc_events_all_entries"] > 0
                assert counts["linked_abc_events"] == 0


@pytest.mark.parametrize("exclusions", [False, True], ids=["before", "after"])
async def test_recorder_rows_across_polls_and_restart(
    async_test_recorder: RecorderContext,
    hass: HomeAssistant,
    hass_storage: dict[str, object],
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
    mock_config_entry_data_zone: dict[str, object],
    exclusions: bool,
) -> None:
    """Persist real entities while warnings age, then read them after a restart."""
    if not exclusions:
        for entity_class in (
            ABCEmergencyGeolocationEvent,
            ABCEmergencySensor,
            ABCEmergencyBinarySensor,
        ):
            monkeypatch.setattr(
                entity_class,
                "_Entity__combined_unrecorded_attributes",
                entity_class._entity_component_unrecorded_attributes,
            )

    freezer.move_to("2026-01-10 00:00:00+00:00")
    start = datetime.now(UTC)
    updated = (start - timedelta(minutes=1)).isoformat()
    entry_data = {**mock_config_entry_data_zone, CONF_ENTITY_SOURCE: SOURCE}
    live_zone_marker_attributes: dict[str, object] = {}

    def make_entry() -> MockConfigEntry:
        return MockConfigEntry(
            domain=DOMAIN,
            data=entry_data,
            title="Home",
            unique_id="recorder-251",
            entry_id="recorder_251",
            version=3,
        )

    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_cls:
        fetch = AsyncMock(return_value=_feed(updated, "extreme"))
        client_cls.return_value.async_get_emergencies_by_state = fetch

        async with async_test_recorder(hass):
            entry = make_entry()
            entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
            await _commit(hass)
            _assert_live_payloads(hass)
            live_zone_nearest = hass.states.get("sensor.abc_emergency_home_nearest_incident")
            assert live_zone_nearest is not None
            assert "direction" in live_zone_nearest.attributes
            live_zone_marker_attributes.update(hass.states.get(SMALL_GEO).attributes)
            live_zone_binary = hass.states.get("binary_sensor.abc_emergency_home_emergency_warning")
            assert live_zone_binary is not None
            assert "nearest_distance_km" in live_zone_binary.attributes
            zone_history = await get_instance(hass).async_add_executor_job(
                _stored_states,
                hass,
                [live_zone_nearest.entity_id, SMALL_GEO, live_zone_binary.entity_id],
            )
            assert "direction" in zone_history[live_zone_nearest.entity_id][0][1]
            assert "nearest_distance_km" in zone_history[live_zone_binary.entity_id][0][1]
            assert "direction" in zone_history[SMALL_GEO][0][1]
            assert {"latitude", "longitude"} <= zone_history[SMALL_GEO][0][1].keys()

            # The same warnings age across polls; the last poll downgrades one.
            for level in ("extreme", "extreme", "extreme", "severe"):
                freezer.tick(timedelta(minutes=5))
                fetch.return_value = _feed(updated, level)
                await hass.data[DOMAIN][entry.entry_id].async_refresh()
                await _commit(hass)
            _assert_live_payloads(hass)
            entity_ids = _entity_ids(hass)
            assert await hass.config_entries.async_unload(entry.entry_id)
            await _commit(hass)
        await hass.async_stop(force=True)

        # A new Home Assistant process on the same database.
        freezer.tick(timedelta(minutes=5))
        async with async_test_home_assistant() as restarted:
            restarted.data.pop(loader.DATA_CUSTOM_COMPONENTS)
            async with async_test_recorder(restarted):
                assert restarted.states.get(SMALL_GEO) is None
                fetch.return_value = _feed(updated, "extreme")
                entry = make_entry()
                entry.add_to_hass(restarted)
                assert await restarted.config_entries.async_setup(entry.entry_id)
                await _commit(restarted)
                _assert_live_payloads(restarted)

                stored: dict[str, Stored] = {}
                for domain in ("all", *EXCLUDED):
                    selected = [e for e in entity_ids if domain == "all" or e.startswith(domain)]
                    stored[domain] = await get_instance(restarted).async_add_executor_job(
                        _read_stored, restarted, selected
                    )
                recorded = await _history(restarted, start - timedelta(seconds=1), entity_ids)
                assert await restarted.config_entries.async_unload(entry.entry_id)
                await _commit(restarted)
            await restarted.async_stop(force=True)

    print(f"Recorder measurement exclusions={exclusions} entities={len(entity_ids)}: {stored}")

    # Scalar history and warning transitions survive either way.
    emergency = recorded["binary_sensor.abc_emergency_home_emergency_warning"]
    inside = recorded["binary_sensor.abc_emergency_home_inside_emergency_warning_zone"]
    states = [state.state for state in emergency if state.state in ("on", "off")]
    assert [s for i, s in enumerate(states) if i == 0 or states[i - 1] != s] == ["on", "off", "on"]

    small = [state for state in recorded[SMALL_GEO] if "alert_level" in state.attributes]
    large = [state for state in recorded[LARGE_GEO] if state.state != "unavailable"]
    assert small
    assert large
    if exclusions:
        for states_of_entity in recorded.values():
            for state in states_of_entity:
                assert (
                    not EXCLUDED[state.entity_id.split(".")[0]]
                    & json.loads(json.dumps(dict(state.attributes))).keys()
                )
        assert all(state.attributes.get("has_polygon") for state in small)
        assert all("direction" in state.attributes for state in small)
        assert all(
            "inside_count" in state.attributes and "nearby_count" in state.attributes
            for state in recorded["sensor.abc_emergency_home_warning_state"]
            if state.state not in {"unknown", "unavailable"}
        )
        assert any("nearest_headline" in state.attributes for state in emergency)
        assert any(
            state.attributes.get("entity_ids")
            for key, rows in recorded.items()
            if key.startswith("sensor.")
            for state in rows
        )
        assert any("containing_entity_ids" in state.attributes for state in inside)
        assert "direction" in live_zone_marker_attributes
        # Without geometry the large marker stays under the size limit.
        assert any(state.attributes.get("alert_level") == "severe" for state in large)
        assert any(state.attributes.get("containing_entity_ids") for state in inside)
    else:
        assert any("geojson" in state.attributes for state in small)
        # Core already drops every attribute of a row over 16,384 bytes.
        assert all("alert_level" not in state.attributes for state in large)
        ages = [
            state.attributes["incidents"][0]["warning_age_text"]
            for state in recorded["binary_sensor.abc_emergency_home_inside_emergency_zone"]
            if state.attributes.get("incidents")
        ]
        # The changing age is what kept creating new attribute rows.
        assert len(set(ages)) > 1
    assert all(part.state_rows and part.attribute_bytes for part in stored.values())
    # Exclusions shrink attribute storage; they cannot remove state rows.
    if exclusions:
        assert stored["all"].attribute_bytes < 20_000
    else:
        assert stored["all"].attribute_bytes > 80_000
