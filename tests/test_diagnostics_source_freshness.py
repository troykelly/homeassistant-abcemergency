"""Source freshness counts in diagnostics (issues #253, #282).

A real loaded entry with a synthetic feed. Only counts leave the module.
An undated warning is reported as ``unknown``, never as ``current``.
"""

from __future__ import annotations

import json
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.diagnostics import async_get_config_entry_diagnostics

from .test_diagnostics_coverage import (
    MALFORMED,
    PERSON,
    _emergency,
    _load,
    _person_entry,
    _place_person,
    _refresh,
    _response,
    _zone_entry,
)


@pytest.fixture
def fetch() -> Generator[AsyncMock]:
    """Patch the ABC client with a synthetic fetch."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        mock = AsyncMock(return_value=_response())
        client.return_value.async_get_emergencies_by_state = mock
        yield mock


def _dated(emergency_id: str, when: str | None) -> dict[str, object]:
    record = _emergency(emergency_id)
    stamp = record["emergencyTimestampPrepared"]
    assert isinstance(stamp, dict)
    if when is None:
        del stamp["updatedTime"]
    else:
        stamp["updatedTime"] = when
    return record


def _ago(hours: float) -> str:
    return (datetime.now(UTC) - timedelta(hours=hours)).isoformat()


async def _freshness(hass: HomeAssistant, entry: object) -> object:
    report = await async_get_config_entry_diagnostics(hass, entry)  # type: ignore[arg-type]
    serialized = json.dumps(report)
    for secret in ("Wallaby", "Quokka", "AUREMER", "151.2", "-33.8", "2026-"):
        assert secret not in serialized
    return report["source_freshness"]


async def test_mixed_freshness_counts_each_label(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """Current, stale and undated warnings are counted apart."""
    fetch.return_value = _response(
        _dated("A-1", _ago(0.5)),
        _dated("A-2", _ago(5)),
        _dated("A-3", None),
        _dated("A-4", "not a time"),
    )
    entry = _zone_entry()
    await _load(hass, entry)

    assert await _freshness(hass, entry) == {"current": 1, "stale": 1, "unknown": 2}


async def test_clean_empty_feed_reports_no_freshness(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """With nothing seen there is nothing to count, and no zero is claimed."""
    entry = _zone_entry()
    await _load(hass, entry)

    assert await _freshness(hass, entry) is None


async def test_failed_refresh_withholds_earlier_counts(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """After a failed check the earlier snapshot is not binned."""
    fetch.return_value = _response(_dated("A-1", None))
    entry = _zone_entry()
    await _load(hass, entry)
    fetch.side_effect = TimeoutError("raw")
    await _refresh(hass, entry)

    assert await _freshness(hass, entry) is None


async def test_unloaded_entry_reports_no_freshness(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """An unloaded entry has no data to describe."""
    fetch.return_value = _response(_dated("A-1", None))
    entry = _zone_entry()
    await _load(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert await _freshness(hass, entry) is None


# --- The served file, with a clock that moves (report-time freshness) ---------


async def _served(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, entry: object
) -> dict[str, object]:
    """Return the ``data`` section of the file that Home Assistant serves."""
    client = await hass_client()
    response = await client.get(f"/api/diagnostics/config_entry/{entry.entry_id}")  # type: ignore[attr-defined]
    assert response.status == 200
    text = await response.text()
    data = json.loads(text)["data"]
    serialized = json.dumps(data)
    for secret in ("Wallaby", "Quokka", "Zanzibar", PERSON, "AUREMER", "151.2", "-33.8", "2026-"):
        assert secret not in serialized
    assert isinstance(data, dict)
    return data


def _at(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).isoformat()


async def test_outage_never_bins_the_earlier_snapshot(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A 2h59m warning is never reported current after a failed check."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()  # sign in at real time, before the clock is moved
    freezer.move_to(datetime.now(UTC))  # token times stay valid
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(hours=2, minutes=59))))
    entry = _zone_entry()
    await _load(hass, entry)
    assert (await _served(hass, hass_client, entry))["source_freshness"] == {"current": 1}

    fetch.side_effect = TimeoutError("raw")
    freezer.tick(timedelta(minutes=3))
    await _refresh(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["coverage_status"] == "failed"
    assert data["counts_basis"] == "earlier_check"
    assert data["source_freshness"] is None


async def test_retained_warnings_are_not_binned(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Warnings retained across a gap have no stated population, so no histogram."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()  # sign in at real time, before the clock is moved
    freezer.move_to(datetime.now(UTC))  # token times stay valid
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(hours=2, minutes=59))))
    entry = _zone_entry()
    await _load(hass, entry)
    fetch.return_value = _response(MALFORMED)  # lists none, with a gap
    freezer.tick(timedelta(minutes=3))
    await _refresh(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["counts_basis"] == "unconfirmed"
    assert data["source_freshness"] is None


async def test_clock_rollback_and_future_time_are_unknown(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A warning dated after the report time proves nothing."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()  # sign in at real time, before the clock is moved
    freezer.move_to(datetime.now(UTC))  # token times stay valid
    now = datetime.now(UTC)
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=10))))
    entry = _zone_entry()
    await _load(hass, entry)

    freezer.move_to(now - timedelta(hours=1))
    report = await async_get_config_entry_diagnostics(hass, entry)

    assert report["source_freshness"] == {"unknown": 1}


async def test_duplicates_are_withheld_not_counted(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A fresh time proves neither coverage nor which duplicate won (#282); nothing is binned."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()  # sign in at real time, before the clock is moved
    freezer.move_to(datetime.now(UTC))  # token times stay valid
    fetch.return_value = _response(
        _dated("A-1", _at(-timedelta(minutes=5))), _dated("A-1", _at(-timedelta(hours=9)))
    )
    entry = _zone_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["coverage_status"] == "completeness_unverified"
    assert data["feed_incomplete"] is None
    assert data["source_freshness"] is None


async def test_two_person_entries_share_data_only(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Each file's data section holds nothing of the other entry (#288 is not claimed fixed)."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()  # sign in at real time, before the clock is moved
    freezer.move_to(datetime.now(UTC))  # token times stay valid
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    _place_person(hass, -33.8688, 151.2093)
    person, zone = _person_entry(), _zone_entry()
    await _load(hass, person)
    await _load(hass, zone)

    for entry, foreign in ((person, zone), (zone, person)):
        client = await hass_client()
        response = await client.get(f"/api/diagnostics/config_entry/{entry.entry_id}")
        data = json.dumps(json.loads(await response.text())["data"])
        assert foreign.entry_id not in data
        assert '"source_freshness": {"current": 1}' in data


def _far_centroid_polygon(emergency_id: str, when: str) -> dict[str, object]:
    """A warning that contains the zone but whose centroid is far outside its radius."""
    record = _dated(emergency_id, when)
    record["geometry"] = {
        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
        "type": "GeometryCollection",
        "geometries": [
            {
                "type": "Polygon",
                "coordinates": [
                    [[150.9, -33.0], [150.9, -34.5], [155.9, -34.5], [150.9, -33.0]],
                ],
            }
        ],
    }
    return record


async def test_containing_only_warning_is_counted_once(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A containing polygon with a far centroid is in the population, once."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    freezer.move_to(datetime.now(UTC))
    fetch.return_value = _response(
        _far_centroid_polygon("P-1", _at(-timedelta(minutes=5))),
        _dated("A-2", _at(-timedelta(hours=4))),
    )
    entry = _zone_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["inside_polygon"] is True
    assert data["containing_count"] == 1
    assert data["source_freshness"] == {"current": 1, "stale": 1}


async def test_partial_refresh_withholds_the_histogram(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A retained union of warnings has no stated population, so it is not binned."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    freezer.move_to(datetime.now(UTC))
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    entry = _zone_entry()
    await _load(hass, entry)
    fetch.return_value = _response(_dated("A-2", _at(-timedelta(hours=5))), MALFORMED)
    await _refresh(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["coverage_status"] == "incomplete"
    assert data["source_freshness"] is None


async def test_failed_check_after_a_partial_one_stays_withheld(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Retained provenance is not proven by a later timeout on the same snapshot."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    freezer.move_to(datetime.now(UTC))
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    entry = _zone_entry()
    await _load(hass, entry)
    fetch.return_value = _response(_dated("A-2", _at(-timedelta(hours=5))), MALFORMED)
    await _refresh(hass, entry)
    assert (await _served(hass, hass_client, entry))["source_freshness"] is None

    fetch.side_effect = TimeoutError("raw")
    freezer.tick(timedelta(minutes=3))
    await _refresh(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["counts_basis"] == "earlier_check"
    assert data["source_freshness"] is None
    assert data["source_freshness_population"] is None


async def test_failed_check_after_a_complete_one_is_also_withheld(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Only the latest successful check is binned; an earlier one has no tracked provenance."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    freezer.move_to(datetime.now(UTC))
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(hours=2, minutes=59))))
    entry = _zone_entry()
    await _load(hass, entry)
    fetch.side_effect = TimeoutError("raw")
    freezer.tick(timedelta(minutes=3))
    await _refresh(hass, entry)

    assert (await _served(hass, hass_client, entry))["source_freshness"] is None


async def test_restart_without_a_check_reports_nothing(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
) -> None:
    """After a reload whose first check fails there is no snapshot to bin."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    entry = _zone_entry()
    await _load(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)
    fetch.side_effect = TimeoutError("raw")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] is None
    assert data["source_freshness_population"] is None


async def test_population_is_named_for_each_instance_type(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
) -> None:
    """State mode lists every record; zone and person list nearby or containing."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    zone = _zone_entry()
    await _load(hass, zone)
    state = MockConfigEntry(
        domain=DOMAIN,
        data={"instance_type": "state", CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
        version=3,
    )
    await _load(hass, state)

    zone_data = await _served(hass, hass_client, zone)
    state_data = await _served(hass, hass_client, state)

    assert zone_data["source_freshness_population"] == "nearby_or_containing"
    assert state_data["source_freshness_population"] == "listed_records_after_state_filter"
    assert state_data["source_freshness"] == {"current": 1}


async def test_latest_check_ages_while_no_refresh_runs(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Between polls the clock passes 3 hours, and the report says stale."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    freezer.move_to(datetime.now(UTC))
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(hours=2, minutes=59))))
    entry = _zone_entry()
    await _load(hass, entry)
    assert (await _served(hass, hass_client, entry))["source_freshness"] == {"current": 1}

    freezer.tick(timedelta(minutes=3))
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] == {"stale": 1}
    assert data["source_freshness_population"] == "nearby_or_containing"


async def _state_served(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    *records: dict[str, object],
) -> dict[str, object]:
    fetch.return_value = _response(*records)
    state = MockConfigEntry(
        domain=DOMAIN,
        data={"instance_type": "state", CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
        version=3,
    )
    await _load(hass, state)
    return await _served(hass, hass_client, state)


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
async def test_state_duplicate_ids_withhold_the_histogram(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    order: tuple[int, int],
) -> None:
    """Which duplicate is shown depends on feed order (#282), so nothing is binned."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    pair = [
        _dated("D-1", _at(-timedelta(minutes=5))),
        _dated("D-1", _at(-timedelta(hours=9))),
    ]
    data = await _state_served(hass, hass_client, fetch, *(pair[i] for i in order))

    assert data["source_freshness"] is None
    assert data["source_freshness_population"] is None


async def test_state_population_label_asserts_no_geography(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
) -> None:
    """A record that carries no state tag is only 'returned for' the state."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    melbourne = _dated("M-1", _at(-timedelta(minutes=5)))
    melbourne["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [{"type": "Point", "coordinates": [144.96, -37.81]}],
    }
    data = await _state_served(hass, hass_client, fetch, melbourne)

    assert data["source_freshness"] == {"current": 1}
    assert data["source_freshness_population"] == "listed_records_after_state_filter"


def _border_response(state: str, *records: dict[str, object]) -> dict[str, object]:
    """A response whose features tag each record with ``state``, near the border zone."""
    for record in records:
        record["geometry"] = {
            "type": "GeometryCollection",
            "geometries": [{"type": "Point", "coordinates": [146.92, -36.08]}],
        }
    response = _response(*records)
    response["features"] = [
        {
            "type": "Feature",
            "id": record["id"],
            "properties": {"state": state, "id": record["id"]},
            "geometry": {"type": "Point", "coordinates": [146.92, -36.08]},
        }
        for record in records
    ]
    return response


@pytest.mark.parametrize("fresh_first", [True, False])
async def test_same_id_from_two_state_feeds_withholds(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    fresh_first: bool,
) -> None:
    """A border zone reads two feeds. The merge keeps the first copy of an ID (#282)."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    fresh, old = _at(-timedelta(minutes=5)), _at(-timedelta(hours=9))
    times = {"nsw": fresh if fresh_first else old, "vic": old if fresh_first else fresh}

    async def by_state(state: str) -> dict[str, object]:
        return _border_response(state, _dated("B-1", times[state]))

    fetch.side_effect = by_state
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Quokka Lane",
            CONF_LATITUDE: -36.08,
            CONF_LONGITUDE: 146.92,
        },
        unique_id="border-253",
    )
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] is None
    assert data["source_freshness_population"] is None


async def test_same_id_twice_in_one_feed_withholds_for_a_zone(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
) -> None:
    """The second copy of an ID inside one feed is dropped before diagnostics."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    fetch.return_value = _response(
        _dated("W-1", _at(-timedelta(minutes=5))), _dated("W-1", _at(-timedelta(hours=9)))
    )
    entry = _zone_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] is None


async def test_one_record_nearby_and_containing_counts_once(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
) -> None:
    """The same record in both lists is not a duplicate."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    record = _dated("N-1", _at(-timedelta(minutes=5)))
    record["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {
                "type": "Polygon",
                "coordinates": [
                    [[151.0, -33.7], [151.0, -34.0], [151.4, -34.0], [151.4, -33.7], [151.0, -33.7]]
                ],
            }
        ],
    }
    fetch.return_value = _response(record)
    entry = _zone_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["inside_polygon"] is True
    assert data["source_freshness"] == {"current": 1}


def _border_zone() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Quokka Lane",
            CONF_LATITUDE: -36.08,
            CONF_LONGITUDE: 146.92,
        },
        unique_id="border-inflight-253",
    )


async def test_published_snapshot_keeps_its_own_duplicate_provenance(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
) -> None:
    """A poll in flight does not change what the published snapshot says."""
    import asyncio

    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    fresh, old = _at(-timedelta(minutes=5)), _at(-timedelta(hours=9))
    times = {"nsw": fresh, "vic": old}

    async def duplicate(state: str) -> dict[str, object]:
        return _border_response(state, _dated("B-1", times[state]))

    fetch.side_effect = duplicate
    entry = _border_zone()
    await _load(hass, entry)
    assert (await _served(hass, hass_client, entry))["source_freshness"] is None

    gate = asyncio.Event()

    async def single(state: str) -> dict[str, object]:
        await gate.wait()
        return _border_response(state, _dated(f"S-{state}", fresh))

    fetch.side_effect = single
    refresh = hass.async_create_task(hass.data[DOMAIN][entry.entry_id].async_refresh())
    await asyncio.sleep(0)
    data = await _served(hass, hass_client, entry)  # new poll in flight, nothing published

    assert data["source_freshness"] is None
    gate.set()
    await refresh


async def test_cancelled_poll_does_not_leave_a_false_histogram(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
) -> None:
    """A poll cancelled mid-flight leaves the duplicate snapshot withheld."""
    import asyncio

    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    fresh, old = _at(-timedelta(minutes=5)), _at(-timedelta(hours=9))
    times = {"nsw": fresh, "vic": old}

    async def duplicate(state: str) -> dict[str, object]:
        return _border_response(state, _dated("B-1", times[state]))

    fetch.side_effect = duplicate
    entry = _border_zone()
    await _load(hass, entry)

    async def hang(state: str) -> dict[str, object]:
        await asyncio.Event().wait()
        raise AssertionError

    fetch.side_effect = hang
    refresh = hass.async_create_task(hass.data[DOMAIN][entry.entry_id].async_refresh())
    await asyncio.sleep(0)
    refresh.cancel()
    with pytest.raises(asyncio.CancelledError):
        await refresh

    assert (await _served(hass, hass_client, entry))["source_freshness"] is None


async def test_unpublished_duplicate_poll_does_not_hide_a_good_histogram(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
) -> None:
    """A duplicate seen only by a poll that is still running is not in the report."""
    import asyncio

    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    fresh = _at(-timedelta(minutes=5))

    async def clean(state: str) -> dict[str, object]:
        return _border_response(state, _dated(f"S-{state}", fresh))

    fetch.side_effect = clean
    entry = _border_zone()
    await _load(hass, entry)
    assert (await _served(hass, hass_client, entry))["source_freshness"] == {"current": 2}

    gate = asyncio.Event()

    async def duplicate(state: str) -> dict[str, object]:
        await gate.wait()
        return _border_response(state, _dated("B-1", fresh))

    fetch.side_effect = duplicate
    refresh = hass.async_create_task(hass.data[DOMAIN][entry.entry_id].async_refresh())
    await asyncio.sleep(0)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] == {"current": 2}
    gate.set()
    await refresh


@pytest.mark.parametrize("blank", [" ", "\t", "\u00a0"])
async def test_blank_id_record_withholds_the_histogram_for_zone_and_state(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    blank: str,
) -> None:
    """A record whose ID is only whitespace cannot be attributed, so nothing is binned."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()
    fetch.return_value = _response(
        _dated("V-1", _at(-timedelta(minutes=5))), _dated(blank, _at(-timedelta(hours=9)))
    )
    zone = _zone_entry()
    await _load(hass, zone)
    zone_data = await _served(hass, hass_client, zone)
    state_data = await _state_served(hass, hass_client, fetch, *fetch.return_value["emergencies"])

    assert zone_data["source_freshness"] is None
    assert state_data["source_freshness"] is None


async def test_caller_context_is_not_changed_by_a_refresh(
    hass: HomeAssistant,
    fetch: AsyncMock,
) -> None:
    """Refreshing from a caller leaves no provenance behind in its context."""
    import contextvars

    entry = _zone_entry()
    await _load(hass, entry)
    before = {var: var.get(None) for var in contextvars.copy_context()}
    await hass.data[DOMAIN][entry.entry_id].async_refresh()

    assert {var: var.get(None) for var in contextvars.copy_context()} == before
