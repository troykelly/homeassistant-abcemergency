"""Tests for issue #147: affected ABC local radio station on incidents."""

from __future__ import annotations

from custom_components.abcemergency.const import AffectedAbcRegion
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.models import EmergencyIncident


def _emergency(emergency_id: str) -> dict:
    """Build a minimal emergency record accepted by _create_incident."""
    return {
        "id": emergency_id,
        "headline": "Test incident",
        "to": f"/emergency/warning/{emergency_id}",
        "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {"updatedTime": "2025-12-06T05:53:02+00:00"},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"source": "NSW Rural Fire Service"},
        "geometry": {"type": "Point", "coordinates": [151.0, -33.87]},
    }


def _region() -> AffectedAbcRegion:
    """Return a sample ABC local radio region."""
    return {
        "region": "sydney",
        "regionName": "Sydney",
        "serviceName": "local_sydney",
        "serviceNameRadio": "local_sydney",
        "brandName": "ABC Radio Sydney",
    }


def test_create_incident_carries_affected_abc_region() -> None:
    """An incident built with a feature region exposes the station brand name."""
    incident: EmergencyIncident | None = ABCEmergencyCoordinator._create_incident(
        ABCEmergencyCoordinator.__new__(ABCEmergencyCoordinator),
        _emergency("AUREMER-1"),
        latitude=None,
        longitude=None,
        feature_affected_abc_region=_region(),
    )
    assert incident is not None
    assert incident.affected_abc_region is not None
    assert incident.affected_abc_region["brandName"] == "ABC Radio Sydney"


def test_create_incident_without_region_is_none() -> None:
    """Missing regional metadata leaves the station unset without failing."""
    incident = ABCEmergencyCoordinator._create_incident(
        ABCEmergencyCoordinator.__new__(ABCEmergencyCoordinator),
        _emergency("AUREMER-2"),
        latitude=None,
        longitude=None,
    )
    assert incident is not None
    assert incident.affected_abc_region is None
