"""Coverage status and safe reason codes in diagnostics (issue #253).

Every case loads a real config entry. Only the ABC client is synthetic.
A data gap must never read as "no warnings".
"""

from __future__ import annotations

import asyncio
import gc
import json
import weakref
from collections.abc import Generator
from pathlib import Path
from unittest.mock import DEFAULT, AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_RADIUS_BUSHFIRE,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.abcemergency.exceptions import (
    ABCEmergencyAPIError,
    ABCEmergencyConnectionError,
    ABCEmergencyRateLimitError,
)

LATITUDE = -33.8688
LONGITUDE = 151.2093
PERSON = "person.alice_zanzibar"
RAW_ERROR = "raw upstream text Wallaby 151.2093"
GAP_COUNT_KEYS = (
    "total_count",
    "nearby_count",
    "containing_count",
    "inside_polygon",
    "incidents_by_type",
)


def _emergency(emergency_id: str = "AUREMER-SECRET-253") -> dict[str, object]:
    return {
        "id": emergency_id,
        "headline": "Bushfire at 42 Wallaby Crescent",
        "to": f"/emergency/warning/{emergency_id}",
        "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {
            "date": "2026-01-27T05:00:00+00:00",
            "formattedTime": "4:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": "2026-01-27T05:00:00+00:00",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bushfire", "size": "1 ha", "status": "Going", "source": "x"},
        "geometry": {
            "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            "type": "GeometryCollection",
            "geometries": [{"type": "Point", "coordinates": [151.21, -33.87]}],
        },
    }


def _response(*emergencies: dict[str, object]) -> dict[str, object]:
    return {
        "emergencies": list(emergencies),
        "features": [],
        "mapBound": [[140.0, -38.0], [154.0, -28.0]],
        "stateName": "nsw",
        "incidentsNumber": len(emergencies),
        "stateCount": len(emergencies),
    }


# A record with no identifier cannot be read, so the snapshot is incomplete.
MALFORMED = _emergency("")


@pytest.fixture
def fetch() -> Generator[AsyncMock]:
    """Patch the ABC client with a synthetic fetch."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        mock = AsyncMock(return_value=_response())
        client.return_value.async_get_emergencies_by_state = mock
        yield mock


def _zone_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="ABC Emergency (Quokka Lane)",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Quokka Lane",
            CONF_LATITUDE: LATITUDE,
            CONF_LONGITUDE: LONGITUDE,
        },
        unique_id="zone-253",
    )


def _person_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="ABC Emergency (Alice)",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: PERSON,
            CONF_PERSON_NAME: "Alice Zanzibar",
        },
        unique_id="person-253",
    )


def _place_person(hass: HomeAssistant, latitude: float | None, longitude: float | None) -> None:
    attributes = {} if latitude is None else {"latitude": latitude, "longitude": longitude}
    hass.states.async_set(PERSON, "not_home", attributes)


async def _load(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()


async def _report(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, object]:
    report = await async_get_config_entry_diagnostics(hass, entry)
    serialized = json.dumps(report)
    for secret in ("Wallaby", "Quokka", "Zanzibar", PERSON, "151.2", "-33.8", "AUREMER"):
        assert secret not in serialized
    return report


def _coverage(report: dict[str, object]) -> tuple[object, object, object, object]:
    return (
        report["coverage_status"],
        report["coverage_reason"],
        report["feed_incomplete"],
        report["counts_basis"],
    )


@pytest.mark.parametrize("prior", [False, True])
@pytest.mark.parametrize("mode", [INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON, INSTANCE_TYPE_STATE])
async def test_cancelled_during_fetch_is_not_latest(
    hass: HomeAssistant, fetch: AsyncMock, prior: bool, mode: str
) -> None:
    """A cancelled read can leave the old snapshot and success flag intact (#253)."""
    if mode == INSTANCE_TYPE_PERSON:
        entry = _person_entry()
        _place_person(hass, LATITUDE, LONGITUDE)
    elif mode == INSTANCE_TYPE_STATE:
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        )
    else:
        entry = _zone_entry()
    if prior:
        fetch.return_value = _response(_emergency())
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    original = coordinator.data
    assert (await _report(hass, entry))["counts_basis"] == "latest_check"
    started = asyncio.Event()

    async def blocked(*args: object, **kwargs: object) -> None:
        started.set()
        await asyncio.Event().wait()

    fetch.side_effect = blocked
    refresh = asyncio.create_task(coordinator.async_refresh())
    try:
        async with asyncio.timeout(5):
            await started.wait()
    finally:
        refresh.cancel()
        with pytest.raises(asyncio.CancelledError):
            await refresh
        fetch.side_effect = None
    assert coordinator.data is original
    if not coordinator.last_update_success:
        assert (await _report(hass, entry))["coverage_status"] == "failed"
        # Exercise minimum Core semantics on newer versions too.
        coordinator.async_set_updated_data(original)
    coordinator.async_update_listeners()
    report = await _report(hass, entry)
    assert _coverage(report) == ("incomplete", "publication_cancelled", True, "earlier_check")
    if mode == INSTANCE_TYPE_ZONE:
        assert report["nearby_count"] == (1 if prior else None)
    assert report["total_count"] == (1 if prior else None)
    if mode == INSTANCE_TYPE_PERSON:
        _place_person(hass, LATITUDE + 0.001, LONGITUDE)
        assert (await _report(hass, entry))["coverage_reason"] == "location_unverified"
    await _refresh(hass, entry)
    assert (await _report(hass, entry))["counts_basis"] == "latest_check"


@pytest.mark.parametrize("prior", [False, True])
@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("cancel", [False, True])
async def test_zone_waiting_for_history_is_not_latest(
    hass: HomeAssistant, fetch: AsyncMock, prior: bool, partial: bool, cancel: bool
) -> None:
    """An already processed Zone report may wait on storage before publication."""
    entry = _zone_entry()
    if prior:
        fetch.return_value = _response(_emergency("prior"))
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert (await _report(hass, entry))["counts_basis"] == "latest_check"
    rows = [_emergency(), _emergency("second")]
    if partial:
        rows.append(MALFORMED)
    fetch.return_value = _response(*rows)
    started = asyncio.Event()
    resume = asyncio.Event()
    save = coordinator._save_seen_incidents

    async def delayed_save() -> None:
        started.set()
        await resume.wait()
        await save()

    with patch.object(coordinator, "_save_seen_incidents", delayed_save):
        refresh = asyncio.create_task(coordinator.async_refresh())
        try:
            async with asyncio.timeout(5):
                await started.wait()
            requests = fetch.await_count
            pending = await _report(hass, entry)
            assert fetch.await_count == requests
        finally:
            if cancel:
                refresh.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await refresh
            else:
                resume.set()
                await refresh
    assert _coverage(pending) == ("incomplete", "publication_pending", True, "earlier_check")
    assert pending["nearby_count"] == (1 if prior else None)
    assert pending["last_refresh_succeeded"] is True
    if cancel:
        interrupted = await _report(hass, entry)
        if not coordinator.last_update_success:
            assert interrupted["coverage_status"] == "failed"
            # Model the minimum Core's preserved success flag and data.
            coordinator.async_set_updated_data(coordinator.data)
        coordinator.async_update_listeners()
        interrupted = await _report(hass, entry)
        assert _coverage(interrupted) == (
            "incomplete",
            "publication_cancelled",
            True,
            "earlier_check",
        )
        assert interrupted["nearby_count"] == (1 if prior else None)
        await _refresh(hass, entry)
    published = await _report(hass, entry)
    # Partial snapshots keep the larger count, not the number of merged IDs.
    assert published["nearby_count"] == 2
    assert len(coordinator.data.incidents) == (3 if prior and partial else 2)
    assert published["coverage_reason"] == (
        "data_incomplete" if partial else "completeness_unverified"
    )


@pytest.mark.parametrize(
    ("change", "available"),
    [
        ("unavailable", False),
        ("missing", False),
        ("moved", True),
        ("replacement", True),
        ("replacement-same-revision", True),
        ("tracker-same-revision", True),
        ("gps-aba", True),
        ("gps-aba-same-revision", True),
        ("removed-same-revision", True),
        ("identical", True),
    ],
)
async def test_http_diagnostics_after_live_person_change_without_poll(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fetch: AsyncMock,
    change: str,
    available: bool,
) -> None:
    assert await async_setup_component(hass, "diagnostics", {})
    fetch.return_value = _response(_emergency())
    attributes = {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "id": "private-person-id",
        "source": "device_tracker.private_source",
    }
    # Freeze just the State revision clock, not HTTP auth or scheduler time.
    timestamp = 1769490000.0
    hass.states.async_set(PERSON, "not_home", attributes, timestamp=timestamp)
    entry = _person_entry()
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    snapshot = coordinator.data
    requests = fetch.await_count
    client = await hass_client()
    url = f"/api/diagnostics/config_entry/{entry.entry_id}"
    before = await client.get(url)
    assert before.status == 200
    previous = (await before.json())["data"]
    assert previous["counts_basis"] == "latest_check"
    assert previous["nearby_count"] == 1
    assert previous["location_available"] is True

    if change == "unavailable":
        hass.states.async_set(PERSON, "unavailable", attributes, timestamp=timestamp)
    elif change == "missing":
        hass.states.async_remove(PERSON)
    elif change == "moved":
        hass.states.async_set(
            PERSON, "not_home", {**attributes, "latitude": 51.5}, timestamp=timestamp
        )
    elif change == "replacement":
        hass.states.async_remove(PERSON)
        hass.states.async_set(
            PERSON, "not_home", {**attributes, "id": "private-replacement"}, timestamp=timestamp
        )
    elif change in {"replacement-same-revision", "tracker-same-revision"}:
        original = hass.states.get(PERSON)
        assert original is not None
        updates = (
            {"id": "private-replacement"}
            if change == "replacement-same-revision"
            else {"source": "device_tracker.private_other"}
        )
        if change == "replacement-same-revision":
            hass.states.async_remove(PERSON)
        hass.states.async_set(
            PERSON,
            "not_home",
            {**attributes, **updates},
            context=original.context,
            timestamp=timestamp,
        )
        changed = hass.states.get(PERSON)
        assert changed is not None
        assert changed.attributes != original.attributes
        assert changed.last_updated == original.last_updated
        assert changed.context.id == original.context.id
    elif change in {"gps-aba-same-revision", "removed-same-revision"}:
        original = hass.states.get(PERSON)
        assert original is not None
        if change == "removed-same-revision":
            hass.states.async_remove(PERSON)
        else:
            hass.states.async_set(PERSON, "unavailable", timestamp=timestamp)
        hass.states.async_set(
            PERSON, "not_home", attributes, timestamp=timestamp, context=original.context
        )
        restored = hass.states.get(PERSON)
        assert restored is not None and restored is not original
        assert restored.attributes == original.attributes
        assert restored.last_updated == original.last_updated
        assert restored.context.id == original.context.id
    elif change == "gps-aba":
        hass.states.async_set(
            PERSON, "not_home", {**attributes, "latitude": 51.5}, timestamp=timestamp
        )
        hass.states.async_set(PERSON, "not_home", attributes, timestamp=timestamp)
    else:
        hass.states.async_set(PERSON, "not_home", attributes, timestamp=timestamp)
    response = await client.get(url)
    assert response.status == 200
    report = (await response.json())["data"]
    assert report["last_refresh_succeeded"] is True
    assert report["location_available"] is available
    if change == "identical":
        assert report["counts_basis"] == "latest_check"
        assert report["coverage_status"] == "completeness_unverified"
    else:
        assert report["counts_basis"] == "earlier_check"
        expected = "location_unverified" if available else "location_unavailable"
        assert report["coverage_status"] == report["coverage_reason"] == expected
        assert report["marker_registry"] == {"total": previous["marker_registry"]["total"]}
    assert report["nearby_count"] == 1
    assert fetch.await_count == requests
    assert coordinator.data is snapshot
    for secret in (PERSON, "private", "Wallaby", "AUREMER", "151.2", "51.5"):
        assert secret not in json.dumps(report)

    if available:
        # Recovery here is a poll at the original supported location.
        hass.states.async_set(PERSON, "not_home", attributes, timestamp=timestamp)
        await _refresh(hass, entry)
        recovered_response = await client.get(url)
        recovered = (await recovered_response.json())["data"]
        assert recovered["counts_basis"] == "latest_check"


@pytest.mark.parametrize("change", ["state", "zone", "person", "options", "undo"])
async def test_http_diagnostics_during_reconfiguration(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, change: str
) -> None:
    """The old coordinator cannot describe the newly configured entry."""
    assert await async_setup_component(hass, "diagnostics", {})
    fetch.return_value = _response(_emergency())
    if change == "state":
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            unique_id="state-253",
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        )
        update = {CONF_STATE: "vic"}
    elif change == "person":
        _place_person(hass, LATITUDE, LONGITUDE)
        hass.states.async_set(
            "person.other", "home", {"latitude": LATITUDE, "longitude": LONGITUDE}
        )
        entry = _person_entry()
        update = {CONF_PERSON_ENTITY_ID: "person.other"}
    else:
        entry = _zone_entry()
        update = {CONF_LATITUDE: LATITUDE + 0.1}
    await _load(hass, entry)
    client = await hass_client()
    url = f"/api/diagnostics/config_entry/{entry.entry_id}"
    before = (await (await client.get(url)).json())["data"]
    assert before["counts_basis"] == "latest_check"
    assert before["total_count"] == 1
    requests = fetch.await_count
    with patch.object(hass.config_entries, "async_reload", return_value=True) as reload_entry:
        if change in {"options", "undo"}:
            assert hass.config_entries.async_update_entry(
                entry, options={CONF_RADIUS_BUSHFIRE: 150}
            )
            if change == "undo":
                assert hass.config_entries.async_update_entry(entry, options={})
        else:
            assert hass.config_entries.async_update_entry(entry, data={**entry.data, **update})
        await hass.async_block_till_done()
        reload_entry.assert_awaited()
        report = (await (await client.get(url)).json())["data"]
        assert _coverage(report) == ("no_data", "configuration_changed", True, None)
        assert report["loaded"] is True
        assert report["marker_registry"] == {"total": before["marker_registry"]["total"]}
        for key in (
            *GAP_COUNT_KEYS,
            "instance_type",
            "selected_state",
            "location_available",
            "last_refresh_succeeded",
            "source_freshness",
            "source_freshness_population",
        ):
            assert report[key] is None
        assert fetch.await_count == requests

    async def fetch_for_state(state: str) -> dict[str, object]:
        return {**fetch.return_value, "stateName": state}

    fetch.side_effect = fetch_for_state
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    recovered = (await (await client.get(url)).json())["data"]
    assert recovered["counts_basis"] == "latest_check"
    assert recovered["selected_state"] == ("vic" if change == "state" else None)


async def test_live_diagnostics_does_not_match_a_changed_target(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """Check the synchronous boundary before HA reloads the updated entry."""
    _place_person(hass, LATITUDE, LONGITUDE)
    entry = _person_entry()
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    original = hass.states.get(PERSON)
    assert original is not None
    replacement = "person.private_other_target"
    hass.states.async_set(
        replacement,
        original.state,
        original.attributes,
        context=original.context,
        timestamp=original.last_updated.timestamp(),
    )
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_PERSON_ENTITY_ID: replacement}
    )
    assert coordinator.person_diagnostics_location() == (True, False)
    await hass.async_block_till_done()


async def test_clean_empty_check_reports_no_absence(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """Completeness cannot be proven (#282), so no zero or "not inside" is reported."""
    entry = _zone_entry()
    await _load(hass, entry)

    report = await _report(hass, entry)

    assert _coverage(report) == (
        "completeness_unverified",
        "completeness_unverified",
        None,
        "latest_check",
    )
    assert [report[key] for key in GAP_COUNT_KEYS] == [None] * len(GAP_COUNT_KEYS)


async def test_partial_reminder_requires_both_coordinates(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """An incomplete snapshot without a full fix must not repeat an inside claim."""
    from dataclasses import replace

    from pytest_homeassistant_custom_component.common import async_capture_events

    entry = _person_entry()
    _place_person(hass, LATITUDE, LONGITUDE)
    card = _emergency()
    card["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[150, -33], [156, -33], [156, -35], [150, -35], [150, -33]]],
    }
    fetch.return_value = _response(card)
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data.inside_polygon
    reminders = async_capture_events(hass, "abc_emergency_inside_polygon")
    partial = replace(coordinator.data, feed_incomplete=True)
    coordinator._fire_containment_events(replace(partial, current_latitude=None))
    coordinator._fire_containment_events(replace(partial, current_longitude=None))
    await hass.async_block_till_done()
    assert not reminders
    coordinator._fire_containment_events(partial)
    await hass.async_block_till_done()
    assert len(reminders) == 1


async def test_person_reminder_failure_retires_the_reused_shape(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """A partial poll can also discover a broken object after primary containment."""
    entry = _person_entry()
    _place_person(hass, LATITUDE, LONGITUDE)
    card = _emergency()
    card["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[150, -33], [156, -33], [156, -35], [150, -35], [150, -33]]],
    }
    fetch.return_value = _response(card)
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    (incident,) = coordinator.data.containing_incidents
    (shape,) = incident._prepared_polygons
    fetch.return_value = _response(card, MALFORMED)
    with patch.object(shape, "contains", side_effect=[True, RuntimeError(RAW_ERROR)]) as check:
        await _refresh(hass, entry)
        assert check.call_count == 2
        assert _coverage(await _report(hass, entry))[1] == "polygon_rejected"
        assert coordinator.data.inside_polygon
        check.side_effect = RuntimeError(RAW_ERROR)
        fetch.return_value = _response(card)
        await _refresh(hass, entry)
        assert coordinator.data.inside_polygon and not coordinator.data.feed_incomplete
        assert check.call_count == 2


@pytest.mark.parametrize("failure", [0, 1, 2])
async def test_retained_boundary_failure_is_reported_for_this_check_only(
    hass: HomeAssistant, fetch: AsyncMock, failure: int
) -> None:
    """A partial Person poll checks the retained polygon for conditions and reminders."""
    from pytest_homeassistant_custom_component.common import async_capture_events

    entry = _person_entry()
    _place_person(hass, LATITUDE, LONGITUDE)
    card = _emergency()
    card["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[150, -33], [156, -33], [156, -35], [150, -35], [150, -33]]],
    }
    fetch.return_value = _response(card)
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    (incident,) = coordinator.data.containing_incidents
    (shape,) = incident._prepared_polygons
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    reminders = async_capture_events(hass, "abc_emergency_inside_polygon")
    fetch.return_value = _response(MALFORMED)
    results = [RuntimeError(RAW_ERROR) if failure == n else True for n in (1, 2)]
    with patch.object(shape, "contains", side_effect=results) as check:
        await _refresh(hass, entry)
    assert check.call_count == 2
    report = await _report(hass, entry)
    assert RAW_ERROR not in str(report)
    assert coordinator.data.inside_polygon and not exits
    assert len(reminders) == int(failure != 2)
    reason = "polygon_rejected" if failure else "data_incomplete"
    assert _coverage(report) == ("incomplete", reason, True, "unconfirmed")
    await _refresh(hass, entry)
    assert _coverage(await _report(hass, entry))[1] == "data_incomplete"
    assert coordinator.data.inside_polygon and not exits


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("prior", [False, True])
async def test_failed_polygon_predicate_is_not_an_exit(
    hass: HomeAssistant, fetch: AsyncMock, person: bool, prior: bool
) -> None:
    """An unusable prepared shape must not confirm that the fix is outside (#278)."""
    from pytest_homeassistant_custom_component.common import async_capture_events
    from shapely.prepared import PreparedGeometry

    entry = _person_entry() if person else _zone_entry()
    if person:
        _place_person(hass, LATITUDE, LONGITUDE)
    card = _emergency()
    card["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [155.6, -33.87]},
            {
                "type": "Polygon",
                "coordinates": [[[150, -33], [156, -33], [156, -35], [150, -35], [150, -33]]],
            },
        ],
    }
    fetch.return_value = _response(card) if prior else _response()
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data.inside_polygon is prior
    assert coordinator.data.nearby_count == 0
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    fetch.return_value = _response(card)
    with patch.object(PreparedGeometry, "contains", side_effect=RuntimeError(RAW_ERROR)):
        await _refresh(hass, entry)
    report = await _report(hass, entry)
    assert _coverage(report) == ("incomplete", "polygon_rejected", True, "unconfirmed")
    assert RAW_ERROR not in str(report)
    assert coordinator.data.inside_polygon is prior and not exits
    await _refresh(hass, entry)
    assert coordinator.data.inside_polygon and not coordinator.data.feed_incomplete
    assert not exits
    fetch.return_value = _response()
    await _refresh(hass, entry)
    assert len(exits) == 1


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("multipart", [False, True])
async def test_retry_incomplete_preparation_on_unchanged_feed(
    hass: HomeAssistant, fetch: AsyncMock, person: bool, multipart: bool
) -> None:
    """A transient preparation failure must not hide the polygon on later polls (#278)."""
    from pytest_homeassistant_custom_component.common import async_capture_events
    from shapely.prepared import prep

    entry = _person_entry() if person else _zone_entry()
    if person:
        _place_person(hass, LATITUDE, LONGITUDE)
    fetch.return_value = _response()
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entered = async_capture_events(hass, "abc_emergency_entered_polygon")
    card = _emergency()
    parts = [[[[150, -33], [156, -33], [156, -35], [150, -35], [150, -33]]]]
    if multipart:
        parts.append([[[140, -33], [141, -33], [141, -35], [140, -35], [140, -33]]])
    card["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [155.6, -33.87]},
            {"type": "MultiPolygon", "coordinates": parts},
        ],
    }
    fetch.return_value = _response(card)
    with patch("custom_components.abcemergency.helpers_geo.prep", wraps=prep) as prepare:
        prepare.side_effect = [RuntimeError(RAW_ERROR), DEFAULT]
        await _refresh(hass, entry)
        assert prepare.call_count == len(parts)
        assert coordinator.data.feed_incomplete and coordinator.data.polygon_rejected
        assert not coordinator.data.inside_polygon and not entered
        prepare.side_effect = None
        await _refresh(hass, entry)
        assert coordinator.data.inside_polygon and coordinator.data.nearby_count == 0
        assert not coordinator.data.feed_incomplete and not coordinator.data.polygon_rejected
        prepare.reset_mock()
        await _refresh(hass, entry)
        prepare.assert_not_called()
        assert coordinator.data.inside_polygon and len(entered) == 1


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("warm", [False, True])
async def test_retire_only_the_prepared_shape_that_raises(
    hass: HomeAssistant, fetch: AsyncMock, person: bool, warm: bool
) -> None:
    """A complete set can still contain an unusable predicate (#278)."""
    from pytest_homeassistant_custom_component.common import async_capture_events
    from shapely.geometry import Polygon
    from shapely.prepared import prep

    entry = _person_entry() if person else _zone_entry()
    if person:
        _place_person(hass, LATITUDE, LONGITUDE)
    other = _emergency("OTHER")
    other["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[140, -33], [141, -33], [141, -35], [140, -35], [140, -33]]],
    }
    card = _emergency("COVER")
    ring = [[150, -33], [156, -33], [156, -35], [150, -35], [150, -33]]
    card["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [155.6, -33.87]},
            {"type": "Polygon", "coordinates": [ring]},
        ],
    }
    fetch.return_value = _response(other, card) if warm else _response(other)
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data.inside_polygon is warm
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    entered = async_capture_events(hass, "abc_emergency_entered_polygon")
    cache = coordinator._prepared_geometry_by_id
    healthy = cache["OTHER"][1]
    broken = cache["COVER"][1][0] if warm else prep(Polygon(ring))
    fetch.return_value = _response(other, card)
    with patch.object(broken, "contains", side_effect=RuntimeError(RAW_ERROR)):
        with patch("custom_components.abcemergency.helpers_geo.prep", return_value=broken):
            await _refresh(hass, entry)
        assert coordinator.data.feed_incomplete and coordinator.data.polygon_rejected
        assert not exits and not entered
        await _refresh(hass, entry)
        assert coordinator.data.inside_polygon and not coordinator.data.feed_incomplete
        assert coordinator.data.nearby_count == 0
        assert coordinator._prepared_geometry_by_id["OTHER"][1] is healthy
        assert not exits and len(entered) == (0 if warm else 1)


async def test_failed_polygon_part_preserves_an_independent_match(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """Keep a verified match without concealing the other failed part."""
    from shapely.prepared import PreparedGeometry

    entry = _zone_entry()
    card = _emergency()
    card["geometry"] = {
        "type": "MultiPolygon",
        "coordinates": [
            [[[140, -33], [141, -33], [141, -35], [140, -35], [140, -33]]],
            [[[150, -33], [152, -33], [152, -35], [150, -35], [150, -33]]],
        ],
    }
    fetch.return_value = _response(card)
    with patch.object(PreparedGeometry, "contains", side_effect=[RuntimeError(RAW_ERROR), True]):
        await _load(hass, entry)
    data = hass.data[DOMAIN][entry.entry_id].data
    assert data.inside_polygon and data.inside_advice
    assert data.feed_incomplete and data.polygon_rejected


@pytest.mark.parametrize("person", [False, True])
async def test_polygon_rejection_is_specific_to_this_check(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, person: bool
) -> None:
    """Unusable shapes explain a gap without leaking which or where."""
    assert await async_setup_component(hass, "diagnostics", {})
    entry = _person_entry() if person else _zone_entry()
    if person:
        _place_person(hass, LATITUDE, LONGITUDE)
    card = _emergency()
    point = [151.21, -33.87]
    card["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": point},
            {
                "type": "Polygon",
                "coordinates": [[point, [151.22, -33.87], [151.23, -33.87], point]],
            },
        ],
    }
    fetch.return_value = _response(card)
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data.malformed_feed and coordinator.data.nearby_count == 1
    calls = fetch.await_count
    client = await hass_client()
    response = await client.get(f"/api/diagnostics/config_entry/{entry.entry_id}")
    assert response.status == 200
    report = await _report(hass, entry)
    assert _coverage(json.loads(await response.text())["data"]) == _coverage(report)
    assert _coverage(report) == ("incomplete", "polygon_rejected", True, "unconfirmed")
    assert report["inside_polygon"] is None and fetch.await_count == calls
    fetch.return_value = _response(MALFORMED)
    await _refresh(hass, entry)
    assert _coverage(await _report(hass, entry)) == (
        "incomplete",
        "data_incomplete",
        True,
        "unconfirmed",
    )
    fetch.return_value = _response(_emergency())
    await _refresh(hass, entry)
    assert _coverage(await _report(hass, entry))[1] == "completeness_unverified"


@pytest.mark.parametrize("person", [False, True])
async def test_source_conflict_reason_is_current_and_anonymous(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, fetch: AsyncMock, person: bool
) -> None:
    """Distinguish conflicting reports from unreadable data without naming either."""
    assert await async_setup_component(hass, "diagnostics", {})
    entry = _person_entry() if person else _zone_entry()
    if person:
        _place_person(hass, LATITUDE, LONGITUDE)
    advice = _emergency()
    extreme = _emergency()
    extreme["alertLevelInfoPrepared"] = {"level": "extreme", "text": "", "style": "extreme"}
    fetch.return_value = _response(advice, extreme)
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data.conflicting_source_ids == {advice["id"]}
    calls = fetch.await_count
    client = await hass_client()
    response = await client.get(f"/api/diagnostics/config_entry/{entry.entry_id}")
    assert response.status == 200
    downloaded = json.loads(await response.text())["data"]
    assert "AUREMER" not in json.dumps(downloaded)
    report = await _report(hass, entry)
    assert _coverage(downloaded) == _coverage(report)
    assert fetch.await_count == calls
    assert _coverage(report) == ("incomplete", "source_conflict", True, "unconfirmed")

    # The earlier dispute still blocks transitions but did not recur.
    fetch.return_value = _response(MALFORMED)
    await _refresh(hass, entry)
    assert coordinator.data.conflicting_source_ids == {advice["id"]}
    assert _coverage(await _report(hass, entry))[1] == "data_incomplete"
    fetch.return_value = _response(advice, advice) | {"incidentsNumber": 1, "stateCount": 1}
    await _refresh(hass, entry)
    assert _coverage(await _report(hass, entry))[1] == "completeness_unverified"


@pytest.mark.parametrize("bad_field", [{"state": "zz"}, {"alertLevel": 5}])
async def test_rejection_alone_is_not_a_source_conflict(
    hass: HomeAssistant, fetch: AsyncMock, bad_field: dict[str, object]
) -> None:
    """A blocked ID need not have competing reports."""
    payload = _response(_emergency())
    payload["features"] = [{"id": "bad", "properties": {"id": "bad", **bad_field}}]
    fetch.return_value = payload
    entry = _zone_entry()
    await _load(hass, entry)
    assert hass.data[DOMAIN][entry.entry_id].data.conflicting_source_ids == {"bad"}
    assert _coverage(await _report(hass, entry))[1] == "data_incomplete"


async def test_partial_keeps_the_real_warning(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """A seen warning stays counted, marked as not the whole picture."""
    fetch.return_value = _response(_emergency(), MALFORMED)
    entry = _zone_entry()
    await _load(hass, entry)

    report = await _report(hass, entry)

    assert _coverage(report) == ("incomplete", "data_incomplete", True, "unconfirmed")
    assert report["total_count"] == 1
    assert report["nearby_count"] == 1
    assert report["incidents_by_type"] == {"Bushfire": 1}
    assert report["containing_count"] is None
    assert report["inside_polygon"] is None


async def test_malformed_only_reports_no_zero(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """With nothing readable, a zero proves nothing and is not reported."""
    fetch.return_value = _response(MALFORMED)
    entry = _zone_entry()
    await _load(hass, entry)

    report = await _report(hass, entry)

    assert _coverage(report) == ("incomplete", "data_incomplete", True, "unconfirmed")
    assert [report[key] for key in GAP_COUNT_KEYS] == [None] * len(GAP_COUNT_KEYS)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ABCEmergencyConnectionError(RAW_ERROR), "connection_failed"),
        (TimeoutError(RAW_ERROR), "connection_failed"),
        (ABCEmergencyAPIError(RAW_ERROR, status=500), "api_error"),
        (ABCEmergencyRateLimitError(RAW_ERROR), "rate_limited"),
        (ValueError(RAW_ERROR), "processing_error"),
    ],
)
async def test_total_failure_after_success_then_recovery(
    hass: HomeAssistant, fetch: AsyncMock, error: Exception, reason: str
) -> None:
    """A failed check marks retained counts as earlier, and recovery clears the gap."""
    fetch.return_value = _response(_emergency())
    entry = _zone_entry()
    await _load(hass, entry)

    fetch.side_effect = error
    await _refresh(hass, entry)
    failed = await _report(hass, entry)

    assert _coverage(failed) == ("failed", reason, True, "earlier_check")
    assert failed["total_count"] == 1
    assert failed["containing_count"] is None

    fetch.side_effect = None
    fetch.return_value = _response()
    await _refresh(hass, entry)
    recovered = await _report(hass, entry)

    assert _coverage(recovered) == (
        "completeness_unverified",
        "completeness_unverified",
        None,
        "latest_check",
    )
    assert recovered["total_count"] is None


async def test_gps_loss_after_success(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """The documented GPS-loss examples match the two reports of one warning."""
    fetch.return_value = _response(_emergency())
    _place_person(hass, LATITUDE, LONGITUDE)
    entry = _person_entry()
    await _load(hass, entry)

    _place_person(hass, None, None)
    before = await _report(hass, entry)
    assert _coverage(before) == (
        "location_unavailable",
        "location_unavailable",
        True,
        "earlier_check",
    )
    assert before["total_count"] == 1

    await _refresh(hass, entry)
    report = await _report(hass, entry)

    assert _coverage(report) == (
        "location_unavailable",
        "location_unavailable",
        True,
        "unconfirmed",
    )
    assert report["total_count"] == 1

    guide = Path(__file__).resolve().parents[1] / "docs" / "troubleshooting.md"
    rows = [
        line.split("|")[1:-1] for line in guide.read_text().splitlines() if line.startswith("|")
    ]
    examples = {
        row[0].strip(): row[1].strip().strip("`")
        for row in rows
        if len(row) == 2 and row[0].strip().startswith("GPS loss:")
    }
    assert examples == {
        "GPS loss: before the next refresh": before["counts_basis"],
        "GPS loss: after a refresh retains the warning without a fix": report["counts_basis"],
    }


async def test_gps_never_available(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """A person with no GPS since startup has no counts, not zero counts."""
    _place_person(hass, None, None)
    entry = _person_entry()
    await _load(hass, entry)

    report = await _report(hass, entry)

    assert report["coverage_status"] == "location_unavailable"
    assert [report[key] for key in GAP_COUNT_KEYS] == [None] * len(GAP_COUNT_KEYS)


async def test_outside_coverage(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """A position outside every supported area is not a complete empty result."""
    _place_person(hass, 51.5, -0.12)
    entry = _person_entry()
    await _load(hass, entry)

    report = await _report(hass, entry)

    assert _coverage(report) == ("outside_coverage", "outside_supported_area", True, "unconfirmed")
    assert report["total_count"] is None
    assert report["nearby_count"] is None


async def test_person_source_removed(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """A removed person entity has its own reason."""
    _place_person(hass, LATITUDE, LONGITUDE)
    entry = _person_entry()
    await _load(hass, entry)

    hass.states.async_remove(PERSON)
    await _refresh(hass, entry)
    report = await _report(hass, entry)

    assert _coverage(report) == ("failed", "location_source_missing", True, "earlier_check")


async def test_loaded_without_data(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """A coordinator with no snapshot never claims a clean result."""
    entry = _zone_entry()
    await _load(hass, entry)
    hass.data[DOMAIN][entry.entry_id].data = None

    report = await _report(hass, entry)

    assert _coverage(report) == ("no_data", "no_data", True, None)


async def test_never_successful_then_retry_then_unload(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """A failed first check is explained by a code, and the code does not outlive it."""
    fetch.side_effect = ABCEmergencyConnectionError(RAW_ERROR)
    entry = _zone_entry()
    await _load(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY

    report = await _report(hass, entry)

    assert report["loaded"] is False
    assert _coverage(report) == ("setup_failed", "connection_failed", None, None)

    fetch.side_effect = None
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await _report(hass, entry))["coverage_status"] == "completeness_unverified"

    assert await hass.config_entries.async_unload(entry.entry_id)
    unloaded = await _report(hass, entry)

    assert unloaded["loaded"] is False
    assert _coverage(unloaded) == ("not_loaded", "not_loaded", None, None)


async def test_removing_a_never_successful_entry_drops_its_code(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """Removal leaves no per-entry failure record behind."""
    fetch.side_effect = ABCEmergencyAPIError(RAW_ERROR, status=503)
    entry = _zone_entry()
    await _load(hass, entry)
    assert (await _report(hass, entry))["coverage_reason"] == "api_error"

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.entry_id not in hass.data[f"{DOMAIN}_setup_failures"]


async def test_retained_warning_is_not_presented_as_current(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """A warning kept through a partial check is counted but not confirmed."""
    fetch.return_value = _response(_emergency())
    entry = _zone_entry()
    await _load(hass, entry)

    fetch.return_value = _response(MALFORMED)
    await _refresh(hass, entry)
    report = await _report(hass, entry)

    assert _coverage(report) == ("incomplete", "data_incomplete", True, "unconfirmed")
    assert report["total_count"] == 1


async def test_first_setup_without_the_person(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """A missing person entity has its own reason at first setup too."""
    entry = _person_entry()
    await _load(hass, entry)

    report = await _report(hass, entry)

    assert _coverage(report) == ("setup_failed", "location_source_missing", None, None)


async def test_no_feed_within_the_time_budget(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """A hung feed gets the generic update code, not an internal one."""
    entry = _zone_entry()
    await _load(hass, entry)

    async def _hang(state: str) -> dict[str, object]:
        await asyncio.sleep(30)
        return _response()

    fetch.side_effect = _hang
    with patch("custom_components.abcemergency.coordinator._STATE_FETCH_TIMEOUT", 0.01):
        await _refresh(hass, entry)

    assert (await _report(hass, entry))["coverage_reason"] == "update_failed"


async def test_disabled_during_setup_retry_is_not_loaded(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """A stopped entry does not keep reporting a setup failure."""
    fetch.side_effect = ABCEmergencyConnectionError(RAW_ERROR)
    entry = _zone_entry()
    await _load(hass, entry)

    assert await hass.config_entries.async_unload(entry.entry_id)
    report = await _report(hass, entry)

    assert _coverage(report) == ("not_loaded", "not_loaded", None, None)


@pytest.mark.parametrize("reverse", [False, True])
async def test_conflicting_duplicates_never_read_as_complete(
    hass: HomeAssistant, fetch: AsyncMock, reverse: bool
) -> None:
    """Two records with one ID that disagree (#282) give no completeness claim."""
    far = _emergency()
    far["geometry"]["geometries"][0]["coordinates"] = [141.0, -33.0]  # type: ignore[index]
    records = [far, _emergency()]
    if reverse:
        records.reverse()
    fetch.return_value = _response(*records)
    entry = _zone_entry()
    await _load(hass, entry)

    report = await _report(hass, entry)

    # The coordinator now explicitly detects the ambiguous duplicate as a gap.
    assert report["feed_incomplete"] is True
    assert report["coverage_status"] == "incomplete"
    assert not any(
        report[key] in (0, False, {}) for key in GAP_COUNT_KEYS if report[key] is not None
    )


async def test_undated_record_never_reads_as_complete(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """A record without a source time (#282) gives no completeness claim."""
    undated = _emergency()
    undated["emergencyTimestampPrepared"] = {}
    fetch.return_value = _response(undated)
    entry = _zone_entry()
    await _load(hass, entry)

    report = await _report(hass, entry)

    assert report["feed_incomplete"] is not False
    assert report["coverage_status"] != "no_gap_detected"


async def test_upstream_event_labels_are_not_copied(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """Only known event types are keys; upstream text never reaches the download."""
    hostile = _emergency("AUREMER-hostile")
    hostile["eventLabelPrepared"] = {"icon": "fire", "labelText": "Wallaby -33.8 Quokka"}
    other = _emergency("AUREMER-other")
    other["eventLabelPrepared"] = {"icon": "fire", "labelText": "Zanzibar"}
    fetch.return_value = _response(_emergency(), hostile, other)
    entry = _zone_entry()
    await _load(hass, entry)

    report = await _report(hass, entry)

    assert report["incidents_by_type"] == {"Bushfire": 1, "unrecognised": 2}


async def test_reason_is_recorded_at_refresh_time(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """A later change of the person entity does not rewrite why a check failed."""
    _place_person(hass, LATITUDE, LONGITUDE)
    entry = _person_entry()
    await _load(hass, entry)
    fetch.side_effect = ABCEmergencyConnectionError(RAW_ERROR)
    await _refresh(hass, entry)

    hass.states.async_remove(PERSON)

    assert (await _report(hass, entry))["coverage_reason"] == "connection_failed"

    await _refresh(hass, entry)
    _place_person(hass, LATITUDE, LONGITUDE)

    assert (await _report(hass, entry))["coverage_reason"] == "location_source_missing"


async def test_first_failure_reason_is_recorded_at_refresh_time(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """A failed first check keeps its cause when the person entity goes later."""
    fetch.side_effect = ABCEmergencyConnectionError(RAW_ERROR)
    _place_person(hass, LATITUDE, LONGITUDE)
    entry = _person_entry()
    await _load(hass, entry)

    hass.states.async_remove(PERSON)

    assert (await _report(hass, entry))["coverage_reason"] == "connection_failed"


async def test_earlier_counts_release_person_snapshot(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """Diagnostics must not pin a previous fix or raw warning after departure."""
    warning = _emergency()
    warning["eventLabelPrepared"] = {"icon": "fire", "labelText": "Wallaby -33.8 Quokka"}
    fetch.return_value = _response(warning)
    _place_person(hass, LATITUDE, LONGITUDE)
    entry = _person_entry()
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    snapshot = weakref.ref(coordinator.data)
    incident = weakref.ref(coordinator.data.incidents[0])
    assert "Wallaby" in coordinator.data.incidents[0].event_type
    _place_person(hass, 51.5, -0.12)
    await _refresh(hass, entry)
    report = await _report(hass, entry)
    assert report["counts_basis"] == "earlier_check"
    assert report["incidents_by_type"] == {"unrecognised": 1}
    await hass.async_add_executor_job(gc.collect)
    assert snapshot() is None
    assert incident() is None
    assert "Wallaby" not in repr(coordinator.seen_snapshot)


@pytest.mark.parametrize("then_fail", [False, True])
async def test_leaving_coverage_keeps_earlier_warnings(
    hass: HomeAssistant, fetch: AsyncMock, then_fail: bool
) -> None:
    """Warnings seen before leaving Australia stay, marked as from an earlier check."""
    fetch.return_value = _response(_emergency())
    _place_person(hass, LATITUDE, LONGITUDE)
    entry = _person_entry()
    await _load(hass, entry)

    _place_person(hass, 51.5, -0.12)
    await _refresh(hass, entry)
    if then_fail:
        hass.states.async_remove(PERSON)
        await _refresh(hass, entry)
    report = await _report(hass, entry)

    assert report["counts_basis"] == "earlier_check"
    assert report["total_count"] == 1
    assert report["nearby_count"] == 1
    assert report["incidents_by_type"] == {"Bushfire": 1}

    # A restart forgets them, and still reports no zero.
    _place_person(hass, 51.5, -0.12)
    fetch.return_value = _response()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    restarted = await _report(hass, entry)

    assert [restarted[key] for key in GAP_COUNT_KEYS] == [None] * len(GAP_COUNT_KEYS)


async def test_a_later_clean_empty_check_drops_earlier_warnings(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """Earlier warnings do not outlive a later check that lists none."""
    fetch.return_value = _response(_emergency())
    entry = _zone_entry()
    await _load(hass, entry)
    fetch.return_value = _response()
    await _refresh(hass, entry)
    fetch.side_effect = ABCEmergencyConnectionError(RAW_ERROR)
    await _refresh(hass, entry)

    assert (await _report(hass, entry))["total_count"] is None


async def test_earlier_warnings_stay_with_their_entry(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """One entry never reports another entry's warnings."""
    fetch.return_value = _response(_emergency())
    person = _person_entry()
    _place_person(hass, 51.5, -0.12)
    zone = _zone_entry()
    await _load(hass, zone)
    await _load(hass, person)

    assert (await _report(hass, zone))["total_count"] == 1
    assert (await _report(hass, person))["total_count"] is None


async def test_automatic_setup_retry_preserves_zone_options(
    hass: HomeAssistant, fetch: AsyncMock, freezer: FrozenDateTimeFactory
) -> None:
    """Core retries the original entry without a manual reload or a new setup."""
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    entry = _zone_entry()
    entry.add_to_hass(hass)
    options = {CONF_RADIUS_BUSHFIRE: 150}
    hass.config_entries.async_update_entry(entry, options=options)
    data = dict(entry.data)
    fetch.side_effect = ABCEmergencyConnectionError(RAW_ERROR)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.entry_id not in hass.data[DOMAIN]

    fetch.side_effect = None
    freezer.tick(30)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert entry.unique_id == "zone-253"
    assert data.items() <= entry.data.items()
    assert entry.options == options
    assert (await _report(hass, entry))["loaded"] is True
