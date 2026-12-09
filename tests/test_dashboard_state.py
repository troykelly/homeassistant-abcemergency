"""Tests for the inside / nearby / none / unknown warning dashboard state (issue #148)."""

from __future__ import annotations

from datetime import UTC, datetime

from custom_components.abcemergency.const import (
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
    AlertLevel,
)
from custom_components.abcemergency.dashboard_state import (
    DASHBOARD_STATE_INSIDE,
    DASHBOARD_STATE_NEARBY,
    DASHBOARD_STATE_NONE,
    DASHBOARD_STATE_UNKNOWN,
    dashboard_state_attributes,
    dashboard_state_value,
)
from custom_components.abcemergency.models import Coordinate, CoordinatorData, EmergencyIncident


def _incident(
    incident_id: str,
    tier: str | None,
    *,
    distance_km: float | None = 5.0,
) -> EmergencyIncident:
    """Build a minimal incident with the given official tier."""
    return EmergencyIncident(
        id=incident_id,
        headline=f"Headline {incident_id}",
        alert_level=AlertLevel.EMERGENCY if tier == "Emergency Warning" else "",
        alert_text=tier or "",
        event_type="Bushfire",
        event_icon="fire",
        status=None,
        size=None,
        source="NSW RFS",
        location=Coordinate(latitude=-33.8, longitude=151.2),
        updated=datetime(2026, 12, 6, tzinfo=UTC),
        official_warning_tier=tier,
        distance_km=distance_km,
    )


def _zone(
    *,
    location_available: bool = True,
    containing: list[EmergencyIncident] | None = None,
    nearby: list[EmergencyIncident] | None = None,
) -> CoordinatorData:
    """Build zone-mode coordinator data."""
    containing_list = containing or []
    nearby_list = nearby if nearby is not None else containing_list
    return CoordinatorData(
        incidents=nearby_list,
        total_count=len(nearby_list),
        nearby_count=len(nearby_list) if location_available else None,
        instance_type=INSTANCE_TYPE_ZONE,
        location_available=location_available,
        containing_incidents=containing_list,
        inside_polygon=bool(containing_list),
        highest_containing_official_warning_tier=_highest(containing_list),
        highest_official_warning_tier=_highest(nearby_list),
    )


def _highest(incidents: list[EmergencyIncident]) -> str:
    """Return the highest explicit tier label among incidents, or empty string."""
    order = ["Emergency Warning", "Watch and Act", "Advice"]
    tiers = [i.official_warning_tier for i in incidents if i.official_warning_tier]
    for tier in order:
        if tier in tiers:
            return tier
    return ""


class TestDashboardStateValue:
    """The single status value separates inside, nearby, none and unknown."""

    def test_inside_red_warning_is_inside(self) -> None:
        """A point inside an Emergency Warning polygon is inside, not nearby."""
        data = _zone(containing=[_incident("A", "Emergency Warning", distance_km=0.0)])
        assert dashboard_state_value(data) == DASHBOARD_STATE_INSIDE

    def test_nearby_only_is_nearby(self) -> None:
        """Incidents within the radius but outside every polygon are nearby."""
        data = _zone(nearby=[_incident("B", "Watch and Act", distance_km=12.0)])
        assert dashboard_state_value(data) == DASHBOARD_STATE_NEARBY

    def test_no_qualifying_alerts_is_none(self) -> None:
        """Location known and no incidents gives none, not unknown."""
        data = _zone()
        assert dashboard_state_value(data) == DASHBOARD_STATE_NONE

    def test_unavailable_location_is_unknown_not_none(self) -> None:
        """Missing GPS or feed must never read as a clear result."""
        data = _zone(location_available=False)
        assert dashboard_state_value(data) == DASHBOARD_STATE_UNKNOWN

    def test_person_unavailable_location_is_unknown(self) -> None:
        """Person mode without a location is unknown."""
        data = CoordinatorData(
            instance_type=INSTANCE_TYPE_PERSON,
            location_available=False,
        )
        assert dashboard_state_value(data) == DASHBOARD_STATE_UNKNOWN

    def test_missing_nearby_count_is_unknown(self) -> None:
        """An unset nearby count is unknown, not none."""
        data = CoordinatorData(instance_type=INSTANCE_TYPE_ZONE, location_available=True)
        assert data.nearby_count is None
        assert dashboard_state_value(data) == DASHBOARD_STATE_UNKNOWN

    def test_state_mode_is_unknown(self) -> None:
        """State instances have no monitored point, so the status is unknown."""
        data = CoordinatorData(instance_type=INSTANCE_TYPE_STATE, total_count=3)
        assert dashboard_state_value(data) == DASHBOARD_STATE_UNKNOWN

    def test_inside_takes_precedence_over_nearby(self) -> None:
        """A containing incident is inside even when other incidents are nearby."""
        containing = [_incident("A", "Advice", distance_km=0.0)]
        nearby = [*containing, _incident("B", "Emergency Warning", distance_km=3.0)]
        data = _zone(containing=containing, nearby=nearby)
        assert dashboard_state_value(data) == DASHBOARD_STATE_INSIDE

    def test_person_inside_with_valid_gps_is_inside(self) -> None:
        """A person instance with valid GPS inside a polygon is inside, not unknown."""
        containing = [_incident("A", "Emergency Warning", distance_km=0.0)]
        data = CoordinatorData(
            incidents=containing,
            total_count=1,
            nearby_count=1,
            instance_type=INSTANCE_TYPE_PERSON,
            location_available=True,
            containing_incidents=containing,
            inside_polygon=True,
            highest_containing_official_warning_tier="Emergency Warning",
            highest_official_warning_tier="Emergency Warning",
        )
        assert dashboard_state_value(data) == DASHBOARD_STATE_INSIDE

    def test_person_nearby_with_valid_gps_is_nearby(self) -> None:
        """A person instance with valid GPS near but not inside a polygon is nearby."""
        nearby = [_incident("B", "Watch and Act", distance_km=8.0)]
        data = CoordinatorData(
            incidents=nearby,
            total_count=1,
            nearby_count=1,
            instance_type=INSTANCE_TYPE_PERSON,
            location_available=True,
            containing_incidents=[],
            inside_polygon=False,
            highest_containing_official_warning_tier="",
            highest_official_warning_tier="Watch and Act",
        )
        assert dashboard_state_value(data) == DASHBOARD_STATE_NEARBY

    def test_person_no_qualifying_alerts_with_valid_gps_is_none(self) -> None:
        """A person instance with valid GPS and no alerts is none, not unknown."""
        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            instance_type=INSTANCE_TYPE_PERSON,
            location_available=True,
            containing_incidents=[],
            inside_polygon=False,
        )
        assert dashboard_state_value(data) == DASHBOARD_STATE_NONE


class TestDashboardStateAttributes:
    """Attributes carry the highest applicable tier for each side."""

    def test_inside_attributes_report_inside_tier_and_count(self) -> None:
        """Inside attributes name the highest containing tier and count."""
        containing = [
            _incident("A", "Advice", distance_km=0.0),
            _incident("B", "Emergency Warning", distance_km=0.0),
        ]
        attrs = dashboard_state_attributes(_zone(containing=containing))
        assert attrs["inside_official_warning_tier"] == "Emergency Warning"
        assert attrs["inside_count"] == 2
        assert attrs["location_available"] is True

    def test_nearby_attributes_report_nearby_tier_and_count(self) -> None:
        """Nearby attributes report the highest tier within the radius."""
        nearby = [_incident("C", "Watch and Act", distance_km=9.5)]
        attrs = dashboard_state_attributes(_zone(nearby=nearby))
        assert attrs["nearby_official_warning_tier"] == "Watch and Act"
        assert attrs["nearby_count"] == 1
        assert attrs["inside_official_warning_tier"] is None
        assert attrs["inside_count"] == 0

    def test_unknown_attributes_report_location_unavailable(self) -> None:
        """Unknown status carries an explicit location_available false flag."""
        attrs = dashboard_state_attributes(_zone(location_available=False))
        assert attrs["location_available"] is False
        assert attrs["nearby_count"] is None

    def test_none_attributes_have_no_tiers(self) -> None:
        """No alerts gives zero counts and no tiers."""
        attrs = dashboard_state_attributes(_zone())
        assert attrs["inside_count"] == 0
        assert attrs["nearby_count"] == 0
        assert attrs["inside_official_warning_tier"] is None
        assert attrs["nearby_official_warning_tier"] is None


class TestDashboardStateSensor:
    """The dashboard state is exposed as a location sensor."""

    def test_warning_state_sensor_description_exists(self) -> None:
        """A warning_state location sensor is declared with the dashboard value."""
        from custom_components.abcemergency.sensor import LOCATION_SENSOR_DESCRIPTIONS

        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "warning_state")
        assert desc.translation_key == "warning_state"
        assert desc.value_fn(_zone(location_available=False)) == DASHBOARD_STATE_UNKNOWN
        assert desc.value_fn(_zone(nearby=[_incident("C", "Advice")])) == DASHBOARD_STATE_NEARBY


class TestIncompleteFeedWarningState:
    """An incomplete feed reports unknown unless containment is confirmed (issue #226)."""

    def _incomplete(self, **kwargs: object) -> CoordinatorData:
        data = _zone(**kwargs)  # type: ignore[arg-type]
        data.feed_incomplete = True
        return data

    def test_incomplete_feed_without_containment_is_unknown(self) -> None:
        """A dropped incident must not turn a feed into a clear none result."""
        assert dashboard_state_value(self._incomplete(nearby=[])) == DASHBOARD_STATE_UNKNOWN

    def test_person_outside_coverage_has_unknown_feed_completeness(self) -> None:
        """A person outside supported states must not publish a complete clear."""
        data = CoordinatorData(
            instance_type=INSTANCE_TYPE_PERSON,
            location_available=True,
            nearby_count=0,
            feed_incomplete=True,
        )
        assert dashboard_state_value(data) == DASHBOARD_STATE_UNKNOWN
        assert dashboard_state_attributes(data)["feed_complete"] is False

    def test_incomplete_feed_with_nearby_is_unknown(self) -> None:
        """Partial nearby counts do not prove nearby incidents are complete."""
        data = self._incomplete(nearby=[_incident("a", "Advice")])
        assert dashboard_state_value(data) == DASHBOARD_STATE_UNKNOWN

    def test_incomplete_feed_with_confirmed_containment_is_inside(self) -> None:
        """A confirmed containing incident is still inside on an incomplete feed."""
        data = self._incomplete(containing=[_incident("c", "Watch and Act")])
        assert dashboard_state_value(data) == DASHBOARD_STATE_INSIDE

    def test_incomplete_feed_attributes_keep_location_available(self) -> None:
        """Unknown from an incomplete feed reports the location as available."""
        attrs = dashboard_state_attributes(self._incomplete(nearby=[]))
        assert attrs["location_available"] is True
        assert attrs["feed_complete"] is False

    def test_complete_feed_attributes_report_feed_complete(self) -> None:
        """A complete feed publishes feed_complete true."""
        attrs = dashboard_state_attributes(_zone(nearby=[]))
        assert attrs["feed_complete"] is True

    def test_complete_feed_keeps_none_result(self) -> None:
        """A complete feed with no incidents still reports none."""
        assert dashboard_state_value(_zone(nearby=[])) == DASHBOARD_STATE_NONE
