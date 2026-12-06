"""Tests for incident details joined from feature metadata (issue #141)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.geo_location import ABCEmergencyGeolocationEvent
from custom_components.abcemergency.models import Coordinate, EmergencyIncident

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def _emergency(emergency_id: str, headline: str) -> dict[str, object]:
    """Build a minimal emergency record."""
    return {
        "id": emergency_id,
        "headline": headline,
        "to": f"/emergency/warning/{emergency_id}",
        "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {
            "date": "2025-12-06T04:00:00+00:00",
            "formattedTime": "3:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": "2025-12-06T04:00:00+00:00",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bushfire", "size": "10 ha", "status": "Going", "source": "NSW RFS"},
        "geometry": {
            "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            "type": "GeometryCollection",
            "geometries": [{"type": "Point", "coordinates": [151.2, -33.87]}],
        },
    }


def _feature(feature_id: str, properties: dict[str, object]) -> dict[str, object]:
    """Build a minimal feature record with the given properties."""
    return {
        "type": "Feature",
        "id": feature_id,
        "geometry": {"type": "Point", "coordinates": [151.2, -33.87]},
        "properties": {"id": feature_id, "state": "nsw", "headline": "x", **properties},
    }


def _entry() -> MockConfigEntry:
    """Build a state-mode config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
    )


async def _update(
    hass: HomeAssistant,
    emergencies: list[dict[str, object]],
    features: list[dict[str, object]],
) -> dict[str, EmergencyIncident]:
    """Run one coordinator update and index incidents by ID."""
    client = MagicMock()
    client.async_get_emergencies_by_state = AsyncMock(
        return_value={"emergencies": emergencies, "features": features}
    )
    coordinator = ABCEmergencyCoordinator(
        hass,
        client,
        _entry(),
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )
    data = await coordinator._async_update_data()
    return {incident.id: incident for incident in data.incidents}


class TestIncidentDetailsJoin:
    """Feature metadata is joined to incidents by ID."""

    async def test_joins_details_from_matching_feature(self, hass: HomeAssistant) -> None:
        """A matching feature supplies affected area, summary and agency link."""
        incidents = await _update(
            hass,
            [_emergency("AUREMER-a", "Fire A")],
            [
                _feature(
                    "AUREMER-a",
                    {
                        "areaDesc": "Blue Mountains and Lithgow",
                        "textSummary": "Fire is burning near the highway.",
                        "orgName": "NSW Rural Fire Service",
                        "orgWeb": "https://www.rfs.nsw.gov.au/",
                    },
                )
            ],
        )

        incident = incidents["AUREMER-a"]
        assert incident.affected_area == "Blue Mountains and Lithgow"
        assert incident.summary == "Fire is burning near the highway."
        assert incident.org_name == "NSW Rural Fire Service"
        assert incident.org_web == "https://www.rfs.nsw.gov.au/"

    async def test_reordered_features_join_by_id(self, hass: HomeAssistant) -> None:
        """Two warnings keep their own details when feature order differs."""
        incidents = await _update(
            hass,
            [_emergency("AUREMER-a", "Fire A"), _emergency("AUREMER-b", "Flood B")],
            [
                _feature("AUREMER-b", {"areaDesc": "Area B", "textSummary": "Summary B"}),
                _feature("AUREMER-a", {"areaDesc": "Area A", "textSummary": "Summary A"}),
            ],
        )

        assert incidents["AUREMER-a"].affected_area == "Area A"
        assert incidents["AUREMER-a"].summary == "Summary A"
        assert incidents["AUREMER-b"].affected_area == "Area B"
        assert incidents["AUREMER-b"].summary == "Summary B"

    async def test_missing_fields_are_none(self, hass: HomeAssistant) -> None:
        """Absent metadata leaves details as None, never as empty strings."""
        incidents = await _update(
            hass,
            [_emergency("AUREMER-a", "Fire A")],
            [_feature("AUREMER-a", {"areaDesc": "   ", "textSummary": ""})],
        )

        incident = incidents["AUREMER-a"]
        assert incident.affected_area is None
        assert incident.summary is None
        assert incident.org_name is None
        assert incident.org_web is None

    async def test_feature_without_id_is_ignored(self, hass: HomeAssistant) -> None:
        """A feature with no ID cannot be joined to any incident."""
        incidents = await _update(
            hass,
            [_emergency("AUREMER-a", "Fire A")],
            [{"type": "Feature", "properties": {"areaDesc": "Orphan area"}}],
        )

        assert incidents["AUREMER-a"].affected_area is None

    async def test_summary_strips_html_and_collapses_whitespace(self, hass: HomeAssistant) -> None:
        """Summaries are plain text: no tags, no runs of whitespace."""
        incidents = await _update(
            hass,
            [_emergency("AUREMER-a", "Fire A")],
            [
                _feature(
                    "AUREMER-a",
                    {"textSummary": "<p>Fire  <b>near</b>\n\nthe   town.</p>"},
                )
            ],
        )

        assert incidents["AUREMER-a"].summary == "Fire near the town."

    async def test_org_web_rejects_non_http_links(self, hass: HomeAssistant) -> None:
        """Only http and https agency links are kept."""
        incidents = await _update(
            hass,
            [_emergency("AUREMER-a", "Fire A")],
            [_feature("AUREMER-a", {"orgWeb": "javascript:alert(1)"})],
        )

        assert incidents["AUREMER-a"].org_web is None


class TestIncidentDetailsAttributes:
    """Details appear on the geo_location entity only when present."""

    def test_attributes_include_present_details(self) -> None:
        """Present details are exposed as entity attributes."""
        incident = _incident(
            affected_area="Blue Mountains",
            summary="Fire near town.",
            org_name="NSW RFS",
            org_web="https://www.rfs.nsw.gov.au/",
        )
        attrs = ABCEmergencyGeolocationEvent(MagicMock(), incident).extra_state_attributes

        assert attrs["affected_area"] == "Blue Mountains"
        assert attrs["summary"] == "Fire near town."
        assert attrs["source_name"] == "NSW RFS"
        assert attrs["source_url"] == "https://www.rfs.nsw.gov.au/"

    def test_attributes_hide_missing_details(self) -> None:
        """Missing details are not exposed as attributes."""
        attrs = ABCEmergencyGeolocationEvent(MagicMock(), _incident()).extra_state_attributes

        assert "affected_area" not in attrs
        assert "summary" not in attrs
        assert "source_name" not in attrs
        assert "source_url" not in attrs


def _incident(**overrides: object) -> EmergencyIncident:
    """Build an incident with optional detail overrides."""
    base: dict[str, object] = {
        "id": "AUREMER-x",
        "headline": "Fire",
        "alert_level": "moderate",
        "alert_text": "Advice",
        "event_type": "Bushfire",
        "event_icon": "fire",
        "status": None,
        "size": None,
        "source": "NSW RFS",
        "location": Coordinate(latitude=-33.87, longitude=151.2),
        "updated": datetime(2025, 12, 6, 4, 0, tzinfo=UTC),
    }
    base.update(overrides)
    return EmergencyIncident(**base)  # type: ignore[arg-type]
