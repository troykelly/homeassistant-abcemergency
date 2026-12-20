"""Map references must name the live marker HA assigned (issue #255).

All feeds are synthetic. References are ``entity_ids`` on sensors and
``containing_entity_ids`` on containment binary sensors.
"""

from __future__ import annotations

import asyncio
import gc
import weakref
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import (
    CONF_LATITUDE,
    CONF_LONGITUDE,
    EVENT_STATE_CHANGED,
    STATE_UNAVAILABLE,
    Platform,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_ENTITY_SOURCE,
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_RADIUS_BUSHFIRE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.diagnostics import async_get_config_entry_diagnostics
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.geo_location import ABCEmergencyGeolocationEvent, _MarkerIndex
from custom_components.abcemergency.models import EmergencyIncident

NEARBY = "AUREMER-NEAR"
COVERING = "AUREMER-POLY"
LATER = "AUREMER-LATER"
BOTH = [NEARBY, COVERING]

# Sydney is inside this polygon; its centroid is ~400 km away (containing only).
POLYGON = [
    [[150.0, -34.5], [161.0, -34.5], [161.0, -33.0], [150.0, -33.0], [150.0, -34.5]],
]


def _emergency(incident_id: str) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    geometry = (
        {"type": "Polygon", "coordinates": POLYGON}
        if incident_id == COVERING
        else {"type": "Point", "coordinates": [151.21, -33.87]}
    )
    return {
        "id": incident_id,
        "headline": f"Fire {incident_id}",
        "to": f"/emergency/warning/{incident_id}",
        "alertLevelInfoPrepared": {"text": "Emergency", "level": "extreme", "style": "extreme"},
        "emergencyTimestampPrepared": {
            "date": now,
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": now,
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bush Fire", "size": "1 ha", "status": "Going", "source": "RFS"},
        "geometry": geometry,
    }


def _feed(incident_ids: list[str]) -> dict[str, Any]:
    return {
        "emergencies": [_emergency(i) for i in incident_ids],
        "features": [],
        "mapBound": None,
        "stateName": "nsw",
        "incidentsNumber": len(incident_ids),
        "stateCount": len(incident_ids),
    }


@pytest.fixture
def client() -> Any:
    """Serve a synthetic feed; no live traffic."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_cls:
        mock = client_cls.return_value
        mock.async_get_emergencies_by_state = AsyncMock(return_value=_feed(BOTH))
        yield mock


def _entry(hass: HomeAssistant, name: str) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=f"ABC Emergency ({name})",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: name,
            CONF_LATITUDE: -33.8688,
            CONF_LONGITUDE: 151.2093,
            CONF_RADIUS_BUSHFIRE: 50,
        },
        unique_id=f"zone_{slugify(name)}",
        entry_id=f"entry_{slugify(name)}",
        version=3,
    )
    entry.add_to_hass(hass)
    return entry


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _refresh(
    hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock, ids: list[str]
) -> None:
    client.async_get_emergencies_by_state = AsyncMock(return_value=_feed(ids))
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()


def _requested(entry: MockConfigEntry, incident_id: str) -> str:
    return f"geo_location.{slugify(f'{entry.title}_{incident_id}')}"


def _marker(hass: HomeAssistant, entry: MockConfigEntry, incident_id: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        "geo_location", DOMAIN, f"{entry.title}_{incident_id}"
    )
    assert entity_id is not None
    return entity_id


def _own(hass: HomeAssistant, platform: str, entry: MockConfigEntry, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}")
    assert entity_id is not None
    return entity_id


def _nearby_refs(hass: HomeAssistant, entry: MockConfigEntry) -> list[str]:
    state = hass.states.get(_own(hass, "sensor", entry, "incidents_total"))
    assert state is not None
    return sorted(state.attributes["entity_ids"])


def _containing_refs(hass: HomeAssistant, entry: MockConfigEntry) -> list[str]:
    state = hass.states.get(_own(hass, "binary_sensor", entry, "inside_polygon"))
    assert state is not None
    return sorted(state.attributes["containing_entity_ids"])


def _assert_refs(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert _nearby_refs(hass, entry) == [_marker(hass, entry, NEARBY)]
    assert _containing_refs(hass, entry) == [_marker(hass, entry, COVERING)]
    for entity_id in [*_nearby_refs(hass, entry), *_containing_refs(hass, entry)]:
        state = hass.states.get(entity_id)
        assert state is not None
        assert state.attributes["source"] == entry.title


async def test_idle_markers_do_not_repeat_unavailable_reports(
    hass: HomeAssistant, client: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Write the omission once, repair changed states and publish each return."""
    entry = _entry(hass, "Idle")
    await _setup(hass, entry)
    covering = _marker(hass, entry, COVERING)
    nearby = _marker(hass, entry, NEARBY)
    writes: list[str] = []
    write = ABCEmergencyGeolocationEvent.async_write_ha_state

    @callback
    def report(entity: ABCEmergencyGeolocationEvent) -> None:
        writes.append(entity.entity_id)
        write(entity)

    monkeypatch.setattr(ABCEmergencyGeolocationEvent, "async_write_ha_state", report)
    await _refresh(hass, entry, client, [NEARBY])
    assert writes.count(covering) == 1
    assert hass.states.is_state(covering, STATE_UNAVAILABLE)
    assert _containing_refs(hass, entry) == []
    writes.clear()
    await _refresh(hass, entry, client, [NEARBY])
    assert writes == [nearby]

    hass.states.async_set(covering, STATE_UNAVAILABLE, {"latitude": 1})
    await _refresh(hass, entry, client, [NEARBY])
    assert "latitude" not in hass.states.get(covering).attributes
    hass.states.async_remove(covering)
    await _refresh(hass, entry, client, [NEARBY])
    assert hass.states.is_state(covering, STATE_UNAVAILABLE)
    assert writes.count(covering) == 2
    await _refresh(hass, entry, client, BOTH)
    _assert_refs(hass, entry)
    await _refresh(hass, entry, client, [NEARBY])
    assert writes.count(covering) == 4
    assert hass.states.is_state(covering, STATE_UNAVAILABLE)


async def test_collision_rename_and_reload(hass: HomeAssistant, client: MagicMock) -> None:
    """A preoccupied slug and a user rename are followed, also across reload."""
    entry = _entry(hass, "Home")
    registry = er.async_get(hass)
    occupants = [
        registry.async_get_or_create(
            "geo_location",
            "other",
            incident_id,
            suggested_object_id=_requested(entry, incident_id).split(".")[1],
        ).entity_id
        for incident_id in BOTH
    ]
    await _setup(hass, entry)

    _assert_refs(hass, entry)
    assert _marker(hass, entry, NEARBY) == f"{occupants[0]}_2"

    registry.async_update_entity(_marker(hass, entry, NEARBY), new_entity_id="geo_location.my_near")
    registry.async_update_entity(
        _marker(hass, entry, COVERING), new_entity_id="geo_location.my_polygon"
    )
    await hass.async_block_till_done()

    # No coordinator refresh is needed.
    assert _nearby_refs(hass, entry) == ["geo_location.my_near"]
    assert _containing_refs(hass, entry) == ["geo_location.my_polygon"]

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert _marker(hass, entry, NEARBY) == "geo_location.my_near"
    _assert_refs(hass, entry)


@pytest.mark.parametrize("person_first", [False, True])
@pytest.mark.parametrize("unload_first", [False, True])
async def test_same_source_preserves_marker_ownership(
    hass: HomeAssistant,
    client: MagicMock,
    mock_config_entry_data_person: dict[str, object],
    person_first: bool,
    unload_first: bool,
) -> None:
    """A matching map source must not transfer a marker or its history (#369)."""
    hass.states.async_set("person.synthetic", "home", {"latitude": -33.91, "longitude": 151.25})
    registry = er.async_get(hass)
    source = "ABC Emergency (Alex)"

    def add(person: bool) -> MockConfigEntry:
        if not person:
            return _entry(hass, "Alex")
        entry = MockConfigEntry(
            domain=DOMAIN,
            title=source,
            data={
                **mock_config_entry_data_person,
                CONF_PERSON_NAME: "Alex",
                CONF_PERSON_ENTITY_ID: "person.synthetic",
                CONF_ENTITY_SOURCE: source,
            },
            unique_id="person_alex",
            version=3,
        )
        entry.add_to_hass(hass)
        return entry

    first = add(person_first)
    await _setup(hass, first)
    original = _marker(hass, first, NEARBY)
    renamed = "geo_location.custom_original"
    old = registry.async_update_entity(original, new_entity_id=renamed, name="Original")
    await hass.async_block_till_done()
    assert _nearby_refs(hass, first) == [renamed]
    if unload_first:
        assert await hass.config_entries.async_unload(first.entry_id)
    second = add(not person_first)
    await _setup(hass, second)
    assert registry.async_get(renamed) == old
    if unload_first:
        await _setup(hass, first)
    assert _nearby_refs(hass, first) == [renamed]
    (other,) = _nearby_refs(hass, second)
    assert other not in (renamed, original)
    assert registry.async_get(other).config_entry_id == second.entry_id
    assert hass.states.get(other).state != hass.states.get(renamed).state
    assert hass.states.get(other).attributes["source"] == source
    (inside_first,) = _containing_refs(hass, first)
    (inside_second,) = _containing_refs(hass, second)
    assert inside_first != inside_second
    report = await async_get_config_entry_diagnostics(hass, second)
    assert report["marker_registry"]["current"] == 2
    for entry in (second, first):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert _nearby_refs(hass, first) == [renamed]
        assert _nearby_refs(hass, second) == [other]
    await hass.config_entries.async_remove(first.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(second.entry_id)
    await hass.async_block_till_done()
    assert _nearby_refs(hass, second) == [other]
    assert _containing_refs(hass, second) == [inside_second]
    assert registry.async_get(renamed) is None


async def test_omitted_scoped_markers_are_not_user_renames(
    hass: HomeAssistant, client: MagicMock
) -> None:
    """An automatic collision suffix is not a customization (#124)."""
    first = _entry(hass, "Shared")
    await _setup(hass, first)
    second = _entry(hass, "Different")
    hass.config_entries.async_update_entry(
        second, data={**second.data, CONF_ENTITY_SOURCE: first.title}
    )
    await _setup(hass, second)
    (near,) = _nearby_refs(hass, second)
    (inside,) = _containing_refs(hass, second)
    registry = er.async_get(hass)
    assert registry.entities[inside].unique_id.startswith("marker:")
    await _refresh(hass, second, client, [])
    report = (await async_get_config_entry_diagnostics(hass, second))["marker_registry"]
    assert report["total"] == report["not_restored"] == 2 and report["customised"] == 0
    # Retaining just the generated suffix is not enough to be a default ID.
    renamed = "geo_location.manual_" + near.rsplit("_", 1)[1]
    registry.async_update_entity(near, new_entity_id=renamed)
    await hass.async_block_till_done()
    report = (await async_get_config_entry_diagnostics(hass, second))["marker_registry"]
    assert report["customised"] == report["not_restored"] == 1
    assert registry.entities[inside].config_entry_id == second.entry_id
    await _refresh(hass, second, client, BOTH)
    assert _nearby_refs(hass, second) == [renamed]
    assert _containing_refs(hass, second) == [inside]


async def test_concurrent_marker_submissions(hass: HomeAssistant, client: MagicMock) -> None:
    """Both managers can submit before Core registers either marker."""
    client.async_get_emergencies_by_state.return_value = _feed([])
    entries = [_entry(hass, name) for name in ("East", "West")]
    for entry in entries:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_ENTITY_SOURCE: "Shared"}
        )
    await _setup(hass, entries[0])
    await hass.async_block_till_done()
    client.async_get_emergencies_by_state.return_value = _feed(BOTH)
    await asyncio.gather(*(hass.data[DOMAIN][e.entry_id].async_refresh() for e in entries))
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    for entry in entries:
        (near,) = _nearby_refs(hass, entry)
        (inside,) = _containing_refs(hass, entry)
        for marker in (near, inside):
            assert registry.async_get(marker).config_entry_id == entry.entry_id


async def test_removed_owner_cannot_donate_customization(
    hass: HomeAssistant, client: MagicMock
) -> None:
    """Core can restore a deleted entity's name and ID on unique ID reuse."""
    first = _entry(hass, "Shared")
    await _setup(hass, first)
    registry = er.async_get(hass)
    old = registry.async_update_entity(_marker(hass, first, NEARBY), name="Private")
    await hass.async_block_till_done()
    await hass.config_entries.async_remove(first.entry_id)
    await hass.async_block_till_done()
    second = _entry(hass, "Different")
    hass.config_entries.async_update_entry(
        second, data={**second.data, CONF_ENTITY_SOURCE: first.title}
    )
    await _setup(hass, second)
    (other,) = _nearby_refs(hass, second)
    assert other != old.entity_id
    assert registry.async_get(other).id != old.id
    assert registry.async_get(other).name is None


async def test_two_entries_reference_their_own_markers(
    hass: HomeAssistant, client: MagicMock
) -> None:
    """Two entries with the same incidents never cross-reference."""
    first = _entry(hass, "Home")
    second = _entry(hass, "Work")
    await _setup(hass, first)
    if second.entry_id not in hass.data[DOMAIN]:
        await _setup(hass, second)

    _assert_refs(hass, first)
    _assert_refs(hass, second)

    await hass.config_entries.async_unload(first.entry_id)
    await hass.async_block_till_done()
    _assert_refs(hass, second)


@pytest.mark.parametrize(
    "platforms",
    [
        [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.GEO_LOCATION],
        [Platform.GEO_LOCATION, Platform.SENSOR, Platform.BINARY_SENSOR],
    ],
    ids=["sensors_first", "geo_first"],
)
async def test_initial_platform_order(
    hass: HomeAssistant, client: MagicMock, platforms: list[Platform]
) -> None:
    """References do not depend on which platform finishes setup first."""
    entry = _entry(hass, "Home")
    original = hass.config_entries.async_forward_entry_setups
    forced = list(platforms)

    async def in_order(config_entry: MockConfigEntry, _: list[Platform]) -> None:
        # Replace the integration's own ordering with the forced one.
        while forced:
            await original(config_entry, [forced.pop(0)])

    with patch.object(hass.config_entries, "async_forward_entry_setups", in_order):
        await _setup(hass, entry)

    _assert_refs(hass, entry)


async def test_new_marker_is_referenced_in_every_published_state(
    hass: HomeAssistant, client: MagicMock
) -> None:
    """An incident added by a refresh is never published without its marker."""
    entry = _entry(hass, "Home")
    client.async_get_emergencies_by_state = AsyncMock(return_value=_feed([COVERING]))
    await _setup(hass, entry)

    sensor_id = _own(hass, "sensor", entry, "incidents_total")
    published: list[tuple[int, int]] = []

    @callback
    def record(event: Event) -> None:
        if event.data["entity_id"] == sensor_id:
            attrs = event.data["new_state"].attributes
            published.append((len(attrs["incidents"]), len(attrs["entity_ids"])))

    hass.bus.async_listen(EVENT_STATE_CHANGED, record)
    await _refresh(hass, entry, client, BOTH)

    assert published
    assert all(incidents == refs for incidents, refs in published), published
    _assert_refs(hass, entry)


async def test_absent_incident_is_not_referenced_but_kept(
    hass: HomeAssistant, client: MagicMock
) -> None:
    """A cleared incident leaves the references; its registry row stays (#124)."""
    entry = _entry(hass, "Home")
    await _setup(hass, entry)
    cleared = _marker(hass, entry, NEARBY)
    registry = er.async_get(hass)
    original = registry.async_get(cleared)
    assert original is not None

    await _refresh(hass, entry, client, [COVERING])
    assert _nearby_refs(hass, entry) == []
    assert _marker(hass, entry, NEARBY) == cleared
    state = hass.states.get(cleared)
    assert state is not None and state.state == STATE_UNAVAILABLE
    assert "latitude" not in state.attributes and "longitude" not in state.attributes

    # Unlike a rejected marker, an admitted but missing marker remains owned
    # by HA, which re-adds the same object on a registry rename.
    renamed = "geo_location.my_missing_marker"
    registry.async_update_entity(cleared, new_entity_id=renamed)
    await hass.async_block_till_done()
    assert hass.states.get(cleared) is None
    assert hass.states.get(renamed).state == STATE_UNAVAILABLE
    assert _nearby_refs(hass, entry) == []

    feed = _feed(BOTH)
    feed["emergencies"][0].update(
        headline="Updated synthetic warning",
        geometry={"type": "Point", "coordinates": [151.27, -33.92]},
    )
    client.async_get_emergencies_by_state = AsyncMock(return_value=feed)
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()
    assert _marker(hass, entry, NEARBY) == renamed
    assert registry.async_get(renamed).id == original.id
    state = hass.states.get(renamed)
    assert state is not None
    assert state.state != STATE_UNAVAILABLE
    assert state.attributes["friendly_name"] == "Updated synthetic warning"
    assert state.attributes["latitude"] == pytest.approx(-33.92)
    assert state.attributes["longitude"] == pytest.approx(151.27)
    assert hass.states.get(cleared) is None
    _assert_refs(hass, entry)


@pytest.mark.parametrize("omitted", [True, False])
async def test_renamed_marker_rejoins_latest_snapshot(
    hass: HomeAssistant, client: MagicMock, omitted: bool
) -> None:
    """A poll while detached must not leave stale coordinates on the renamed marker."""
    entry = _entry(hass, "Home")
    await _setup(hass, entry)
    before = _marker(hass, entry, NEARBY)
    after = "geo_location.renamed_during_poll"
    paused, resume = asyncio.Event(), asyncio.Event()
    original = ABCEmergencyGeolocationEvent.async_added_to_hass

    async def delayed(marker: ABCEmergencyGeolocationEvent) -> None:
        paused.set()
        await resume.wait()
        await original(marker)

    with patch.object(ABCEmergencyGeolocationEvent, "async_added_to_hass", delayed):
        er.async_get(hass).async_update_entity(before, new_entity_id=after)
        try:
            await asyncio.wait_for(paused.wait(), 5)
            feed = _feed([COVERING] if omitted else BOTH)
            if not omitted:
                feed["emergencies"][0].update(
                    headline="New report",
                    geometry={"type": "Point", "coordinates": [151.27, -33.92]},
                )
            client.async_get_emergencies_by_state = AsyncMock(return_value=feed)
            await hass.data[DOMAIN][entry.entry_id].async_refresh()
        finally:
            resume.set()
        await hass.async_block_till_done()

    state = hass.states.get(after)
    assert state is not None and hass.states.get(before) is None
    if omitted:
        assert state.state == STATE_UNAVAILABLE
        assert "latitude" not in state.attributes and "longitude" not in state.attributes
        assert _nearby_refs(hass, entry) == []
    else:
        assert state.attributes["latitude"] == pytest.approx(-33.92)
        assert state.attributes["longitude"] == pytest.approx(151.27)
        assert state.attributes["friendly_name"] == "New report"
        assert _nearby_refs(hass, entry) == [after]


async def test_disabled_or_removed_marker_is_omitted(
    hass: HomeAssistant, client: MagicMock
) -> None:
    """With no live marker the reference is omitted; the incident stays listed."""
    entry = _entry(hass, "Home")
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        f"{entry.title}_{NEARBY}",
        config_entry=entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    await _setup(hass, entry)

    sensor_id = _own(hass, "sensor", entry, "incidents_total")
    assert _nearby_refs(hass, entry) == []
    assert [i["id"] for i in hass.states.get(sensor_id).attributes["incidents"]] == [NEARBY]
    assert _containing_refs(hass, entry) == [_marker(hass, entry, COVERING)]

    registry.async_update_entity(
        _marker(hass, entry, COVERING), disabled_by=er.RegistryEntryDisabler.USER
    )
    await hass.async_block_till_done()
    assert _containing_refs(hass, entry) == []


@pytest.mark.parametrize("disabled_at_setup", [True, False], ids=["rejected", "detached"])
async def test_manager_does_not_retain_disabled_marker_payload(
    hass: HomeAssistant,
    client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    disabled_at_setup: bool,
) -> None:
    """Only HA owns admitted markers; a disabled marker has no update listener (#124)."""
    entry = _entry(hass, "Home")
    registry = er.async_get(hass)
    marker_row = registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        f"{entry.title}_{COVERING}",
        config_entry=entry,
        suggested_object_id="retired_marker",
        disabled_by=er.RegistryEntryDisabler.USER if disabled_at_setup else None,
    )
    marker_id = marker_row.entity_id
    marker_refs: list[weakref.ReferenceType[ABCEmergencyGeolocationEvent]] = []
    payload_refs: list[weakref.ReferenceType[EmergencyIncident]] = []
    original_init = ABCEmergencyGeolocationEvent.__init__

    def observe_init(
        self: ABCEmergencyGeolocationEvent,
        coordinator: ABCEmergencyCoordinator,
        incident: EmergencyIncident,
        instance_source: str = "abc_emergency",
        index: _MarkerIndex | None = None,
    ) -> None:
        original_init(self, coordinator, incident, instance_source, index)
        if incident.id == COVERING:
            assert incident.polygons
            marker_refs.append(weakref.ref(self))
            payload_refs.append(weakref.ref(incident))

    # No mock call history or test-owned list may hold the marker or its payload.
    monkeypatch.setattr(ABCEmergencyGeolocationEvent, "__init__", observe_init)
    await _setup(hass, entry)
    assert len(marker_refs) == 1
    if not disabled_at_setup:
        _assert_refs(hass, entry)
        assert marker_refs[0]() is not None
        registry.async_update_entity(marker_id, disabled_by=er.RegistryEntryDisabler.USER)
        await hass.async_block_till_done()

    assert hass.states.get(marker_id) is None
    assert _containing_refs(hass, entry) == []
    await _refresh(hass, entry, client, [NEARBY])
    assert hass.data[DOMAIN][entry.entry_id].last_update_success
    gc.collect()
    assert (marker_refs[0](), payload_refs[0]()) == (None, None)
    assert _marker(hass, entry, COVERING) == marker_id
    assert registry.async_get(marker_id).id == marker_row.id
    assert _nearby_refs(hass, entry) == [_marker(hass, entry, NEARBY)]

    # The incident can return without a new submission or a false reference.
    await _refresh(hass, entry, client, BOTH)
    assert len(marker_refs) == 1
    assert hass.states.get(marker_id) is None
    assert _containing_refs(hass, entry) == []

    # HA enables registry entities by reloading the config entry. Preserve its
    # row and user-selected ID, and publish fresh live data on the new entity.
    renamed = "geo_location.my_reenabled_polygon"
    registry.async_update_entity(marker_id, new_entity_id=renamed, disabled_by=None)
    feed = _feed(BOTH)
    feed["emergencies"][1]["headline"] = "Reenabled synthetic warning"
    client.async_get_emergencies_by_state = AsyncMock(return_value=feed)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(marker_refs) == 2
    assert marker_refs[1]() is not None
    assert marker_refs[0]() is None and payload_refs[0]() is None
    assert registry.async_get(renamed).id == marker_row.id
    assert hass.states.get(marker_id) is None
    state = hass.states.get(renamed)
    assert state is not None and state.state != STATE_UNAVAILABLE
    assert state.attributes["friendly_name"] == "Reenabled synthetic warning"
    assert state.attributes["geojson"]["type"] == "Polygon"
    _assert_refs(hass, entry)


async def test_removed_registry_row_is_omitted(hass: HomeAssistant, client: MagicMock) -> None:
    """A marker the user deletes is no longer referenced."""
    entry = _entry(hass, "Home")
    await _setup(hass, entry)

    er.async_get(hass).async_remove(_marker(hass, entry, NEARBY))
    await hass.async_block_till_done()

    assert _nearby_refs(hass, entry) == []


async def test_marker_change_does_not_write_unavailable_entities(
    hass: HomeAssistant, client: MagicMock
) -> None:
    """A rename during a feed outage is published when the feed recovers."""
    entry = _entry(hass, "Home")
    await _setup(hass, entry)
    sensor_id = _own(hass, "sensor", entry, "incidents_total")
    client.async_get_emergencies_by_state = AsyncMock(side_effect=ABCEmergencyConnectionError)
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()
    outage = hass.states.get(sensor_id)
    assert outage is not None
    assert outage.state == STATE_UNAVAILABLE

    er.async_get(hass).async_update_entity(
        _marker(hass, entry, NEARBY), new_entity_id="geo_location.my_near"
    )
    await hass.async_block_till_done()
    assert hass.states.get(sensor_id) is outage

    await _refresh(hass, entry, client, BOTH)
    assert _nearby_refs(hass, entry) == ["geo_location.my_near"]


async def test_reading_references_does_not_use_the_registry(
    hass: HomeAssistant, client: MagicMock
) -> None:
    """Attribute properties do no registry lookup or scan."""
    entry = _entry(hass, "Home")
    await _setup(hass, entry)
    sensor = hass.data["entity_components"]["sensor"].get_entity(
        _own(hass, "sensor", entry, "incidents_total")
    )
    expected = [_marker(hass, entry, NEARBY)]

    with patch.object(er, "async_get", side_effect=AssertionError("registry used")):
        assert sensor.extra_state_attributes["entity_ids"] == expected


async def test_unload_releases_listeners(hass: HomeAssistant, client: MagicMock) -> None:
    """Reloads do not accumulate listeners; unload leaves no listener or marker."""
    entry = _entry(hass, "Home")
    await _setup(hass, entry)
    first = hass.data[DOMAIN][entry.entry_id].marker_ids
    loaded = first.listener_count
    assert loaded > 0

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    markers = hass.data[DOMAIN][entry.entry_id].marker_ids
    assert first.listener_count == 0
    assert first.resolve(NEARBY) is None
    assert markers.listener_count == loaded

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert markers.listener_count == 0
    assert markers.resolve(NEARBY) is None
