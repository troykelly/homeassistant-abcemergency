"""Source freshness counts in diagnostics (issues #253, #282, #298).

Every case loads a real config entry and reads the file that Home Assistant
serves over authenticated HTTP. Only the ABC client is synthetic.

Only state entries export a count: the state feed is public and not tied to a
place. A zone or person count of nearby warnings would show which public
warnings are near the monitored point, so those entries never export one.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.abcemergency import coordinator as module
from custom_components.abcemergency.const import CONF_STATE, DOMAIN
from custom_components.abcemergency.diagnostics import async_get_config_entry_diagnostics
from custom_components.abcemergency.models import EmergencyIncident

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

POPULATION = "listed_records_after_state_filter"


@pytest.fixture
def fetch() -> Generator[AsyncMock]:
    """Patch the ABC client with a synthetic fetch."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        mock = AsyncMock(return_value=_response())
        client.return_value.async_get_emergencies_by_state = mock
        yield mock


def _state_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"instance_type": "state", CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
        version=3,
    )


def _dated(emergency_id: str, when: str | None) -> dict[str, object]:
    record = _emergency(emergency_id)
    stamp = record["emergencyTimestampPrepared"]
    assert isinstance(stamp, dict)
    if when is None:
        del stamp["updatedTime"]
    else:
        stamp["updatedTime"] = when
    return record


def _at(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).isoformat()


async def _served(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, entry: MockConfigEntry
) -> dict[str, object]:
    """Return the ``data`` section of the file that Home Assistant serves."""
    client = await hass_client()
    response = await client.get(f"/api/diagnostics/config_entry/{entry.entry_id}")
    assert response.status == 200
    data = json.loads(await response.text())["data"]
    serialized = json.dumps(data)
    for secret in ("Wallaby", "Quokka", "Zanzibar", PERSON, "AUREMER", "151.2", "-33.8", "2026-"):
        assert secret not in serialized
    assert isinstance(data, dict)
    return data


@pytest.fixture
async def signed_in(hass: HomeAssistant, hass_client: ClientSessionGenerator) -> None:
    """Sign in at real time, before a test moves the clock."""
    assert await async_setup_component(hass, "diagnostics", {})
    await hass_client()


async def test_state_counts_each_label(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """Current, stale and undated warnings are counted apart, with a stated population."""
    fetch.return_value = _response(
        _dated("A-1", _at(-timedelta(minutes=30))),
        _dated("A-2", _at(-timedelta(hours=5))),
        _dated("A-3", None),
        _dated("A-4", "not a time"),
    )
    entry = _state_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] == {"current": 1, "stale": 1, "unknown": 2}
    assert data["source_freshness_population"] == POPULATION


async def test_zone_and_person_never_export_a_count(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """A count of nearby warnings would point at the monitored area."""
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    _place_person(hass, -33.8688, 151.2093)
    zone, person = _zone_entry(), _person_entry()
    await _load(hass, zone)
    await _load(hass, person)

    for entry in (zone, person):
        data = await _served(hass, hass_client, entry)
        assert data["total_count"] == 1
        assert data["source_freshness"] is None
        assert data["source_freshness_population"] is None


async def test_two_entries_hold_nothing_of_each_other(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """The data section of each entry names no other entry (#288 is not claimed fixed)."""
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    state, zone = _state_entry(), _zone_entry()
    await _load(hass, state)
    await _load(hass, zone)

    state_data = json.dumps(await _served(hass, hass_client, state))
    zone_data = json.dumps(await _served(hass, hass_client, zone))

    assert zone.entry_id not in state_data
    assert state.entry_id not in zone_data
    assert '"source_freshness": {"current": 1}' in state_data


async def test_clean_empty_feed_reports_no_zero(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """Nothing listed means no count, and no zero is claimed."""
    entry = _state_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] is None
    assert data["source_freshness_population"] is None


async def test_unloaded_entry_reports_nothing(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """An unloaded entry has no data to describe."""
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    entry = _state_entry()
    await _load(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert (await _served(hass, hass_client, entry))["source_freshness"] is None


async def test_latest_check_ages_while_no_refresh_runs(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
    signed_in: None,
) -> None:
    """Between polls the clock passes 3 hours, and the report says stale."""
    freezer.move_to(datetime.now(UTC))
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(hours=2, minutes=59))))
    entry = _state_entry()
    await _load(hass, entry)
    assert (await _served(hass, hass_client, entry))["source_freshness"] == {"current": 1}

    freezer.tick(timedelta(minutes=3))

    assert (await _served(hass, hass_client, entry))["source_freshness"] == {"stale": 1}


async def test_failed_check_never_bins_the_earlier_snapshot(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
    signed_in: None,
) -> None:
    """A 2h59m warning is never reported current after a failed check."""
    freezer.move_to(datetime.now(UTC))
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(hours=2, minutes=59))))
    entry = _state_entry()
    await _load(hass, entry)
    fetch.side_effect = TimeoutError("raw")
    freezer.tick(timedelta(minutes=3))
    await _refresh(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["coverage_status"] == "failed"
    assert data["counts_basis"] == "earlier_check"
    assert data["source_freshness"] is None


async def test_partial_then_timeout_stays_withheld(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """A snapshot with a gap is withheld, and a later timeout does not change that."""
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    entry = _state_entry()
    await _load(hass, entry)
    fetch.return_value = _response(_dated("A-2", _at(-timedelta(hours=5))), MALFORMED)
    await _refresh(hass, entry)
    partial = await _served(hass, hass_client, entry)
    fetch.side_effect = TimeoutError("raw")
    await _refresh(hass, entry)
    failed = await _served(hass, hass_client, entry)

    assert partial["coverage_status"] == "incomplete"
    assert partial["source_freshness"] is None
    assert failed["counts_basis"] == "earlier_check"
    assert failed["source_freshness"] is None


async def test_restart_with_a_failed_first_check_reports_nothing(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """After a reload whose first check fails there is no snapshot to bin."""
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    entry = _state_entry()
    await _load(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)
    fetch.side_effect = TimeoutError("raw")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] is None
    assert data["source_freshness_population"] is None


@pytest.mark.parametrize("mode", ["state", "zone", "person"])
@pytest.mark.parametrize("partial", [False, True])
async def test_repeated_source_after_clock_rollback(
    hass: HomeAssistant, fetch: AsyncMock, freezer: FrozenDateTimeFactory, mode: str, partial: bool
) -> None:
    """A clock correction alone cannot make an old warning fresh (#434)."""
    start = datetime.now(UTC)
    freezer.move_to(start)
    record = _dated("A", _at(-timedelta(seconds=10801)))
    fetch.return_value = _response(record)
    if mode == "person":
        _place_person(hass, -33.8688, 151.2093)
    entry = {"zone": _zone_entry, "state": _state_entry, "person": _person_entry}[mode]()
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    original = coordinator.data.incidents[0]
    assert original.warning_freshness == "stale"
    freezer.move_to(start - timedelta(minutes=10))
    if mode == "state":
        report = await async_get_config_entry_diagnostics(hass, entry)
        assert report["source_freshness"] == {"unknown": 1}
    fetch.return_value = _response(record, MALFORMED) if partial else _response(record)
    await _refresh(hass, entry)
    repeated = coordinator.data.incidents[0]
    assert repeated.updated == original.updated
    assert repeated.official_warning_tier == original.official_warning_tier
    assert repeated.warning_freshness == "unknown"
    assert repeated.warning_age_seconds is None
    freezer.move_to(start - timedelta(minutes=5))
    await _refresh(hass, entry)
    assert coordinator.data.incidents[0].warning_freshness == "unknown"
    if mode != "state":
        fetch.return_value = _response(MALFORMED, _dated("other", None))
        await _refresh(hass, entry)
        retained = next(i for i in coordinator.data.incidents if i.id == original.id)
        assert retained.warning_freshness == "unknown"
    freezer.move_to(start + timedelta(seconds=1))
    fetch.return_value = _response(record)
    await _refresh(hass, entry)
    assert coordinator.data.incidents[0].warning_freshness == "stale"
    fetch.return_value = _response(_dated("A", _at(-timedelta(seconds=30))))
    await _refresh(hass, entry)
    assert coordinator.data.incidents[0].warning_freshness == "current"


async def test_clock_rollback_is_unknown(
    hass: HomeAssistant,
    fetch: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A warning dated after the report time proves nothing."""
    now = datetime.now(UTC)
    freezer.move_to(now)
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=10))))
    entry = _state_entry()
    await _load(hass, entry)

    freezer.move_to(now - timedelta(hours=1))
    report = await async_get_config_entry_diagnostics(hass, entry)

    assert report["source_freshness"] == {"unknown": 1}


@pytest.mark.parametrize("failed", [False, True])
async def test_completed_state_task_withholds_previous_freshness(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    failed: bool,
) -> None:
    """Read diagnostics after task completion but before the State waiter wakes."""
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    entry = _state_entry()
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert (await _served(hass, hass_client, entry))["source_freshness"] == {"current": 1}
    reports: list[asyncio.Task[dict[str, object]]] = []

    async def response(state: str) -> object:
        assert coordinator.diagnostics_publication_gap is None
        # Queue the download without eager execution in the client task.
        reports.append(asyncio.create_task(async_get_config_entry_diagnostics(hass, entry)))
        if failed:
            raise TimeoutError
        return _response(_dated("B-1", None), _dated("B-2", None))

    with patch.object(coordinator._client, "async_get_emergencies_by_state", response):
        await _refresh(hass, entry)
    (download,) = reports
    pending = await download
    assert pending["counts_basis"] == "earlier_check"
    assert pending["coverage_reason"] == "publication_pending"
    assert pending["total_count"] == 1
    assert pending["source_freshness"] is None
    assert coordinator.diagnostics_publication_gap is None
    assert coordinator.last_update_success is not failed
    if failed:
        fetch.return_value = _response(_dated("B-1", None), _dated("B-2", None))
        await _refresh(hass, entry)
    published = await _served(hass, hass_client, entry)
    assert published["counts_basis"] == "latest_check"
    assert published["source_freshness"] == {"unknown": 2}


@pytest.mark.parametrize("cancel", [False, True])
@pytest.mark.parametrize("partial", [False, True])
async def test_state_waiting_for_history_withholds_freshness(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    cancel: bool,
    partial: bool,
) -> None:
    """Do not label earlier State counts as latest while a new check awaits storage."""
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    entry = _state_entry()
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert (await _served(hass, hass_client, entry))["source_freshness"] == {"current": 1}
    rows = [_dated("B-1", None), _dated("B-2", None)]
    if partial:
        rows.append(MALFORMED)
    fetch.return_value = _response(*rows)
    started = asyncio.Event()
    resume = asyncio.Event()
    save = coordinator._save_seen_incidents

    async def pause() -> None:
        started.set()
        await resume.wait()
        await save()

    with patch.object(coordinator, "_save_seen_incidents", pause):
        refresh = asyncio.create_task(coordinator.async_refresh())
        try:
            async with asyncio.timeout(5):
                await started.wait()
            coordinator.async_update_listeners()
            requests = fetch.await_count
            pending = await _served(hass, hass_client, entry)
            assert fetch.await_count == requests
        finally:
            if cancel:
                refresh.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await refresh
            else:
                resume.set()
                await refresh
    assert pending["counts_basis"] == "earlier_check"
    assert pending["coverage_reason"] == "publication_pending"
    assert pending["total_count"] == 1
    assert pending["source_freshness"] is None
    assert pending["source_freshness_population"] is None
    if cancel:
        interrupted = await _served(hass, hass_client, entry)
        assert interrupted["counts_basis"] == "earlier_check"
        assert interrupted["coverage_reason"] != "publication_pending"
        await _refresh(hass, entry)
    published = await _served(hass, hass_client, entry)
    assert published["total_count"] == 2
    assert published["coverage_reason"] == (
        "data_incomplete" if partial else "completeness_unverified"
    )
    assert published["source_freshness"] == (None if partial else {"unknown": 2})


@pytest.mark.parametrize("cancel", [False, True])
async def test_person_waiting_for_history_reports_earlier_check(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    cancel: bool,
) -> None:
    """A previous write can still hold the lock when the next fix has been checked."""
    _place_person(hass, -33.8688, 151.2093)
    entry = _person_entry()
    fetch.return_value = _response()
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    fetch.return_value = _response(_dated("B-1", None))
    queued = asyncio.Event()
    save = coordinator._save_seen_incidents

    async def checkpoint() -> None:
        queued.set()
        await save()

    with patch.object(coordinator, "_save_seen_incidents", checkpoint):
        async with coordinator._history_lock:
            refresh = asyncio.create_task(coordinator.async_refresh())
            async with asyncio.timeout(5):
                await queued.wait()
            coordinator.async_update_listeners()
            pending = await _served(hass, hass_client, entry)
            if cancel:
                refresh.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await refresh
        if not cancel:
            await refresh
    await hass.async_block_till_done()
    assert pending["counts_basis"] == "earlier_check"
    assert pending["coverage_reason"] == "publication_pending"
    assert pending["total_count"] is None  # A zero is never exported as evidence of absence.
    assert pending["source_freshness"] is None
    if cancel:
        interrupted = await _served(hass, hass_client, entry)
        assert interrupted["counts_basis"] == "earlier_check"
        assert interrupted["coverage_reason"] != "publication_pending"
        await _refresh(hass, entry)
    published = await _served(hass, hass_client, entry)
    assert published["total_count"] == 1
    assert published["counts_basis"] == "latest_check"
    assert published["source_freshness"] is None


@pytest.mark.parametrize("person", [False, True])
async def test_cancelled_geometry_withholds_previous_check(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    person: bool,
) -> None:
    """Unfinished polygon work must not qualify previous counts or Zone grants."""
    _place_person(hass, -33.8688, 151.2093)
    entry = _person_entry() if person else _zone_entry()
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    token = coordinator.fixed_publication
    assert (token is None) == person
    card = _emergency()
    card["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[150, -35], [153, -35], [153, -32], [150, -32], [150, -35]]],
    }
    fetch.return_value = _response(card)
    started = asyncio.Event()
    release = threading.Event()
    prepare = module._prepare_geometry_batch

    def worker(batch: list[EmergencyIncident]) -> None:
        hass.loop.call_soon_threadsafe(started.set)
        assert release.wait(10)
        prepare(batch)

    with patch.object(module, "_prepare_geometry_batch", worker):
        refresh = asyncio.create_task(coordinator.async_refresh())
        try:
            await asyncio.wait_for(started.wait(), 5)
            grant = coordinator.fixed_publication
            coordinator.async_update_listeners()
            pending = await _served(hass, hass_client, entry)
            refresh.cancel()
            with pytest.raises(asyncio.CancelledError):
                await refresh
        finally:
            release.set()
    assert pending["counts_basis"] == "earlier_check"
    assert pending["coverage_reason"] == "publication_pending"
    assert grant is None and coordinator.fixed_publication is None
    assert coordinator.diagnostics_publication_gap == "publication_cancelled"
    await _refresh(hass, entry)
    assert coordinator.diagnostics_publication_gap is None
    assert (coordinator.fixed_publication is None) == person
    assert (await _served(hass, hass_client, entry))["counts_basis"] == "latest_check"


async def test_cancelled_refresh_reports_by_its_own_basis(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """A poll cancelled mid-flight never leaves an earlier snapshot binned as latest."""
    fetch.return_value = _response(_dated("A-1", _at(-timedelta(minutes=5))))
    entry = _state_entry()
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

    data = await _served(hass, hass_client, entry)

    # Core 2024.12 preserves success, but the cancelled check cannot certify
    # the old snapshot. Withhold its freshness until a real poll recovers.
    if data["last_refresh_succeeded"]:
        assert data["coverage_status"] == "incomplete"
        assert data["coverage_reason"] == "publication_cancelled"
    else:
        assert data["coverage_status"] == "failed"
    assert data["counts_basis"] == "earlier_check"
    assert data["source_freshness"] is None

    fetch.side_effect = None
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    recovered = await _served(hass, hass_client, entry)
    assert recovered["counts_basis"] == "latest_check"
    assert recovered["source_freshness"] == {"current": 1}


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
async def test_duplicate_ids_in_a_state_feed_withhold(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    order: tuple[int, int],
) -> None:
    """Which duplicate is shown depends on feed order (#282), so nothing is binned."""
    pair = [_dated("D-1", _at(-timedelta(minutes=5))), _dated("D-1", _at(-timedelta(hours=9)))]
    fetch.return_value = _response(*(pair[i] for i in order))
    entry = _state_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] is None
    assert data["source_freshness_population"] is None


@pytest.mark.parametrize(
    "blank",
    [
        " ",
        "\t",
        "\u00a0",
        "\u200b",
        "\u2060",
        "\ufeff",
        "\u200d",
        "\u3164",
        "\u115f",
        "\uffa0",
        "AUREMER-\u200b0123",  # an ordinary ID with an invisible character inside
        "AUREMER-0123\u3164",
        "AUREMER-0123\n",
        "AUREMER-\x00",
        "AUREMER-\u0430bc",  # Cyrillic a
        "\uff21UREMER-1",  # full-width A
        "A" * 129,
    ],
)
async def test_blank_or_invisible_ids_withhold(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    blank: str,
) -> None:
    """An ID that names nothing cannot be attributed to one warning (#298)."""
    fetch.return_value = _response(
        _dated("V-1", _at(-timedelta(minutes=5))), _dated(blank, _at(-timedelta(hours=9)))
    )
    entry = _state_entry()
    await _load(hass, entry)

    assert (await _served(hass, hass_client, entry))["source_freshness"] is None


async def test_documented_id_shape_is_binned(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """The documented shape, AUREMER- and hex digits, is within the grammar."""
    fetch.return_value = _response(
        _dated("AUREMER-2e8be225833f43cc63cccf9eef5f0922", _at(-timedelta(minutes=5))),
        _dated("AUREMER-72446a8d6888092c5e42f6ed9985f935", _at(-timedelta(hours=9))),
    )
    entry = _state_entry()
    await _load(hass, entry)

    assert (await _served(hass, hass_client, entry))["source_freshness"] == {
        "current": 1,
        "stale": 1,
    }


async def test_non_text_id_withholds(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """A number is not an identifier."""
    odd = _dated("V-2", _at(-timedelta(hours=9)))
    odd["id"] = 12345
    fetch.return_value = _response(_dated("V-1", _at(-timedelta(minutes=5))), odd)
    entry = _state_entry()
    await _load(hass, entry)

    assert (await _served(hass, hass_client, entry))["source_freshness"] is None


async def test_state_label_asserts_no_geography(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """A record with no state tag is only 'listed after the state filter'."""
    melbourne = _dated("M-1", _at(-timedelta(minutes=5)))
    melbourne["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [{"type": "Point", "coordinates": [144.96, -37.81]}],
    }
    fetch.return_value = _response(melbourne)
    entry = _state_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] == {"current": 1}
    assert data["source_freshness_population"] == POPULATION


def _feature(feature_id: object, state: object, **extra: object) -> dict[str, object]:
    return {
        "type": "Feature",
        "id": feature_id,
        "properties": {"id": feature_id, "state": state, **extra},
        "geometry": {"type": "Point", "coordinates": [151.21, -33.87]},
    }


async def _state_with_features(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    features: list[object],
) -> dict[str, object]:
    response = _response(
        _dated("F-1", _at(-timedelta(minutes=5))), _dated("F-2", _at(-timedelta(hours=9)))
    )
    response["features"] = features
    fetch.return_value = response
    entry = _state_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)
    return data


async def test_clean_features_are_binned(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """One feature for each ID, all in the requested state, is within the grammar."""
    data = await _state_with_features(
        hass, hass_client, fetch, [_feature("F-1", "nsw"), _feature("F-2", "nsw")]
    )

    assert data["source_freshness"] == {"current": 1, "stale": 1}


@pytest.mark.parametrize("reverse", [False, True])
async def test_conflicting_feature_states_withhold_in_both_orders(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    reverse: bool,
) -> None:
    """The state filter keeps the last feature, so the order of rows decides the list."""
    features = [_feature("F-1", "nsw"), _feature("F-1", "vic"), _feature("F-2", "nsw")]
    data = await _state_with_features(
        hass, hass_client, fetch, features[::-1] if reverse else features
    )

    assert data["source_freshness"] is None
    assert data["source_freshness_population"] is None


async def test_repeated_feature_with_the_same_state_withholds(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """Two rows for one ID may differ in agency or tier (#282), so nothing is binned."""
    data = await _state_with_features(
        hass,
        hass_client,
        fetch,
        [
            _feature("F-1", "nsw", alertLevel="extreme"),
            _feature("F-1", "nsw"),
            _feature("F-2", "nsw"),
        ],
    )

    assert data["source_freshness"] is None


@pytest.mark.parametrize(
    "bad",
    [
        "not a dict",
        _feature("F-3\u200b", "nsw"),
        _feature(None, "nsw"),
        _feature("F-3", ["nsw"]),
        {"type": "Feature", "id": "F-3", "properties": "x"},
        {"type": "Feature", "id": "F-3"},
    ],
)
async def test_malformed_feature_withholds(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    bad: object,
) -> None:
    """A feature that cannot be read cannot be trusted to place the records.

    Some of these make the existing state filter raise, so the entry has no snapshot
    at all. That is how main behaves and it is not changed here (#298).
    """
    data = await _state_with_features(
        hass, hass_client, fetch, [_feature("F-1", "nsw"), _feature("F-2", "nsw"), bad]
    )

    assert data["source_freshness"] is None


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "variant", ["unknown_state", "wrong_nested_id", "duplicate_nested_id", "padded_state"]
)
async def test_feature_authority_fails_closed(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    variant: str,
    reverse: bool,
) -> None:
    """An unknown state code or a nested ID that disagrees cannot place a record."""
    current = _dated("AUREMER-" + "a" * 32, _at(-timedelta(minutes=5)))
    stale = _dated("AUREMER-" + "b" * 32, _at(-timedelta(hours=8)))
    rows = [_feature(current["id"], "NSW"), _feature(stale["id"], "vic")]
    if variant == "unknown_state":
        rows[1] = _feature(stale["id"], "zz")
    if variant == "padded_state":
        rows[1] = _feature(stale["id"], " vic ")
    if variant == "wrong_nested_id":
        rows[1] = {
            **_feature(stale["id"], "nsw"),
            "properties": {"id": "AUREMER-" + "c" * 32, "state": "nsw"},
        }
    if variant == "duplicate_nested_id":
        rows.append(
            {
                "type": "Feature",
                "id": "AUREMER-" + "c" * 32,
                "properties": {"id": stale["id"], "state": "nsw"},
            }
        )
    cards = [current, stale]
    if reverse:
        rows.reverse()
        cards.reverse()
    response = _response(*cards)
    response["features"] = rows
    fetch.return_value = response
    entry = _state_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] is None
    assert data["source_freshness_population"] is None


async def test_known_states_in_any_case_are_binned_for_the_kept_records(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, signed_in: None
) -> None:
    """Valid NSW and VIC rows are filtered on purpose; the count covers the kept record."""
    current = _dated("AUREMER-" + "a" * 32, _at(-timedelta(minutes=5)))
    stale = _dated("AUREMER-" + "b" * 32, _at(-timedelta(hours=8)))
    response = _response(current, stale)
    response["features"] = [_feature(current["id"], "NSW"), _feature(stale["id"], "vic")]
    response["stateCount"] = 1
    fetch.return_value = response
    entry = _state_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] == {"current": 1}
    assert data["source_freshness_population"] == POPULATION


@pytest.mark.parametrize("shape", [{}, "", None, 0, False, {"junk": 1}, ["junk"]])
async def test_present_non_list_features_withhold(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    shape: object,
) -> None:
    """A present features value that is not a list hides rows from the check."""
    old = _dated("F-1", _at(-timedelta(hours=8)))
    fetch.return_value = _response(old) | {"features": [_feature("F-1", "nsw")]}
    entry = _state_entry()
    await _load(hass, entry)
    assert (await _served(hass, hass_client, entry))["source_freshness"] == {"stale": 1}

    fetch.return_value = _response(_dated("F-2", _at(-timedelta(minutes=5)))) | {"features": shape}
    await _refresh(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] is None
    assert data["source_freshness_population"] is None


@pytest.mark.parametrize("baseline", ["missing", "empty"])
async def test_missing_or_empty_features_still_count(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    baseline: str,
) -> None:
    """No features key, or an empty list, is the plain baseline and is kept."""
    response = _response(_dated("F-2", _at(-timedelta(minutes=5))))
    if baseline == "empty":
        response["features"] = []
    else:
        response.pop("features", None)
    fetch.return_value = response
    entry = _state_entry()
    await _load(hass, entry)

    assert (await _served(hass, hass_client, entry))["source_freshness"] == {"current": 1}


@pytest.mark.parametrize("shape", [{}, "", None, 0])
async def test_present_non_list_emergencies_withhold(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    signed_in: None,
    shape: object,
) -> None:
    """A present emergencies value that is not a list is withheld, not counted."""
    response = _response()
    response["emergencies"] = shape
    fetch.return_value = response
    entry = _state_entry()
    await _load(hass, entry)
    data = await _served(hass, hass_client, entry)

    assert data["source_freshness"] is None
