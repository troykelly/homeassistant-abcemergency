"""A self-intersecting boundary far away must not hold every location (#253).

Every point such a ring can enclose lies inside its convex hull. The hull may
rule a location out. It must never place one inside, or clear a covering report.
"""

from __future__ import annotations

import math
import random
import threading
from itertools import pairwise
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.abcemergency import helpers_geo
from custom_components.abcemergency.const import DOMAIN, StoredPolygon
from custom_components.abcemergency.coordinator import STORAGE_KEY_PREFIX
from custom_components.abcemergency.helpers import calculate_distance
from custom_components.abcemergency.helpers_geo import (
    check_incident_boundary,
    get_prepared_polygons,
    prepare_incident_geometry,
)
from custom_components.abcemergency.models import Coordinate, EmergencyIncident

from .test_diagnostics_coverage import (
    LATITUDE,
    LONGITUDE,
    _coverage,
    _emergency,
    _load,
    _person_entry,
    _place_person,
    _refresh,
    _report,
    _response,
    _zone_entry,
    fetch,
)

__all__ = ["fetch"]

Ring = list[list[float]]
KM = 1 / 111.19


def bowtie(lon: float, lat: float, size: float = 0.05) -> Ring:
    """Return a self-intersecting ring whose hull is a square from (lon, lat)."""
    return [
        [lon, lat],
        [lon + size, lat + size],
        [lon + size, lat],
        [lon, lat + size],
        [lon, lat],
    ]


def square(lon: float, lat: float, size: float = 0.05) -> Ring:
    return [
        [lon, lat],
        [lon + size, lat],
        [lon + size, lat + size],
        [lon, lat + size],
        [lon, lat],
    ]


AROUND = square(LONGITUDE - 0.05, LATITUDE - 0.05, 0.1)
FAR = bowtie(LONGITUDE + 3, LATITUDE)
OVER = bowtie(LONGITUDE - 0.05, LATITUDE - 0.05, 0.1)


def _incident(*rings: Ring, holes: list[Ring] | None = None) -> EmergencyIncident:
    polygons: list[StoredPolygon] = [{"outer_ring": ring, "inner_rings": holes} for ring in rings]
    return EmergencyIncident(
        id="one",
        headline="Synthetic",
        alert_level="moderate",
        alert_text="Advice",
        event_type="Bushfire",
        event_icon="fire",
        status=None,
        size=None,
        source="Synthetic",
        location=Coordinate(latitude=LATITUDE, longitude=LONGITUDE),
        updated=None,
        polygons=polygons,
        has_polygon=True,
    )


def _check(
    *rings: Ring, holes: list[Ring] | None = None, lat: float = LATITUDE
) -> tuple[bool, bool, int]:
    incident = _incident(*rings, holes=holes)
    prepare_incident_geometry(incident)
    result = check_incident_boundary(lat, LONGITUDE, incident)
    return result.contains, result.failed, result.rejected


@pytest.mark.parametrize(
    ("ring", "failed"),
    [
        (FAR, False),
        (OVER, True),
        # Due north and due east of the point: 9.8 km holds, 10.3 km is clear.
        (bowtie(LONGITUDE, LATITUDE + 9.8 * KM), True),
        (bowtie(LONGITUDE, LATITUDE + 10.3 * KM), False),
        (bowtie(LONGITUDE + 9.8 * KM / math.cos(math.radians(LATITUDE)), LATITUDE), True),
        (bowtie(LONGITUDE + 10.3 * KM / math.cos(math.radians(LATITUDE)), LATITUDE), False),
        # The ring touches itself at one vertex.
        ([[200, 0], [202, 0], [201, 1], [202, 2], [200, 2], [201, 1], [200, 0]], True),
        ([[160, 0], [162, 0], [161, 1], [162, 2], [160, 2], [161, 1], [160, 0]], False),
        # Collapsed, there and back, and collinear rings have lost their extent.
        ([[160.0, 0.0]] * 9, True),
        ([[160, 0], [161, 1], [160, 0], [161, 1], [160, 0]], True),
        ([[160, 0], [161, 1], [162, 2], [160, 0]], True),
        ([[160, 0], [math.nan, 1], [161, 0], [160, 1], [160, 0]], True),
        ([[160, 0], [math.inf, 1], [161, 0], [160, 1], [160, 0]], True),
    ],
)
def test_only_a_distant_self_intersecting_ring_is_ruled_out(ring: Ring, failed: bool) -> None:
    assert _check(ring) == (False, failed, 1)


def test_hull_never_matches_and_every_part_must_resolve() -> None:
    assert _check(OVER) == (False, True, 1)
    assert _check(FAR, FAR) == (False, False, 2)
    assert _check(FAR, OVER) == (False, True, 2)
    assert _check(FAR, [[160.0, 0.0]] * 9) == (False, True, 2)
    # A verified part still matches. A distant broken part is then resolved.
    assert _check(AROUND, FAR) == (True, False, 1)
    assert _check(AROUND, OVER) == (True, True, 1)
    assert _check(square(160, 0), FAR) == (False, False, 1)
    # Holes can hide a second fault behind the one reported.
    assert _check(FAR, holes=[square(10, 10)]) == (False, True, 1)
    assert _check(square(160, 0, 4), holes=[bowtie(161, 1)]) == (False, True, 1)


def test_the_date_line_does_not_hide_a_near_boundary() -> None:
    incident = _incident(bowtie(-179.99, 0, 0.005))
    prepare_incident_geometry(incident)
    assert check_incident_boundary(0, 179.99, incident).failed
    assert not check_incident_boundary(0, 178, incident).failed
    # A wide ring wraps when seen from the far side, so it cannot be measured.
    incident = _incident([[-60, 0], [40, 10], [40, 0], [-60, 10], [-60, 0]])
    prepare_incident_geometry(incident)
    assert incident._exclusion_hulls
    assert check_incident_boundary(-20, 179, incident).failed
    assert not check_incident_boundary(0, 60, incident).failed


def test_errors_hold_and_ask_for_another_try() -> None:
    # A valid distant boundary that could not be prepared is not a broken ring.
    incident = _incident(square(160, 0), FAR)
    with patch.object(helpers_geo, "prep", side_effect=RuntimeError):
        prepare_incident_geometry(incident)
    result = check_incident_boundary(LATITUDE, LONGITUDE, incident)
    assert result.failed and result.retry
    for name in ("explain_validity", "MultiPoint"):
        incident = _incident(FAR)
        with patch.object(helpers_geo, name, side_effect=RuntimeError):
            prepare_incident_geometry(incident)
        result = check_incident_boundary(LATITUDE, LONGITUDE, incident)
        assert result.failed and result.retry
    incident = _incident(FAR)
    prepare_incident_geometry(incident)
    with patch.object(helpers_geo.ExclusionHull, "clears", side_effect=RuntimeError):
        result = check_incident_boundary(LATITUDE, LONGITUDE, incident)
    assert result.failed and result.retry
    # Near is a settled answer, not an error to retry.
    incident = _incident(OVER)
    prepare_incident_geometry(incident)
    result = check_incident_boundary(LATITUDE, LONGITUDE, incident)
    assert result.failed and not result.retry
    # Without the worker step there is no hull, so the boundary holds.
    incident = _incident(FAR)
    assert get_prepared_polygons(incident) == []
    assert check_incident_boundary(LATITUDE, LONGITUDE, incident).failed


def _card(*rings: Ring, incident_id: str = "BROKEN") -> dict[str, object]:
    card = _emergency(incident_id)
    card["geometry"] = {"type": "MultiPolygon", "coordinates": [[ring] for ring in rings]}
    return card


@pytest.mark.parametrize("person", [False, True])
async def test_distant_ring_no_longer_holds_the_check(
    hass: HomeAssistant, fetch: AsyncMock, person: bool
) -> None:
    entry = _person_entry() if person else _zone_entry()
    if person:
        _place_person(hass, LATITUDE, LONGITUDE)
    fetch.return_value = _response(_card(FAR))
    threads: list[int] = []
    real = helpers_geo.MultiPoint

    def hull(points: object) -> object:
        threads.append(threading.get_ident())
        return real(points)

    with patch.object(helpers_geo, "MultiPoint", side_effect=hull):
        await _load(hass, entry)
        coordinator = hass.data[DOMAIN][entry.entry_id]
        data = coordinator.data
        assert data.feed_complete and not data.polygon_rejected and not data.malformed_feed
        assert not data.inside_polygon and data.last_successful_feed_check is not None
        assert data.rejected_polygon_count == 1
        report = await _report(hass, entry)
        assert _coverage(report)[0] == "completeness_unverified"
        assert report["rejected_polygon_count"] == 1
        # One hull per geometry, off the event loop.
        await _refresh(hass, entry)
        assert len(threads) == 1 and threads[0] != threading.get_ident()
        fetch.return_value = _response(_card(OVER))
        await _refresh(hass, entry)
        await _refresh(hass, entry)
        assert len(threads) == 2
    assert not coordinator.data.feed_complete and coordinator.data.polygon_rejected
    assert (await _report(hass, entry))["rejected_polygon_count"] == 1
    fetch.return_value = _response(_card(FAR, OVER))
    await _refresh(hass, entry)
    assert coordinator.data.polygon_rejected and coordinator.data.rejected_polygon_count == 2


@pytest.mark.parametrize("person", [False, True])
async def test_hull_miss_cannot_clear_a_report_that_covered_the_location(
    hass: HomeAssistant, fetch: AsyncMock, person: bool
) -> None:
    entry = _person_entry() if person else _zone_entry()
    if person:
        _place_person(hass, LATITUDE, LONGITUDE)
    fetch.return_value = _response(_card(AROUND))
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    assert coordinator.data.inside_polygon
    fetch.return_value = _response(_card(FAR))
    for _ in range(3):
        await _refresh(hass, entry)
        assert coordinator.data.inside_polygon and coordinator.data.polygon_rejected
        assert not coordinator.data.feed_complete and not exits
    # Another report with the same fault is judged on its own.
    fetch.return_value = _response(_card(FAR), _card(FAR, incident_id="OTHER"))
    await _refresh(hass, entry)
    assert coordinator.data.inside_polygon and not exits
    # A valid boundary proves the exit, once. After that a hull miss is enough.
    fetch.return_value = _response(_card(square(LONGITUDE + 3, LATITUDE)))
    await _refresh(hass, entry)
    assert not coordinator.data.inside_polygon and coordinator.data.feed_complete
    assert len(exits) == 1
    fetch.return_value = _response(_card(FAR))
    await _refresh(hass, entry)
    assert coordinator.data.feed_complete and len(exits) == 1


def _place(hass: HomeAssistant, person: bool) -> MockConfigEntry:
    if person:
        _place_person(hass, LATITUDE, LONGITUDE)
        return _person_entry()
    return _zone_entry()


def _key(entry: MockConfigEntry) -> str:
    return f"{STORAGE_KEY_PREFIX}_{entry.entry_id}"


@pytest.mark.parametrize("person", [False, True])
async def test_restart_does_not_forget_what_covered_the_location(
    hass: HomeAssistant, fetch: AsyncMock, hass_storage: dict[str, Any], person: bool
) -> None:
    entry = _place(hass, person)
    fetch.return_value = _response(_card(AROUND))
    await _load(hass, entry)
    assert hass_storage[_key(entry)]["data"]["covering_ids"] == ["BROKEN"]
    # Another distant report with the same fault never covered the location.
    fetch.return_value = _response(_card(FAR), _card(FAR, incident_id="OTHER"))
    for _ in range(2):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        data = hass.data[DOMAIN][entry.entry_id].data
        assert data.polygon_rejected and not data.feed_complete
        assert hass_storage[_key(entry)]["data"]["covering_ids"] == ["BROKEN"]
    fetch.return_value = _response(_card(FAR, incident_id="OTHER"))
    await _refresh(hass, entry)
    assert hass.data[DOMAIN][entry.entry_id].data.feed_complete
    assert hass_storage[_key(entry)]["data"]["covering_ids"] == []
    # A complete check settled it, so a later restart does not hold either.
    fetch.return_value = _response(_card(FAR))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.data[DOMAIN][entry.entry_id].data.feed_complete


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize(
    "extra", [{}, {"covering_ids": {"BROKEN": "bad"}}, {"covering_ids": [["OTHER"]]}]
)
async def test_older_history_holds_until_one_complete_check(
    hass: HomeAssistant,
    fetch: AsyncMock,
    hass_storage: dict[str, Any],
    person: bool,
    extra: dict[str, object],
) -> None:
    """History from an older release cannot say what covered the location."""
    entry = _place(hass, person)
    hass_storage[_key(entry)] = {
        "version": 2,
        "minor_version": 1,
        "key": _key(entry),
        "data": {"seen_incidents": {}, **extra},
    }
    fetch.return_value = _response(_card(FAR))
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    await _refresh(hass, entry)
    assert coordinator.data.polygon_rejected and not coordinator.data.feed_complete
    # Still unknown, so nothing that looks settled is written.
    assert "covering_ids" not in hass_storage[_key(entry)]["data"] or extra
    fetch.return_value = _response()
    await _refresh(hass, entry)
    assert hass_storage[_key(entry)]["data"]["covering_ids"] == []
    fetch.return_value = _response(_card(FAR))
    await _refresh(hass, entry)
    assert coordinator.data.feed_complete


async def test_partial_check_only_adds_covering_reports(
    hass: HomeAssistant, fetch: AsyncMock, hass_storage: dict[str, Any]
) -> None:
    entry = _zone_entry()
    fetch.return_value = _response(_card(AROUND))
    await _load(hass, entry)
    fetch.return_value = _response(
        _card(AROUND, incident_id="SECOND"), _card(OVER, incident_id="NEAR")
    )
    await _refresh(hass, entry)
    assert hass_storage[_key(entry)]["data"]["covering_ids"] == ["BROKEN", "SECOND"]


async def test_moving_person_is_checked_at_each_fix(hass: HomeAssistant, fetch: AsyncMock) -> None:
    entry = _person_entry()
    _place_person(hass, LATITUDE, LONGITUDE)
    fetch.return_value = _response(_card(FAR))
    with patch.object(helpers_geo, "MultiPoint", wraps=helpers_geo.MultiPoint) as hull:
        await _load(hass, entry)
        coordinator = hass.data[DOMAIN][entry.entry_id]
        entered = async_capture_events(hass, "abc_emergency_entered_polygon")
        assert coordinator.data.feed_complete
        _place_person(hass, LATITUDE + 0.02, LONGITUDE + 3.02)
        await _refresh(hass, entry)
        assert not coordinator.data.feed_complete and coordinator.data.polygon_rejected
        assert not coordinator.data.inside_polygon and not entered
        _place_person(hass, LATITUDE, LONGITUDE)
        await _refresh(hass, entry)
        assert coordinator.data.feed_complete and not coordinator.data.inside_polygon
        assert hull.call_count == 1


async def test_person_who_left_still_needs_a_valid_boundary(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    entry = _person_entry()
    _place_person(hass, LATITUDE, LONGITUDE)
    fetch.return_value = _response(_card(AROUND))
    await _load(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    _place_person(hass, LATITUDE, LONGITUDE + 1)
    fetch.return_value = _response(_card(OVER))
    for _ in range(2):
        await _refresh(hass, entry)
        assert not coordinator.data.feed_complete and not exits
    fetch.return_value = _response(_card(AROUND))
    await _refresh(hass, entry)
    assert coordinator.data.feed_complete and len(exits) == 1


@pytest.mark.parametrize(
    "reason", ["Hole lies outside shell[1 1]", "Too few points in geometry component[1 1]", ""]
)
def test_any_other_reported_fault_holds(reason: str) -> None:
    incident = _incident(FAR)
    with patch.object(helpers_geo, "explain_validity", return_value=reason):
        prepare_incident_geometry(incident)
    assert check_incident_boundary(LATITUDE, LONGITUDE, incident).failed


def test_margin_uses_the_short_degree_of_latitude_in_the_north() -> None:
    """A degree north is about 110.6 km near Darwin, not the sphere's 111.19."""
    offset = 10.03 / 111.19
    assert offset * 110.62 < 10
    assert _check(bowtie(LONGITUDE, -12.0 + offset), lat=-12.0) == (False, True, 1)


def test_margin_is_never_overstated_on_the_ground() -> None:
    """Compare with great-circle distance to points along every hull edge."""
    rng = random.Random(253)
    cleared = 0
    for _ in range(3000):
        lat, lon = rng.uniform(-60, 60), rng.uniform(-180, 180)
        reach = 0.25 / math.cos(math.radians(lat))
        west = (lon + rng.uniform(-reach, reach) + 180) % 360 - 180
        south = lat + rng.uniform(-0.25, 0.25)
        size = rng.uniform(0.001, 0.2)
        if west + size > 180:
            continue
        incident = _incident(bowtie(west, south, size))
        prepare_incident_geometry(incident)
        if check_incident_boundary(lat, lon, incident).failed:
            continue
        cleared += 1
        for (x1, y1), (x2, y2) in pairwise(square(west, south, size)):
            for step in range(21):
                part = step / 20
                x, y = x1 + (x2 - x1) * part, y1 + (y2 - y1) * part
                assert calculate_distance(lat, lon, y, x) > 9.999
    assert cleared > 500
