"""Selected notification incident record per monitored location (issue #130).

The coordinator selects one incident per update across containment OR the
configured proximity radii. Ranking: explicit official AWS tier first, then
containment, then distance, then stable incident id. The record is published as
the additive ``notification_incident`` attribute of the nearest incident sensor.
"""

from __future__ import annotations

import itertools
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_RADIUS_BUSHFIRE,
    CONF_RADIUS_EARTHQUAKE,
    CONF_RADIUS_FIRE,
    CONF_RADIUS_FLOOD,
    CONF_RADIUS_HEAT,
    CONF_RADIUS_OTHER,
    CONF_RADIUS_STORM,
    CONF_ZONE_NAME,
    DEFAULT_RADIUS_BUSHFIRE,
    DEFAULT_RADIUS_EARTHQUAKE,
    DEFAULT_RADIUS_FIRE,
    DEFAULT_RADIUS_FLOOD,
    DEFAULT_RADIUS_HEAT,
    DEFAULT_RADIUS_OTHER,
    DEFAULT_RADIUS_STORM,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.models import (
    Coordinate,
    CoordinatorData,
    EmergencyIncident,
    NotificationIncident,
)
from custom_components.abcemergency.notification import select_notification_incident
from custom_components.abcemergency.sensor import _get_nearest_incident_attrs

HOME_LAT = -33.8688
HOME_LON = 151.2093

_RADII = {
    CONF_RADIUS_BUSHFIRE: DEFAULT_RADIUS_BUSHFIRE,
    CONF_RADIUS_EARTHQUAKE: DEFAULT_RADIUS_EARTHQUAKE,
    CONF_RADIUS_STORM: DEFAULT_RADIUS_STORM,
    CONF_RADIUS_FLOOD: DEFAULT_RADIUS_FLOOD,
    CONF_RADIUS_FIRE: DEFAULT_RADIUS_FIRE,
    CONF_RADIUS_HEAT: DEFAULT_RADIUS_HEAT,
    CONF_RADIUS_OTHER: DEFAULT_RADIUS_OTHER,
}

LEGACY_NEAREST_KEYS = {
    "headline",
    "alert_level",
    "official_warning_tier",
    "hazard_severity",
    "warning_freshness",
    "warning_age_seconds",
    "event_type",
    "direction",
    "contains_point",
    "has_polygon",
}


def _emergency(
    emergency_id: str,
    headline: str,
    label: str,
    level: str,
    text: str,
    latitude: float,
    *,
    polygon_half_size: float | None = None,
) -> dict[str, Any]:
    """Build one emergencySearch record north of home, optionally containing home."""
    now = datetime.now(UTC).isoformat()
    record: dict[str, Any] = {
        "id": emergency_id,
        "headline": headline,
        "to": f"/emergency/warning/{emergency_id}",
        "alertLevelInfoPrepared": {"text": text, "level": level, "style": level},
        "emergencyTimestampPrepared": {
            "date": now,
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": now,
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": label},
        "cardBody": {"type": label, "size": None, "status": "Going", "source": "Test"},
        "geometry": {"type": "Point", "coordinates": [HOME_LON, latitude]},
    }
    if polygon_half_size is not None:
        # A polygon spanning home and the reported point.
        top = max(latitude, HOME_LAT) + polygon_half_size
        bottom = min(latitude, HOME_LAT) - polygon_half_size
        left = HOME_LON - polygon_half_size
        right = HOME_LON + polygon_half_size
        record["geometry"] = {
            "type": "GeometryCollection",
            "geometries": [
                {"type": "Point", "coordinates": [HOME_LON, latitude]},
                {
                    "type": "Polygon",
                    "coordinates": [
                        [[left, bottom], [right, bottom], [right, top], [left, top], [left, bottom]]
                    ],
                },
            ],
        }
    return record


def _response(*emergencies: dict[str, Any]) -> dict[str, Any]:
    # Shared location fixture: callers can poll it from more than one state.
    return {
        "emergencies": list(emergencies),
        "features": [],
        "mapBound": None,
        "incidentsNumber": len(emergencies),
        "stateCount": len(emergencies),
    }


@pytest.fixture
def zone_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Home",
            CONF_LATITUDE: HOME_LAT,
            CONF_LONGITUDE: HOME_LON,
            **_RADII,
        },
        unique_id="notify_zone_home",
        entry_id="notify_zone",
        version=3,
    )


@pytest.fixture
def person_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: "person.dad",
            CONF_PERSON_NAME: "Dad",
            **_RADII,
        },
        unique_id="notify_person_dad",
        entry_id="notify_person",
        version=3,
    )


def _zone_coordinator(hass: HomeAssistant, entry: MockConfigEntry) -> ABCEmergencyCoordinator:
    return ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        entry,
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=HOME_LAT,
        longitude=HOME_LON,
    )


async def _select(
    hass: HomeAssistant, entry: MockConfigEntry, *emergencies: dict[str, Any]
) -> CoordinatorData:
    coordinator = _zone_coordinator(hass, entry)
    coordinator._client.async_get_emergencies_by_state = AsyncMock(
        return_value=_response(*emergencies)
    )
    return await coordinator._async_update_data()


# ---------------------------------------------------------------------------
# Required: reversed co-containing tiers
# ---------------------------------------------------------------------------


async def test_reversed_co_containing_tiers_select_higher_tier(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Two warnings both contain home; the higher tier wins in either list order."""
    advice = _emergency(
        "AUREMER-A", "Advice area", "Flood", "moderate", "Advice", HOME_LAT, polygon_half_size=0.05
    )
    red = _emergency(
        "AUREMER-Z",
        "Emergency area",
        "Bushfire",
        "extreme",
        "Emergency",
        HOME_LAT + 0.02,
        polygon_half_size=0.05,
    )
    for order in ((advice, red), (red, advice)):
        data = await _select(hass, zone_entry, *order)
        record = data.notification_incident
        assert record is not None
        assert record.id == "AUREMER-Z"
        assert record.official_warning_tier == "Emergency Warning"
        assert record.contains_point is True


# ---------------------------------------------------------------------------
# Required: outside-radius containing red vs nearer Advice
# ---------------------------------------------------------------------------


async def test_outside_radius_containing_red_beats_nearer_advice(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """A red polygon containing home, centroid beyond radius, beats a nearby Advice."""
    red = _emergency(
        "AUREMER-RED",
        "Blue Mountains fire",
        "Bushfire",
        "extreme",
        "Emergency",
        HOME_LAT + 0.6,  # ~67 km, beyond the 50 km bushfire radius
        polygon_half_size=0.1,
    )
    advice = _emergency(
        "AUREMER-ADV", "Flood Advice", "Flood", "moderate", "Advice", HOME_LAT + 0.027
    )
    data = await _select(hass, zone_entry, advice, red)

    # Legacy semantics unchanged: the red is not "nearby", nearest is the Advice.
    assert data.nearby_count == 1
    assert data.nearest_incident is not None
    assert data.nearest_incident.id == "AUREMER-ADV"

    record = data.notification_incident
    assert record is not None
    assert record.id == "AUREMER-RED"
    assert record.official_warning_tier == "Emergency Warning"
    assert record.contains_point is True
    assert record.distance_km is not None
    assert record.distance_km > 50


async def test_nearby_winner_is_never_described_as_containing(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """A nearby (non-containing) winner keeps contains_point False."""
    watch = _emergency(
        "AUREMER-W", "Watch fire", "Bushfire", "severe", "Watch and Act", HOME_LAT + 0.05
    )
    advice = _emergency(
        "AUREMER-A", "Advice area", "Flood", "moderate", "Advice", HOME_LAT, polygon_half_size=0.05
    )
    data = await _select(hass, zone_entry, advice, watch)
    record = data.notification_incident
    assert record is not None
    assert record.id == "AUREMER-W"
    assert record.contains_point is False


async def test_selected_notification_incident_carries_validated_warning_url(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """The selected record exposes the same validated warning_url as the incident.

    The notification_incident is the record used for the actionable Emergency
    Warning/Watch and Act/Advice notifications (issue #140); it must carry the
    exact ABC warning link, not just the generic nearest_incident record.
    """
    red = _emergency(
        "AUREMER-RED", "Fire near home", "Bushfire", "extreme", "Emergency", HOME_LAT + 0.01
    )
    data = await _select(hass, zone_entry, red)
    record = data.notification_incident
    assert record is not None
    assert record.warning_url == "https://www.abc.net.au/emergency/warning/AUREMER-RED"


async def test_selected_notification_incident_warning_url_is_none_when_unsafe(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """An unsafe/undefined source path yields warning_url=None, never a link."""
    red = _emergency(
        "AUREMER-BAD", "Fire near home", "Bushfire", "extreme", "Emergency", HOME_LAT + 0.01
    )
    red["to"] = "/undefined"
    data = await _select(hass, zone_entry, red)
    record = data.notification_incident
    assert record is not None
    assert record.warning_url is None


async def test_far_non_containing_incident_is_not_a_candidate(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """An incident neither containing home nor within its radius is never selected."""
    far_red = _emergency(
        "AUREMER-FAR", "Far fire", "Bushfire", "extreme", "Emergency", HOME_LAT + 2
    )
    data = await _select(hass, zone_entry, far_red)
    assert data.nearest_incident is not None
    assert data.notification_incident is None


# ---------------------------------------------------------------------------
# Required: duplicate or blank headlines
# ---------------------------------------------------------------------------


async def test_duplicate_and_blank_headlines_use_id_for_identity(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Same/blank headlines do not confuse selection; identity is the incident id."""
    watch = _emergency("AUREMER-W", "", "Flood", "severe", "Watch and Act", HOME_LAT + 0.03)
    advice = _emergency("AUREMER-A", "", "Flood", "moderate", "Advice", HOME_LAT + 0.01)
    data = await _select(hass, zone_entry, advice, watch)
    record = data.notification_incident
    assert record is not None
    assert record.id == "AUREMER-W"
    assert record.headline == ""
    assert record.official_warning_tier == "Watch and Act"

    same_a = _emergency("AUREMER-2", "Same", "Flood", "moderate", "Advice", HOME_LAT + 0.01)
    same_b = _emergency("AUREMER-1", "Same", "Flood", "moderate", "Advice", HOME_LAT + 0.01)
    data = await _select(hass, zone_entry, same_a, same_b)
    assert data.notification_incident is not None
    assert data.notification_incident.id == "AUREMER-1"
    assert data.notification_incident.official_warning_tier == "Advice"


# ---------------------------------------------------------------------------
# Required: equal distances and shuffled input order
# ---------------------------------------------------------------------------


async def test_equal_distances_any_order_select_lowest_id(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Ties on tier, containment and distance resolve by stable incident id."""
    items = [
        _emergency(
            f"AUREMER-{suffix}", f"Advice {suffix}", "Flood", "moderate", "Advice", HOME_LAT + 0.02
        )
        for suffix in ("C", "A", "B")
    ]
    selected = set()
    for order in itertools.permutations(items):
        data = await _select(hass, zone_entry, *order)
        assert data.notification_incident is not None
        selected.add(data.notification_incident.id)
    assert selected == {"AUREMER-A"}


async def test_containment_then_distance_break_tier_ties(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Same tier: containing beats nearer non-containing; then nearer beats farther."""
    near = _emergency("AUREMER-NEAR", "Near", "Flood", "moderate", "Advice", HOME_LAT + 0.01)
    far = _emergency("AUREMER-FAR", "Far", "Flood", "moderate", "Advice", HOME_LAT + 0.1)
    containing = _emergency(
        "AUREMER-IN", "In", "Flood", "moderate", "Advice", HOME_LAT + 0.2, polygon_half_size=0.05
    )
    data = await _select(hass, zone_entry, near, far, containing)
    assert data.notification_incident is not None
    assert data.notification_incident.id == "AUREMER-IN"

    data = await _select(hass, zone_entry, far, near)
    assert data.notification_incident is not None
    assert data.notification_incident.id == "AUREMER-NEAR"


# ---------------------------------------------------------------------------
# Required: untiered extreme
# ---------------------------------------------------------------------------


async def test_untiered_extreme_claims_no_tier_and_preserves_hazard(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """An untiered extreme is selected as a hazard with no official tier."""
    hazard = _emergency("AUREMER-HZ", "Storm hazard", "Storm", "extreme", "", HOME_LAT + 0.01)
    data = await _select(hass, zone_entry, hazard)
    record = data.notification_incident
    assert record is not None
    assert record.id == "AUREMER-HZ"
    assert record.official_warning_tier is None
    assert record.hazard_severity == "extreme"
    assert record.event_type == "Storm"
    # Legacy aggregate does not claim a red tier.
    assert data.highest_alert_level == ""


async def test_official_tier_outranks_closer_untiered_extreme(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Explicit official tier ranks first, even over an untiered extreme hazard."""
    hazard = _emergency("AUREMER-HZ", "Storm hazard", "Storm", "extreme", "", HOME_LAT + 0.01)
    advice = _emergency("AUREMER-ADV", "Advice", "Flood", "moderate", "Advice", HOME_LAT + 0.05)
    data = await _select(hass, zone_entry, hazard, advice)
    assert data.notification_incident is not None
    assert data.notification_incident.id == "AUREMER-ADV"


async def test_untiered_extreme_keeps_emergency_warning_off(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """End to end: emergency_warning stays OFF; record carries no tier."""
    from unittest.mock import patch

    hazard = _emergency("AUREMER-HZ", "Storm hazard", "Storm", "extreme", "", HOME_LAT + 0.01)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        client_class.return_value.async_get_emergencies_by_state = AsyncMock(
            return_value=_response(hazard)
        )
        zone_entry.add_to_hass(hass)
        await hass.config_entries.async_setup(zone_entry.entry_id)
        await hass.async_block_till_done()

    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    red = registry.async_get_entity_id("binary_sensor", DOMAIN, "notify_zone_emergency_warning")
    nearest = registry.async_get_entity_id("sensor", DOMAIN, "notify_zone_nearest_incident")
    assert red is not None
    assert nearest is not None
    red_state = hass.states.get(red)
    nearest_state = hass.states.get(nearest)
    assert red_state is not None
    assert red_state.state == "off"
    assert nearest_state is not None
    record = nearest_state.attributes["notification_incident"]
    assert record["id"] == "AUREMER-HZ"
    assert record["official_warning_tier"] is None
    assert record["hazard_severity"] == "extreme"


# ---------------------------------------------------------------------------
# Required: unavailable location
# ---------------------------------------------------------------------------


async def test_unavailable_person_location_never_keeps_stale_winner(
    hass: HomeAssistant, person_entry: MockConfigEntry
) -> None:
    """Person mode: losing location clears the record instead of keeping the old winner."""
    red = _emergency("AUREMER-RED", "Red", "Bushfire", "extreme", "Emergency", HOME_LAT + 0.02)
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        person_entry,
        instance_type=INSTANCE_TYPE_PERSON,
        person_entity_id="person.dad",
    )
    coordinator._client.async_get_emergencies_by_state = AsyncMock(return_value=_response(red))
    first = await coordinator._async_update_data()
    assert first.notification_incident is not None
    assert first.notification_incident.id == "AUREMER-RED"
    coordinator.data = first

    hass.states.async_set("person.dad", "not_home", {})
    stale = await coordinator._async_update_data()
    assert stale.location_available is False
    assert stale.notification_incident is None

    coordinator.data = None  # type: ignore[assignment]
    cold = await coordinator._async_update_data()
    assert cold.notification_incident is None


async def test_person_outside_tracked_area_has_no_record(
    hass: HomeAssistant, person_entry: MockConfigEntry
) -> None:
    """Outside Australia there is no selectable incident."""
    hass.states.async_set("person.dad", "away", {"latitude": 51.5, "longitude": -0.12})
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        person_entry,
        instance_type=INSTANCE_TYPE_PERSON,
        person_entity_id="person.dad",
    )
    data = await coordinator._async_update_data()
    assert data.notification_incident is None


async def test_person_instance_selects_record(
    hass: HomeAssistant, person_entry: MockConfigEntry
) -> None:
    """Person instances get the same selection as zones."""
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    watch = _emergency("AUREMER-W", "Watch", "Flood", "severe", "Watch and Act", HOME_LAT + 0.05)
    advice = _emergency("AUREMER-A", "Advice", "Flood", "moderate", "Advice", HOME_LAT + 0.01)
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        person_entry,
        instance_type=INSTANCE_TYPE_PERSON,
        person_entity_id="person.dad",
    )
    coordinator._client.async_get_emergencies_by_state = AsyncMock(
        return_value=_response(advice, watch)
    )
    data = await coordinator._async_update_data()
    assert data.notification_incident is not None
    assert data.notification_incident.id == "AUREMER-W"


# ---------------------------------------------------------------------------
# Required: escalation while already active
# ---------------------------------------------------------------------------


async def test_escalation_while_active_updates_record(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """A new higher tier on a later update replaces the earlier winner."""
    advice = _emergency("AUREMER-A", "Advice", "Flood", "moderate", "Advice", HOME_LAT + 0.01)
    watch = _emergency("AUREMER-W", "Watch", "Bushfire", "severe", "Watch and Act", HOME_LAT + 0.1)
    coordinator = _zone_coordinator(hass, zone_entry)
    coordinator._client.async_get_emergencies_by_state = AsyncMock(return_value=_response(advice))
    first = await coordinator._async_update_data()
    assert first.notification_incident is not None
    assert first.notification_incident.official_warning_tier == "Advice"
    coordinator.data = first

    coordinator._client.async_get_emergencies_by_state = AsyncMock(
        return_value=_response(advice, watch)
    )
    second = await coordinator._async_update_data()
    assert second.notification_incident is not None
    assert second.notification_incident.id == "AUREMER-W"
    assert second.notification_incident.official_warning_tier == "Watch and Act"


# ---------------------------------------------------------------------------
# Required: legacy attributes unchanged
# ---------------------------------------------------------------------------


def test_nearest_sensor_legacy_attributes_unchanged_and_record_additive(
    mock_coordinator_data: CoordinatorData,
) -> None:
    """Legacy keys and values stay; notification_incident is the only addition."""
    record = NotificationIncident(
        id="AUREMER-X",
        headline="Selected",
        official_warning_tier="Watch and Act",
        contains_point=False,
        distance_km=12.345,
        event_type="Flood",
        hazard_severity="severe",
        warning_url="https://www.abc.net.au/emergency/warning/AUREMER-X",
    )
    before = _get_nearest_incident_attrs(mock_coordinator_data)
    assert set(before) == LEGACY_NEAREST_KEYS | {"notification_incident"}
    assert before["notification_incident"] is None

    mock_coordinator_data.notification_incident = record
    after = _get_nearest_incident_attrs(mock_coordinator_data)
    assert {k: v for k, v in after.items() if k != "notification_incident"} == {
        k: v for k, v in before.items() if k != "notification_incident"
    }
    assert after["headline"] == mock_coordinator_data.nearest_incident.headline  # type: ignore[union-attr]
    assert after["notification_incident"] == {
        "id": "AUREMER-X",
        "headline": "Selected",
        "official_warning_tier": "Watch and Act",
        "contains_point": False,
        "distance_km": 12.3,
        "event_type": "Flood",
        "hazard_severity": "severe",
        "warning_url": "https://www.abc.net.au/emergency/warning/AUREMER-X",
        "notice_id": None,
        "notice_effective": None,
        "notice_sent": None,
    }


def test_record_distance_is_nullable() -> None:
    """A record with unknown distance publishes distance_km as None."""
    data = CoordinatorData(
        nearest_incident=None,
        notification_incident=NotificationIncident(
            id="AUREMER-X",
            headline="",
            official_warning_tier=None,
            contains_point=True,
            distance_km=None,
            event_type="Flood",
            hazard_severity="extreme",
            warning_url=None,
        ),
    )
    from custom_components.abcemergency.sensor import _notification_incident_attr

    assert _notification_incident_attr(data) == {
        "id": "AUREMER-X",
        "headline": "",
        "official_warning_tier": None,
        "contains_point": True,
        "distance_km": None,
        "event_type": "Flood",
        "hazard_severity": "extreme",
        "warning_url": None,
        "notice_id": None,
        "notice_effective": None,
        "notice_sent": None,
    }
    assert _notification_incident_attr(CoordinatorData()) is None


async def test_state_mode_has_no_record(hass: HomeAssistant) -> None:
    """State instances never select a notification incident."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_INSTANCE_TYPE: "state", "state": "nsw"})
    coordinator = ABCEmergencyCoordinator(
        hass, MagicMock(), entry, instance_type="state", state="nsw"
    )
    red = _emergency("AUREMER-RED", "Red", "Bushfire", "extreme", "Emergency", HOME_LAT)
    coordinator._client.async_get_emergencies_by_state = AsyncMock(return_value=_response(red))
    data = await coordinator._async_update_data()
    assert data.notification_incident is None


# ---------------------------------------------------------------------------
# Duplicate incident ids must not let input order decide the winner
# ---------------------------------------------------------------------------


def _direct_incident(
    tier: str | None,
    *,
    contains_point: bool,
    headline: str = "Duplicate",
    incident_id: str = "AUREMER-DUP",
) -> EmergencyIncident:
    """Build one processed incident for direct selector tests."""
    return EmergencyIncident(
        id=incident_id,
        headline=headline,
        alert_level="",
        alert_text=tier or "",
        event_type="Bushfire",
        event_icon="fire",
        status=None,
        size=None,
        source="Test",
        location=Coordinate(latitude=HOME_LAT, longitude=HOME_LON),
        updated=datetime.now(UTC),
        official_warning_tier=tier,
        distance_km=0.0 if contains_point else 5.0,
        contains_point=contains_point,
    )


@pytest.mark.parametrize("contains_point", [True, False])
def test_duplicate_id_selects_highest_tier_in_any_order(contains_point: bool) -> None:
    """Same-id candidates rank over all inputs; a lower tier never wins by order."""
    advice = _direct_incident("Advice", contains_point=contains_point)
    emergency = _direct_incident("Emergency Warning", contains_point=contains_point)
    for order in ([advice, emergency], [emergency, advice]):
        if contains_point:
            record = select_notification_incident(list(order), [])
        else:
            record = select_notification_incident([], list(order))
        assert record is not None
        assert record.official_warning_tier == "Emergency Warning"
        assert record.contains_point is contains_point


def test_duplicate_id_full_ties_are_order_independent() -> None:
    """Same id, tier, containment and distance still resolve without input order."""
    first = _direct_incident("Advice", contains_point=False, headline="A")
    second = _direct_incident("Advice", contains_point=False, headline="B")
    headlines = {
        record.headline
        for order in ([first, second], [second, first])
        if (record := select_notification_incident([], list(order))) is not None
    }
    assert headlines == {"A"}
