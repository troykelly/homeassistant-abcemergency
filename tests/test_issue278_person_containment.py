"""Issue #278: a polygon that covers a person or zone must never read as safe.

Each test loads the integration in Home Assistant with a synthetic feed. The
incident centre is far outside every radius while its polygon covers the
monitored point.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.abcemergency.api import ABCEmergencyConnectionError
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_ZONE,
)

PERSON = "person.synthetic"
LAT, LON = -33.8688, 151.2093
# About 410 km east of the monitored point.
FAR = (155.6, -33.8688)
NEAR = (151.25, -33.87)
BOTH_MODES = (INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON)
TIER_KEYS = ("emergency_warning", "watch_and_act", "advice")


def _card(
    incident_id: str,
    *,
    hazard: str = "extreme",
    covering: bool,
    centre: tuple[float, float] = FAR,
    lat: float = LAT,
    lon: float = LON,
) -> dict[str, Any]:
    """Build an untiered card; a covering card has a polygon around the point."""
    now = datetime.now(UTC).isoformat()
    point = {"type": "Point", "coordinates": list(centre)}
    geometry: dict[str, Any] = point
    if covering:
        ring = [
            [lon - 0.5, lat - 0.5],
            [centre[0] + 0.5, lat - 0.5],
            [centre[0] + 0.5, lat + 0.5],
            [lon - 0.5, lat + 0.5],
            [lon - 0.5, lat - 0.5],
        ]
        geometry = {
            "type": "GeometryCollection",
            "geometries": [point, {"type": "Polygon", "coordinates": [ring]}],
        }
    return {
        "id": incident_id,
        "headline": f"Synthetic heat {incident_id}",
        "to": f"/emergency/warning/{incident_id}",
        "alertLevelInfoPrepared": {"text": "", "level": hazard, "style": hazard},
        "emergencyTimestampPrepared": {
            "date": now,
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": now,
        },
        "eventLabelPrepared": {"icon": "heat", "labelText": "Extreme Heat"},
        "cardBody": {"type": "Heat", "status": "Going", "source": "Synthetic Bureau"},
        "geometry": geometry,
    }


def _feed(*cards: dict[str, Any], state: str = "nsw") -> dict[str, Any]:
    """Build a complete search payload for one state."""
    return {
        "emergencies": list(cards),
        "features": [{"id": card["id"], "properties": {"state": state}} for card in cards],
        "mapBound": [[140.0, -38.0], [156.0, -28.0]],
        "stateName": state,
        "incidentsNumber": len(cards),
        "stateCount": len(cards),
    }


def _partial(*cards: dict[str, Any]) -> dict[str, Any]:
    """Build an incomplete payload: it also holds a card with no id."""
    feed = _feed(*cards)
    broken = _card("", covering=False)
    feed["emergencies"] = [*cards, broken]
    return feed


def _locate(hass: HomeAssistant, lat: float = LAT, lon: float = LON) -> None:
    hass.states.async_set(PERSON, "not_home", {"latitude": lat, "longitude": lon})


class _Loaded:
    """One loaded entry with a replaceable synthetic feed."""

    def __init__(self, hass: HomeAssistant, entry: MockConfigEntry, fetch: AsyncMock) -> None:
        self.hass = hass
        self.entry = entry
        self.fetch = fetch

    async def refresh(self, feed: dict[str, Any] | None = None) -> None:
        if feed is not None:
            self.fetch.side_effect = None
            self.fetch.return_value = feed
        await self.hass.data[DOMAIN][self.entry.entry_id].async_refresh()
        await self.hass.async_block_till_done()

    def entity_id(self, platform: str, key: str) -> str:
        entity_id = er.async_get(self.hass).async_get_entity_id(
            platform, DOMAIN, f"{self.entry.entry_id}_{key}"
        )
        assert entity_id is not None
        return entity_id

    def state(self, platform: str, key: str) -> str:
        state = self.hass.states.get(self.entity_id(platform, key))
        assert state is not None
        return state.state

    def alert(self) -> str:
        return self.state("binary_sensor", "active_alert")

    def hazard(self) -> str:
        return self.state("sensor", "highest_hazard_severity")


async def _load(
    hass: HomeAssistant,
    mode: str,
    feed: dict[str, Any],
    *,
    lat: float = LAT,
    lon: float = LON,
) -> _Loaded:
    """Load a zone or person entry against the synthetic feed."""
    data: dict[str, Any] = {CONF_INSTANCE_TYPE: mode}
    if mode == INSTANCE_TYPE_PERSON:
        _locate(hass, lat, lon)
        data |= {CONF_PERSON_ENTITY_ID: PERSON, CONF_PERSON_NAME: "Synthetic"}
    else:
        data |= {CONF_ZONE_NAME: "Synthetic", "latitude": lat, "longitude": lon}
    entry = MockConfigEntry(
        domain=DOMAIN, data=data, version=3, title="ABC Emergency (Synthetic)", unique_id=mode
    )
    entry.add_to_hass(hass)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_cls:
        fetch = AsyncMock(return_value=feed)
        client_cls.return_value.async_get_emergencies_by_state = fetch
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return _Loaded(hass, entry, fetch)


@pytest.mark.parametrize("mode", BOTH_MODES)
async def test_covering_untiered_extreme_is_not_safe(hass: HomeAssistant, mode: str) -> None:
    """Active alert is on and the hazard is extreme, with no official tier."""
    loaded = await _load(hass, mode, _feed(_card("COVER", covering=True)))

    assert loaded.alert() == "on"
    assert loaded.hazard() == "extreme"
    assert loaded.state("sensor", "warning_state") == "inside"
    for key in TIER_KEYS:
        assert loaded.state("binary_sensor", key) == "off"
    assert loaded.state("sensor", "highest_official_warning_tier") == "unknown"
    assert loaded.state("sensor", "highest_alert_level") == "unknown"
    # The proximity count keeps its meaning.
    assert loaded.state("sensor", "incidents_nearby") == "0"


async def test_person_attributes_are_not_changed(hass: HomeAssistant) -> None:
    """The integration reads the person entity and never writes it."""
    loaded = await _load(hass, INSTANCE_TYPE_PERSON, _feed(_card("COVER", covering=True)))
    before = hass.states.get(PERSON)

    await loaded.refresh()

    assert hass.states.get(PERSON) is before


@pytest.mark.parametrize("mode", BOTH_MODES)
@pytest.mark.parametrize(
    ("covering_hazard", "nearby_hazard", "expected"),
    [
        ("extreme", "moderate", "extreme"),
        ("moderate", "extreme", "extreme"),
        ("severe", "minor", "severe"),
    ],
)
async def test_hazard_covers_covering_and_nearby_sets(
    hass: HomeAssistant, mode: str, covering_hazard: str, nearby_hazard: str, expected: str
) -> None:
    """The highest hazard comes from both incident sets."""
    loaded = await _load(
        hass,
        mode,
        _feed(
            _card("COVER", hazard=covering_hazard, covering=True),
            _card("NEAR", hazard=nearby_hazard, covering=False, centre=NEAR),
        ),
    )

    assert loaded.alert() == "on"
    assert loaded.hazard() == expected


@pytest.mark.parametrize("mode", BOTH_MODES)
async def test_complete_feed_clears_after_the_polygon_is_gone(
    hass: HomeAssistant, mode: str
) -> None:
    """A complete feed without the incident turns the alert off; nearby stays on."""
    near = _card("NEAR", hazard="moderate", covering=False, centre=NEAR)
    loaded = await _load(hass, mode, _feed(_card("COVER", covering=True), near))

    await loaded.refresh(_feed(near))
    assert loaded.alert() == "on"
    assert loaded.hazard() == "moderate"

    await loaded.refresh(_feed())
    assert loaded.alert() == "off"
    assert loaded.hazard() == "unknown"


@pytest.mark.parametrize("mode", BOTH_MODES)
async def test_far_incident_that_does_not_cover_stays_off(hass: HomeAssistant, mode: str) -> None:
    """A distant incident that does not cover the point adds nothing."""
    loaded = await _load(hass, mode, _feed(_card("FAR", covering=False)))

    assert loaded.alert() == "off"
    assert loaded.hazard() == "unknown"


@pytest.mark.parametrize("mode", BOTH_MODES)
async def test_partial_feed_does_not_clear_a_covering_incident(
    hass: HomeAssistant, mode: str
) -> None:
    """A partial feed that omits the covering incident keeps the alert."""
    loaded = await _load(hass, mode, _feed(_card("COVER", covering=True)))

    await loaded.refresh(_partial(_card("NEAR", hazard="minor", covering=False, centre=NEAR)))

    assert loaded.alert() == "on"
    assert loaded.hazard() == "extreme"


@pytest.mark.parametrize("mode", BOTH_MODES)
async def test_partial_empty_feed_at_start_is_not_off(hass: HomeAssistant, mode: str) -> None:
    """With no retained incident, a partial feed gives no clear reading."""
    loaded = await _load(hass, mode, _partial())

    assert loaded.alert() == "unavailable"


@pytest.mark.parametrize("mode", BOTH_MODES)
async def test_failed_feed_is_not_off(hass: HomeAssistant, mode: str) -> None:
    """A failed poll makes the alert unavailable."""
    loaded = await _load(hass, mode, _feed(_card("COVER", covering=True)))
    loaded.fetch.side_effect = ABCEmergencyConnectionError("offline")

    await loaded.refresh()

    assert loaded.alert() == "unavailable"


async def test_moved_person_with_partial_feed_is_not_off(hass: HomeAssistant) -> None:
    """A moved person drops the old snapshot, but never reads as clear."""
    loaded = await _load(hass, INSTANCE_TYPE_PERSON, _feed(_card("COVER", covering=True)))
    _locate(hass, LAT - 0.2, LON)

    await loaded.refresh(_partial())

    assert loaded.alert() == "unavailable"


async def test_gps_loss_is_not_off_and_recovers(hass: HomeAssistant) -> None:
    """Lost GPS is unavailable; the alert returns with the location."""
    loaded = await _load(hass, INSTANCE_TYPE_PERSON, _feed(_card("COVER", covering=True)))

    hass.states.async_set(PERSON, "unknown", {})
    await loaded.refresh()
    assert loaded.alert() == "unavailable"

    _locate(hass)
    await loaded.refresh()
    assert loaded.alert() == "on"
    assert loaded.hazard() == "extreme"


async def test_person_automation_trigger_and_events(hass: HomeAssistant) -> None:
    """Containment gives one off-to-on change; GPS loss gives no off and no exit."""
    loaded = await _load(hass, INSTANCE_TYPE_PERSON, _feed())
    entity_id = loaded.entity_id("binary_sensor", "active_alert")
    changes = async_capture_events(hass, "state_changed")
    entered = async_capture_events(hass, "abc_emergency_entered_polygon")
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    new = async_capture_events(hass, "abc_emergency_new_incident")

    def alert_changes() -> list[tuple[str, str]]:
        return [
            (event.data["old_state"].state, event.data["new_state"].state)
            for event in changes
            if event.data["entity_id"] == entity_id
            and event.data["old_state"].state != event.data["new_state"].state
        ]

    covering = _feed(_card("COVER", covering=True))
    await loaded.refresh(covering)
    await loaded.refresh(covering)
    assert alert_changes() == [("off", "on")]
    assert len(entered) == 1
    assert not new  # new-incident events stay limited to the radius

    hass.states.async_set(PERSON, "unknown", {})
    await loaded.refresh()
    assert alert_changes() == [("off", "on"), ("on", "unavailable")]
    assert not exited


@pytest.mark.parametrize("mode", BOTH_MODES)
async def test_incident_listed_by_two_states_is_counted_once(
    hass: HomeAssistant, mode: str
) -> None:
    """A border point reads two feeds; a repeated incident is one incident."""
    lat, lon = -36.0806, 146.9158  # NSW and Victorian feeds are both read.
    card = _card("BORDER", covering=True, centre=(151.5, lat), lat=lat, lon=lon)
    feed = _feed(card)
    feed["features"] = []  # no state tag: both responses keep the card
    loaded = await _load(hass, mode, feed, lat=lat, lon=lon)

    assert loaded.fetch.await_count >= 2
    assert loaded.alert() == "on"
    assert loaded.hazard() == "extreme"
    inside = hass.states.get(loaded.entity_id("binary_sensor", "inside_polygon"))
    assert inside is not None
    assert inside.attributes["containing_count"] == 1
