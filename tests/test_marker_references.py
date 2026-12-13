"""Map references must name the live marker HA assigned (issue #255).

All feeds are synthetic. References are ``entity_ids`` on sensors and
``containing_entity_ids`` on containment binary sensors.
"""

from __future__ import annotations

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
    CONF_INSTANCE_TYPE,
    CONF_RADIUS_BUSHFIRE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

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

    await _refresh(hass, entry, client, [COVERING])
    assert _nearby_refs(hass, entry) == []
    assert _marker(hass, entry, NEARBY) == cleared

    await _refresh(hass, entry, client, BOTH)
    _assert_refs(hass, entry)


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
