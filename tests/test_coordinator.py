"""Tests for ABC Emergency coordinator."""

from __future__ import annotations

import asyncio
import json
import threading
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import Event
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import coordinator as coordinator_module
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
    CONF_STATE,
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
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
    AlertLevel,
    ContainmentState,
    Emergency,
    Feature,
    GeometryCollectionGeometry,
    MultiPolygonGeometry,
    PointGeometry,
    PolygonGeometry,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator, _SourceObservation
from custom_components.abcemergency.exceptions import (
    ABCEmergencyAPIError,
    ABCEmergencyConnectionError,
)
from custom_components.abcemergency.helpers_geo import _build_prepared_polygons, point_in_incident
from custom_components.abcemergency.models import Coordinate, CoordinatorData, EmergencyIncident
from custom_components.abcemergency.warning_levels import warning_status_label

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def test_projection_only_formats_observations_to_break_rank_ties() -> None:
    """Avoid formatting full incident boundaries when higher rank fields decide."""
    first = EmergencyIncident(
        id="shared",
        headline="A warning",
        alert_level="minor",
        alert_text="",
        event_type="Bushfire",
        event_icon="fire",
        status=None,
        size=None,
        source="Test",
        location=Coordinate(latitude=-33.0, longitude=151.0),
        updated=datetime(2025, 1, 1, tzinfo=UTC),
    )
    lower = replace(first, headline="B warning")
    tied = replace(first, alert_text="Information")
    format_incident = EmergencyIncident.__repr__

    with patch.object(
        EmergencyIncident, "__repr__", autospec=True, side_effect=format_incident
    ) as fmt:
        assert coordinator_module._project_incidents([lower, first])[0] is first
        fmt.assert_not_called()

        winner = min((first, tied), key=format_incident)
        assert coordinator_module._project_incidents([first, tied])[0] is winner
        assert coordinator_module._project_incidents([tied, first])[0] is winner
        assert fmt.call_count == 4


@pytest.fixture
def mock_client() -> MagicMock:
    """Create a mock API client."""
    return MagicMock()


@pytest.fixture
def mock_config_entry_state() -> MockConfigEntry:
    """Create a mock config entry for state mode."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
            CONF_STATE: "nsw",
        },
        unique_id="abc_emergency_state_nsw",
    )


@pytest.fixture
def mock_config_entry_zone() -> MockConfigEntry:
    """Create a mock config entry for zone mode."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Home",
            CONF_LATITUDE: -33.8688,
            CONF_LONGITUDE: 151.2093,
            CONF_RADIUS_BUSHFIRE: DEFAULT_RADIUS_BUSHFIRE,
            CONF_RADIUS_EARTHQUAKE: DEFAULT_RADIUS_EARTHQUAKE,
            CONF_RADIUS_STORM: DEFAULT_RADIUS_STORM,
            CONF_RADIUS_FLOOD: DEFAULT_RADIUS_FLOOD,
            CONF_RADIUS_FIRE: DEFAULT_RADIUS_FIRE,
            CONF_RADIUS_HEAT: DEFAULT_RADIUS_HEAT,
            CONF_RADIUS_OTHER: DEFAULT_RADIUS_OTHER,
        },
        unique_id="abc_emergency_zone_home",
    )


@pytest.fixture
def mock_config_entry_person() -> MockConfigEntry:
    """Create a mock config entry for person mode."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: "person.john",
            CONF_PERSON_NAME: "John",
            CONF_RADIUS_BUSHFIRE: DEFAULT_RADIUS_BUSHFIRE,
            CONF_RADIUS_EARTHQUAKE: DEFAULT_RADIUS_EARTHQUAKE,
            CONF_RADIUS_STORM: DEFAULT_RADIUS_STORM,
            CONF_RADIUS_FLOOD: DEFAULT_RADIUS_FLOOD,
            CONF_RADIUS_FIRE: DEFAULT_RADIUS_FIRE,
            CONF_RADIUS_HEAT: DEFAULT_RADIUS_HEAT,
            CONF_RADIUS_OTHER: DEFAULT_RADIUS_OTHER,
        },
        unique_id="abc_emergency_person_john",
    )


def _make_feature(emergency_id: str, state: str) -> dict:
    """Create a minimal feature object for testing state filtering."""
    return {
        "type": "Feature",
        "id": emergency_id,
        "geometry": {"type": "Point", "coordinates": [151.0, -33.87]},
        "properties": {
            "id": emergency_id,
            "state": state,
            "headline": "Test",
        },
    }


@pytest.fixture
def sample_api_response() -> dict:
    """Provide a sample API response with multiple incidents."""
    return {
        "emergencies": [
            {
                "id": "AUREMER-emergency1",
                "headline": "Critical Fire",
                "to": "/emergency/warning/AUREMER-emergency1",
                "alertLevelInfoPrepared": {
                    "text": "Emergency",
                    "level": "extreme",
                    "style": "extreme",
                },
                "emergencyTimestampPrepared": {
                    "date": "2025-12-06T05:34:00+00:00",
                    "formattedTime": "4:34:00 pm AEDT",
                    "prefix": "Effective from",
                    "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                },
                "eventLabelPrepared": {
                    "icon": "fire",
                    "labelText": "Bushfire",
                },
                "cardBody": {
                    "type": "Bush Fire",
                    "size": "500 ha",
                    "status": "Out of control",
                    "source": "NSW Rural Fire Service",
                },
                "geometry": {
                    "crs": {
                        "type": "name",
                        "properties": {"name": "EPSG:4326"},
                    },
                    "type": "GeometryCollection",
                    "geometries": [
                        # About 20km from Sydney CBD
                        {"type": "Point", "coordinates": [151.0, -33.87]},
                    ],
                },
            },
            {
                "id": "AUREMER-warning2",
                "headline": "Watch Fire",
                "to": "/emergency/warning/AUREMER-warning2",
                "alertLevelInfoPrepared": {
                    "text": "Watch and Act",
                    "level": "severe",
                    "style": "severe",
                },
                "emergencyTimestampPrepared": {
                    "date": "2025-12-06T04:00:00+00:00",
                    "formattedTime": "3:00:00 pm AEDT",
                    "prefix": "Effective from",
                    "updatedTime": "2025-12-06T04:30:00.00+00:00",
                },
                "eventLabelPrepared": {
                    "icon": "fire",
                    "labelText": "Bushfire",
                },
                "cardBody": {
                    "type": "Bush Fire",
                    "size": "100 ha",
                    "status": "Being controlled",
                    "source": "NSW Rural Fire Service",
                },
                "geometry": {
                    "crs": {
                        "type": "name",
                        "properties": {"name": "EPSG:4326"},
                    },
                    "type": "GeometryCollection",
                    "geometries": [
                        # About 100km from Sydney CBD
                        {"type": "Point", "coordinates": [150.5, -33.5]},
                    ],
                },
            },
            {
                "id": "AUREMER-flood3",
                "headline": "Flood Warning",
                "to": "/emergency/warning/AUREMER-flood3",
                "alertLevelInfoPrepared": {
                    "text": "Advice",
                    "level": "moderate",
                    "style": "moderate",
                },
                "emergencyTimestampPrepared": {
                    "date": "2025-12-06T03:00:00+00:00",
                    "formattedTime": "2:00:00 pm AEDT",
                    "prefix": "Effective from",
                    "updatedTime": "2025-12-06T03:30:00.00+00:00",
                },
                "eventLabelPrepared": {
                    "icon": "weather",
                    "labelText": "Storm",
                },
                "cardBody": {
                    "type": "Flood/Storm/Tree Down",
                    "size": None,
                    "status": "Active",
                    "source": "New South Wales State Emergency Service",
                },
                "geometry": {
                    "crs": {
                        "type": "name",
                        "properties": {"name": "EPSG:4326"},
                    },
                    "type": "GeometryCollection",
                    "geometries": [
                        # Far away (about 400km)
                        {"type": "Point", "coordinates": [148.0, -35.0]},
                    ],
                },
            },
        ],
        "features": [
            _make_feature("AUREMER-emergency1", "nsw"),
            _make_feature("AUREMER-warning2", "nsw"),
            _make_feature("AUREMER-flood3", "nsw"),
        ],
        "mapBound": [[140.0, -38.0], [154.0, -28.0]],
        "stateName": "nsw",
        "incidentsNumber": 3,
        "stateCount": 3,
    }


@pytest.fixture
def empty_api_response() -> dict:
    """Provide an empty API response."""
    return {
        "emergencies": [],
        "features": [],
        "mapBound": [[140.0, -38.0], [154.0, -28.0]],
        "stateName": "nsw",
        "incidentsNumber": 0,
        "stateCount": 0,
    }


class TestCoordinatorInitState:
    """Test coordinator initialization for state mode."""

    def test_init_stores_state_configuration(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test coordinator stores state configuration correctly."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        assert coordinator._instance_type == INSTANCE_TYPE_STATE
        assert coordinator.instance_type == INSTANCE_TYPE_STATE
        assert coordinator._state == "nsw"
        assert coordinator._latitude is None
        assert coordinator._longitude is None

    def test_init_sets_update_interval(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test coordinator sets correct update interval."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        assert coordinator.update_interval == timedelta(seconds=300)


class TestCoordinatorInitZone:
    """Test coordinator initialization for zone mode."""

    def test_init_stores_zone_configuration(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Test coordinator stores zone configuration correctly."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        assert coordinator._instance_type == INSTANCE_TYPE_ZONE
        assert coordinator._latitude == -33.8688
        assert coordinator._longitude == 151.2093
        assert coordinator._state is None


class TestCoordinatorInitPerson:
    """Test coordinator initialization for person mode."""

    def test_init_stores_person_configuration(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
    ) -> None:
        """Test coordinator stores person configuration correctly."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        assert coordinator._instance_type == INSTANCE_TYPE_PERSON
        assert coordinator._person_entity_id == "person.john"


class TestCoordinatorUpdateStateMode:
    """Test coordinator update functionality for state mode."""

    async def test_successful_update_state_mode(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """Test successful data update for state mode."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert isinstance(data, CoordinatorData)
        assert data.feed_incomplete is False
        assert data.total_count == 3
        assert data.instance_type == INSTANCE_TYPE_STATE
        assert data.nearby_count is None  # Not applicable for state mode
        mock_client.async_get_emergencies_by_state.assert_called_once_with("nsw")

    async def test_empty_response_state_mode(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        empty_api_response: dict,
    ) -> None:
        """Test handling of empty response in state mode."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty_api_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert data.total_count == 0
        assert data.incidents == []

    async def test_connection_error_raises_update_failed(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test connection error raises UpdateFailed."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=ABCEmergencyConnectionError("Connection failed")
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()

    async def test_api_error_raises_update_failed(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test API error raises UpdateFailed."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=ABCEmergencyAPIError("API error")
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()


class TestCoordinatorUpdateZoneMode:
    """Test coordinator update functionality for zone mode."""

    async def test_successful_update_zone_mode(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """Test successful data update for zone mode."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert isinstance(data, CoordinatorData)
        assert data.total_count == 3
        assert data.instance_type == INSTANCE_TYPE_ZONE
        assert data.nearby_count is not None

    async def test_incidents_have_calculated_distances(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """Test incidents have distance from configured location."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        for incident in data.incidents:
            assert incident.distance_km is not None
            assert incident.distance_km >= 0

    async def test_incidents_have_bearings(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """Test incidents have bearing calculated."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        for incident in data.incidents:
            assert incident.bearing is not None
            assert 0 <= incident.bearing < 360
            assert incident.direction is not None
            assert incident.direction in ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

    async def test_incidents_sorted_by_distance(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Test incidents are sorted by distance (nearest first)."""
        # Create response with multiple nearby bushfires (within 50km radius)
        nearby_response = {
            "emergencies": [
                {
                    "id": "AUREMER-far",
                    "headline": "Far Fire",
                    "to": "/emergency/warning/AUREMER-far",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "500 ha",
                        "status": "Out of control",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [151.0, -33.87]}],  # ~20km
                    },
                },
                {
                    "id": "AUREMER-near",
                    "headline": "Near Fire",
                    "to": "/emergency/warning/AUREMER-near",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T04:00:00+00:00",
                        "formattedTime": "3:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T04:30:00.00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "100 ha",
                        "status": "Being controlled",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [151.25, -33.87]}],  # ~5km
                    },
                },
            ],
            "features": [],
            "mapBound": [[140.0, -38.0], [154.0, -28.0]],
            "stateName": "nsw",
            "incidentsNumber": 2,
            "stateCount": 125,
        }
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=nearby_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        # Both incidents should be within 50km bushfire radius
        assert len(data.incidents) == 2
        distances = [i.distance_km for i in data.incidents]
        assert distances == sorted(distances)

    async def test_nearest_incident_identified(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """Test nearest incident is correctly identified."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert data.nearest_incident is not None
        assert data.nearest_incident == data.incidents[0]
        assert data.nearest_distance_km == data.incidents[0].distance_km


class TestCoordinatorUpdatePersonMode:
    """Test coordinator update functionality for person mode."""

    async def test_successful_update_person_mode(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """Test successful data update for person mode."""
        # Set up person entity with location
        hass.states.async_set(
            "person.john",
            "home",
            {"latitude": -33.8688, "longitude": 151.2093},
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        data = await coordinator._async_update_data()

        assert isinstance(data, CoordinatorData)
        assert data.instance_type == INSTANCE_TYPE_PERSON
        assert data.location_available is True

    async def test_person_no_location_returns_empty(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
    ) -> None:
        """Test person mode with no location returns empty data."""
        # Set up person entity without location
        hass.states.async_set("person.john", "unknown", {})

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        data = await coordinator._async_update_data()

        assert data.total_count == 0
        assert data.location_available is False
        assert data.inside_emergency_warning is False
        coordinator._fire_containment_events(data)
        coordinator.data = CoordinatorData()
        assert coordinator._person_location_matches(None, CoordinatorData()) is False
        assert (
            coordinator._person_location_matches(
                CoordinatorData(current_latitude=1, current_longitude=None), CoordinatorData()
            )
            is False
        )
        assert (
            coordinator._person_location_matches(
                CoordinatorData(current_latitude=1, current_longitude=1), CoordinatorData()
            )
            is False
        )

    async def test_person_entity_not_found_raises_error(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
    ) -> None:
        """Test person entity not found raises UpdateFailed."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.nonexistent",
        )

        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()


class TestAlertLevelAggregation:
    """Test alert level aggregation."""

    async def test_highest_alert_level_extreme(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """Test highest alert level is extreme when present in nearby."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        # The first incident (extreme level) is nearby (~20km)
        assert data.highest_alert_level == AlertLevel.EMERGENCY

    async def test_highest_alert_level_empty_when_no_nearby(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """Test highest alert level is empty when no nearby incidents."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)

        # Create entry with very small radius
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
                CONF_RADIUS_BUSHFIRE: 1,  # 1km - too small
                CONF_RADIUS_EARTHQUAKE: 1,
                CONF_RADIUS_STORM: 1,
                CONF_RADIUS_FLOOD: 1,
                CONF_RADIUS_FIRE: 1,
                CONF_RADIUS_HEAT: 1,
                CONF_RADIUS_OTHER: 1,
            },
            unique_id="abc_emergency_zone_test",
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            entry,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        # With 1km radius, no incidents should be nearby
        assert data.highest_alert_level == ""


class TestIncidentsByType:
    """Test incidents grouped by type."""

    async def test_incidents_by_type_counts(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """Test incidents are correctly grouped by type."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert "Bushfire" in data.incidents_by_type
        assert data.incidents_by_type["Bushfire"] == 2
        assert "Storm" in data.incidents_by_type
        assert data.incidents_by_type["Storm"] == 1


class TestGeometryExtraction:
    """Test geometry extraction edge cases."""

    async def test_multipolygon_geometry_extracts_centroid(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test MultiPolygon geometry uses centroid for location."""
        bom_response = {
            "emergencies": [
                {
                    "id": "AUREMER-bom-warning",
                    "headline": "Severe Heatwave Warning",
                    "to": "/emergency/warning/AUREMER-bom-warning",
                    "alertLevelInfoPrepared": {
                        "text": "",
                        "level": "severe",
                        "style": "minor",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T03:00:00+00:00",
                        "formattedTime": "2:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T03:30:00.00+00:00",
                    },
                    "eventLabelPrepared": {
                        "icon": "heat",
                        "labelText": "Heatwave",
                    },
                    "cardBody": {
                        "type": None,
                        "size": None,
                        "status": "Active",
                        "source": "Australian Government Bureau of Meteorology",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "MultiPolygon",
                        "coordinates": [
                            [
                                [
                                    [150.0, -33.0],
                                    [151.0, -33.0],
                                    [151.0, -34.0],
                                    [150.0, -34.0],
                                    [150.0, -33.0],
                                ]
                            ]
                        ],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -35.0], [152.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=bom_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert len(data.incidents) == 1
        incident = data.incidents[0]
        # Centroid of the polygon
        assert incident.location.latitude == pytest.approx(-33.4, abs=0.1)
        assert incident.location.longitude == pytest.approx(150.4, abs=0.1)

    async def test_direct_point_geometry(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test direct Point geometry type."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-point",
                    "headline": "Point Warning",
                    "to": "/emergency/warning/AUREMER-point",
                    "alertLevelInfoPrepared": {
                        "text": "",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T03:00:00+00:00",
                        "formattedTime": "2:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T03:30:00.00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "weather", "labelText": "Storm"},
                    "cardBody": {"type": None, "size": None, "status": "Active", "source": "BOM"},
                    "geometry": {
                        "type": "Point",
                        "coordinates": [151.0, -33.5],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -35.0], [152.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert len(data.incidents) == 1
        incident = data.incidents[0]
        assert incident.location.latitude == -33.5
        assert incident.location.longitude == 151.0

    async def test_unknown_geometry_type_skipped(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test unknown geometry type results in skipped incident."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-unknown",
                    "headline": "Unknown Geometry",
                    "to": "/emergency/warning/AUREMER-unknown",
                    "alertLevelInfoPrepared": {
                        "text": "",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T03:00:00+00:00",
                        "formattedTime": "2:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T03:30:00.00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "weather", "labelText": "Storm"},
                    "cardBody": {"type": None, "size": None, "status": "Active", "source": "BOM"},
                    "geometry": {
                        "type": "LineString",  # Unknown/unsupported type
                        "coordinates": [[150.0, -33.0], [151.0, -34.0]],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -35.0], [152.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 0,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        # Incident should be skipped due to unknown geometry
        assert len(data.incidents) == 0


class TestModels:
    """Test model classes."""

    def test_coordinator_data_defaults(self) -> None:
        """Test CoordinatorData has correct defaults."""
        data = CoordinatorData()

        assert data.incidents == []
        assert data.total_count == 0
        assert data.nearby_count is None  # Changed from 0 to None
        assert data.nearest_distance_km is None
        assert data.nearest_incident is None
        assert data.highest_alert_level == ""
        assert data.incidents_by_type == {}
        assert data.instance_type == "state"

    def test_emergency_incident_optional_fields(self) -> None:
        """Test EmergencyIncident optional fields."""
        from custom_components.abcemergency.models import Coordinate

        incident = EmergencyIncident(
            id="test",
            headline="Test",
            alert_level="minor",
            alert_text="",
            event_type="Test",
            event_icon="other",
            status=None,
            size=None,
            source="Test",
            location=Coordinate(latitude=-33.0, longitude=151.0),
            updated=datetime.now(),
        )

        assert incident.distance_km is None
        assert incident.bearing is None
        assert incident.direction is None

    def test_emergency_incident_geometry_fields_defaults(self) -> None:
        """Test EmergencyIncident new geometry fields have correct defaults."""
        from custom_components.abcemergency.models import Coordinate

        incident = EmergencyIncident(
            id="test",
            headline="Test",
            alert_level="minor",
            alert_text="",
            event_type="Test",
            event_icon="other",
            status=None,
            size=None,
            source="Test",
            location=Coordinate(latitude=-33.0, longitude=151.0),
            updated=datetime.now(),
        )

        # New geometry fields should default to None/False
        assert incident.geometry_type is None
        assert incident.polygons is None
        assert incident.has_polygon is False

    def test_emergency_incident_with_polygon_data(self) -> None:
        """Test EmergencyIncident can store polygon geometry data."""
        from custom_components.abcemergency.models import Coordinate

        polygon_data = [
            {
                "outer_ring": [
                    [151.0, -33.0],
                    [152.0, -33.0],
                    [152.0, -34.0],
                    [151.0, -34.0],
                    [151.0, -33.0],
                ],
                "inner_rings": None,
            }
        ]

        incident = EmergencyIncident(
            id="test-polygon",
            headline="Test With Polygon",
            alert_level="severe",
            alert_text="Watch and Act",
            event_type="Bushfire",
            event_icon="fire",
            status="Out of control",
            size="100 ha",
            source="NSW Rural Fire Service",
            location=Coordinate(latitude=-33.5, longitude=151.5),
            updated=datetime.now(),
            geometry_type="Polygon",
            polygons=polygon_data,
            has_polygon=True,
        )

        assert incident.geometry_type == "Polygon"
        assert incident.polygons is not None
        assert len(incident.polygons) == 1
        assert incident.has_polygon is True


class TestCoordinatorEdgeCases:
    """Test edge cases and error handling in coordinator."""

    async def test_unknown_instance_type_raises_error(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
    ) -> None:
        """Test unknown instance type raises UpdateFailed."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: "unknown",
            },
            unique_id="abc_emergency_unknown",
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            entry,
            instance_type="unknown",  # type: ignore[arg-type]
        )

        with pytest.raises(UpdateFailed, match="Unknown instance type"):
            await coordinator._async_update_data()

    async def test_state_mode_no_state_configured_raises_error(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
    ) -> None:
        """Test state mode with no state configured raises UpdateFailed."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
            },
            unique_id="abc_emergency_state_empty",
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            entry,
            instance_type=INSTANCE_TYPE_STATE,
            state=None,
        )

        with pytest.raises(UpdateFailed, match="No state configured"):
            await coordinator._async_update_data()

    async def test_zone_mode_no_location_raises_error(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
    ) -> None:
        """Test zone mode with no location raises UpdateFailed."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Test",
            },
            unique_id="abc_emergency_zone_test",
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            entry,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=None,
            longitude=None,
        )

        with pytest.raises(UpdateFailed, match="No location configured"):
            await coordinator._async_update_data()

    async def test_zone_mode_outside_australia_raises_error(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
    ) -> None:
        """Test zone mode with coordinates outside Australia raises UpdateFailed."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "London",
                CONF_LATITUDE: 51.5074,  # London
                CONF_LONGITUDE: -0.1278,
            },
            unique_id="abc_emergency_zone_london",
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            entry,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=51.5074,
            longitude=-0.1278,
        )

        with pytest.raises(UpdateFailed, match="Could not determine state"):
            await coordinator._async_update_data()

    async def test_zone_mode_connection_error(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Test zone mode connection error raises UpdateFailed."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=ABCEmergencyConnectionError("Connection failed")
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        with pytest.raises(UpdateFailed, match="Connection error"):
            await coordinator._async_update_data()

    async def test_zone_mode_api_error(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Test zone mode API error raises UpdateFailed."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=ABCEmergencyAPIError("API error")
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        with pytest.raises(UpdateFailed, match="API error"):
            await coordinator._async_update_data()

    async def test_person_mode_no_entity_configured_raises_error(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
    ) -> None:
        """Test person mode with no entity configured raises UpdateFailed."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            },
            unique_id="abc_emergency_person_empty",
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            entry,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id=None,
        )

        with pytest.raises(UpdateFailed, match="No person entity configured"):
            await coordinator._async_update_data()

    async def test_person_mode_outside_australia_returns_empty(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test person mode outside Australia returns empty data with location."""
        # Set up person entity in London
        hass.states.async_set(
            "person.john",
            "away",
            {"latitude": 51.5074, "longitude": -0.1278},  # London
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        with caplog.at_level("DEBUG"):
            data = await coordinator._async_update_data()

        integration_log = "\n".join(
            record.getMessage()
            for record in caplog.records
            if record.name.startswith("custom_components.abcemergency")
        )
        assert "person.john" not in integration_log
        assert "London" not in integration_log
        assert "51.5074" not in integration_log
        assert "-0.1278" not in integration_log
        assert data.total_count == 0
        assert data.location_available is True
        assert data.current_latitude == 51.5074
        assert data.current_longitude == -0.1278

    async def test_moving_person_partial_feed_does_not_reuse_old_location_snapshot(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
    ) -> None:
        """Partial feed at a new coordinate cannot retain prior-place incidents."""
        old_lat, old_lon = -33.8688, 151.2093
        hass.states.async_set("person.john", "home", {"latitude": old_lat, "longitude": old_lon})
        old = TestIssue122OverlappingStateBoxes._emergency("sydney-alert", old_lon, old_lat)

        async def partial(state: str) -> dict:
            if state == "nsw":
                return TestIssue122OverlappingStateBoxes._response("nsw", [old], [])
            raise ABCEmergencyConnectionError("state feed down")

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=partial)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )
        coordinator.data = CoordinatorData(
            incidents=[
                EmergencyIncident(
                    id="sydney-alert",
                    headline="Sydney",
                    alert_level="extreme",
                    alert_text="Emergency Warning",
                    event_type="Bushfire",
                    event_icon="fire",
                    status="Active",
                    size=None,
                    source="ABC",
                    location=Coordinate(old_lat, old_lon),
                    updated=datetime.now(UTC),
                    distance_km=2,
                    hazard_severity="extreme",
                    official_warning_tier="Emergency Warning",
                )
            ],
            total_count=1,
            nearby_count=1,
            nearest_distance_km=2,
            highest_alert_level="extreme",
            highest_official_warning_tier="Emergency Warning",
            highest_hazard_severity="extreme",
            instance_type=INSTANCE_TYPE_PERSON,
            current_latitude=old_lat,
            current_longitude=old_lon,
        )
        hass.states.async_set("person.john", "away", {"latitude": 51.5074, "longitude": -0.1278})
        data = await coordinator._async_update_data()
        assert data.current_latitude == 51.5074
        assert data.current_longitude == -0.1278
        assert data.incidents == []
        assert data.nearby_count == 0
        assert data.nearest_distance_km is None
        assert data.highest_alert_level == ""
        assert data.feed_incomplete
        assert data.alert_unclassified

    async def test_person_partial_with_one_meter_jitter_retains_warning_and_suppresses_exit(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
    ) -> None:
        """GPS jitter in same tracked area cannot false-exit retained containment."""
        lat, lon = -37.10359805304484, 144.11629199981692
        hass.states.async_set("person.john", "home", {"latitude": lat, "longitude": lon})
        event = TestIssue122OverlappingStateBoxes._emergency("jitter-alert", lon, lat)

        async def fake_fetch(state: str) -> dict:
            if state == "nsw":
                return TestIssue122OverlappingStateBoxes._response("nsw", [event], [])
            raise ABCEmergencyConnectionError("vic unavailable")

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )
        first = await coordinator._async_update_data()
        first = replace(
            first,
            containing_incidents=first.incidents,
            inside_polygon=True,
            highest_alert_level=AlertLevel.EMERGENCY,
            highest_containing_alert_level=AlertLevel.EMERGENCY,
            inside_emergency_warning=True,
        )
        coordinator.data = first
        coordinator._first_containment_check = False
        from custom_components.abcemergency.const import ContainmentState

        coordinator._previous_containment_state = {
            event_id: ContainmentState(
                was_containing=True, alert_level="extreme", alert_text="Emergency Warning"
            )
            for event_id in {incident.id for incident in first.incidents}
        }
        hass.states.async_set("person.john", "away", {"latitude": lat + 0.00001, "longitude": lon})
        with patch.object(coordinator, "_fire_exited_polygon_event") as exited:
            second = await coordinator._async_update_data()
        assert second.feed_incomplete
        assert second.inside_polygon
        assert second.highest_alert_level in (AlertLevel.EMERGENCY, AlertLevel.WATCH_AND_ACT)
        assert second.last_successful_feed_check == first.last_successful_feed_check
        exited.assert_not_called()

    async def test_person_mode_connection_error(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
    ) -> None:
        """Test person mode connection error raises UpdateFailed."""
        hass.states.async_set(
            "person.john",
            "home",
            {"latitude": -33.8688, "longitude": 151.2093},
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=ABCEmergencyConnectionError("Connection failed")
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        with pytest.raises(UpdateFailed, match="Connection error"):
            await coordinator._async_update_data()

    async def test_person_mode_api_error(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
    ) -> None:
        """Test person mode API error raises UpdateFailed."""
        hass.states.async_set(
            "person.john",
            "home",
            {"latitude": -33.8688, "longitude": 151.2093},
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=ABCEmergencyAPIError("API error")
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        with pytest.raises(UpdateFailed, match="API error"):
            await coordinator._async_update_data()

    async def test_timestamp_parsing_error_uses_now(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """An unparseable source timestamp stays unknown, never "current"."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-test",
                    "headline": "Test Warning",
                    "to": "/emergency/warning/AUREMER-test",
                    "alertLevelInfoPrepared": {
                        "text": "",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "invalid-date",
                        "formattedTime": "invalid",
                        "prefix": "Effective from",
                        "updatedTime": "not-a-valid-timestamp",  # Invalid
                    },
                    "eventLabelPrepared": {"icon": "weather", "labelText": "Storm"},
                    "cardBody": {"type": None, "size": None, "status": "Active", "source": "BOM"},
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [151.0, -33.5]}],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -35.0], [152.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert len(data.incidents) == 1
        incident = data.incidents[0]
        assert incident.updated is None
        assert incident.warning_freshness == "unknown"
        assert incident.warning_age_seconds is None
        assert warning_status_label(incident.warning_freshness) == "unknown"

    async def test_missing_timestamp_stays_unknown(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """A warning without any updatedTime key is not presented as current."""
        for emergency in sample_api_response["emergencies"]:
            del emergency["emergencyTimestampPrepared"]["updatedTime"]
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        data = await coordinator._async_update_data()
        assert data.incidents
        assert all(i.updated is None for i in data.incidents)
        assert all(i.warning_freshness == "unknown" for i in data.incidents)
        assert all(i.warning_age_seconds is None for i in data.incidents)


class TestPolygonCentroidCalculation:
    """Test polygon centroid calculation methods."""

    async def test_polygon_centroid_empty_coords(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test polygon with empty coordinates returns None."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        result = coordinator._calculate_polygon_centroid(
            {
                "type": "Polygon",
                "coordinates": [],
                "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            }
        )
        assert result is None

    async def test_multipolygon_centroid_empty_coords(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test multipolygon with empty coordinates returns None."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        result = coordinator._calculate_multipolygon_centroid(
            {
                "type": "MultiPolygon",
                "coordinates": [],
                "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            }
        )
        assert result is None

    async def test_polygon_from_polygon_empty_coords(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test nested polygon with empty coordinates returns None."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        result = coordinator._calculate_polygon_centroid_from_polygon(
            {"type": "Polygon", "coordinates": []}
        )
        assert result is None

    async def test_polygon_centroid_no_valid_points(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test polygon with no valid points returns None."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        result = coordinator._calculate_polygon_centroid(
            {
                "type": "Polygon",
                "coordinates": [[]],
                "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            }
        )
        assert result is None

    async def test_multipolygon_centroid_no_valid_points(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test multipolygon with no valid points returns None."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        result = coordinator._calculate_multipolygon_centroid(
            {
                "type": "MultiPolygon",
                "coordinates": [[[]]],
                "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            }
        )
        assert result is None

    async def test_polygon_from_polygon_no_valid_points(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test nested polygon with no valid points returns None."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        result = coordinator._calculate_polygon_centroid_from_polygon(
            {"type": "Polygon", "coordinates": [[]]}
        )
        assert result is None

    async def test_multipolygon_centroid_valid(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test multipolygon with valid coordinates returns centroid."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        result = coordinator._calculate_multipolygon_centroid(
            {
                "type": "MultiPolygon",
                "coordinates": [
                    [
                        [
                            [150.0, -33.0],
                            [151.0, -33.0],
                            [151.0, -34.0],
                            [150.0, -34.0],
                            [150.0, -33.0],
                        ]
                    ]
                ],
                "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            }
        )
        assert result is not None
        assert result.latitude == pytest.approx(-33.4, abs=0.1)
        assert result.longitude == pytest.approx(150.4, abs=0.1)

    async def test_nested_polygon_centroid_valid(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test nested polygon geometry with valid coordinates returns centroid."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        result = coordinator._calculate_polygon_centroid_from_polygon(
            {
                "type": "Polygon",
                "coordinates": [
                    [[150.0, -33.0], [151.0, -33.0], [151.0, -34.0], [150.0, -34.0], [150.0, -33.0]]
                ],
            }
        )
        assert result is not None
        assert result.latitude == pytest.approx(-33.4, abs=0.1)
        assert result.longitude == pytest.approx(150.4, abs=0.1)

    async def test_polygon_centroid_valid(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test top-level polygon with valid coordinates returns centroid."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        result = coordinator._calculate_polygon_centroid(
            {
                "type": "Polygon",
                "coordinates": [
                    [[150.0, -33.0], [151.0, -33.0], [151.0, -34.0], [150.0, -34.0], [150.0, -33.0]]
                ],
                "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            }
        )
        assert result is not None
        assert result.latitude == pytest.approx(-33.4, abs=0.1)
        assert result.longitude == pytest.approx(150.4, abs=0.1)


class TestGeometryCoordinateExtraction:
    """Test coordinate extraction from different geometry types."""

    async def test_extract_location_from_polygon(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test location extraction from top-level Polygon geometry."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        geometry = {
            "type": "Polygon",
            "coordinates": [
                [[150.0, -33.0], [151.0, -33.0], [151.0, -34.0], [150.0, -34.0], [150.0, -33.0]]
            ],
            "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
        }

        location, geom_type, polygons = coordinator._extract_location_and_geometry(geometry)
        assert location is not None
        assert location.latitude == pytest.approx(-33.4, abs=0.1)
        assert location.longitude == pytest.approx(150.4, abs=0.1)
        assert geom_type == "Polygon"
        assert polygons is not None

    async def test_extract_location_from_geometry_collection_polygon_fallback(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test location extraction from GeometryCollection falls back to polygon."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        geometry = {
            "type": "GeometryCollection",
            "geometries": [
                # No Point geometry, should fall back to Polygon
                {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [150.0, -33.0],
                            [151.0, -33.0],
                            [151.0, -34.0],
                            [150.0, -34.0],
                            [150.0, -33.0],
                        ]
                    ],
                }
            ],
            "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
        }

        location, geom_type, polygons = coordinator._extract_location_and_geometry(geometry)
        assert location is not None
        assert location.latitude == pytest.approx(-33.4, abs=0.1)
        assert location.longitude == pytest.approx(150.4, abs=0.1)
        assert geom_type == "GeometryCollection"
        assert polygons is not None


class TestPolygonGeometryStorage:
    """Test storing polygon geometry in EmergencyIncident."""

    async def test_polygon_geometry_stored_in_incident(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test that polygon geometry is stored when processing incidents."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-polygon-test",
                    "headline": "Test Bushfire With Polygon",
                    "to": "/emergency/warning/AUREMER-polygon-test",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {
                        "icon": "fire",
                        "labelText": "Bushfire",
                    },
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "500 ha",
                        "status": "Out of control",
                        "source": "NSW Rural Fire Service",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [150.0, -33.0],
                                [151.0, -33.0],
                                [151.0, -34.0],
                                [150.0, -34.0],
                                [150.0, -33.0],
                            ]
                        ],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -35.0], [152.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert len(data.incidents) == 1
        incident = data.incidents[0]
        assert incident.geometry_type == "Polygon"
        assert incident.has_polygon is True
        assert incident.polygons is not None
        assert len(incident.polygons) == 1
        assert len(incident.polygons[0]["outer_ring"]) == 5
        assert incident.polygons[0]["inner_rings"] is None

    async def test_point_geometry_has_no_polygon(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test that Point geometry results in has_polygon=False."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-point-test",
                    "headline": "Test Fire Point",
                    "to": "/emergency/warning/AUREMER-point-test",
                    "alertLevelInfoPrepared": {
                        "text": "Advice",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {
                        "icon": "fire",
                        "labelText": "Fire",
                    },
                    "cardBody": {
                        "type": "Structure Fire",
                        "size": None,
                        "status": "Under control",
                        "source": "Fire and Rescue NSW",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "Point",
                        "coordinates": [151.2, -33.9],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -35.0], [152.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert len(data.incidents) == 1
        incident = data.incidents[0]
        assert incident.geometry_type == "Point"
        assert incident.has_polygon is False
        assert incident.polygons is None

    async def test_multipolygon_geometry_stores_all_polygons(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test that MultiPolygon geometry stores all polygons."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-multi-test",
                    "headline": "Severe Heatwave Warning",
                    "to": "/emergency/warning/AUREMER-multi-test",
                    "alertLevelInfoPrepared": {
                        "text": "",
                        "level": "severe",
                        "style": "minor",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T03:00:00+00:00",
                        "formattedTime": "2:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T03:30:00.00+00:00",
                    },
                    "eventLabelPrepared": {
                        "icon": "heat",
                        "labelText": "Heatwave",
                    },
                    "cardBody": {
                        "type": None,
                        "size": None,
                        "status": "Active",
                        "source": "Australian Government Bureau of Meteorology",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "MultiPolygon",
                        "coordinates": [
                            [
                                [
                                    [150.0, -33.0],
                                    [151.0, -33.0],
                                    [151.0, -34.0],
                                    [150.0, -34.0],
                                    [150.0, -33.0],
                                ]
                            ],
                            [
                                [
                                    [152.0, -35.0],
                                    [153.0, -35.0],
                                    [153.0, -36.0],
                                    [152.0, -36.0],
                                    [152.0, -35.0],
                                ]
                            ],
                        ],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -37.0], [154.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert len(data.incidents) == 1
        incident = data.incidents[0]
        assert incident.geometry_type == "MultiPolygon"
        assert incident.has_polygon is True
        assert incident.polygons is not None
        assert len(incident.polygons) == 2

    async def test_geometry_collection_stores_polygon(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test that GeometryCollection extracts and stores the polygon."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-collection-test",
                    "headline": "Test With Point and Polygon",
                    "to": "/emergency/warning/AUREMER-collection-test",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {
                        "icon": "fire",
                        "labelText": "Bushfire",
                    },
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "1000 ha",
                        "status": "Out of control",
                        "source": "NSW Rural Fire Service",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "GeometryCollection",
                        "geometries": [
                            {"type": "Point", "coordinates": [150.5, -33.5]},
                            {
                                "type": "Polygon",
                                "coordinates": [
                                    [
                                        [150.0, -33.0],
                                        [151.0, -33.0],
                                        [151.0, -34.0],
                                        [150.0, -34.0],
                                        [150.0, -33.0],
                                    ]
                                ],
                            },
                        ],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -35.0], [152.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert len(data.incidents) == 1
        incident = data.incidents[0]
        # GeometryCollection with Point + Polygon
        assert incident.geometry_type == "GeometryCollection"
        assert incident.has_polygon is True
        assert incident.polygons is not None
        assert len(incident.polygons) == 1
        # Location should come from Point
        assert incident.location.latitude == pytest.approx(-33.5, abs=0.01)
        assert incident.location.longitude == pytest.approx(150.5, abs=0.01)

    async def test_geometry_collection_polygon_only_uses_centroid(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test GeometryCollection with only Polygon (no Point) uses centroid for location."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-polygon-only-collection",
                    "headline": "Test With Polygon Only",
                    "to": "/emergency/warning/AUREMER-polygon-only-collection",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {
                        "icon": "fire",
                        "labelText": "Bushfire",
                    },
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "200 ha",
                        "status": "Under control",
                        "source": "NSW Rural Fire Service",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "GeometryCollection",
                        "geometries": [
                            # No Point - only Polygon
                            {
                                "type": "Polygon",
                                "coordinates": [
                                    [
                                        [150.0, -33.0],
                                        [151.0, -33.0],
                                        [151.0, -34.0],
                                        [150.0, -34.0],
                                        [150.0, -33.0],
                                    ]
                                ],
                            },
                        ],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -35.0], [152.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert len(data.incidents) == 1
        incident = data.incidents[0]
        assert incident.geometry_type == "GeometryCollection"
        assert incident.has_polygon is True
        assert incident.polygons is not None
        # Location should be calculated from polygon centroid
        # Centroid of polygon [150, 151] x [-33, -34] - using abs=0.1 tolerance
        # because centroid calculation uses triangulation, not simple average
        assert incident.location.latitude == pytest.approx(-33.4, abs=0.1)
        assert incident.location.longitude == pytest.approx(150.4, abs=0.1)


class TestContainmentDetection:
    """Test point-in-polygon containment detection in coordinator."""

    @pytest.fixture
    def api_response_with_containing_polygon(self) -> dict:
        """API response with a polygon that contains the monitored point."""
        # Polygon encompasses Sydney CBD (-33.8688, 151.2093)
        return {
            "emergencies": [
                {
                    "id": "AUREMER-containing",
                    "headline": "Bushfire Containing Sydney",
                    "to": "/emergency/warning/AUREMER-containing",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {
                        "icon": "fire",
                        "labelText": "Bushfire",
                    },
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "5000 ha",
                        "status": "Out of control",
                        "source": "NSW Rural Fire Service",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "Polygon",
                        "coordinates": [
                            [
                                # Large polygon around Sydney
                                [150.0, -33.0],
                                [152.0, -33.0],
                                [152.0, -35.0],
                                [150.0, -35.0],
                                [150.0, -33.0],
                            ]
                        ],
                    },
                }
            ],
            "features": [
                {
                    "type": "Feature",
                    "id": "AUREMER-containing",
                    "geometry": {"type": "Point", "coordinates": [151.0, -33.0]},
                    "properties": {
                        "id": "AUREMER-containing",
                        "state": "nsw",
                        "alertType": "warning",
                        "alertLevel": None,
                        "alertLevelInfoPrepared": {
                            "text": "Emergency",
                            "level": "extreme",
                            "style": "extreme",
                        },
                    },
                }
            ],
            "mapBound": [[149.0, -36.0], [153.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

    @staticmethod
    def _far_centroid_containing_response() -> dict:
        """API response where centroid is far but polygon still contains point.

        This tests the critical requirement from issue #73: containment must be
        checked for ALL incidents BEFORE radius filtering, because a polygon
        centroid may be far away but the polygon itself may still contain the
        monitored point.
        """
        # Large irregular polygon: centroid would be ~100km from Sydney
        # but the polygon extends to include Sydney
        return {
            "emergencies": [
                {
                    "id": "AUREMER-far-centroid",
                    "headline": "Large Bushfire Far Centroid",
                    "to": "/emergency/warning/AUREMER-far-centroid",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {
                        "icon": "fire",
                        "labelText": "Bushfire",
                    },
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "50000 ha",
                        "status": "Out of control",
                        "source": "NSW Rural Fire Service",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "Polygon",
                        "coordinates": [
                            [
                                # Polygon extends west and south far from Sydney
                                # but includes Sydney at the east edge
                                [148.0, -32.0],  # Far west-north
                                [152.0, -32.0],  # East-north (past Sydney longitude)
                                [152.0, -35.0],  # East-south (past Sydney latitude)
                                [148.0, -36.0],  # Far west-south
                                [148.0, -32.0],
                            ]
                        ],
                    },
                }
            ],
            "features": [],
            "mapBound": [[147.0, -37.0], [153.0, -31.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

    async def test_incident_contains_point_field_true_when_inside(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test incident.contains_point is True when monitored point is inside polygon."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,  # Sydney CBD
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert len(data.incidents) == 1
        assert data.incidents[0].contains_point is True

    async def test_incident_contains_point_field_false_when_outside(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Test incident.contains_point is False when monitored point is outside polygon.

        Note: The polygon is positioned close enough to be within radius filtering
        so the incident appears in data.incidents.
        """
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-not-containing",
                    "headline": "Bushfire Near But Not Containing Sydney",
                    "to": "/emergency/warning/AUREMER-not-containing",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {
                        "icon": "fire",
                        "labelText": "Bushfire",
                    },
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "500 ha",
                        "status": "Out of control",
                        "source": "NSW Rural Fire Service",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "Polygon",
                        "coordinates": [
                            [
                                # Polygon near Sydney but NOT containing Sydney CBD
                                # This polygon is west of Sydney (~20km away)
                                [150.9, -33.7],
                                [151.1, -33.7],
                                [151.1, -34.0],
                                [150.9, -34.0],
                                [150.9, -33.7],
                            ]
                        ],
                    },
                }
            ],
            "features": [],
            "mapBound": [[150.8, -34.1], [151.2, -33.6]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,  # Sydney CBD - outside the polygon
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert len(data.incidents) == 1
        assert data.incidents[0].contains_point is False
        # Verify the containment summary is correct
        assert data.inside_polygon is False
        assert len(data.containing_incidents) == 0

    async def test_coordinator_data_inside_polygon_true_when_contained(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test CoordinatorData.inside_polygon is True when point is inside any polygon."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert data.inside_polygon is True

    async def test_coordinator_data_containing_incidents_list(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test CoordinatorData.containing_incidents contains incidents whose polygons contain point."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert data.containing_incidents is not None
        assert len(data.containing_incidents) == 1
        assert data.containing_incidents[0].id == "AUREMER-containing"

    async def test_inside_emergency_warning_true_when_inside_extreme(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test inside_emergency_warning is True when inside extreme alert polygon."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert data.inside_emergency_warning is True

    @pytest.fixture
    def api_response_with_far_centroid_but_containing_polygon(self) -> dict:
        """Return a fresh far-centroid polygon response for tests."""
        return self._far_centroid_containing_response()

    async def test_inside_watch_and_act_true_when_inside_severe(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_far_centroid_but_containing_polygon: dict,
    ) -> None:
        """Test inside_watch_and_act is True when inside severe alert polygon."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_far_centroid_but_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert data.inside_watch_and_act is True

    async def test_inside_advice_true_when_inside_moderate(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Test inside_advice is True when inside moderate alert polygon."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-advice",
                    "headline": "Advisory Zone",
                    "to": "/emergency/warning/AUREMER-advice",
                    "alertLevelInfoPrepared": {
                        "text": "Advice",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "100 ha",
                        "status": "Being controlled",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [150.0, -33.0],
                                [152.0, -33.0],
                                [152.0, -35.0],
                                [150.0, -35.0],
                                [150.0, -33.0],
                            ]
                        ],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -36.0], [153.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert data.inside_advice is True

    async def test_highest_containing_alert_level(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Test highest_containing_alert_level returns highest alert level among containing incidents."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-moderate-containing",
                    "headline": "Advice Zone",
                    "to": "/emergency/warning/AUREMER-moderate-containing",
                    "alertLevelInfoPrepared": {
                        "text": "Advice",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {"icon": "weather", "labelText": "Storm"},
                    "cardBody": {
                        "type": "Storm",
                        "size": None,
                        "status": "Active",
                        "source": "BOM",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [150.0, -33.0],
                                [152.0, -33.0],
                                [152.0, -35.0],
                                [150.0, -35.0],
                                [150.0, -33.0],
                            ]
                        ],
                    },
                },
                {
                    "id": "AUREMER-severe-containing",
                    "headline": "Watch and Act Zone",
                    "to": "/emergency/warning/AUREMER-severe-containing",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "500 ha",
                        "status": "Out of control",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [150.0, -33.0],
                                [152.0, -33.0],
                                [152.0, -35.0],
                                [150.0, -35.0],
                                [150.0, -33.0],
                            ]
                        ],
                    },
                },
            ],
            "features": [],
            "mapBound": [[149.0, -36.0], [153.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 2,
            "stateCount": 2,
        }
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert data.highest_containing_alert_level == AlertLevel.WATCH_AND_ACT

    async def test_containment_checked_before_radius_filtering(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        api_response_with_far_centroid_but_containing_polygon: dict,
    ) -> None:
        """Test containment is checked for ALL incidents before radius filtering.

        CRITICAL TEST: This validates issue #73 requirement that containment
        must be checked before radius filtering. The polygon's centroid is far
        (~100km) but the polygon still contains the monitored point.
        """
        # Use small radius that would exclude based on centroid distance
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
                CONF_RADIUS_BUSHFIRE: 10,  # 10km - centroid is ~100km away
                CONF_RADIUS_EARTHQUAKE: 10,
                CONF_RADIUS_STORM: 10,
                CONF_RADIUS_FLOOD: 10,
                CONF_RADIUS_FIRE: 10,
                CONF_RADIUS_HEAT: 10,
                CONF_RADIUS_OTHER: 10,
            },
            unique_id="abc_emergency_zone_small_radius",
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_far_centroid_but_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            entry,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        # Even with small radius, containment should be detected
        # because containment checks ALL incidents before radius filtering
        assert data.inside_polygon is True
        assert data.inside_watch_and_act is True
        assert len(data.containing_incidents) == 1

    async def test_state_mode_no_containment_fields(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test state mode has no containment detection (no monitored point)."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-state-incident",
                    "headline": "Some Bushfire",
                    "to": "/emergency/warning/AUREMER-state-incident",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "1000 ha",
                        "status": "Out of control",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [150.0, -33.0],
                                [152.0, -33.0],
                                [152.0, -35.0],
                                [150.0, -35.0],
                                [150.0, -33.0],
                            ]
                        ],
                    },
                }
            ],
            "features": [],
            "mapBound": [[149.0, -36.0], [153.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        # State mode has no monitored point, so containment fields should be empty/False
        assert data.inside_polygon is False
        assert data.inside_emergency_warning is False
        assert data.inside_watch_and_act is False
        assert data.inside_advice is False
        assert data.containing_incidents == []
        assert data.highest_containing_alert_level == ""
        # Incidents in state mode should have contains_point as None (not applicable)
        assert data.incidents[0].contains_point is None

    async def test_person_mode_containment_detection(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test person mode has containment detection based on person location."""
        # Set up person entity in Sydney
        hass.states.async_set(
            "person.john",
            "home",
            {"latitude": -33.8688, "longitude": 151.2093},
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        data = await coordinator._async_update_data()

        assert data.inside_polygon is True
        assert data.inside_emergency_warning is True
        assert len(data.containing_incidents) == 1

    async def test_removed_storage_is_not_resurrected_by_later_poll(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """A delayed coordinator update cannot recreate removed history."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        coordinator._seen_incidents["old"] = datetime.now(UTC).isoformat()
        coordinator._persisted_seen_incidents["old"] = coordinator._seen_incidents["old"]
        coordinator._store.async_remove = AsyncMock()
        coordinator._store.async_save = AsyncMock()

        await coordinator.async_remove_storage()
        coordinator._seen_incidents["new"] = datetime.now(UTC).isoformat()
        await coordinator._save_seen_incidents()

        coordinator._store.async_remove.assert_awaited_once()
        coordinator._store.async_save.assert_not_awaited()
        assert coordinator._history_removed is True

    async def test_history_load_without_data_keeps_empty_snapshot(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Empty storage load does not mark removed history or save data."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        coordinator._store.async_load = AsyncMock(return_value=None)
        coordinator._store.async_save = AsyncMock()

        await coordinator.async_load_seen_incidents()
        await coordinator._save_seen_incidents()

        assert coordinator._persisted_seen_incidents == {}
        assert coordinator._history_removed is False
        coordinator._store.async_save.assert_not_awaited()

    async def test_store_write_error_is_retried_on_unchanged_poll(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Retry snapshots when Home Assistant Store swallows a write failure."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        coordinator._seen_incidents["incident"] = datetime.now(UTC).isoformat()
        coordinator._store.async_save = AsyncMock(side_effect=OSError("write failed"))

        with pytest.raises(OSError):
            await coordinator._save_seen_incidents()
        assert coordinator._has_persisted_seen_incidents is False
        coordinator._store.async_save.side_effect = None
        await coordinator._save_seen_incidents()
        assert coordinator._store.async_save.await_count == 2

    async def test_save_failure_keeps_snapshot_dirty_for_retry(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Do not mark a history snapshot as persisted after a failed save."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        coordinator._seen_incidents["incident"] = datetime.now(UTC).isoformat()
        coordinator._store.async_save = AsyncMock(side_effect=[OSError("disk"), None])

        with pytest.raises(OSError):
            await coordinator._save_seen_incidents()

        assert coordinator._persisted_seen_incidents == {}
        await coordinator._save_seen_incidents()
        assert coordinator._store.async_save.await_count == 2
        assert coordinator._persisted_seen_incidents == coordinator._seen_incidents

    async def test_person_gps_loss_does_not_refresh_seen_incident(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """GPS loss must not extend the retention timestamp of a stale sighting."""
        hass.states.async_set(
            "person.john",
            "home",
            {"latitude": -33.8688, "longitude": 151.2093},
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )
        coordinator._store.async_save = AsyncMock()
        # A full refresh includes the post-publication history checkpoint.
        await coordinator.async_refresh()
        incident_id = api_response_with_containing_polygon["emergencies"][0]["id"]
        assert coordinator._store.async_save.await_count == 1
        coordinator._store.async_save.reset_mock()
        original_seen = coordinator._seen_incidents[incident_id]
        freezer.tick(delta=timedelta(days=20))
        hass.states.async_set("person.john", "unknown", {})

        await coordinator._async_update_data()

        assert coordinator._seen_incidents[incident_id] == original_seen
        assert coordinator._store.async_save.await_count == 0
        assert coordinator._first_refresh is False

    async def test_history_prunes_once_and_saves_expiry(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """Persist expired history once and avoid repeat writes."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={"emergencies": [], "features": []}
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        coordinator._seen_incidents["old"] = (datetime.now(UTC) - timedelta(days=31)).isoformat()
        coordinator._persisted_seen_incidents = dict(coordinator._seen_incidents)
        coordinator._store.async_save = AsyncMock()

        await coordinator._async_update_data()
        await coordinator._async_update_data()

        assert "old" not in coordinator._seen_incidents
        assert coordinator._store.async_save.await_count == 1

    async def test_initial_empty_refresh_persists_for_restart_suppression(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Persist the empty initial snapshot so restart does not announce old IDs."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={"emergencies": [], "features": []}
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        coordinator._store.async_save = AsyncMock()

        await coordinator._async_update_data()

        coordinator._store.async_save.assert_awaited_once_with({"seen_incidents": {}})

    async def test_empty_unchanged_history_is_not_saved(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Do not write identical empty incident history after each poll."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={"emergencies": [], "features": []}
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        coordinator._store.async_save = AsyncMock()

        await coordinator._async_update_data()
        await coordinator._async_update_data()

        assert coordinator._store.async_save.await_count == 1
        assert coordinator._first_refresh is False

    async def test_person_gps_loss_expires_history_without_extending_timestamp(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """A GPS outage can prune expired history but cannot renew it."""
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )
        coordinator._store.async_save = AsyncMock()
        await coordinator._async_update_data()
        incident_id = api_response_with_containing_polygon["emergencies"][0]["id"]
        freezer.tick(delta=timedelta(days=31))
        coordinator._store.async_save.reset_mock()
        hass.states.async_set("person.john", "unknown", {})

        await coordinator._async_update_data()

        assert incident_id not in coordinator._seen_incidents
        assert coordinator._store.async_save.await_count == 1
        # GPS loss does not prove that the warning stopped covering the person.
        assert coordinator._store.async_save.await_args.args[0] == {
            "seen_incidents": {},
            "covering_ids": [incident_id],
        }

    @pytest.mark.parametrize(
        ("person_state", "latitude", "longitude"),
        [
            ("unknown", -33.8688, 151.2093),
            ("unavailable", -33.8688, 151.2093),
            ("home", True, 151.2093),
            ("home", -33.8688, False),
            ("home", "-33.8688", 151.2093),
            ("home", -33.8688, "151.2093"),
            ("home", 91, 151.2093),
            ("home", -33.8688, -181),
            ("home", float("nan"), 151.2093),
            ("home", float("inf"), 151.2093),
        ],
    )
    async def test_person_invalid_fix_retains_warning_without_polling(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
        freezer: FrozenDateTimeFactory,
        person_state: str,
        latitude: object,
        longitude: object,
    ) -> None:
        """Old or malformed coordinates cannot establish a new sighting or an exit."""
        person = "person.john"
        hass.states.async_set(person, "home", {"latitude": -33.8688, "longitude": 151.2093})
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id=person,
        )
        events: list[Event[object]] = []
        hass.bus.async_listen("abc_emergency_exited_polygon", events.append)
        coordinator._store.async_save = AsyncMock()
        await coordinator.async_refresh()
        previous = coordinator.data
        assert previous.inside_emergency_warning
        assert previous.notification_incident is not None
        history = dict(coordinator._seen_incidents)
        containment = dict(coordinator._previous_containment_state)
        mock_client.async_get_emergencies_by_state.reset_mock()
        coordinator._store.async_save.reset_mock()
        freezer.tick(delta=timedelta(minutes=10))

        # If the invalid fix were used, this empty response could clear the warning.
        mock_client.async_get_emergencies_by_state.return_value = {
            "emergencies": [],
            "features": [],
        }
        hass.states.async_set(person, person_state, {"latitude": latitude, "longitude": longitude})
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert coordinator.last_update_success
        data = coordinator.data
        assert not data.location_available
        assert data.feed_incomplete
        assert data.inside_emergency_warning
        assert data.containing_incidents == previous.containing_incidents
        assert data.incidents == previous.incidents
        assert data.notification_incident is None
        assert data.last_successful_feed_check == previous.last_successful_feed_check
        assert coordinator._seen_incidents == history
        assert coordinator._previous_containment_state == containment
        mock_client.async_get_emergencies_by_state.assert_not_awaited()
        coordinator._store.async_save.assert_not_awaited()
        assert not events

        # Recover at the same location. Do not treat the existing warning as a new notice.
        mock_client.async_get_emergencies_by_state.return_value = (
            api_response_with_containing_polygon
        )
        hass.states.async_set(person, "home", {"latitude": -33.8688, "longitude": 151.2093})
        await coordinator.async_refresh()
        assert coordinator.data.location_available
        assert coordinator.data.inside_emergency_warning
        assert coordinator.data.notification_incident is not None
        assert coordinator.data.notification_incident.notice_id is None

    @pytest.mark.parametrize("person_state", ["unknown", "unavailable"])
    async def test_first_poll_invalid_person_state_does_not_seed_history(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        person_state: str,
    ) -> None:
        """The first poll without a valid source does not establish an initial baseline."""
        hass.states.async_set(
            "person.john", person_state, {"latitude": -33.8688, "longitude": 151.2093}
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={"emergencies": [], "features": []}
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )
        coordinator._store.async_save = AsyncMock()
        await coordinator.async_refresh()

        assert coordinator.last_update_success
        assert not coordinator.data.location_available
        assert coordinator.data.feed_incomplete
        assert coordinator.data.last_successful_feed_check is None
        assert coordinator._first_refresh
        mock_client.async_get_emergencies_by_state.assert_not_awaited()
        coordinator._store.async_save.assert_not_awaited()

    async def test_person_gps_loss_does_not_publish_exit_event(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test GPS loss preserves containment state without publishing an exit."""
        hass.states.async_set(
            "person.john",
            "home",
            {"latitude": -33.8688, "longitude": 151.2093},
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )
        events: list[Event[object]] = []

        def collect_exit(event: Event[object]) -> None:
            events.append(event)

        hass.bus.async_listen("abc_emergency_exited_polygon", collect_exit)
        await hass.async_block_till_done()
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        inside_data = await coordinator._async_update_data()
        coordinator.data = inside_data
        assert inside_data.inside_emergency_warning is True
        hass.states.async_set("person.john", "unknown", {})

        lost_data = await coordinator._async_update_data()

        assert lost_data.location_available is False
        assert lost_data.inside_emergency_warning is True
        assert lost_data.incidents
        assert lost_data.highest_alert_level == AlertLevel.EMERGENCY
        assert coordinator._previous_containment_state
        assert not events

        # The polygon fixture encloses Sydney; use coordinates outside it.
        hass.states.async_set(
            "person.john",
            "home",
            {"latitude": -36.0, "longitude": 151.8},
        )
        outside_data = await coordinator._async_update_data()
        assert outside_data.location_available is True
        assert outside_data.inside_emergency_warning is False
        await hass.async_block_till_done()
        assert len(events) == 1

    @pytest.mark.parametrize(
        ("stage", "change"),
        [
            ("fetch", "loss"),
            ("fetch", "missed_callback"),
            ("fetch", "move"),
            ("fetch", "aba"),
            ("fetch", "remove"),
            ("fetch", "tracker"),
            ("fetch", "replacement"),
            ("fetch_error", "loss"),
            ("geometry", "loss"),
            ("geometry", "aba"),
        ],
    )
    async def test_person_invalidated_before_history_keeps_last_published_warning(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
        freezer: FrozenDateTimeFactory,
        stage: str,
        change: str,
    ) -> None:
        """Do not commit a stale request even when the person returns to the old fix."""
        person = "person.john"
        fix = {
            "latitude": -33.8688,
            "longitude": 151.2093,
            "source": "device_tracker.test_gps",
            "id": "john",
        }
        hass.states.async_set(person, "home", fix)
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id=person,
        )
        events: list[Event[object]] = []
        hass.bus.async_listen("abc_emergency_exited_polygon", events.append)
        hass.bus.async_listen("abc_emergency_new_incident", events.append)
        coordinator._store.async_save = AsyncMock()
        await coordinator.async_refresh()
        previous = coordinator.data
        assert previous.inside_emergency_warning
        assert previous.notification_incident is not None
        assert previous.notification_incident.notice_id == 1
        history = dict(coordinator._seen_incidents)
        containment = dict(coordinator._previous_containment_state)
        coordinator._store.async_save.reset_mock()
        freezer.tick(delta=timedelta(days=31))

        def change_source() -> None:
            if change == "remove":
                hass.states.async_remove(person)
            elif change == "move":
                hass.states.async_set(person, "home", {**fix, "latitude": -33.86881})
            elif change == "tracker":
                hass.states.async_set(person, "home", {**fix, "source": "device_tracker.other"})
            elif change == "replacement":
                hass.states.async_set(person, "home", {**fix, "id": "other"})
            else:
                hass.states.async_set(person, "unknown", fix)
                if change == "aba":
                    hass.states.async_set(person, "home", fix)

        empty = {"emergencies": [], "features": []}
        new_warning = deepcopy(api_response_with_containing_polygon)
        new_warning["emergencies"][0]["id"] = "AUREMER-new-during-geometry"
        geometry_ran = False
        original_executor = hass.async_add_executor_job

        async def fetch(_state: str) -> dict:
            if stage == "geometry":
                return new_warning
            change_source()
            if stage == "fetch_error":
                raise ABCEmergencyConnectionError("offline")
            return empty

        async def executor_job(target, *args: object) -> object:
            nonlocal geometry_ran
            if target is coordinator_module._prepare_geometry_batch:
                geometry_ran = True
                change_source()
            return await original_executor(target, *args)

        mock_client.async_get_emergencies_by_state.side_effect = fetch
        if stage == "geometry":
            with patch.object(hass, "async_add_executor_job", side_effect=executor_job):
                await coordinator.async_refresh()
            assert geometry_ran
        elif change == "missed_callback":
            # Even if the event callback did not run, the live state disproves the fix.
            with patch.object(type(hass.bus), "async_listen", return_value=lambda: None):
                await coordinator.async_refresh()
        else:
            await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert coordinator.last_update_success
        data = coordinator.data
        assert not data.location_available
        assert data.feed_incomplete
        assert data.containing_incidents == previous.containing_incidents
        assert data.incidents == previous.incidents
        assert data.notification_incident is None
        assert data.last_successful_feed_check == previous.last_successful_feed_check
        assert coordinator._seen_incidents == history
        assert coordinator._previous_containment_state == containment
        coordinator._store.async_save.assert_not_awaited()
        assert not events

        mock_client.async_get_emergencies_by_state.side_effect = None
        hass.states.async_set(person, "home", fix)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        data = coordinator.data
        assert data.location_available
        assert data.inside_emergency_warning
        assert data.notification_incident is not None
        assert data.notification_incident.notice_id is None
        assert not events

    @pytest.mark.parametrize("interruption", ["loss", "aba", "cancel", "reload", "write_failure"])
    async def test_person_history_write_cannot_commit_invalidated_observations(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
        freezer: FrozenDateTimeFactory,
        interruption: str,
    ) -> None:
        """Pause a real Store save after writing, before the poll can commit."""
        person = "person.john"
        fix = {"latitude": -33.8688, "longitude": 151.2093}
        hass.states.async_set(person, "home", fix)
        warning = deepcopy(api_response_with_containing_polygon)
        new_id = "AUREMER-new-during-save"
        warning["emergencies"][0]["id"] = new_id
        warning["features"][0]["id"] = new_id
        warning["features"][0]["properties"]["id"] = new_id
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        def make_coordinator() -> ABCEmergencyCoordinator:
            return ABCEmergencyCoordinator(
                hass,
                mock_client,
                mock_config_entry_person,
                instance_type=INSTANCE_TYPE_PERSON,
                person_entity_id=person,
            )

        coordinator = make_coordinator()
        with patch.object(
            coordinator._store, "async_save", side_effect=coordinator_module.WriteError
        ):
            await coordinator.async_refresh()
        previous = coordinator.data
        assert previous.inside_emergency_warning
        assert previous.last_successful_feed_check is not None
        freezer.tick(delta=timedelta(minutes=5))
        history = dict(coordinator._seen_incidents)
        events: list[Event[object]] = []
        for event_type in (
            "abc_emergency_new_incident",
            "abc_emergency_entered_polygon",
            "abc_emergency_exited_polygon",
        ):
            hass.bus.async_listen(event_type, events.append)
        started = asyncio.Event()
        release = asyncio.Event()
        save = coordinator._store.async_save
        written: list[dict[str, dict[str, str] | list[str]]] = []

        async def slow_save(data: dict[str, dict[str, str] | list[str]]) -> None:
            written.append(data)
            await save(data)
            if not started.is_set():
                started.set()
                await release.wait()
                if interruption == "write_failure":
                    raise coordinator_module.WriteError("Synthetic checkpoint confirmation failure")

        mock_client.async_get_emergencies_by_state.return_value = warning
        with patch.object(coordinator._store, "async_save", side_effect=slow_save):
            poll = hass.async_create_task(coordinator.async_refresh())
            async with asyncio.timeout(5):
                await started.wait()
            if interruption == "cancel":
                poll.cancel()
            elif interruption == "reload":
                coordinator.async_invalidate_geometry_cache()
                retirement = hass.async_create_task(coordinator.async_retire_history())
                await asyncio.sleep(0)
                assert not retirement.done()
            elif interruption in {"loss", "aba", "write_failure"}:
                hass.states.async_set(person, "unknown", fix)
                if interruption == "aba":
                    hass.states.async_set(person, "home", fix)
            release.set()
            if interruption == "cancel":
                with pytest.raises(asyncio.CancelledError):
                    await poll
            else:
                await poll
            if interruption == "reload":
                await retirement
        await hass.async_block_till_done()

        assert written == [{"seen_incidents": history, "covering_ids": list(history)}]
        assert not events
        assert coordinator._seen_incidents == history
        assert coordinator.data.incidents == previous.incidents
        assert coordinator.data.last_successful_feed_check == previous.last_successful_feed_check
        assert coordinator.data.inside_emergency_warning
        if interruption in {"loss", "aba", "write_failure"}:
            assert not coordinator.data.location_available
            assert coordinator.data.feed_incomplete
        # Read actual disk from a fresh store, and prove the same warning was not
        # preemptively marked as seen by the rejected refresh.
        restarted = make_coordinator()
        await restarted.async_load_seen_incidents()
        assert restarted._seen_incidents == history
        hass.states.async_set(person, "home", fix)
        await restarted.async_refresh()
        await hass.async_block_till_done()
        assert restarted.data.last_successful_feed_check is not None
        assert restarted.data.last_successful_feed_check > previous.last_successful_feed_check
        assert new_id in restarted._seen_incidents
        new_events = [event for event in events if event.event_type == "abc_emergency_new_incident"]
        assert len(new_events) == 1

    async def test_person_refresh_can_fetch_while_previous_positive_saves(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """The next observation does not become durable or fire on ABA during an older save."""
        person = "person.john"
        fix = {"latitude": -33.8688, "longitude": 151.2093}
        hass.states.async_set(person, "home", fix)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id=person,
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={"emergencies": [], "features": []}
        )
        await coordinator.async_refresh()
        events: list[Event[dict[str, object]]] = []
        hass.bus.async_listen("abc_emergency_new_incident", events.append)
        ready = asyncio.Event()
        release = asyncio.Event()
        next_checkpoint = asyncio.Event()
        save = coordinator._store.async_save
        queue_checkpoint = coordinator._queue_person_history_checkpoint
        checkpoints = 0
        first_id = api_response_with_containing_polygon["emergencies"][0]["id"]
        second_id = "AUREMER-second-while-first-saves"
        second_warning = deepcopy(api_response_with_containing_polygon)
        second_warning["emergencies"][0]["id"] = second_id
        second_warning["features"][0]["id"] = second_id
        second_warning["features"][0]["properties"]["id"] = second_id

        async def save_with_pause(data: dict[str, dict[str, str] | list[str]]) -> None:
            if not ready.is_set():
                assert set(data["seen_incidents"]) == {first_id}
                ready.set()
                await release.wait()
            await save(data)

        def queue_with_signal() -> asyncio.Task[None]:
            nonlocal checkpoints
            checkpoints += 1
            task = queue_checkpoint()
            if checkpoints == 2:
                next_checkpoint.set()
            return task

        mock_client.async_get_emergencies_by_state.return_value = (
            api_response_with_containing_polygon
        )
        with (
            patch.object(coordinator._store, "async_save", side_effect=save_with_pause),
            patch.object(
                coordinator, "_queue_person_history_checkpoint", side_effect=queue_with_signal
            ),
        ):
            first = hass.async_create_task(coordinator.async_refresh())
            async with asyncio.timeout(5):
                await ready.wait()
                assert coordinator.data.inside_emergency_warning
                mock_client.async_get_emergencies_by_state.return_value = second_warning
                # Current Core holds its manual-refresh debouncer lock until
                # the public call returns; scheduled refresh uses this path.
                second = hass.async_create_task(coordinator._async_refresh(scheduled=True))
                await next_checkpoint.wait()
                hass.states.async_set(person, "unknown", fix)
                hass.states.async_set(person, "home", fix)
                release.set()
                await asyncio.gather(first, second)

        await hass.async_block_till_done()
        assert not coordinator.data.location_available
        assert coordinator.data.inside_emergency_warning
        assert set(coordinator._seen_incidents) == {first_id}
        assert [event.data["incident_id"] for event in events] == [first_id]
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert [event.data["incident_id"] for event in events] == [first_id, second_id]

    async def test_person_retirement_does_not_resurrect_removed_history(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
    ) -> None:
        """Repeated retirement cannot write after permanent removal, even after a failure."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )
        coordinator._seen_incidents["accepted"] = datetime.now(UTC).isoformat()
        save = coordinator._store.async_save
        with patch.object(
            coordinator._store, "async_save", side_effect=coordinator_module.WriteError
        ):
            await coordinator.async_remove_storage()
        with patch.object(coordinator._store, "async_save", wraps=save) as save_calls:
            await coordinator.async_retire_history()
        save_calls.assert_not_called()
        assert await coordinator._store.async_load() is None

    async def test_person_retirement_waits_for_cancelled_checkpoint_waiter(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Neither refresh nor retirement waiter cancellation releases a real write early."""
        person = "person.john"
        hass.states.async_set(person, "home", {"latitude": -33.8688, "longitude": 151.2093})
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id=person,
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )
        started = asyncio.Event()
        release = asyncio.Event()
        save = coordinator._store.async_save

        async def blocked_save(data: dict[str, dict[str, str] | list[str]]) -> None:
            started.set()
            await release.wait()
            await save(data)

        with patch.object(coordinator._store, "async_save", side_effect=blocked_save):
            poll = hass.async_create_task(coordinator.async_refresh())
            async with asyncio.timeout(5):
                await started.wait()
                assert coordinator.data.inside_emergency_warning
                poll.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await poll
                coordinator.async_invalidate_geometry_cache()
                retire = hass.async_create_task(coordinator.async_retire_history())
                await asyncio.sleep(0)
                retire.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await retire
                remove = hass.async_create_task(coordinator.async_remove_storage())
                await asyncio.sleep(0)
                assert not remove.done()
                release.set()
                await remove
        await hass.async_block_till_done()
        assert await coordinator._store.async_load() is None
        assert coordinator._seen_incidents == coordinator._persisted_seen_incidents

    @pytest.mark.parametrize("fetch_outcome", ["success", "cancel", "error"])
    async def test_person_source_listener_cleanup_ignores_unrelated_updates(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
        fetch_outcome: str,
    ) -> None:
        """No listener outlives a poll, and irrelevant attributes cannot starve it."""
        person = "person.john"
        fix = {"latitude": -33.8688, "longitude": 151.2093}
        hass.states.async_set(person, "home", fix)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id=person,
        )
        before = hass.bus.async_listeners().get("state_changed", 0)
        started = asyncio.Event()
        release = asyncio.Event()

        async def fetch(_state: str) -> dict:
            hass.states.async_set("person.other", "unknown", fix)
            hass.states.async_set(person, "work", {**fix, "friendly_name": "Changed"})
            started.set()
            await release.wait()
            if fetch_outcome == "error":
                raise ABCEmergencyConnectionError("offline")
            return api_response_with_containing_polygon

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fetch)
        pending = hass.async_create_task(coordinator._async_update_data())
        await started.wait()
        assert hass.bus.async_listeners().get("state_changed", 0) == before + 1
        if fetch_outcome == "cancel":
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
        else:
            release.set()
            if fetch_outcome == "error":
                with pytest.raises(UpdateFailed, match="Connection error"):
                    await pending
            else:
                data = await pending
                assert data.location_available
                assert data.inside_emergency_warning
        assert hass.bus.async_listeners().get("state_changed", 0) == before

    async def test_point_geometry_no_containment(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Test Point geometry (no polygon) cannot contain the monitored point."""
        response = {
            "emergencies": [
                {
                    "id": "AUREMER-point-only",
                    "headline": "Point Fire",
                    "to": "/emergency/warning/AUREMER-point-only",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:34:00+00:00",
                        "formattedTime": "4:34:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Fire"},
                    "cardBody": {
                        "type": "Structure Fire",
                        "size": None,
                        "status": "Under control",
                        "source": "FRNSW",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "Point",
                        "coordinates": [151.2093, -33.8688],  # At the monitored location
                    },
                }
            ],
            "features": [],
            "mapBound": [[150.0, -35.0], [152.0, -32.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        # Point geometry has no polygon, so contains_point should be False
        assert data.incidents[0].contains_point is False
        assert data.incidents[0].has_polygon is False
        assert data.inside_polygon is False

    async def test_containment_with_no_incidents(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        empty_api_response: dict,
    ) -> None:
        """Test containment fields are properly initialized with no incidents."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty_api_response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        assert data.inside_polygon is False
        assert data.inside_emergency_warning is False
        assert data.inside_watch_and_act is False
        assert data.inside_advice is False
        assert data.containing_incidents == []
        assert data.highest_containing_alert_level == ""


class TestCoordinatorDataContainmentFields:
    """Test CoordinatorData containment field defaults and types."""

    def test_coordinator_data_containment_defaults(self) -> None:
        """Test CoordinatorData has correct containment field defaults."""
        data = CoordinatorData()

        # New containment fields should have proper defaults
        assert data.containing_incidents == []
        assert data.inside_polygon is False
        assert data.inside_emergency_warning is False
        assert data.inside_watch_and_act is False
        assert data.inside_advice is False
        assert data.highest_containing_alert_level == ""


class TestEmergencyIncidentContainsPointField:
    """Test EmergencyIncident contains_point field."""

    def test_emergency_incident_contains_point_default(self) -> None:
        """Test EmergencyIncident.contains_point defaults to None."""
        from custom_components.abcemergency.models import Coordinate

        incident = EmergencyIncident(
            id="test",
            headline="Test",
            alert_level="minor",
            alert_text="",
            event_type="Test",
            event_icon="other",
            status=None,
            size=None,
            source="Test",
            location=Coordinate(latitude=-33.0, longitude=151.0),
            updated=datetime.now(),
        )

        # Default should be None (not yet checked)
        assert incident.contains_point is None

    def test_emergency_incident_contains_point_can_be_set(self) -> None:
        """Test EmergencyIncident.contains_point can be set to True/False."""
        from custom_components.abcemergency.models import Coordinate

        incident = EmergencyIncident(
            id="test",
            headline="Test",
            alert_level="minor",
            alert_text="",
            event_type="Test",
            event_icon="other",
            status=None,
            size=None,
            source="Test",
            location=Coordinate(latitude=-33.0, longitude=151.0),
            updated=datetime.now(),
            contains_point=True,
        )

        assert incident.contains_point is True


class TestContainmentEvents:
    """Test containment event firing for enter/exit/inside polygon."""

    @pytest.fixture
    def polygon_near_sydney(self) -> list[list[list[float]]]:
        """Create a small polygon near Sydney that contains the test point."""
        # Sydney coords: -33.8688, 151.2093
        # Create a box around Sydney
        return [
            [
                [151.15, -33.92],  # SW
                [151.25, -33.92],  # SE
                [151.25, -33.82],  # NE
                [151.15, -33.82],  # NW
                [151.15, -33.92],  # Close the ring
            ]
        ]

    @pytest.fixture
    def polygon_away_from_sydney(self) -> list[list[list[float]]]:
        """Create a polygon that doesn't contain the test point."""
        # Far away from Sydney
        return [
            [
                [150.0, -34.5],
                [150.1, -34.5],
                [150.1, -34.4],
                [150.0, -34.4],
                [150.0, -34.5],
            ]
        ]

    @pytest.fixture
    def api_response_with_containing_polygon(
        self, polygon_near_sydney: list[list[list[float]]]
    ) -> dict:
        """Create API response with an incident polygon containing the monitored point."""
        return {
            "emergencies": [
                {
                    "id": "incident-inside",
                    "headline": "Bushfire Inside Zone",
                    "to": "/emergency/warning/incident-inside",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2024-01-15T01:00:00+00:00",
                        "formattedTime": "12:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2024-01-15T01:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "Large",
                        "status": "Going",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "Polygon",
                        "coordinates": polygon_near_sydney,
                    },
                }
            ],
            "features": [],
        }

    @pytest.fixture
    def api_response_with_non_containing_polygon(
        self, polygon_away_from_sydney: list[list[list[float]]]
    ) -> dict:
        """Create API response with an incident polygon NOT containing the monitored point."""
        return {
            "emergencies": [
                {
                    "id": "incident-outside",
                    "headline": "Bushfire Outside Zone",
                    "to": "/emergency/warning/incident-outside",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2024-01-15T01:00:00+00:00",
                        "formattedTime": "12:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2024-01-15T01:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "Large",
                        "status": "Going",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "Polygon",
                        "coordinates": polygon_away_from_sydney,
                    },
                }
            ],
            "features": [],
        }

    async def test_entered_polygon_event_fired_when_entering(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_non_containing_polygon: dict,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test abc_emergency_entered_polygon event fires when entering polygon."""
        # Set up to start outside, then move inside
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                api_response_with_non_containing_polygon,  # First refresh - outside
                api_response_with_containing_polygon,  # Second refresh - inside
            ]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        # Track fired events
        entered_events: list = []

        def capture_entered_event(event) -> None:
            entered_events.append(event)

        hass.bus.async_listen("abc_emergency_entered_polygon", capture_entered_event)

        # First refresh - outside polygon
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(entered_events) == 0  # No enter event on first refresh

        # Second refresh - now inside polygon
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(entered_events) == 1

        # Verify event data
        event_data = entered_events[0].data
        assert event_data["incident_id"] == "incident-inside"
        assert event_data["headline"] == "Bushfire Inside Zone"
        assert event_data["alert_level"] == "severe"
        assert event_data["instance_type"] == "zone"
        assert event_data["warning_url"].endswith("/emergency/warning/incident-inside")

    async def test_concurrent_person_refresh_preserves_unknown_location_availability(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        empty_api_response: dict,
    ) -> None:
        """A queued person poll sees lost GPS rather than stale available data."""
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty_api_response)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_person.entry_id] = coordinator
        await coordinator.async_refresh()
        started = hass.loop.create_future()
        release = hass.loop.create_future()
        original_fetch = coordinator._update_person_mode

        async def delayed_person_update() -> CoordinatorData:
            if not started.done():
                started.set_result(None)
                await release
            return await original_fetch()

        with patch.object(coordinator, "_update_person_mode", side_effect=delayed_person_update):
            old_poll = hass.async_create_task(coordinator.async_refresh())
            await started
            hass.states.async_set("person.john", "unknown", {})
            next_poll = hass.async_create_task(coordinator.async_refresh())
            release.set_result(None)
            await asyncio.gather(old_poll, next_poll)
        await hass.async_block_till_done()
        assert coordinator.data is not None
        assert coordinator.data.location_available is False
        assert coordinator.data.feed_complete is False
        assert coordinator.data.notification_incident is None

    async def test_refresh_after_unload_returns_unavailable(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """A refresh queued before unload rechecks validity after locking."""
        from custom_components.abcemergency import async_unload_entry

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        await coordinator._refresh_lock.acquire()
        with patch.object(hass.config_entries, "async_unload_platforms", return_value=True):
            pending = hass.async_create_task(coordinator._async_update_data())
            await asyncio.sleep(0)
            assert await async_unload_entry(hass, mock_config_entry_zone)
            coordinator._refresh_lock.release()
            result = await pending
        assert result.location_available is False

    async def test_unload_during_store_save_suppresses_containment_events(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Containment events are suppressed if unload occurs during seen save."""
        from custom_components.abcemergency import async_unload_entry

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        coordinator._first_refresh = False
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )
        entered_events: list[Event] = []
        hass.bus.async_listen("abc_emergency_entered_polygon", entered_events.append)
        save_started = hass.loop.create_future()
        save_release = hass.loop.create_future()

        async def blocked_save(data: object) -> None:
            save_started.set_result(None)
            await save_release

        coordinator._store.async_save = blocked_save
        with patch.object(hass.config_entries, "async_unload_platforms", return_value=True):
            pending = hass.async_create_task(coordinator._async_update_data())
            await save_started
            assert await async_unload_entry(hass, mock_config_entry_zone)
            save_release.set_result(None)
            result = await pending
        await hass.async_block_till_done()
        assert result.containing_incidents
        assert not entered_events
        assert not coordinator._previous_containment_state

    async def test_concurrent_async_refresh_serializes_incomplete_feed_state(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """A delayed incomplete poll cannot overwrite newer complete data."""
        lat, lon = -37.10359805304484, 144.11629199981692
        empty_response = TestIssue122OverlappingStateBoxes._response("vic", [], [])
        started = hass.loop.create_future()
        release = hass.loop.create_future()

        async def delayed_failure(state: str) -> dict:
            if not started.done():
                started.set_result(None)
                await release
                raise ABCEmergencyConnectionError("old poll failure")
            return {**empty_response, "stateName": state}

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=delayed_failure)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=lat,
            longitude=lon,
        )
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        older = hass.async_create_task(coordinator.async_refresh())
        await started
        newer = hass.async_create_task(coordinator.async_refresh())
        release.set_result(None)
        await asyncio.gather(older, newer)
        await hass.async_block_till_done()
        assert coordinator.data is not None
        assert coordinator.data.feed_complete is True
        assert coordinator.data.nearby_count == 0
        assert coordinator._last_feed_incomplete is False

    async def test_superseded_refresh_does_not_emit_false_exit(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_containing_polygon: dict,
        api_response_with_non_containing_polygon: dict,
    ) -> None:
        """Older superseded poll returns data without changing state or cache."""
        # Set up to start inside, then move outside
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_non_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        # Track fired events
        exited_events: list = []

        def capture_exited_event(event) -> None:
            exited_events.append(event)

        hass.bus.async_listen("abc_emergency_exited_polygon", capture_exited_event)

        # First refresh - establish real containing baseline.
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_non_containing_polygon
        )
        assert coordinator._previous_containment_state
        assert len(exited_events) == 0

        # Older fetch is outside; the newer fetch still contains the incident.
        responses = iter(
            [api_response_with_non_containing_polygon, api_response_with_containing_polygon]
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=lambda *args: next(responses)
        )
        started = threading.Event()
        release = threading.Event()
        loop = hass.loop
        coordinator.hass.async_add_executor_job = lambda target, *args: loop.run_in_executor(
            None, target, *args
        )
        original_prepare = coordinator_module._prepare_geometry_batch
        prepare_calls = 0

        def blocking_prepare(batch: list[EmergencyIncident]) -> None:
            nonlocal prepare_calls
            prepare_calls += 1
            if prepare_calls == 1:
                started.set()
                assert release.wait(timeout=5)
            original_prepare(batch)

        # Launch the older outside snapshot, then a newer containing snapshot.
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        with patch(
            "custom_components.abcemergency.coordinator._prepare_geometry_batch",
            side_effect=blocking_prepare,
        ):
            pending = hass.async_create_task(coordinator.async_refresh())
            await hass.async_add_executor_job(started.wait, 5)
            second = hass.async_create_task(coordinator.async_refresh())
            release.set()
            await asyncio.gather(pending, second)
        await hass.async_block_till_done()
        assert coordinator.data is not None
        assert coordinator.data.containing_incidents
        assert coordinator._previous_containment_state
        assert coordinator._prepared_geometry_by_id
        assert len(exited_events) == 1

        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )
        stale_data = replace(coordinator.data, geometry_generation=-1)
        with (
            patch.object(coordinator, "_update_zone_mode", new=AsyncMock(return_value=stale_data)),
            patch.object(coordinator, "_handle_new_incident_detection", new=AsyncMock()),
        ):
            stale_generation_result = await coordinator._async_update_data_serialized()
        assert stale_generation_result.containing_incidents

    async def test_entered_event_warning_url_none_without_warning_path(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_non_containing_polygon: dict,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test entered event carries warning_url None when the incident has no warning path."""
        api_response_with_containing_polygon["emergencies"][0].pop("to")
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                api_response_with_non_containing_polygon,
                api_response_with_containing_polygon,
            ]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        entered_events: list = []
        hass.bus.async_listen("abc_emergency_entered_polygon", lambda e: entered_events.append(e))

        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(entered_events) == 1
        assert entered_events[0].data["incident_id"] == "incident-inside"
        assert entered_events[0].data["warning_url"] is None

    async def test_inside_polygon_event_fired_each_update(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test abc_emergency_inside_polygon event fires on each update while inside."""
        # Always inside
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        # Track fired events
        inside_events: list = []

        def capture_inside_event(event) -> None:
            inside_events.append(event)

        hass.bus.async_listen("abc_emergency_inside_polygon", capture_inside_event)

        # First refresh - inside but shouldn't fire yet (first load)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(inside_events) == 0

        # Second refresh - should fire inside event
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(inside_events) == 1
        assert inside_events[0].data["warning_url"].endswith("/emergency/warning/incident-inside")

        # Third refresh - should fire again
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(inside_events) == 2

    async def test_no_containment_events_on_first_load(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test that no containment events fire on first data load."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        # Track all containment events
        entered_events: list = []
        inside_events: list = []

        hass.bus.async_listen("abc_emergency_entered_polygon", lambda e: entered_events.append(e))
        hass.bus.async_listen("abc_emergency_inside_polygon", lambda e: inside_events.append(e))

        # First refresh - no events should fire
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(entered_events) == 0
        assert len(inside_events) == 0

    async def test_state_mode_no_containment_events(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test that state mode does not fire containment events."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        # Track all containment events
        all_events: list = []

        hass.bus.async_listen("abc_emergency_entered_polygon", lambda e: all_events.append(e))
        hass.bus.async_listen("abc_emergency_inside_polygon", lambda e: all_events.append(e))
        hass.bus.async_listen("abc_emergency_exited_polygon", lambda e: all_events.append(e))

        # Multiple refreshes - no containment events for state mode
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(all_events) == 0

    async def test_entered_event_includes_monitored_location(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_non_containing_polygon: dict,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test entered event includes monitored location coordinates."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                api_response_with_non_containing_polygon,
                api_response_with_containing_polygon,
            ]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        entered_events: list = []
        hass.bus.async_listen("abc_emergency_entered_polygon", lambda e: entered_events.append(e))

        await coordinator.async_refresh()  # Outside
        await hass.async_block_till_done()
        await coordinator.async_refresh()  # Inside
        await hass.async_block_till_done()

        assert len(entered_events) == 1
        event_data = entered_events[0].data
        assert event_data["monitored_latitude"] == -33.8688
        assert event_data["monitored_longitude"] == 151.2093

    async def test_exited_event_works_when_incident_cleared(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test exit event fires with incident details even when incident is cleared."""
        # First inside, then incident disappears completely
        empty_response = {"emergencies": [], "features": []}
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                api_response_with_containing_polygon,  # First refresh - inside
                empty_response,  # Second refresh - incident gone
            ]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        exited_events: list = []
        hass.bus.async_listen("abc_emergency_exited_polygon", lambda e: exited_events.append(e))

        await coordinator.async_refresh()  # Inside
        await hass.async_block_till_done()
        await coordinator.async_refresh()  # Incident gone
        await hass.async_block_till_done()

        assert len(exited_events) == 1
        # Event should still have incident details from cache
        event_data = exited_events[0].data
        assert event_data["incident_id"] == "incident-inside"
        assert event_data["headline"] == "Bushfire Inside Zone"

    async def test_entered_event_data_structure(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        api_response_with_non_containing_polygon: dict,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test that entered event has all expected data fields."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                api_response_with_non_containing_polygon,
                api_response_with_containing_polygon,
            ]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        entered_events: list = []
        hass.bus.async_listen("abc_emergency_entered_polygon", lambda e: entered_events.append(e))

        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(entered_events) == 1
        event_data = entered_events[0].data

        # Verify all expected fields are present
        expected_fields = [
            "config_entry_id",
            "instance_name",
            "instance_type",
            "incident_id",
            "headline",
            "event_type",
            "event_icon",
            "alert_level",
            "alert_text",
            "latitude",
            "longitude",
            "monitored_latitude",
            "monitored_longitude",
            "status",
            "source",
            "updated",
        ]

        for field in expected_fields:
            assert field in event_data, f"Missing field: {field}"


class TestContainmentEventsPersonMode:
    """Test containment events in person mode."""

    @pytest.fixture
    def polygon_near_sydney(self) -> list[list[list[float]]]:
        """Create a small polygon near Sydney."""
        return [
            [
                [151.15, -33.92],
                [151.25, -33.92],
                [151.25, -33.82],
                [151.15, -33.82],
                [151.15, -33.92],
            ]
        ]

    @pytest.fixture
    def api_response_with_containing_polygon(
        self, polygon_near_sydney: list[list[list[float]]]
    ) -> dict:
        """Create API response with containing polygon."""
        return {
            "emergencies": [
                {
                    "id": "incident-person-inside",
                    "headline": "Flood Near Person",
                    "to": "/emergency/warning/incident-person-inside",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency Warning",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2024-01-15T03:00:00+00:00",
                        "formattedTime": "2:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2024-01-15T03:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "weather", "labelText": "Flood"},
                    "cardBody": {
                        "type": "Flood",
                        "size": None,
                        "status": "Active",
                        "source": "NSW SES",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "Polygon",
                        "coordinates": polygon_near_sydney,
                    },
                }
            ],
            "features": [],
        }

    async def test_person_mode_entered_event_when_person_moves_into_polygon(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test person mode fires entered event when person moves into polygon."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        # Create person entity states
        hass.states.async_set(
            "person.troy",
            "home",
            {
                "latitude": -34.0,  # Outside polygon
                "longitude": 151.0,
            },
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.troy",
        )

        entered_events: list = []
        hass.bus.async_listen("abc_emergency_entered_polygon", lambda e: entered_events.append(e))

        # First refresh - outside
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(entered_events) == 0

        # Move person into polygon
        hass.states.async_set(
            "person.troy",
            "home",
            {
                "latitude": -33.87,  # Inside polygon
                "longitude": 151.2,
            },
        )

        # Second refresh - now inside
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(entered_events) == 1
        assert entered_events[0].data["instance_type"] == "person"

    async def test_person_mode_no_exit_when_location_unknown(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        api_response_with_containing_polygon: dict,
    ) -> None:
        """Test no exit event fires when person location becomes unknown."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=api_response_with_containing_polygon
        )

        # Start with known location inside polygon
        hass.states.async_set(
            "person.troy",
            "home",
            {
                "latitude": -33.87,
                "longitude": 151.2,
            },
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.troy",
        )

        exited_events: list = []
        hass.bus.async_listen("abc_emergency_exited_polygon", lambda e: exited_events.append(e))

        # First refresh - inside
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Make location unknown
        hass.states.async_set("person.troy", "unknown", {})

        # Second refresh - location unknown
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Should NOT fire exit event when location becomes unknown
        assert len(exited_events) == 0


class TestContainmentEventEdgeCases:
    """Test containment event edge cases including polygon changes and severity changes.

    These tests verify the refactored containment tracking that tracks actual
    containment state rather than just incident IDs. This enables detection of:
    - Polygon expansion (incident existed but wasn't containing, now is)
    - Polygon contraction (incident was containing, still exists but isn't)
    - Severity changes (alert level changed while inside polygon)
    """

    @pytest.fixture
    def polygon_containing_sydney(self) -> list[list[list[float]]]:
        """Create a polygon that contains Sydney coordinates (-33.8688, 151.2093)."""
        return [
            [
                [151.15, -33.92],
                [151.25, -33.92],
                [151.25, -33.82],
                [151.15, -33.82],
                [151.15, -33.92],
            ]
        ]

    @pytest.fixture
    def polygon_not_containing_sydney(self) -> list[list[list[float]]]:
        """Create a polygon that does NOT contain Sydney coordinates."""
        return [
            [
                [150.00, -34.50],
                [150.10, -34.50],
                [150.10, -34.40],
                [150.00, -34.40],
                [150.00, -34.50],
            ]
        ]

    def _create_api_response(
        self,
        incident_id: str,
        polygon: list[list[list[float]]],
        alert_level: str = "severe",
        alert_text: str = "Watch and Act",
    ) -> dict:
        """Create API response with specified polygon and alert level."""
        return {
            "emergencies": [
                {
                    "id": incident_id,
                    "headline": f"Test Incident {incident_id}",
                    "to": f"/emergency/warning/{incident_id}",
                    "alertLevelInfoPrepared": {
                        "text": alert_text,
                        "level": alert_level,
                        "style": alert_level,
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2024-01-15T01:00:00+00:00",
                        "formattedTime": "12:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2024-01-15T01:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "Large",
                        "status": "Going",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "Polygon",
                        "coordinates": polygon,
                    },
                }
            ],
            "features": [],
        }

    async def test_untiered_hazard_transition_does_not_claim_false_deescalation(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Unknown AWS tier cannot be ranked as a severity downgrade or upgrade."""
        baseline = self._create_api_response(
            "untiered-transition", polygon_containing_sydney, "extreme", "Emergency Warning"
        )
        emergency = self._create_api_response(
            "untiered-transition", polygon_containing_sydney, "extreme", ""
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=[baseline, emergency])
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert events == []

    async def test_issuer_candidate_must_repeat_same_identity(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """A→B→C→C confirms only C and does not create cross-issuer events."""

        def response(issuer: str, text: str, timestamp: str) -> dict:
            result = self._create_api_response(
                "issuer-sequence",
                polygon_containing_sydney,
                "extreme" if text == "Emergency Warning" else "moderate",
                text,
            )
            result["emergencies"][0]["cardBody"]["source"] = issuer
            result["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = timestamp
            return result

        snapshots = [
            response("Agency A", "Advice", "2024-01-15T01:00:00+00:00"),
            response("Agency B", "Emergency Warning", "2024-01-15T02:00:00+00:00"),
            response("Agency C", "Advice", "2024-01-15T03:00:00+00:00"),
            response("Agency C", "Emergency Warning", "2024-01-15T04:00:00+00:00"),
        ]
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=snapshots)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in snapshots:
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert events == []

    async def test_first_official_warning_after_untiered_observation_emits_positive(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """A genuinely new official warning stays visible after untiered data."""
        untiered = self._create_api_response(
            "new-official-warning", polygon_containing_sydney, "extreme", ""
        )
        warning = self._create_api_response(
            "new-official-warning", polygon_containing_sydney, "extreme", "Emergency Warning"
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=[untiered, warning])
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(events) == 1
        assert events[0].data["escalated"] is True
        assert events[0].data["previous_official_warning_tier"] is None
        assert events[0].data["new_official_warning_tier"] == "Emergency Warning"

    @pytest.mark.parametrize("identity_change", ["issuer", "event_type", "older_timestamp"])
    async def test_severity_transition_requires_continuous_incident_identity(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
        identity_change: str,
    ) -> None:
        """Changed issuer/type or older update cannot inherit prior tier direction."""
        previous = self._create_api_response(
            "identity-transition", polygon_containing_sydney, "moderate", "Advice"
        )
        current = self._create_api_response(
            "identity-transition", polygon_containing_sydney, "extreme", "Emergency Warning"
        )
        if identity_change == "issuer":
            current["emergencies"][0]["cardBody"]["source"] = "Different Agency"
        elif identity_change == "event_type":
            current["emergencies"][0]["eventLabelPrepared"]["labelText"] = "Flood"
            current["emergencies"][0]["cardBody"]["type"] = "Flood"
        else:
            current["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = (
                "2024-01-14T01:00:00+00:00"
            )
            current["emergencies"][0]["emergencyTimestampPrepared"]["date"] = (
                "2024-01-14T01:00:00+00:00"
            )
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=[previous, current])
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert events == []

    @pytest.mark.parametrize("escalating", [True, False])
    @pytest.mark.parametrize("next_time", ["03", "06"])
    async def test_undated_gap_before_dated_severity_change(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
        escalating: bool,
        next_time: str,
    ) -> None:
        """An undated repeat must neither erase time evidence nor invent a date."""

        def response(emergency: bool, hour: str | None) -> dict:
            result = self._create_api_response(
                "gap",
                polygon_containing_sydney,
                "extreme" if emergency else "moderate",
                "Emergency Warning" if emergency else "Advice",
            )
            card = result["emergencies"][0]
            if hour is None:
                card.pop("emergencyTimestampPrepared")
            else:
                card["emergencyTimestampPrepared"]["updatedTime"] = f"2024-01-15T{hour}:00:00Z"
            return result

        readings = [
            (not escalating, "05"),
            (not escalating, None),
            (not escalating, None),
            (escalating, next_time),
            (not escalating, "07"),
            (escalating, "08"),
        ]
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[response(level, hour) for level, hour in readings]
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen("abc_emergency_containment_severity_changed", events.append)
        for level, hour in readings:
            await coordinator.async_refresh()
            await hass.async_block_till_done()
            assert coordinator.last_update_success
            (live,) = coordinator.data.containing_incidents
            assert live.official_warning_tier == ("Emergency Warning" if level else "Advice")
            assert (live.updated is None) == (hour is None)
        expected = [("08", escalating)]
        if next_time == "06":
            expected = [("06", escalating), ("07", not escalating), *expected]
        assert [
            (event.data["updated"][11:13], event.data["escalated"]) for event in events
        ] == expected

    @pytest.mark.parametrize(
        ("start_text", "stale_text", "fresh_text", "recovery_text", "direction"),
        [
            (
                "Emergency Warning",
                "Advice",
                "Emergency Warning",
                "Advice",
                False,
            ),
            (
                "Advice",
                "Emergency Warning",
                "Advice",
                "Emergency Warning",
                True,
            ),
        ],
    )
    async def test_timestamp_rollback_stays_quarantined_until_fresh_baseline(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
        start_text: str,
        stale_text: str,
        fresh_text: str,
        recovery_text: str,
        direction: bool,
    ) -> None:
        """Repeated rollback cannot regain a false direction; fresh baseline recovers."""

        def response(text: str, timestamp: str) -> dict:
            result = self._create_api_response(
                "timestamp-watermark",
                polygon_containing_sydney,
                "extreme" if text == "Emergency Warning" else "moderate",
                text,
            )
            result["emergencies"][0]["emergencyTimestampPrepared"]["date"] = timestamp
            result["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = timestamp
            return result

        snapshots = [
            response(start_text, "2024-01-15T05:00:00+00:00"),
            response(stale_text, "2024-01-15T03:00:00+00:00"),
            response(recovery_text, "2024-01-15T01:00:00+00:00"),
            response(fresh_text, "2024-01-15T04:00:00+00:00"),
            response(recovery_text, "2024-01-15T05:00:00+00:00"),
            response(fresh_text, "2024-01-15T06:00:00+00:00"),
            response(recovery_text, "2024-01-15T07:00:00+00:00"),
        ]
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=snapshots)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in snapshots:
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert len(events) == 1
        assert events[0].data["updated"] == "2024-01-15T07:00:00+00:00"
        assert events[0].data["escalated"] is direction

    @pytest.mark.parametrize(
        ("start_text", "rollback_text", "final_text"),
        [
            ("Emergency Warning", "Advice", "Emergency Warning"),
            ("Advice", "Emergency Warning", "Advice"),
        ],
    )
    async def test_rollback_recovery_waits_for_complete_feed(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
        start_text: str,
        rollback_text: str,
        final_text: str,
    ) -> None:
        """An incomplete newer observation cannot clear rollback quarantine."""

        def response(text: str, timestamp: str, *, incomplete: bool = False) -> dict:
            result = self._create_api_response(
                "rollback-partial",
                polygon_containing_sydney,
                "extreme" if text == "Emergency Warning" else "moderate",
                text,
            )
            result["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = timestamp
            if incomplete:
                result["emergencies"].append({"id": "unparseable-record"})
            return result

        snapshots = [
            response(start_text, "2024-01-15T03:00:00+00:00"),
            response(rollback_text, "2024-01-15T01:00:00+00:00"),
            {"emergencies": [{"id": "unparseable-record"}], "features": []},
            response(rollback_text, "2024-01-15T04:00:00+00:00", incomplete=True),
            response(final_text, "2024-01-15T05:00:00+00:00"),
        ]
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=snapshots)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in snapshots:
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert events == []

    async def test_identity_candidate_recovery_waits_for_complete_feed(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """An incomplete repeated identity cannot establish candidate baseline."""

        def response(issuer: str, text: str, timestamp: str, *, incomplete: bool = False) -> dict:
            result = self._create_api_response(
                "identity-partial",
                polygon_containing_sydney,
                "extreme" if text == "Emergency Warning" else "moderate",
                text,
            )
            result["emergencies"][0]["cardBody"]["source"] = issuer
            result["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = timestamp
            if incomplete:
                result["emergencies"].append({"id": "unparseable-record"})
            return result

        snapshots = [
            response("Agency A", "Advice", "2024-01-15T01:00:00+00:00"),
            response("Agency B", "Emergency Warning", "2024-01-15T02:00:00+00:00"),
            response("Agency B", "Emergency Warning", "2024-01-15T03:00:00+00:00", incomplete=True),
            response("Agency B", "Advice", "2024-01-15T04:00:00+00:00", incomplete=True),
            response("Agency B", "Advice", "2024-01-15T05:00:00+00:00"),
        ]
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=snapshots)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in snapshots:
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert events == []

    async def test_partial_feed_still_emits_positive_severity_transition(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Incomplete unrelated records do not suppress positive severity changes."""

        def response(text: str, timestamp: str, *, incomplete: bool = False) -> dict:
            result = self._create_api_response(
                "positive-partial",
                polygon_containing_sydney,
                "extreme" if text == "Emergency Warning" else "moderate",
                text,
            )
            result["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = timestamp
            if incomplete:
                result["emergencies"].append({"id": "unparseable-record"})
            return result

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                response("Advice", "2024-01-15T01:00:00+00:00"),
                response("Emergency Warning", "2024-01-15T02:00:00+00:00", incomplete=True),
            ]
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in range(2):
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert len(events) == 1
        assert events[0].data["escalated"] is True

    async def test_untiered_fresh_timestamp_keeps_tier_gap_semantics(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """A fresh untiered snapshot must not erase a previous known-tier gap."""

        def response(level: str, text: str, timestamp: str) -> dict:
            result = self._create_api_response(
                "untiered-fresh", polygon_containing_sydney, level, text
            )
            result["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = timestamp
            return result

        warning = response("extreme", "Emergency Warning", "2024-01-15T05:00:00+00:00")
        rollback = response("moderate", "Advice", "2024-01-15T01:00:00+00:00")
        untiered = response("minor", "", "2024-01-15T06:00:00+00:00")
        restored = response("extreme", "Emergency Warning", "2024-01-15T07:00:00+00:00")
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[warning, rollback, untiered, restored]
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in range(4):
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert events == []

    @pytest.mark.parametrize("timestamp", ["2024-01-15T03:00:00+00:00", None])
    async def test_rollback_quarantine_requires_strictly_newer_timestamp(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
        timestamp: str | None,
    ) -> None:
        """Equal or absent timestamps cannot clear a poisoned direction baseline."""

        def response(text: str, value: str | None) -> dict:
            result = self._create_api_response(
                "rollback-equal",
                polygon_containing_sydney,
                "extreme" if text == "Emergency Warning" else "moderate",
                text,
            )
            if value is not None:
                result["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = value
            else:
                result["emergencies"][0]["emergencyTimestampPrepared"].pop("updatedTime")
            return result

        snapshots = [
            response("Emergency Warning", "2024-01-15T04:00:00+00:00"),
            response("Advice", "2024-01-15T02:00:00+00:00"),
            response("Advice", "2024-01-15T02:00:00+00:00"),
            response("Advice", timestamp),
        ]
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=snapshots)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in snapshots:
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert events == []

    async def test_issuer_mismatch_does_not_replace_previous_tier_before_next_poll(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """One rejected issuer observation does not become the event baseline."""
        advice = self._create_api_response(
            "issuer-watermark", polygon_containing_sydney, "moderate", "Advice"
        )
        changed_issuer = self._create_api_response(
            "issuer-watermark", polygon_containing_sydney, "extreme", "Emergency Warning"
        )
        changed_issuer["emergencies"][0]["cardBody"]["source"] = "Different Agency"
        emergency = self._create_api_response(
            "issuer-watermark", polygon_containing_sydney, "extreme", "Emergency Warning"
        )
        emergency["emergencies"][0]["cardBody"]["source"] = "Different Agency"
        emergency["emergencies"][0]["emergencyTimestampPrepared"]["date"] = (
            "2024-01-15T02:00:00+00:00"
        )
        emergency["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = (
            "2024-01-15T02:00:00+00:00"
        )
        emergency_again = self._create_api_response(
            "issuer-watermark", polygon_containing_sydney, "extreme", "Emergency Warning"
        )
        emergency_again["emergencies"][0]["cardBody"]["source"] = "Different Agency"
        emergency_again["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = (
            "2024-01-15T03:00:00+00:00"
        )
        emergency_later = self._create_api_response(
            "issuer-watermark", polygon_containing_sydney, "moderate", "Advice"
        )
        emergency_later["emergencies"][0]["cardBody"]["source"] = "Different Agency"
        emergency_later["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = (
            "2024-01-15T04:00:00+00:00"
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[advice, changed_issuer, emergency, emergency_again, emergency_later]
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in range(5):
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert len(events) == 1
        assert events[0].data["previous_alert_text"] == "Emergency Warning"
        assert events[0].data["escalated"] is False

    async def test_identity_candidate_rejected_when_timestamp_regresses(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """A stale snapshot cannot confirm a candidate issuer as the baseline."""

        def response(issuer: str, timestamp: str, text: str) -> dict:
            result = self._create_api_response(
                "issuer-stale",
                polygon_containing_sydney,
                "extreme" if text == "Emergency Warning" else "moderate",
                text,
            )
            result["emergencies"][0]["cardBody"]["source"] = issuer
            result["emergencies"][0]["emergencyTimestampPrepared"]["updatedTime"] = timestamp
            return result

        snapshots = [
            response("NSW RFS", "2024-01-15T03:00:00+00:00", "Advice"),
            response("Different Agency", "2024-01-15T04:00:00+00:00", "Emergency Warning"),
            response("Different Agency", "2024-01-15T01:00:00+00:00", "Advice"),
            response("Different Agency", "2024-01-15T05:00:00+00:00", "Emergency Warning"),
        ]
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=snapshots)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in snapshots:
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert events == []

    @pytest.mark.parametrize(
        ("warning_level", "warning_text"),
        [
            ("moderate", "Advice"),
            ("extreme", "Emergency Warning"),
        ],
    )
    async def test_new_tier_after_high_rank_untiered_observation_is_not_deescalation(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
        warning_level: str,
        warning_text: str,
    ) -> None:
        """Unclassified high feature rank cannot imply a warning reduction."""
        warning = self._create_api_response(
            "high-untiered", polygon_containing_sydney, warning_level, warning_text
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=warning)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        coordinator._first_containment_check = False
        coordinator._previous_containment_state = {
            "high-untiered": ContainmentState(
                was_containing=True,
                alert_level=AlertLevel.EMERGENCY,
                alert_text="",
                official_warning_tier=None,
                tier_continuity_unknown=False,
            )
        }
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert events == []

    async def test_initial_official_tier_after_high_hazard_only_is_positive(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """A first known official tier remains a positive issuance."""
        untiered = self._create_api_response(
            "initial-high-hazard", polygon_containing_sydney, "extreme", ""
        )
        warning = self._create_api_response(
            "initial-high-hazard", polygon_containing_sydney, "extreme", "Emergency Warning"
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=[untiered, warning])
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in range(2):
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert len(events) == 1
        assert events[0].data["escalated"] is True

    @pytest.mark.parametrize(
        ("first_tier", "last_tier"),
        [
            ("Emergency Warning", "Emergency Warning"),
            ("Advice", "Advice"),
            ("Emergency Warning", "Advice"),
        ],
    )
    async def test_unclassified_poll_breaks_tier_transition_continuity(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
        first_tier: str,
        last_tier: str,
    ) -> None:
        """An unclassified poll prevents an assumed transition on recovery."""
        api_level = {
            "Emergency Warning": "extreme",
            "Advice": "moderate",
        }
        first = self._create_api_response(
            "tier-gap", polygon_containing_sydney, api_level[first_tier], first_tier
        )
        missing = self._create_api_response("tier-gap", polygon_containing_sydney, "extreme", "")
        recovered = self._create_api_response(
            "tier-gap", polygon_containing_sydney, api_level[last_tier], last_tier
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[first, missing, missing, recovered]
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        for _ in range(4):
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert events == []

    async def test_minor_to_untiered_extreme_does_not_emit_directional_event(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """An official minor bucket is not a proven AWS tier."""
        advice = self._create_api_response(
            "unknown-axis", polygon_containing_sydney, "minor", "Advice"
        )
        extreme_hazard = self._create_api_response(
            "unknown-axis", polygon_containing_sydney, "extreme", ""
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=[advice, extreme_hazard])
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert events == []

    async def test_hazard_change_without_official_tier_change_is_suppressed(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Same-tier source hazard changes do not use the directional event."""
        advice_minor = self._create_api_response(
            "hazard-only-change", polygon_containing_sydney, "minor", "Advice"
        )
        advice_extreme = self._create_api_response(
            "hazard-only-change", polygon_containing_sydney, "extreme", "Advice"
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[advice_minor, advice_extreme]
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert events == []

    async def test_equal_official_tier_does_not_emit_deescalation_for_hazard_rise(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Equal warning tier cannot mean de-escalation even if hazard changes."""
        first = self._create_api_response(
            "equal-tier-hazard-rise", polygon_containing_sydney, "minor", "Advice"
        )
        second = self._create_api_response(
            "equal-tier-hazard-rise", polygon_containing_sydney, "extreme", "Advice"
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=[first, second])
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda event: events.append(event)
        )
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert events == []

    async def test_entered_event_fires_when_polygon_expands(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_not_containing_sydney: list[list[list[float]]],
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test entered event fires when existing incident polygon expands to contain point.

        This tests the key fix for Issue #91: when an incident's polygon changes
        from not containing to containing, the entered event should fire even
        though the incident ID already existed.
        """
        # Same incident ID, but polygon changes from not containing to containing
        response_not_containing = self._create_api_response(
            "incident-123", polygon_not_containing_sydney
        )
        response_containing = self._create_api_response("incident-123", polygon_containing_sydney)

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                response_not_containing,  # First: incident exists but doesn't contain
                response_containing,  # Second: same incident now contains (polygon expanded)
            ]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        entered_events: list = []
        hass.bus.async_listen("abc_emergency_entered_polygon", lambda e: entered_events.append(e))

        # First refresh - incident exists but doesn't contain point
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(entered_events) == 0

        # Second refresh - same incident now contains point (polygon expanded)
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Should fire entered event because containment state changed
        assert len(entered_events) == 1
        assert entered_events[0].data["incident_id"] == "incident-123"

    async def test_exited_event_fires_when_polygon_contracts(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
        polygon_not_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test exited event fires when existing incident polygon shrinks to not contain point.

        This tests the key fix for Issue #91: when an incident's polygon changes
        from containing to not containing, the exited event should fire even
        though the incident ID still exists.
        """
        # Same incident ID, but polygon changes from containing to not containing
        response_containing = self._create_api_response("incident-456", polygon_containing_sydney)
        response_not_containing = self._create_api_response(
            "incident-456", polygon_not_containing_sydney
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                response_containing,  # First: incident contains point
                response_not_containing,  # Second: same incident no longer contains
            ]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        exited_events: list = []
        hass.bus.async_listen("abc_emergency_exited_polygon", lambda e: exited_events.append(e))

        # First refresh - inside polygon (baseline)
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(exited_events) == 0

        # Second refresh - same incident but polygon no longer contains
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Should fire exited event because containment state changed
        assert len(exited_events) == 1
        assert exited_events[0].data["incident_id"] == "incident-456"

    async def test_severity_changed_event_fires_on_escalation(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test severity changed event fires when alert level escalates while inside.

        This tests Issue #92: when the severity of an incident changes from
        Advice to Emergency Warning while the point is inside, a severity
        changed event should fire.
        """
        response_advice = self._create_api_response(
            "incident-escalate",
            polygon_containing_sydney,
            alert_level="moderate",
            alert_text="Advice",
        )
        response_emergency = self._create_api_response(
            "incident-escalate",
            polygon_containing_sydney,
            alert_level="extreme",
            alert_text="Emergency Warning",
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                response_advice,  # First: Advice level
                response_emergency,  # Second: Escalated to Emergency Warning
            ]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        severity_events: list = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda e: severity_events.append(e)
        )

        # First refresh - inside at Advice level
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert len(severity_events) == 0

        # Second refresh - escalated to Emergency Warning
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(severity_events) == 1
        event_data = severity_events[0].data
        assert event_data["incident_id"] == "incident-escalate"
        assert event_data["previous_alert_level"] == "moderate"
        assert event_data["previous_alert_text"] == "Advice"
        assert event_data["new_alert_level"] == "extreme"
        assert event_data["new_alert_text"] == "Emergency Warning"
        assert event_data["escalated"] is True
        assert event_data["previous_official_warning_tier"] == "Advice"
        assert event_data["new_official_warning_tier"] == "Emergency Warning"
        assert event_data["warning_url"].endswith("/emergency/warning/incident-escalate")

    async def test_severity_changed_event_fires_on_deescalation(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test severity changed event fires when alert level de-escalates while inside.

        This tests Issue #92: when the severity decreases (e.g., Emergency Warning
        to Advice), a severity changed event should fire with escalated=False.
        """
        response_emergency = self._create_api_response(
            "incident-deescalate",
            polygon_containing_sydney,
            alert_level="extreme",
            alert_text="Emergency Warning",
        )
        response_advice = self._create_api_response(
            "incident-deescalate",
            polygon_containing_sydney,
            alert_level="moderate",
            alert_text="Advice",
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                response_emergency,  # First: Emergency Warning
                response_advice,  # Second: De-escalated to Advice
            ]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        severity_events: list = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda e: severity_events.append(e)
        )
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator

        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(severity_events) == 1
        event_data = severity_events[0].data
        assert event_data["previous_alert_level"] == "extreme"
        assert event_data["new_alert_level"] == "moderate"
        assert event_data["escalated"] is False

    async def test_no_severity_event_when_level_unchanged(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test no severity changed event when alert level is unchanged."""
        response = self._create_api_response(
            "incident-unchanged",
            polygon_containing_sydney,
            alert_level="severe",
            alert_text="Watch and Act",
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        severity_events: list = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda e: severity_events.append(e)
        )

        # Multiple refreshes with same alert level
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # No severity changed events
        assert len(severity_events) == 0

    async def test_no_severity_event_when_not_containing(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_not_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test no severity changed event for incidents not containing the point."""
        response_advice = self._create_api_response(
            "incident-outside",
            polygon_not_containing_sydney,
            alert_level="moderate",
            alert_text="Advice",
        )
        response_emergency = self._create_api_response(
            "incident-outside",
            polygon_not_containing_sydney,
            alert_level="extreme",
            alert_text="Emergency Warning",
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[response_advice, response_emergency]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        severity_events: list = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda e: severity_events.append(e)
        )
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator

        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # No events since point was never inside polygon
        assert len(severity_events) == 0

    async def test_polygon_expansion_and_severity_change_combined(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_not_containing_sydney: list[list[list[float]]],
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test when polygon expands AND severity changes in same update.

        When polygon expands to contain point, only entered event should fire,
        not severity changed (since there's no previous containing state).
        """
        response_outside_advice = self._create_api_response(
            "incident-combo",
            polygon_not_containing_sydney,
            alert_level="moderate",
            alert_text="Advice",
        )
        response_inside_emergency = self._create_api_response(
            "incident-combo",
            polygon_containing_sydney,
            alert_level="extreme",
            alert_text="Emergency Warning",
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[response_outside_advice, response_inside_emergency]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        entered_events: list = []
        severity_events: list = []
        hass.bus.async_listen("abc_emergency_entered_polygon", lambda e: entered_events.append(e))
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda e: severity_events.append(e)
        )

        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Should fire entered event (polygon expanded to contain)
        assert len(entered_events) == 1
        # Should NOT fire severity event (no previous containing state to compare)
        assert len(severity_events) == 0

    async def test_no_event_when_still_inside_unchanged(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test no entered/exited event when containment state unchanged.

        When point was inside and remains inside with same alert level,
        only inside_polygon event should fire, not entered or severity_changed.
        """
        response = self._create_api_response("incident-stable", polygon_containing_sydney)

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        entered_events: list = []
        exited_events: list = []
        inside_events: list = []
        severity_events: list = []

        hass.bus.async_listen("abc_emergency_entered_polygon", lambda e: entered_events.append(e))
        hass.bus.async_listen("abc_emergency_exited_polygon", lambda e: exited_events.append(e))
        hass.bus.async_listen("abc_emergency_inside_polygon", lambda e: inside_events.append(e))
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda e: severity_events.append(e)
        )

        # First refresh - baseline (no events on first load)
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Second refresh - still inside, unchanged
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Third refresh - still inside, unchanged
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Only inside_polygon events should fire (one per refresh after first)
        assert len(entered_events) == 0  # No re-entry
        assert len(exited_events) == 0  # No exit
        assert len(inside_events) == 2  # Two inside events (second and third refresh)
        assert len(severity_events) == 0  # No severity change

    async def test_severity_changed_event_data_structure(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test that severity changed event has all expected data fields."""
        response_watch = self._create_api_response(
            "incident-data-test",
            polygon_containing_sydney,
            alert_level="severe",
            alert_text="Watch and Act",
        )
        response_emergency = self._create_api_response(
            "incident-data-test",
            polygon_containing_sydney,
            alert_level="extreme",
            alert_text="Emergency Warning",
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[response_watch, response_emergency]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        severity_events: list = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda e: severity_events.append(e)
        )
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator

        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(severity_events) == 1
        event_data = severity_events[0].data

        # Verify all standard containment event fields
        expected_standard_fields = [
            "config_entry_id",
            "instance_name",
            "instance_type",
            "incident_id",
            "headline",
            "event_type",
            "event_icon",
            "alert_level",
            "alert_text",
            "latitude",
            "longitude",
            "monitored_latitude",
            "monitored_longitude",
            "status",
            "source",
            "updated",
        ]
        for field in expected_standard_fields:
            assert field in event_data, f"Missing standard field: {field}"

        # Verify severity-specific fields
        severity_specific_fields = [
            "previous_alert_level",
            "previous_alert_text",
            "new_alert_level",
            "new_alert_text",
            "escalated",
        ]
        for field in severity_specific_fields:
            assert field in event_data, f"Missing severity field: {field}"

    async def test_severity_watch_and_act_to_advice(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test severity change from Watch and Act to Advice (de-escalation)."""
        response_watch = self._create_api_response(
            "incident-waa",
            polygon_containing_sydney,
            alert_level="severe",
            alert_text="Watch and Act",
        )
        response_advice = self._create_api_response(
            "incident-waa",
            polygon_containing_sydney,
            alert_level="moderate",
            alert_text="Advice",
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[response_watch, response_advice]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        severity_events: list = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda e: severity_events.append(e)
        )
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator

        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(severity_events) == 1
        event_data = severity_events[0].data
        assert event_data["previous_alert_level"] == "severe"
        assert event_data["new_alert_level"] == "moderate"
        assert event_data["escalated"] is False

    async def test_severity_advice_to_watch_and_act(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test severity change from Advice to Watch and Act (escalation)."""
        response_advice = self._create_api_response(
            "incident-atw",
            polygon_containing_sydney,
            alert_level="moderate",
            alert_text="Advice",
        )
        response_watch = self._create_api_response(
            "incident-atw",
            polygon_containing_sydney,
            alert_level="severe",
            alert_text="Watch and Act",
        )

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[response_advice, response_watch]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        severity_events: list = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed", lambda e: severity_events.append(e)
        )
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator

        await coordinator.async_refresh()
        await hass.async_block_till_done()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(severity_events) == 1
        event_data = severity_events[0].data
        assert event_data["previous_alert_level"] == "moderate"
        assert event_data["new_alert_level"] == "severe"
        assert event_data["escalated"] is True

    async def test_containment_tracking_handles_incident_not_containing_in_previous_state(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        polygon_containing_sydney: list[list[list[float]]],
        polygon_not_containing_sydney: list[list[list[float]]],
    ) -> None:
        """Test that previous containment state with was_containing=False is handled.

        This covers line 1007 - the continue statement when iterating previous
        state and finding an incident that wasn't containing. We need to:
        1. First refresh with some incident (populates first_containment_check)
        2. Second refresh with a non-containing incident (stores was_containing=False)
        3. Third refresh removes it (iterates previous state, should skip exit event)
        """
        # First have one containing incident, then add another non-containing, then remove it
        response_containing_only = self._create_api_response(
            "incident-inside", polygon_containing_sydney
        )
        # Two incidents: one containing, one not
        response_both = {
            "emergencies": [
                {
                    "id": "incident-inside",
                    "headline": "Test Inside",
                    "to": "/emergency/warning/incident-inside",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2024-01-15T01:00:00+00:00",
                        "formattedTime": "12:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2024-01-15T01:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "Large",
                        "status": "Going",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "Polygon",
                        "coordinates": polygon_containing_sydney,
                    },
                },
                {
                    "id": "incident-outside",
                    "headline": "Test Outside",
                    "to": "/emergency/warning/incident-outside",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2024-01-15T01:00:00+00:00",
                        "formattedTime": "12:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2024-01-15T01:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "Large",
                        "status": "Going",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {
                            "type": "name",
                            "properties": {"name": "EPSG:4326"},
                        },
                        "type": "Polygon",
                        "coordinates": polygon_not_containing_sydney,
                    },
                },
            ],
            "features": [],
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=[
                response_containing_only,  # First: one containing (populates first check)
                response_both,  # Second: add non-containing incident (was_containing=False stored)
                response_containing_only,  # Third: remove non-containing (should NOT fire exit)
            ]
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )

        exited_events: list = []
        hass.bus.async_listen("abc_emergency_exited_polygon", lambda e: exited_events.append(e))

        # First refresh - baseline with one containing incident
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Second refresh - add non-containing incident
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Third refresh - remove non-containing incident
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        # Should NOT fire exited event for the outside incident because it was never containing
        # Only inside_polygon events should have fired for incident-inside
        assert len(exited_events) == 0


class TestStateFiltering:
    """Test filtering emergencies by state (Issue #117).

    The ABC Emergency API returns incidents from neighboring states when querying
    for a specific state. These tests verify that the coordinator correctly filters
    emergencies to only include those from the requested state.
    """

    async def test_filters_out_incidents_from_other_states(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test that incidents from other states are filtered out."""
        # Create response with incidents from NSW (target) and VIC (should be filtered)
        response_with_mixed_states = {
            "emergencies": [
                {
                    "id": "AUREMER-nsw-incident",
                    "headline": "NSW Bushfire",
                    "to": "/emergency/warning/AUREMER-nsw-incident",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:00:00+00:00",
                        "formattedTime": "4:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "500 ha",
                        "status": "Out of control",
                        "source": "NSW Rural Fire Service",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [151.0, -33.87]}],
                    },
                },
                {
                    "id": "AUREMER-vic-incident",
                    "headline": "VIC Bushfire",
                    "to": "/emergency/warning/AUREMER-vic-incident",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T04:00:00+00:00",
                        "formattedTime": "3:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T04:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "200 ha",
                        "status": "Going",
                        "source": "CFA Victoria",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [145.0, -37.5]}],
                    },
                },
            ],
            "features": [
                _make_feature("AUREMER-nsw-incident", "nsw"),
                _make_feature("AUREMER-vic-incident", "vic"),
            ],
            "mapBound": [[140.0, -38.0], [154.0, -28.0]],
            "stateName": "nsw",
            "incidentsNumber": 2,
            "stateCount": 125,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=response_with_mixed_states
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        # Should only have 1 incident (NSW), not 2
        assert data.total_count == 1
        assert len(data.incidents) == 1
        assert data.incidents[0].id == "AUREMER-nsw-incident"

    async def test_filters_multiple_other_states(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test filtering when API returns incidents from multiple other states."""
        response_with_multiple_states = {
            "emergencies": [
                {
                    "id": "AUREMER-nsw-1",
                    "headline": "NSW Fire",
                    "to": "/emergency/warning/AUREMER-nsw-1",
                    "alertLevelInfoPrepared": {
                        "text": "Advice",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:00:00+00:00",
                        "formattedTime": "4:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "100 ha",
                        "status": "Going",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [151.0, -33.87]}],
                    },
                },
                {
                    "id": "AUREMER-vic-1",
                    "headline": "VIC Fire",
                    "to": "/emergency/warning/AUREMER-vic-1",
                    "alertLevelInfoPrepared": {
                        "text": "Watch and Act",
                        "level": "severe",
                        "style": "severe",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T04:00:00+00:00",
                        "formattedTime": "3:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T04:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "200 ha",
                        "status": "Going",
                        "source": "CFA",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [145.0, -37.5]}],
                    },
                },
                {
                    "id": "AUREMER-qld-1",
                    "headline": "QLD Storm",
                    "to": "/emergency/warning/AUREMER-qld-1",
                    "alertLevelInfoPrepared": {
                        "text": "Advice",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T03:00:00+00:00",
                        "formattedTime": "2:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T03:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "weather", "labelText": "Storm"},
                    "cardBody": {
                        "type": "Storm",
                        "size": None,
                        "status": "Active",
                        "source": "QLD Fire",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [153.0, -27.5]}],
                    },
                },
                {
                    "id": "AUREMER-sa-1",
                    "headline": "SA Fire",
                    "to": "/emergency/warning/AUREMER-sa-1",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T02:00:00+00:00",
                        "formattedTime": "1:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T02:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "1000 ha",
                        "status": "Going",
                        "source": "CFS SA",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [138.0, -34.9]}],
                    },
                },
            ],
            "features": [
                _make_feature("AUREMER-nsw-1", "nsw"),
                _make_feature("AUREMER-vic-1", "vic"),
                _make_feature("AUREMER-qld-1", "qld"),
                _make_feature("AUREMER-sa-1", "sa"),
            ],
            "mapBound": [[113.0, -44.0], [154.0, -10.0]],
            "stateName": "nsw",
            "incidentsNumber": 4,
            "stateCount": 500,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=response_with_multiple_states
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        # Should only have 1 incident (NSW), filtering out VIC, QLD, SA
        assert data.total_count == 1
        assert len(data.incidents) == 1
        assert data.incidents[0].id == "AUREMER-nsw-1"

    async def test_state_filtering_case_insensitive(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test that state filtering is case insensitive."""
        response_with_mixed_case = {
            "emergencies": [
                {
                    "id": "AUREMER-nsw-upper",
                    "headline": "NSW Fire",
                    "to": "/emergency/warning/AUREMER-nsw-upper",
                    "alertLevelInfoPrepared": {
                        "text": "Advice",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:00:00+00:00",
                        "formattedTime": "4:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "100 ha",
                        "status": "Going",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [151.0, -33.87]}],
                    },
                },
            ],
            "features": [
                {
                    "type": "Feature",
                    "id": "AUREMER-nsw-upper",
                    "geometry": {"type": "Point", "coordinates": [151.0, -33.87]},
                    "properties": {
                        "id": "AUREMER-nsw-upper",
                        "state": "NSW",  # Upper case
                        "headline": "Test",
                    },
                },
            ],
            "mapBound": [[140.0, -38.0], [154.0, -28.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 125,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=response_with_mixed_case
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",  # Lower case in config
        )

        data = await coordinator._async_update_data()

        # Should match despite case difference
        assert data.total_count == 1

    async def test_zone_mode_filters_by_determined_state(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Test that zone mode also filters by state."""
        # Location is in NSW (Sydney area)
        response_with_mixed_states = {
            "emergencies": [
                {
                    "id": "AUREMER-nsw-zone",
                    "headline": "NSW Fire Near Zone",
                    "to": "/emergency/warning/AUREMER-nsw-zone",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:00:00+00:00",
                        "formattedTime": "4:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "500 ha",
                        "status": "Out of control",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [151.22, -33.87]}],
                    },
                },
                {
                    "id": "AUREMER-vic-zone",
                    "headline": "VIC Fire (Should be filtered)",
                    "to": "/emergency/warning/AUREMER-vic-zone",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T04:00:00+00:00",
                        "formattedTime": "3:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T04:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "1000 ha",
                        "status": "Out of control",
                        "source": "CFA Victoria",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [145.0, -37.5]}],
                    },
                },
            ],
            "features": [
                _make_feature("AUREMER-nsw-zone", "nsw"),
                _make_feature("AUREMER-vic-zone", "vic"),
            ],
            "mapBound": [[140.0, -38.0], [154.0, -28.0]],
            "stateName": "nsw",
            "incidentsNumber": 2,
            "stateCount": 125,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=response_with_mixed_states
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,  # Sydney
            longitude=151.2093,
        )

        data = await coordinator._async_update_data()

        # Should only have NSW incident (zone is in NSW)
        assert data.total_count == 1
        assert len(data.incidents) == 1
        assert data.incidents[0].id == "AUREMER-nsw-zone"

    async def test_no_filtering_when_features_empty(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Test that no filtering occurs when features array is empty."""
        # This handles edge cases where API might not return features
        response_no_features = {
            "emergencies": [
                {
                    "id": "AUREMER-unknown-1",
                    "headline": "Unknown State Fire",
                    "to": "/emergency/warning/AUREMER-unknown-1",
                    "alertLevelInfoPrepared": {
                        "text": "Advice",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:00:00+00:00",
                        "formattedTime": "4:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "100 ha",
                        "status": "Going",
                        "source": "Unknown Service",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [151.0, -33.87]}],
                    },
                },
            ],
            "features": [],  # Empty features array
            "mapBound": [[140.0, -38.0], [154.0, -28.0]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 125,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response_no_features)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        # Should return all emergencies when features is empty (fallback behavior)
        assert data.total_count == 1

    async def test_person_mode_filters_by_state(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
    ) -> None:
        """Test that person mode also filters by state."""
        # Person is in Sydney (NSW)
        hass.states.async_set(
            "person.john",
            "home",
            {"latitude": -33.8688, "longitude": 151.2093},
        )

        response_with_mixed_states = {
            "emergencies": [
                {
                    "id": "AUREMER-nsw-person",
                    "headline": "NSW Fire",
                    "to": "/emergency/warning/AUREMER-nsw-person",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T05:00:00+00:00",
                        "formattedTime": "4:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T05:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "500 ha",
                        "status": "Out of control",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [151.22, -33.87]}],
                    },
                },
                {
                    "id": "AUREMER-vic-person",
                    "headline": "VIC Fire",
                    "to": "/emergency/warning/AUREMER-vic-person",
                    "alertLevelInfoPrepared": {
                        "text": "Emergency",
                        "level": "extreme",
                        "style": "extreme",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2025-12-06T04:00:00+00:00",
                        "formattedTime": "3:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2025-12-06T04:00:00+00:00",
                    },
                    "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                    "cardBody": {
                        "type": "Bushfire",
                        "size": "1000 ha",
                        "status": "Out of control",
                        "source": "CFA Victoria",
                    },
                    "geometry": {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [{"type": "Point", "coordinates": [145.0, -37.5]}],
                    },
                },
            ],
            "features": [
                _make_feature("AUREMER-nsw-person", "nsw"),
                _make_feature("AUREMER-vic-person", "vic"),
            ],
            "mapBound": [[140.0, -38.0], [154.0, -28.0]],
            "stateName": "nsw",
            "incidentsNumber": 2,
            "stateCount": 125,
        }

        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=response_with_mixed_states
        )

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        data = await coordinator._async_update_data()

        # Should only have NSW incident (person is in NSW)
        assert data.total_count == 1
        assert len(data.incidents) == 1
        assert data.incidents[0].id == "AUREMER-nsw-person"


@pytest.mark.asyncio
async def test_create_incident_preserves_source_instructions_and_warning_url(
    hass: HomeAssistant,
) -> None:
    """Preserve protective actions and exact source URL for notification templates."""
    emergency = {
        "id": "AUREMER-source-action",
        "headline": "Evacuate Koolewong now",
        "to": "/emergency/warning/AUREMER-source-action",
        "alertLevelInfoPrepared": {"level": "extreme", "text": "Emergency"},
        "emergencyTimestampPrepared": {"updatedTime": "2025-01-15T13:00:00+00:00"},
        "eventLabelPrepared": {"labelText": "Bushfire", "icon": "fire"},
        "cardBody": {
            "type": "Bushfire",
            "size": None,
            "status": "Going",
            "source": "NSW RFS",
            "instructions": "Leave immediately via the northern route.",
        },
        "geometry": {"type": "Point", "coordinates": [151.21, -33.88]},
    }
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        MockConfigEntry(domain=DOMAIN, data={CONF_STATE: "nsw"}),
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )

    incident = coordinator._create_incident(emergency, latitude=None, longitude=None)

    assert incident is not None
    assert incident.instructions == "Leave immediately via the northern route."
    assert incident.warning_url == "https://www.abc.net.au/emergency/warning/AUREMER-source-action"


@pytest.mark.asyncio
async def test_create_incident_keeps_unattributed_extreme_hazard_out_of_aws_tier(
    hass: HomeAssistant,
) -> None:
    """Observed BOM split fields describe extreme severity, not an AWS emergency tier."""
    emergency = json.loads(
        Path("tests/fixtures/issue145_split_fields.json").read_text(encoding="utf-8")
    )
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        MockConfigEntry(domain=DOMAIN, data={CONF_STATE: "nsw"}),
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )

    incident = coordinator._create_incident(emergency, latitude=None, longitude=None)

    assert incident is not None
    assert incident.hazard_severity == "extreme"
    assert incident.alert_level == ""
    assert incident.alert_text == ""
    assert incident.official_warning_tier is None


@pytest.mark.asyncio
async def test_create_incident_uses_matched_feature_aws_level_when_explicit(
    hass: HomeAssistant,
) -> None:
    """The matched GeoJSON alertLevel is source tier evidence when prepared text is empty."""
    emergency = json.loads(Path("tests/fixtures/issue145_split_fields.json").read_text())
    emergency["alertLevelInfoPrepared"]["text"] = ""
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        MockConfigEntry(domain=DOMAIN, data={CONF_STATE: "nsw"}),
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )

    incident = coordinator._create_incident(
        emergency,
        latitude=None,
        longitude=None,
        feature_alert_level="Emergency Warning",
        feature_alert_type="warning",
    )

    assert incident is not None
    assert incident.hazard_severity == "extreme"
    assert incident.alert_level == "extreme"
    assert incident.official_warning_tier == "Emergency Warning"


@pytest.mark.asyncio
async def test_feature_alert_type_incident_cannot_create_aws_warning_tier(
    hass: HomeAssistant,
) -> None:
    """Non-warning feature types do not turn text into an AWS tier."""
    emergency = json.loads(Path("tests/fixtures/issue145_split_fields.json").read_text())
    emergency["alertLevelInfoPrepared"]["text"] = "Emergency"
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        MockConfigEntry(domain=DOMAIN, data={CONF_STATE: "nsw"}),
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )

    incident = coordinator._create_incident(
        emergency,
        latitude=None,
        longitude=None,
        feature_alert_type="incident",
    )

    assert incident is not None
    assert incident.official_warning_tier is None
    assert incident.alert_level == ""


def _build_metadata_emergency(emergency_id: str | None, headline: str) -> dict:
    """Build a minimal state-mode emergency card for feature-metadata tests (#141)."""
    card: dict = {
        "headline": headline,
        "to": "/emergency/warning/metadata-card",
        "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {"updatedTime": "2025-12-06T05:53:02+00:00"},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bushfire", "size": None, "status": "Active", "source": "RFS"},
        "geometry": {"type": "Point", "coordinates": [151.2, -33.8]},
    }
    if emergency_id is not None:
        card["id"] = emergency_id
    return card


def _build_metadata_feature(feature_id: str, properties: dict) -> dict:
    """Build a minimal Feature with the given optional metadata properties (#141)."""
    return {
        "type": "Feature",
        "id": feature_id,
        "geometry": {"type": "Point", "coordinates": [151.2, -33.8]},
        "properties": {"id": feature_id, **properties},
    }


@pytest.mark.asyncio
async def test_create_incident_joins_area_description_summary_and_source_from_feature(
    hass: HomeAssistant,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """The matched feature's areaDesc/textSummary/orgName/orgWeb populate incident details."""
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )

    incident = coordinator._create_incident(
        _build_metadata_emergency("AUREMER-detail-1", "Bulloo River"),
        latitude=None,
        longitude=None,
        feature_area_description="Queensland: Bulloo River downstream of Quilpie",
        feature_summary="The Bureau of Meteorology has issued a Flood Warning.",
        feature_source_name="Bureau of Meteorology",
        feature_source_url="http://www.bom.gov.au/",
    )

    assert incident is not None
    assert incident.area_description == "Queensland: Bulloo River downstream of Quilpie"
    assert incident.summary == "The Bureau of Meteorology has issued a Flood Warning."
    assert incident.source_name == "Bureau of Meteorology"
    assert incident.source_url == "http://www.bom.gov.au/"


@pytest.mark.asyncio
async def test_create_incident_missing_optional_feature_fields_leaves_them_none(
    hass: HomeAssistant,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """A feature missing areaDesc/textSummary/org fields leaves them None, no error."""
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )

    incident = coordinator._create_incident(
        _build_metadata_emergency("AUREMER-detail-2", "No metadata"),
        latitude=None,
        longitude=None,
    )

    assert incident is not None
    assert incident.area_description is None
    assert incident.summary is None
    assert incident.source_name is None
    assert incident.source_url is None


@pytest.mark.asyncio
async def test_process_state_emergencies_joins_metadata_by_id_reordered_and_missing(
    hass: HomeAssistant,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """Join is by ID, independent of array order, across two different warnings.

    Covers: a reordered feature array, missing optional fields on one feature,
    a card with no matching feature at all, and two distinct warning types.
    """
    first_emergency = _build_metadata_emergency("AUREMER-first", "North East Pastoral")
    second_emergency = _build_metadata_emergency("AUREMER-second", "Nimbin Rd, Koolewong")
    unmatched_emergency = _build_metadata_emergency("AUREMER-unmatched", "No feature at all")

    # Features are listed in a different order than the emergencies, and the
    # second feature omits textSummary/orgWeb entirely (observed for some
    # incident types, issue #141 evidence).
    second_feature = _build_metadata_feature(
        "AUREMER-second",
        {
            "areaDesc": "Nimbin Rd area",
            "orgName": "NSW Rural Fire Service",
            # textSummary and orgWeb intentionally omitted.
        },
    )
    first_feature = _build_metadata_feature(
        "AUREMER-first",
        {
            "areaDesc": "North East Pastoral",
            "textSummary": "The Bureau of Meteorology has issued a Severe heatwave warning.",
            "orgName": "Bureau of Meteorology",
            "orgWeb": "http://www.bom.gov.au/",
        },
    )

    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )

    result = coordinator._process_state_emergencies(
        [first_emergency, second_emergency, unmatched_emergency],
        [second_feature, first_feature],
    )

    by_id = {incident.id: incident for incident in result.incidents}
    assert len(by_id) == 3

    first = by_id["AUREMER-first"]
    assert first.area_description == "North East Pastoral"
    assert first.summary == "The Bureau of Meteorology has issued a Severe heatwave warning."
    assert first.source_name == "Bureau of Meteorology"
    assert first.source_url == "http://www.bom.gov.au/"

    second = by_id["AUREMER-second"]
    assert second.area_description == "Nimbin Rd area"
    assert second.source_name == "NSW Rural Fire Service"
    assert second.summary is None
    assert second.source_url is None

    unmatched = by_id["AUREMER-unmatched"]
    assert unmatched.area_description is None
    assert unmatched.summary is None
    assert unmatched.source_name is None
    assert unmatched.source_url is None


@pytest.mark.asyncio
async def test_create_incident_strips_html_and_rejects_bogus_source_url(
    hass: HomeAssistant,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """A summary with HTML is rendered as plain text; an unsafe link is dropped."""
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )

    incident = coordinator._create_incident(
        _build_metadata_emergency("AUREMER-detail-3", "HTML summary"),
        latitude=None,
        longitude=None,
        feature_summary="<p>Evacuate <b>now</b>.</p>",
        feature_source_url="javascript:alert(1)",
    )

    assert incident is not None
    assert incident.summary == "Evacuate now ."
    assert "<" not in incident.summary
    assert incident.source_url is None


@pytest.mark.asyncio
async def test_process_emergencies_uses_nested_explicit_tier_and_preserves_unknown_hazard(
    hass: HomeAssistant,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """Explicit nested feature tier survives independently from unrecognized raw severity."""
    emergency = json.loads(Path("tests/fixtures/issue145_split_fields.json").read_text())
    emergency["alertLevelInfoPrepared"]["text"] = ""
    feature: Feature = {
        "type": "Feature",
        "id": emergency["id"],
        "geometry": {"type": "Point", "coordinates": [151.2, -33.8]},
        "properties": {
            "id": emergency["id"],
            "alertType": "warning",
            "alertLevel": None,
            "alertLevelInfoPrepared": {
                "text": "Emergency",
                "level": "catastrophic",
                "style": "catastrophic",
            },
        },
    }
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )

    result = coordinator._process_state_emergencies([emergency], [feature])

    incident = result.incidents[0]
    assert incident.hazard_severity == "extreme"
    assert incident.official_warning_tier == "Emergency Warning"
    assert incident.alert_level == "extreme"
    assert result.highest_official_warning_tier == "Emergency Warning"
    assert result.highest_hazard_severity == "extreme"


@pytest.mark.asyncio
async def test_geometry_collection_extracts_all_polygons_independent_of_order(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """Collect each polygon member, preserve holes, and ignore point ordering."""
    first_polygon: PolygonGeometry = {
        "type": "Polygon",
        "coordinates": [
            [[150.0, -33.0], [151.0, -33.0], [151.0, -34.0], [150.0, -34.0], [150.0, -33.0]]
        ],
    }
    second_polygon: PolygonGeometry = {
        "type": "Polygon",
        "coordinates": [
            [[151.0, -33.0], [152.0, -33.0], [152.0, -34.0], [151.0, -34.0], [151.0, -33.0]],
            [
                [151.25, -33.25],
                [151.75, -33.25],
                [151.75, -33.75],
                [151.25, -33.75],
                [151.25, -33.25],
            ],
        ],
    }
    point: PointGeometry = {"type": "Point", "coordinates": [150.5, -33.5]}
    emergency: Emergency = {
        "id": "AUREMER-collection-order",
        "headline": "Collection warning",
        "to": "/emergency/warning/AUREMER-collection-order",
        "alertLevelInfoPrepared": {"text": "Emergency", "level": "extreme", "style": "extreme"},
        "emergencyTimestampPrepared": {"updatedTime": "2025-12-06T05:53:02+00:00"},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bushfire", "size": None, "status": "Active", "source": "RFS"},
        "geometry": GeometryCollectionGeometry(
            type="GeometryCollection",
            crs={"type": "name", "properties": {"name": "EPSG:4326"}},
            geometries=[first_polygon, point, second_polygon],
        ),
    }
    coordinator = ABCEmergencyCoordinator(
        hass, MagicMock(), mock_config_entry_state, instance_type=INSTANCE_TYPE_STATE, state="nsw"
    )

    incident = coordinator._create_incident(emergency, latitude=None, longitude=None)

    assert incident is not None
    assert incident.location.latitude == pytest.approx(-33.5)
    assert incident.location.longitude == pytest.approx(150.5)
    assert incident.polygons is not None
    assert len(incident.polygons) == 2
    assert incident.polygons[0]["outer_ring"] == first_polygon["coordinates"][0]
    assert incident.polygons[0]["inner_rings"] is None
    assert incident.polygons[1]["outer_ring"] == second_polygon["coordinates"][0]
    assert incident.polygons[1]["inner_rings"] == [second_polygon["coordinates"][1]]

    emergency["geometry"] = GeometryCollectionGeometry(
        type="GeometryCollection",
        crs={"type": "name", "properties": {"name": "EPSG:4326"}},
        geometries=[second_polygon, first_polygon, point],
    )
    reversed_incident = coordinator._create_incident(emergency, latitude=None, longitude=None)
    assert reversed_incident is not None
    assert reversed_incident.location.latitude == pytest.approx(-33.5)
    assert reversed_incident.polygons is not None
    assert len(reversed_incident.polygons) == 2
    assert reversed_incident.polygons[0]["inner_rings"] == [second_polygon["coordinates"][1]]
    assert reversed_incident.polygons[1]["outer_ring"] == first_polygon["coordinates"][0]

    # Verify that the extracted polygons drive containment in the second area,
    # but the later Polygon's hole remains excluded from coverage.
    second_area_point = EmergencyIncident(
        id=incident.id,
        headline=incident.headline,
        alert_level=incident.alert_level,
        alert_text=incident.alert_text,
        event_type=incident.event_type,
        event_icon=incident.event_icon,
        status=incident.status,
        size=incident.size,
        source=incident.source,
        location=incident.location,
        updated=incident.updated,
        polygons=incident.polygons,
        has_polygon=True,
    )
    assert point_in_incident(-33.5, 151.1, second_area_point) is True
    assert point_in_incident(-33.5, 151.5, second_area_point) is False


@pytest.mark.asyncio
async def test_zone_update_yields_to_event_loop_before_geometry_processing(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_zone: MockConfigEntry,
) -> None:
    """Prepare polygon data in a worker so a slow build does not block the loop."""
    coordinator = ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry_zone,
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=-33.5,
        longitude=151.0,
    )
    hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
    emergency: Emergency = {
        "id": "polygon",
        "headline": "Area",
        "to": "/emergency/warning/polygon",
        "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {"updatedTime": "2025-12-06T05:53:02+00:00"},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bushfire", "size": None, "status": "Active", "source": "RFS"},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [[150.0, -34.0], [152.0, -34.0], [152.0, -33.0], [150.0, -33.0], [150.0, -34.0]]
            ],
        },
    }
    mock_client.async_get_emergencies_by_state = AsyncMock(
        return_value={"emergencies": [emergency], "features": []}
    )
    await hass.async_block_till_done()
    from custom_components.abcemergency import coordinator as coordinator_module

    assert (
        coordinator._process_location_emergencies([], -33.5, 151.0, INSTANCE_TYPE_ZONE).total_count
        == 0
    )

    thread_ids: list[int] = []
    loop = hass.loop
    coordinator.hass.async_add_executor_job = lambda target, *args: loop.run_in_executor(
        None, target, *args
    )

    original_prepare = coordinator_module._prepare_geometry_batch

    def observe_worker(incident_batch: list[EmergencyIncident]) -> None:
        thread_ids.append(threading.get_ident())
        original_prepare(incident_batch)

    with (
        patch.object(
            coordinator_module,
            "_prepare_geometry_batch",
            side_effect=lambda batch: observe_worker(batch),
        ),
        patch.object(
            coordinator_module.asyncio, "sleep", wraps=coordinator_module.asyncio.sleep
        ) as sleep,
    ):
        hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
        result = await coordinator._update_zone_mode()

    assert thread_ids and thread_ids[0] != threading.get_ident()
    sleep.assert_awaited_once_with(0)
    assert result.inside_polygon is True
    hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator
    assert coordinator._prepared_geometry_by_id["polygon"]
    cached_polygons, cached_prepared = coordinator._prepared_geometry_by_id["polygon"]
    assert cached_polygons == result.incidents[0].polygons
    assert len(cached_prepared) == 1
    assert coordinator._prepared_geometry_by_id
    with (
        patch.object(
            coordinator_module, "_prepare_geometry_batch", wraps=original_prepare
        ) as prepare,
        patch(
            "custom_components.abcemergency.helpers_geo._build_prepared_polygons",
            wraps=_build_prepared_polygons,
        ) as build,
    ):
        repeated = await coordinator._async_process_location_emergencies(
            coordinator._pair_observations([emergency], None), -33.5, 151.0, INSTANCE_TYPE_ZONE
        )
    assert repeated.inside_polygon is True
    prepare.assert_not_called()
    build.assert_not_called()
    coordinator._prepared_geometry_by_id.clear()
    from custom_components.abcemergency import async_unload_entry

    started = threading.Event()
    release = threading.Event()
    loop = hass.loop
    coordinator.hass.async_add_executor_job = lambda target, *args: loop.run_in_executor(
        None, target, *args
    )
    original_prepare = coordinator_module._prepare_geometry_batch

    def blocked_prepare(batch: list[EmergencyIncident]) -> None:
        started.set()
        assert release.wait(timeout=5)
        original_prepare(batch)

    mock_client.async_get_emergencies_by_state = AsyncMock(
        return_value={"emergencies": [emergency], "features": []}
    )
    hass.data.setdefault(DOMAIN, {})[mock_config_entry_zone.entry_id] = coordinator

    stale_events: list[str] = []
    containment_events: list[str] = []

    def record_stale_event(event: object) -> None:
        stale_events.append("entered")

    unsub = hass.bus.async_listen("abc_emergency_entered_polygon", record_stale_event)
    unsub_exit = hass.bus.async_listen(
        "abc_emergency_exited_polygon", lambda event: containment_events.append("exit")
    )
    coordinator._instance_type = "zone"
    stale_hass = hass
    coordinator.hass.data = stale_hass.data
    with patch.object(coordinator_module, "_prepare_geometry_batch", side_effect=blocked_prepare):
        baseline = coordinator._process_location_emergencies(
            [emergency], -33.5, 151.0, INSTANCE_TYPE_ZONE
        )
        coordinator._previous_containment_state = {
            incident.id: incident for incident in baseline.containing_incidents
        }
        pending = hass.async_create_task(coordinator._async_update_data())
        await hass.async_add_executor_job(started.wait, 5)
        generation_before_unload = coordinator._geometry_work_generation
        assert await async_unload_entry(hass, mock_config_entry_zone)
        assert coordinator._geometry_cache_valid is False
        assert coordinator._geometry_work_generation == generation_before_unload + 1
        assert not coordinator._is_current_entry()
        assert mock_config_entry_zone.entry_id not in hass.data[DOMAIN]
        release.set()
        stale_result = await pending
    unsub()
    unsub_exit()
    await hass.async_block_till_done()
    assert stale_result.inside_polygon is False
    assert not coordinator._prepared_geometry_by_id
    assert coordinator._previous_containment_state
    assert not containment_events
    coordinator._previous_containment_state.clear()
    # An invalidated coordinator can still calculate, but can't publish it.
    after_unload = await coordinator._async_process_location_emergencies(
        coordinator._pair_observations([emergency], None), -33.5, 151.0, INSTANCE_TYPE_ZONE
    )
    assert after_unload.inside_polygon is True
    await coordinator._handle_new_incident_detection(stale_result)
    assert not coordinator._previous_containment_state
    assert not containment_events
    assert not stale_events


@pytest.mark.asyncio
async def test_geometry_collection_point_only_has_no_polygons(
    hass: HomeAssistant,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """Keep Point-only GeometryCollections as point markers without polygons."""
    emergency: Emergency = {
        "id": "AUREMER-collection-point",
        "headline": "Point only",
        "to": "/emergency/warning/AUREMER-collection-point",
        "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {"updatedTime": "2025-12-06T05:53:02+00:00"},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bushfire", "size": None, "status": "Active", "source": "RFS"},
        "geometry": GeometryCollectionGeometry(
            type="GeometryCollection",
            crs={"type": "name", "properties": {"name": "EPSG:4326"}},
            geometries=[{"type": "Point", "coordinates": [150.5, -33.5]}],
        ),
    }
    coordinator = ABCEmergencyCoordinator(
        hass, MagicMock(), mock_config_entry_state, instance_type=INSTANCE_TYPE_STATE, state="nsw"
    )

    incident = coordinator._create_incident(emergency, latitude=None, longitude=None)

    assert incident is not None
    assert incident.location.latitude == pytest.approx(-33.5)
    assert incident.location.longitude == pytest.approx(150.5)
    assert incident.polygons is None
    assert incident.has_polygon is False


@pytest.mark.asyncio
async def test_geometry_collection_flattens_multipolygon_members(
    hass: HomeAssistant,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """Flatten nested MultiPolygon areas into the incident's stored polygons."""
    multipolygon: MultiPolygonGeometry = {
        "type": "MultiPolygon",
        "coordinates": [
            [[[10.0, 10.0], [11.0, 10.0], [11.0, 11.0], [10.0, 11.0], [10.0, 10.0]]],
            [[[20.0, 20.0], [21.0, 20.0], [21.0, 21.0], [20.0, 21.0], [20.0, 20.0]]],
        ],
    }
    emergency: Emergency = {
        "id": "AUREMER-collection-multipolygon",
        "headline": "Collection MultiPolygon warning",
        "to": "/emergency/warning/AUREMER-collection-multipolygon",
        "alertLevelInfoPrepared": {"text": "Emergency", "level": "extreme", "style": "extreme"},
        "emergencyTimestampPrepared": {"updatedTime": "2025-12-06T05:53:02+00:00"},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bushfire", "size": None, "status": "Active", "source": "RFS"},
        "geometry": GeometryCollectionGeometry(
            type="GeometryCollection",
            crs={"type": "name", "properties": {"name": "EPSG:4326"}},
            geometries=[multipolygon],
        ),
    }
    coordinator = ABCEmergencyCoordinator(
        hass, MagicMock(), mock_config_entry_state, instance_type=INSTANCE_TYPE_STATE, state="nsw"
    )

    incident = coordinator._create_incident(emergency, latitude=None, longitude=None)

    assert incident is not None
    assert incident.polygons is not None
    assert len(incident.polygons) == 2
    assert incident.polygons[0]["outer_ring"] == multipolygon["coordinates"][0][0]
    assert incident.polygons[1]["outer_ring"] == multipolygon["coordinates"][1][0]


def _variant_emergency(emergency_id: str | None) -> dict:
    """Build a minimal state-mode card; id is omitted when None (issue #146)."""
    card: dict = {
        "headline": "Variant card",
        "to": "/emergency/warning/variant",
        "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {"updatedTime": "2026-12-04T06:33:00+00:00"},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": None, "size": None, "status": "Active", "source": "RFS"},
        "geometry": {"type": "Point", "coordinates": [151.2, -33.8]},
    }
    if emergency_id is not None:
        card["id"] = emergency_id
    return card


class TestLiveApiVariants:
    """Pin documented live API variants (issue #146): missing IDs, absent keys, zero counters."""

    async def test_response_without_features_key_does_not_crash(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """A response that omits the optional features key is processed, not raised."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={
                "emergencies": [_variant_emergency("AUREMER-nofeatures")],
                "stateName": "nsw",
                "incidentsNumber": 1,
                "stateCount": 1,
            }
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert data.total_count == 1
        assert data.incidents[0].id == "AUREMER-nofeatures"

    async def test_card_without_id_is_skipped_and_valid_card_kept(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """An id-less card never crashes or merges; identified cards still publish."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={
                "emergencies": [
                    _variant_emergency(None),
                    _variant_emergency("AUREMER-with-id"),
                ],
                "features": [],
                "stateName": "nsw",
                "incidentsNumber": 2,
                "stateCount": 2,
            }
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert data.total_count == 1
        assert [incident.id for incident in data.incidents] == ["AUREMER-with-id"]

    async def test_zero_counters_with_nonempty_emergencies_are_ignored(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Zero incidentsNumber/stateCount never replaces the non-empty emergencies list."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={
                "emergencies": [_variant_emergency("AUREMER-zero-counter")],
                "features": [],
                "stateName": "nsw",
                "incidentsNumber": 0,
                "stateCount": 0,
            }
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert data.total_count == 1
        assert data.highest_alert_level is not None


class TestLastSuccessfulFeedCheck:
    """Issue #144: last successful ABC feed check is separate from incident update time."""

    async def test_initial_value_is_none_before_any_success(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """Truthful initial state: no successful check has happened yet."""
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        assert coordinator._last_successful_feed_check is None

    async def test_successful_state_poll_sets_timestamp(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        empty_api_response: dict,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """A successful ABC response sets the feed check time to now (UTC)."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty_api_response)
        freezer.move_to("2026-12-04T01:00:00+00:00")
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )

        data = await coordinator._async_update_data()

        assert data.last_successful_feed_check == datetime(2026, 12, 4, 1, 0, tzinfo=UTC)

    async def test_unchanged_empty_success_advances_timestamp(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        empty_api_response: dict,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """An empty successful response on a later poll advances the feed check time."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty_api_response)
        freezer.move_to("2026-12-04T01:00:00+00:00")
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        await coordinator._async_update_data()

        freezer.move_to("2026-12-04T01:05:00+00:00")
        data = await coordinator._async_update_data()

        assert data.last_successful_feed_check == datetime(2026, 12, 4, 1, 5, tzinfo=UTC)

    async def test_partial_feed_keeps_last_successful_timestamp(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """A partial refresh is not represented as a successful full-feed check."""
        freezer.move_to("2026-12-04T01:00:00+00:00")

        async def fake_fetch(state: str) -> dict:
            if state == "nsw":
                return TestIssue122OverlappingStateBoxes._response("nsw", [], [])
            raise ABCEmergencyConnectionError("down")

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        prior = datetime(2026, 12, 4, 0, 55, tzinfo=UTC)
        coordinator._last_successful_feed_check = prior
        freezer.move_to("2026-12-04T01:05:00+00:00")
        data = await coordinator._async_update_data()
        assert data.feed_incomplete
        assert data.last_successful_feed_check == prior
        assert coordinator._last_successful_feed_check == prior

    async def test_incomplete_state_poll_does_not_advance_timestamp(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """Malformed state response cannot claim a complete feed check."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={
                "emergencies": [
                    {"id": "unparseable", "geometry": {"type": "LineString", "coordinates": []}}
                ],
                "features": [],
            }
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        prior = datetime(2026, 12, 4, 0, 55, tzinfo=UTC)
        coordinator._last_successful_feed_check = prior
        freezer.move_to("2026-12-04T01:05:00+00:00")

        data = await coordinator._async_update_data()

        assert data.feed_incomplete
        assert data.last_successful_feed_check == prior
        assert coordinator._last_successful_feed_check == prior

    async def test_connection_error_keeps_last_success(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        empty_api_response: dict,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """A connection error does not advance the feed check time."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty_api_response)
        freezer.move_to("2026-12-04T01:00:00+00:00")
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        await coordinator._async_update_data()

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=ABCEmergencyConnectionError("timeout")
        )
        freezer.move_to("2026-12-04T01:05:00+00:00")
        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()

        assert coordinator._last_successful_feed_check == datetime(2026, 12, 4, 1, 0, tzinfo=UTC)

    async def test_api_error_keeps_last_success(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        empty_api_response: dict,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """An ABC API error does not advance the feed check time."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty_api_response)
        freezer.move_to("2026-12-04T01:00:00+00:00")
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        await coordinator._async_update_data()

        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=ABCEmergencyAPIError("500")
        )
        freezer.move_to("2026-12-04T01:05:00+00:00")
        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()

        assert coordinator._last_successful_feed_check == datetime(2026, 12, 4, 1, 0, tzinfo=UTC)

    async def test_parse_failure_does_not_advance_timestamp(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        empty_api_response: dict,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """A response that fails to process does not count as a successful check."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty_api_response)
        freezer.move_to("2026-12-04T01:00:00+00:00")
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        await coordinator._async_update_data()

        # The missing fields invalidate this record, not the coordinator refresh.
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={"emergencies": [{"id": "bad"}], "features": []}
        )
        freezer.move_to("2026-12-04T01:05:00+00:00")
        data = await coordinator._async_update_data()

        assert data.feed_incomplete
        assert not data.incidents
        assert coordinator._last_successful_feed_check == datetime(2026, 12, 4, 1, 0, tzinfo=UTC)

    async def test_person_without_location_does_not_request_or_advance(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        empty_api_response: dict,
        freezer: FrozenDateTimeFactory,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A skipped GPS poll makes no ABC request and keeps the last success time."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty_api_response)
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
        freezer.move_to("2026-12-04T01:00:00+00:00")
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )
        await coordinator._async_update_data()

        hass.states.async_set("person.john", "unknown", {})
        mock_client.async_get_emergencies_by_state.reset_mock()
        freezer.move_to("2026-12-04T01:05:00+00:00")
        with caplog.at_level("DEBUG"):
            data = await coordinator._async_update_data()

        mock_client.async_get_emergencies_by_state.assert_not_called()
        coordinator_records = [
            record
            for record in caplog.records
            if record.name.startswith("custom_components.abcemergency")
        ]
        integration_log = "\n".join(record.getMessage() for record in coordinator_records)
        assert "person.john" not in integration_log
        assert "33.8688" not in integration_log
        assert "151.2093" not in integration_log
        assert data.location_available is False
        assert data.last_successful_feed_check == datetime(2026, 12, 4, 1, 0, tzinfo=UTC)


class TestIssue122OverlappingStateBoxes:
    """Issue #122: zone and person modes must fetch every overlapping state."""

    @staticmethod
    def _emergency(emergency_id: str, lon: float, lat: float) -> dict:
        return {
            "id": emergency_id,
            "headline": emergency_id,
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
                "geometries": [{"type": "Point", "coordinates": [lon, lat]}],
            },
        }

    @staticmethod
    def _response(state: str, emergencies: list[dict], features: list[dict]) -> dict:
        return {
            "emergencies": emergencies,
            "features": features,
            "mapBound": [[140.0, -38.0], [154.0, -28.0]],
            "stateName": state,
            "incidentsNumber": len(emergencies),
            "stateCount": len(emergencies),
        }

    async def test_zone_mode_fetches_and_returns_both_overlapping_states(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Reported point: incidents from NSW and VIC inside radius are both returned once."""
        lat, lon = -37.10359805304484, 144.11629199981692
        nsw_inc = self._emergency("AUREMER-nsw-122", 144.12, -37.10)
        vic_inc = self._emergency("AUREMER-vic-122", 144.13, -37.11)
        responses = {
            "nsw": self._response(
                "nsw",
                [nsw_inc, vic_inc],
                [_make_feature("AUREMER-nsw-122", "nsw"), _make_feature("AUREMER-vic-122", "vic")],
            ),
            "vic": self._response(
                "vic",
                [vic_inc],
                [_make_feature("AUREMER-vic-122", "vic")],
            ),
        }

        async def fake_fetch(state: str) -> dict:
            return responses[state]

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=lat,
            longitude=lon,
        )

        data = await coordinator._async_update_data()

        fetched = {c.args[0] for c in mock_client.async_get_emergencies_by_state.call_args_list}
        assert fetched == {"nsw", "vic"}
        ids = sorted(i.id for i in data.incidents)
        assert ids == ["AUREMER-nsw-122", "AUREMER-vic-122"]

    async def test_zone_mode_kerang_returns_vic_incident_within_radius(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Kerang (VIC town inside NSW box): a VIC incident within radius is returned."""
        lat, lon = -35.73, 143.92
        vic_inc = self._emergency("AUREMER-vic-kerang", 143.93, -35.74)
        responses = {
            "nsw": self._response("nsw", [], []),
            "vic": self._response(
                "vic",
                [vic_inc],
                [_make_feature("AUREMER-vic-kerang", "vic")],
            ),
        }

        async def fake_fetch(state: str) -> dict:
            return responses[state]

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=lat,
            longitude=lon,
        )

        data = await coordinator._async_update_data()

        fetched = {c.args[0] for c in mock_client.async_get_emergencies_by_state.call_args_list}
        assert fetched == {"nsw", "vic"}
        assert [i.id for i in data.incidents] == ["AUREMER-vic-kerang"]

    async def test_person_mode_fetches_and_returns_both_overlapping_states(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
    ) -> None:
        """Person at the reported point: both states are fetched; duplicate IDs appear once."""
        lat, lon = -37.10359805304484, 144.11629199981692
        hass.states.async_set("person.john", "home", {"latitude": lat, "longitude": lon})
        nsw_inc = self._emergency("AUREMER-nsw-122p", 144.12, -37.10)
        vic_inc = self._emergency("AUREMER-vic-122p", 144.13, -37.11)
        responses = {
            "nsw": self._response(
                "nsw",
                [nsw_inc, vic_inc],
                [
                    _make_feature("AUREMER-nsw-122p", "nsw"),
                    _make_feature("AUREMER-vic-122p", "vic"),
                ],
            ),
            "vic": self._response(
                "vic",
                [vic_inc],
                [_make_feature("AUREMER-vic-122p", "vic")],
            ),
        }

        async def fake_fetch(state: str) -> dict:
            return responses[state]

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        data = await coordinator._async_update_data()

        fetched = {c.args[0] for c in mock_client.async_get_emergencies_by_state.call_args_list}
        assert fetched == {"nsw", "vic"}
        ids = sorted(i.id for i in data.incidents)
        assert ids == ["AUREMER-nsw-122p", "AUREMER-vic-122p"]


class TestIssue247BoundedStateFetch:
    """State requests overlap, retain request order, and have a finite budget."""

    async def test_fetches_states_concurrently_and_merges_in_state_order(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """A slow earlier state does not serialize later requests or reorder results."""
        import asyncio

        lat, lon = -37.10359805304484, 144.11629199981692
        first_started = asyncio.Event()
        second_started = asyncio.Event()
        release_first = asyncio.Event()
        responses = {
            "nsw": TestIssue122OverlappingStateBoxes._response(
                "nsw",
                [TestIssue122OverlappingStateBoxes._emergency("ordered-nsw", 144.12, -37.10)],
                [_make_feature("ordered-nsw", "nsw")],
            ),
            "vic": TestIssue122OverlappingStateBoxes._response(
                "vic",
                [TestIssue122OverlappingStateBoxes._emergency("ordered-vic", 144.13, -37.11)],
                [_make_feature("ordered-vic", "vic")],
            ),
        }

        async def fake_fetch(state: str) -> dict:
            if state == "nsw":
                first_started.set()
                await release_first.wait()
            else:
                await first_started.wait()
                second_started.set()
            return responses[state]

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=lat,
            longitude=lon,
        )
        task = asyncio.create_task(coordinator._fetch_states_filtered(["nsw", "vic"]))
        await asyncio.wait_for(second_started.wait(), timeout=1)
        release_first.set()
        observations, complete = await task
        assert [item.card["id"] for item in observations] == ["ordered-nsw", "ordered-vic"]
        assert complete

    def test_incomplete_snapshot_takes_maximum_severity_and_retains_containment(self) -> None:
        """Advice data cannot downgrade a prior Emergency Warning snapshot."""
        prior_incident = EmergencyIncident(
            id="same",
            headline="Contained emergency",
            alert_level="extreme",
            alert_text="Emergency Warning",
            event_type="Bushfire",
            event_icon="fire",
            status="Active",
            size=None,
            source="ABC",
            location=Coordinate(-37.1, 144.1),
            updated=datetime.now(UTC),
            hazard_severity="extreme",
            official_warning_tier="Emergency Warning",
            distance_km=7.8,
            direction="NE",
            contains_point=True,
        )
        previous = CoordinatorData(
            instance_type=INSTANCE_TYPE_ZONE,
            incidents=[prior_incident],
            total_count=1,
            highest_alert_level="extreme",
            highest_official_warning_tier="Emergency Warning",
            highest_hazard_severity="extreme",
            containing_incidents=[prior_incident],
            inside_polygon=True,
            inside_emergency_warning=True,
            highest_containing_alert_level="extreme",
            highest_containing_official_warning_tier="Emergency Warning",
        )
        current_incident = replace(
            prior_incident,
            alert_level="moderate",
            alert_text="Advice",
            headline="Current advice outside",
            official_warning_tier="Advice",
            distance_km=2.3,
            contains_point=False,
        )
        emergency_tie = replace(
            prior_incident,
            id="other",
            headline="Other emergency",
            distance_km=2.3,
            direction="SW",
            contains_point=False,
        )
        current = CoordinatorData(
            instance_type=INSTANCE_TYPE_ZONE,
            incidents=[current_incident, emergency_tie],
            highest_alert_level="extreme",
            highest_official_warning_tier="Emergency Warning",
            highest_hazard_severity="extreme",
            inside_polygon=False,
        )
        merged = ABCEmergencyCoordinator._preserve_incomplete_snapshot(previous, current)
        assert merged.highest_alert_level == "extreme"
        assert merged.highest_official_warning_tier == "Emergency Warning"
        assert merged.highest_hazard_severity == "extreme"
        assert merged.highest_containing_alert_level == "extreme"
        assert merged.highest_containing_official_warning_tier == "Emergency Warning"
        assert merged.inside_polygon
        assert merged.inside_emergency_warning
        from custom_components.abcemergency.binary_sensor import BINARY_SENSOR_DESCRIPTIONS

        emergency_binary = next(
            d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "emergency_warning"
        )
        assert emergency_binary.is_on_fn(merged)
        assert merged.containing_incidents == [prior_incident]
        assert merged.containing_incidents[0].alert_level == "extreme"
        assert merged.incidents[0].alert_level == "moderate"
        assert [incident.id for incident in merged.incidents] == ["same", "other"]
        # Model what a containing duplicate does in the full concatenated feed: its later
        # occurrence wins the value but retains the initial key position.
        legacy_order = {
            incident.id: incident for incident in [*merged.incidents, *merged.containing_incidents]
        }
        assert list(legacy_order.values()) == [prior_incident, emergency_tie]
        assert emergency_binary.attr_fn is not None
        assert emergency_binary.attr_fn(merged) == {
            "count": 2,
            "nearest_headline": "Other emergency",
            "nearest_distance_km": 2.3,
            "nearest_direction": "SW",
        }

        watch_binary = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "watch_and_act")
        advice_binary = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "advice")
        assert watch_binary.attr_fn is not None
        assert advice_binary.attr_fn is not None
        assert watch_binary.attr_fn(merged) == {
            "count": 2,
            "nearest_headline": "Other emergency",
            "nearest_distance_km": 2.3,
            "nearest_direction": "SW",
        }
        assert advice_binary.attr_fn(merged) == {
            "count": 2,
            "nearest_headline": "Other emergency",
            "nearest_distance_km": 2.3,
            "nearest_direction": "SW",
        }

    async def test_incomplete_initial_snapshot_is_explicitly_uncertain(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """No prior snapshot means partial coverage cannot imply no alert."""

        async def fake_fetch(state: str) -> dict:
            if state == "nsw":
                return TestIssue122OverlappingStateBoxes._response("nsw", [], [])
            raise ABCEmergencyConnectionError("state feed down")

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        data = await coordinator._async_update_data()
        assert data.feed_incomplete
        assert data.alert_unclassified
        assert data.highest_alert_level == ""
        assert data.nearby_count == 0
        assert data.last_successful_feed_check is None

    async def test_eight_state_entries_share_global_fetch_cap(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
    ) -> None:
        """State-mode entries also share the upstream request cap."""
        import asyncio

        active = 0
        peak = 0
        release = asyncio.Event()
        four_started = asyncio.Event()

        async def blocked(state: str) -> dict:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            if peak >= 4:
                four_started.set()
            await release.wait()
            active -= 1
            return TestIssue122OverlappingStateBoxes._response(state, [], [])

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=blocked)
        coordinators = [
            ABCEmergencyCoordinator(
                hass,
                mock_client,
                mock_config_entry_state,
                instance_type=INSTANCE_TYPE_STATE,
                state=f"state-{index}",
            )
            for index in range(8)
        ]
        tasks = [asyncio.create_task(c._update_state_mode()) for c in coordinators]
        await asyncio.wait_for(four_started.wait(), timeout=1)
        await asyncio.sleep(0)
        assert peak == 4
        assert mock_client.async_get_emergencies_by_state.await_count == 4
        release.set()
        await asyncio.gather(*tasks)
        assert peak == 4
        assert mock_client.async_get_emergencies_by_state.await_count == 8

    async def test_actual_global_cap_is_four(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """The production shared semaphore limits global concurrency to four."""
        import asyncio

        active = 0
        peak = 0
        release = asyncio.Event()
        entered = asyncio.Event()

        async def fake_fetch(state: str) -> dict:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            if peak >= 4:
                entered.set()
            await release.wait()
            active -= 1
            return TestIssue122OverlappingStateBoxes._response(state, [], [])

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        coordinators = [
            ABCEmergencyCoordinator(
                hass,
                mock_client,
                mock_config_entry_zone,
                instance_type=INSTANCE_TYPE_ZONE,
                latitude=-37.1,
                longitude=144.1,
            )
            for _ in range(2)
        ]
        tasks = [
            asyncio.create_task(c._fetch_states_filtered(states))
            for c, states in zip(
                coordinators, (["nsw", "vic", "qld"], ["sa", "wa", "tas"]), strict=True
            )
        ]
        await asyncio.wait_for(entered.wait(), timeout=1)
        await asyncio.sleep(0)
        assert peak == 4
        release.set()
        await asyncio.gather(*tasks)
        assert peak <= 4

    async def test_cancellation_propagates_and_releases_shared_capacity(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Cancellation stops the request and does not hold the shared slot."""
        import asyncio

        import custom_components.abcemergency.coordinator as coordinator_module

        semaphore = asyncio.Semaphore(1)
        monkeypatch.setattr(coordinator_module, "_STATE_FETCH_LIMIT", semaphore)
        started = asyncio.Event()

        async def blocked(state: str) -> dict:
            started.set()
            await asyncio.Event().wait()
            return TestIssue122OverlappingStateBoxes._response(state, [], [])

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=blocked)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        task = asyncio.create_task(coordinator._fetch_states_filtered(["nsw"]))
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert semaphore._value == 1

    async def test_global_semaphore_bounds_two_coordinators(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The shared semaphore caps requests across independent coordinators."""
        import asyncio

        import custom_components.abcemergency.coordinator as coordinator_module

        gate = asyncio.Semaphore(1)
        monkeypatch.setattr(coordinator_module, "_STATE_FETCH_LIMIT", gate)
        monkeypatch.setattr(
            coordinator_module, "_STATE_FETCH_LIMIT_LOOP", asyncio.get_running_loop()
        )
        active = 0
        peak = 0
        release = asyncio.Event()
        entered = asyncio.Event()

        async def fake_fetch(state: str) -> dict:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            entered.set()
            await release.wait()
            active -= 1
            return TestIssue122OverlappingStateBoxes._response(state, [], [])

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        first = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        second = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        one = asyncio.create_task(first._fetch_states_filtered(["nsw"]))
        await asyncio.wait_for(entered.wait(), timeout=1)
        two = asyncio.create_task(second._fetch_states_filtered(["vic"]))
        await asyncio.sleep(0)
        assert peak == 1
        release.set()
        await asyncio.gather(one, two)
        assert peak == 1

    async def test_state_mode_uses_the_same_shared_fetch_cap(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_state: MockConfigEntry,
        empty_api_response: dict,
    ) -> None:
        """State-mode refreshes also use the shared request path."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty_api_response)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_state,
            instance_type=INSTANCE_TYPE_STATE,
            state="nsw",
        )
        data = await coordinator._async_update_data()
        assert data.feed_incomplete is False
        mock_client.async_get_emergencies_by_state.assert_awaited_once_with("nsw")

    def test_partial_aggregate_retention_preserves_nearby_winner(self) -> None:
        """Missing-feed state must retain existing nearby count and winner."""
        incident = EmergencyIncident(
            id="near",
            headline="Nearby",
            alert_level=AlertLevel.EMERGENCY,
            alert_text="Emergency Warning",
            event_type="Bushfire",
            event_icon="fire",
            status="Going",
            size=None,
            source="test",
            location=Coordinate(-37.1, 144.1),
            updated=datetime.now(UTC),
            distance_km=3.2,
        )
        previous = CoordinatorData(
            incidents=[incident],
            total_count=1,
            nearby_count=1,
            nearest_distance_km=3.2,
            nearest_incident=incident,
            highest_alert_level=AlertLevel.EMERGENCY,
            instance_type=INSTANCE_TYPE_ZONE,
        )
        partial = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            highest_alert_level="",
            feed_incomplete=True,
            instance_type=INSTANCE_TYPE_ZONE,
        )
        merged = ABCEmergencyCoordinator._preserve_previous_aggregates(previous, partial)
        assert merged.nearby_count == 1
        assert merged.nearest_distance_km == 3.2
        assert merged.nearest_incident is incident
        from custom_components.abcemergency.binary_sensor import _is_active_alert

        assert _is_active_alert(merged)

    async def test_partial_binary_positive_condition_only_is_available(
        self,
        hass: HomeAssistant,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Each partial safety binary is available only on its own positive."""
        from unittest.mock import MagicMock

        from custom_components.abcemergency.binary_sensor import (
            BINARY_SENSOR_DESCRIPTIONS,
            ABCEmergencyBinarySensor,
        )
        from custom_components.abcemergency.models import CoordinatorData

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.setup_interrupted = False
        coordinator.data = CoordinatorData(feed_incomplete=True, alert_unclassified=True)
        entities = {
            desc.key: ABCEmergencyBinarySensor(coordinator, mock_config_entry_zone, desc)
            for desc in BINARY_SENSOR_DESCRIPTIONS
        }
        assert all(not entity.available for entity in entities.values())
        coordinator.data = replace(coordinator.data, highest_alert_level=AlertLevel.ADVICE)
        assert entities["advice"].available
        assert not entities["emergency_warning"].available
        assert not entities["watch_and_act"].available

    async def test_successful_empty_state_response_is_not_a_timeout(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """A completed empty feed is distinct from no response."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=TestIssue122OverlappingStateBoxes._response("nsw", [], [])
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        observations, complete = await coordinator._fetch_states_filtered(["nsw"])
        assert observations == []
        assert complete

    async def test_mixed_connection_failure_and_state_timeout_fails_refresh(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Connection failure plus a timeout leaves no trustworthy feed."""
        import asyncio

        import custom_components.abcemergency.coordinator as coordinator_module

        monkeypatch.setattr(coordinator_module, "_STATE_FETCH_TIMEOUT", 0.01)

        async def mixed(state: str) -> dict:
            if state == "nsw":
                raise ABCEmergencyConnectionError("unavailable")
            await asyncio.Event().wait()

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=mixed)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        with pytest.raises(UpdateFailed, match="No state feeds returned data"):
            await coordinator._fetch_states_filtered(["nsw", "vic"])

    async def test_all_hung_state_requests_timeout_as_update_failed(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """No completed state result at the overall deadline is a failed refresh."""
        import asyncio

        import custom_components.abcemergency.coordinator as coordinator_module

        monkeypatch.setattr(coordinator_module, "_STATE_FETCH_TIMEOUT", 0.01)

        async def hang(state: str) -> dict:
            await asyncio.Event().wait()

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=hang)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()

    async def test_successful_state_results_are_kept_when_slow_state_times_out(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Timeout retains completed state results and marks coverage incomplete."""
        import asyncio

        import custom_components.abcemergency.coordinator as coordinator_module

        monkeypatch.setattr(coordinator_module, "_STATE_FETCH_TIMEOUT", 0.02)
        slow_started = asyncio.Event()

        async def fake_fetch(state: str) -> dict:
            if state == "nsw":
                slow_started.set()
                await asyncio.Event().wait()
            else:
                await slow_started.wait()
                return TestIssue122OverlappingStateBoxes._response(
                    "vic",
                    [TestIssue122OverlappingStateBoxes._emergency("quick-vic", 144.1, -37.1)],
                    [],
                )
            raise AssertionError("cancelled request resumed")

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        observations, complete = await coordinator._fetch_states_filtered(["nsw", "vic"])
        assert [item.card["id"] for item in observations] == ["quick-vic"]
        assert complete is False
        assert coordinator._last_feed_incomplete

    async def test_request_budget_includes_time_waiting_for_shared_capacity(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Queue time counts against the whole refresh budget."""
        import asyncio

        import custom_components.abcemergency.coordinator as coordinator_module

        monkeypatch.setattr(coordinator_module, "_STATE_FETCH_TIMEOUT", 0.02)
        gate = asyncio.Semaphore(1)
        await gate.acquire()
        monkeypatch.setattr(coordinator_module, "_STATE_FETCH_LIMIT", gate)
        monkeypatch.setattr(
            coordinator_module, "_STATE_FETCH_LIMIT_LOOP", asyncio.get_running_loop()
        )
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value=TestIssue122OverlappingStateBoxes._response("nsw", [], [])
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        with pytest.raises(UpdateFailed, match="No state feeds completed"):
            await coordinator._fetch_states_filtered(["nsw"])
        assert coordinator._last_feed_incomplete
        mock_client.async_get_emergencies_by_state.assert_not_awaited()

    async def test_partial_outside_escalation_preserves_previous_tier_until_return(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """A partial outside escalation preserves the previous tier until return."""
        from custom_components.abcemergency.const import ContainmentState

        incident = EmergencyIncident(
            id="return-escalation",
            headline="Alert",
            alert_level=AlertLevel.EMERGENCY,
            alert_text="Emergency Warning",
            event_type="Bushfire",
            event_icon="fire",
            status="Active",
            size=None,
            source="ABC",
            location=Coordinate(-37.1, 144.1),
            updated=datetime.now(UTC),
            distance_km=3,
            hazard_severity="extreme",
            official_warning_tier="Emergency Warning",
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        coordinator._first_containment_check = False
        coordinator._previous_containment_state = {
            incident.id: ContainmentState(
                was_containing=True,
                alert_level=AlertLevel.ADVICE,
                alert_text="Advice",
                official_warning_tier="Advice",
                tier_continuity_unknown=False,
            )
        }
        coordinator._previously_containing_incidents = {incident.id: incident}
        outside_partial = CoordinatorData(
            incidents=[replace(incident, alert_level=AlertLevel.ADVICE, alert_text="Advice")],
            feed_incomplete=True,
            instance_type=INSTANCE_TYPE_ZONE,
            location_available=True,
            current_latitude=-37.1,
            current_longitude=144.1,
        )
        coordinator._fire_containment_events(outside_partial)
        assert (
            coordinator._previous_containment_state[incident.id]["alert_level"] == AlertLevel.ADVICE
        )
        returned = replace(
            outside_partial,
            containing_incidents=[incident],
            inside_polygon=True,
            feed_incomplete=False,
        )
        with patch.object(coordinator, "_fire_severity_changed_event") as changed:
            coordinator._fire_containment_events(returned)
        changed.assert_called_once()
        assert changed.call_args.kwargs["previous_alert_level"] == AlertLevel.ADVICE
        assert changed.call_args.kwargs["previous_official_warning_tier"] == "Advice"

    async def test_partial_outside_upgrade_keeps_containment_tiers_consistent(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """A partial outside emergency upgrade does not split sensor/event state."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
            ABCEmergencyBinarySensor,
        )
        from custom_components.abcemergency.const import ContainmentState

        prior = EmergencyIncident(
            id="partial-upgrade",
            headline="Synthetic partial upgrade",
            alert_level=AlertLevel.ADVICE,
            alert_text="Advice",
            event_type="Bushfire",
            event_icon="fire",
            status="Active",
            size=None,
            source="Synthetic",
            location=Coordinate(-37.1, 144.1),
            updated=datetime.now(UTC),
            distance_km=3,
            official_warning_tier="Advice",
        )
        observed = replace(
            prior,
            alert_level=AlertLevel.EMERGENCY,
            alert_text="Emergency Warning",
            official_warning_tier="Emergency Warning",
            distance_km=157.8,
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        coordinator._first_containment_check = False
        coordinator._previous_containment_state = {
            prior.id: ContainmentState(
                was_containing=True,
                alert_level=prior.alert_level,
                alert_text=prior.alert_text,
                official_warning_tier=prior.official_warning_tier,
                tier_continuity_unknown=False,
            )
        }
        coordinator._previously_containing_incidents = {prior.id: prior}
        previous = CoordinatorData(
            incidents=[prior],
            containing_incidents=[prior],
            inside_polygon=True,
            inside_advice=True,
            highest_containing_alert_level=AlertLevel.ADVICE,
            instance_type=INSTANCE_TYPE_ZONE,
            location_available=True,
            current_latitude=-37.1,
            current_longitude=144.1,
        )
        partial = CoordinatorData(
            incidents=[observed],
            feed_incomplete=True,
            instance_type=INSTANCE_TYPE_ZONE,
            location_available=True,
            current_latitude=-37.1,
            current_longitude=144.1,
        )
        retained = ABCEmergencyCoordinator._preserve_incomplete_snapshot(previous, partial)
        coordinator.data = retained
        emergency_description = next(
            description
            for description in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS
            if description.key == "inside_emergency_warning"
        )
        emergency_sensor = ABCEmergencyBinarySensor(
            coordinator, mock_config_entry_zone, emergency_description
        )
        severity_events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed",
            lambda event: severity_events.append(event),
        )
        coordinator._fire_containment_events(retained)
        await hass.async_block_till_done()
        assert not emergency_sensor.is_on
        assert retained.containing_incidents[0].alert_level == AlertLevel.ADVICE
        assert retained.incidents[0].alert_level == AlertLevel.EMERGENCY
        assert not retained.inside_emergency_warning
        assert retained.containing_incidents[0].distance_km == 3
        assert retained.incidents[0].distance_km == 157.8
        assert retained.unmatched_containment_marker_ids == {prior.id}
        assert not severity_events
        assert coordinator._previous_containment_state[prior.id]["alert_level"] == AlertLevel.ADVICE
        current_containing_emergency = replace(observed, distance_km=277)
        moved_out = replace(current_containing_emergency, alert_level=AlertLevel.ADVICE)
        current_by_id_emergency = replace(current_containing_emergency, distance_km=180)
        previous_advice = replace(
            previous,
            incidents=[prior],
            containing_incidents=[prior],
            highest_alert_level=AlertLevel.ADVICE,
            highest_containing_alert_level=AlertLevel.ADVICE,
        )
        containing_only_upgrade = ABCEmergencyCoordinator._preserve_incomplete_snapshot(
            previous_advice,
            replace(
                partial,
                incidents=[],
                containing_incidents=[observed],
                incidents_by_type={"Bushfire": 1},
            ),
        )
        assert containing_only_upgrade.containing_incidents[0].alert_level == AlertLevel.EMERGENCY
        assert containing_only_upgrade.containing_incidents[0].distance_km == 157.8
        current_by_id_snapshot = ABCEmergencyCoordinator._preserve_incomplete_snapshot(
            previous,
            replace(
                partial,
                incidents=[current_by_id_emergency],
                containing_incidents=[current_by_id_emergency],
            ),
        )
        assert current_by_id_snapshot.incidents[0].distance_km == 180
        moved_out_snapshot = ABCEmergencyCoordinator._preserve_incomplete_snapshot(
            previous,
            replace(
                partial,
                incidents=[prior],
                containing_incidents=[moved_out],
                incidents_by_type={"Bushfire": 1},
                highest_alert_level=AlertLevel.ADVICE,
            ),
        )
        assert moved_out_snapshot.incidents[0].distance_km == 3
        assert moved_out_snapshot.containing_incidents[0].distance_km == 277
        assert not severity_events
        assert coordinator._previous_containment_state[prior.id]["alert_level"] == AlertLevel.ADVICE

    async def test_partial_outside_downgrade_keeps_sensor_and_events_conservative(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """A partial outside downgrade must not replace known Emergency tier."""
        from custom_components.abcemergency.const import ContainmentState

        incident = EmergencyIncident(
            id="return-escalation",
            headline="Alert",
            alert_level=AlertLevel.EMERGENCY,
            alert_text="Emergency Warning",
            event_type="Bushfire",
            event_icon="fire",
            status="Active",
            size=None,
            source="ABC",
            location=Coordinate(-37.1, 144.1),
            updated=datetime.now(UTC),
            distance_km=3,
            hazard_severity="extreme",
            official_warning_tier="Emergency Warning",
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        coordinator._first_containment_check = False
        coordinator._previous_containment_state = {
            incident.id: ContainmentState(
                was_containing=True,
                alert_level=AlertLevel.EMERGENCY,
                alert_text="Emergency Warning",
                official_warning_tier="Emergency Warning",
                tier_continuity_unknown=False,
            )
        }
        coordinator._previously_containing_incidents = {incident.id: incident}
        outside_partial = CoordinatorData(
            incidents=[replace(incident, alert_level=AlertLevel.ADVICE, alert_text="Advice")],
            feed_incomplete=True,
            instance_type=INSTANCE_TYPE_ZONE,
            location_available=True,
            current_latitude=-37.1,
            current_longitude=144.1,
        )
        previous_data = CoordinatorData(
            incidents=[incident],
            containing_incidents=[incident],
            inside_polygon=True,
            inside_emergency_warning=True,
            inside_watch_and_act=True,
            inside_advice=True,
            highest_containing_alert_level=AlertLevel.EMERGENCY,
            feed_incomplete=False,
            instance_type=INSTANCE_TYPE_ZONE,
            location_available=True,
            current_latitude=-37.1,
            current_longitude=144.1,
        )
        outside_partial = ABCEmergencyCoordinator._preserve_incomplete_snapshot(
            previous_data, outside_partial
        )
        coordinator._fire_containment_events(outside_partial)
        assert outside_partial.incidents[0].alert_level == AlertLevel.ADVICE
        assert outside_partial.inside_emergency_warning
        assert outside_partial.containing_incidents[0].alert_level == AlertLevel.EMERGENCY
        assert outside_partial.highest_containing_alert_level == AlertLevel.EMERGENCY
        assert outside_partial.highest_containing_official_warning_tier == "Emergency Warning"
        assert (
            coordinator._previous_containment_state[incident.id]["alert_level"]
            == AlertLevel.EMERGENCY
        )
        returned = replace(
            outside_partial,
            containing_incidents=[incident],
            inside_polygon=True,
            feed_incomplete=False,
        )
        with patch.object(coordinator, "_fire_severity_changed_event") as changed:
            coordinator._fire_containment_events(returned)
        changed.assert_not_called()
        assert (
            coordinator._previous_containment_state[incident.id]["alert_level"]
            == AlertLevel.EMERGENCY
        )
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
            ABCEmergencyBinarySensor,
        )

        emergency_sensor_description = next(
            description
            for description in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS
            if description.key == "inside_emergency_warning"
        )
        emergency_sensor = ABCEmergencyBinarySensor(
            coordinator, mock_config_entry_zone, emergency_sensor_description
        )
        coordinator.data = outside_partial
        assert emergency_sensor.is_on

    async def test_partial_containment_only_downgrade_waits_for_complete_feed(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """A far-centroid containing warning keeps its tier until complete coverage."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
            ABCEmergencyBinarySensor,
        )

        api_response_with_far_centroid_but_containing_polygon = (
            TestContainmentDetection._far_centroid_containing_response()
        )
        initial_response = deepcopy(api_response_with_far_centroid_but_containing_polygon)
        initial_emergency = initial_response["emergencies"][0]
        initial_emergency["alertLevelInfoPrepared"] = {
            "text": "Emergency",
            "level": "extreme",
            "style": "extreme",
        }
        advice_response = deepcopy(api_response_with_far_centroid_but_containing_polygon)
        advice_emergency = advice_response["emergencies"][0]
        advice_emergency["alertLevelInfoPrepared"] = {
            "text": "Advice",
            "level": "moderate",
            "style": "moderate",
        }
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=initial_response)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        containment_events: list[Event] = []
        hass.bus.async_listen(
            "abc_emergency_containment_severity_changed",
            lambda event: containment_events.append(event),
        )
        emergency_sensor_description = next(
            description
            for description in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS
            if description.key == "inside_emergency_warning"
        )
        emergency_sensor = ABCEmergencyBinarySensor(
            coordinator, mock_config_entry_zone, emergency_sensor_description
        )

        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert not coordinator.data.incidents
        assert len(coordinator.data.containing_incidents) == 1
        assert emergency_sensor.is_on

        previous_data = coordinator.data
        retained_nearby = ABCEmergencyCoordinator._preserve_incomplete_snapshot(
            previous_data,
            replace(
                previous_data,
                incidents=[
                    replace(previous_data.containing_incidents[0], alert_level=AlertLevel.ADVICE)
                ],
                containing_incidents=[
                    replace(previous_data.containing_incidents[0], alert_level=AlertLevel.ADVICE)
                ],
                feed_incomplete=True,
            ),
        )
        assert retained_nearby.incidents[0].alert_level == AlertLevel.ADVICE
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=advice_response)
        original_fetch = coordinator._fetch_states_filtered

        async def partial_fetch(states: list[str]) -> tuple[list[_SourceObservation], bool]:
            observations, _ = await original_fetch(states)
            coordinator._last_feed_incomplete = True
            return observations, False

        coordinator._fetch_states_filtered = partial_fetch  # type: ignore[method-assign]
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert coordinator.data.feed_incomplete
        assert not coordinator.data.incidents
        assert len(coordinator.data.containing_incidents) == 1
        assert coordinator.data.containing_incidents[0].alert_level == AlertLevel.EMERGENCY
        assert emergency_sensor.is_on
        assert emergency_sensor.extra_state_attributes["count"] == 1
        assert containment_events == []

        async def complete_fetch(states: list[str]) -> tuple[list[_SourceObservation], bool]:
            observations, _ = await original_fetch(states)
            coordinator._last_feed_incomplete = False
            return observations, True

        coordinator._fetch_states_filtered = complete_fetch  # type: ignore[method-assign]
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert not coordinator.data.feed_incomplete
        assert len(coordinator.data.containing_incidents) == 1
        assert coordinator.data.containing_incidents[0].alert_level == AlertLevel.ADVICE
        assert not emergency_sensor.is_on
        assert len(containment_events) == 1
        assert containment_events[0].data["previous_alert_level"] == AlertLevel.EMERGENCY
        assert containment_events[0].data["new_alert_level"] == AlertLevel.ADVICE

    async def test_partial_outside_then_complete_outside_fires_single_exit(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Partial outside observations must not consume a later confirmed exit."""
        from dataclasses import replace

        from custom_components.abcemergency.const import ContainmentState

        incident = EmergencyIncident(
            id="outside-partial",
            headline="Alert",
            alert_level=AlertLevel.EMERGENCY,
            alert_text="Emergency Warning",
            event_type="Bushfire",
            event_icon="fire",
            status="Active",
            size=None,
            source="ABC",
            location=Coordinate(-37.1, 144.1),
            updated=datetime.now(UTC),
            distance_km=3,
            hazard_severity="extreme",
            official_warning_tier="Emergency Warning",
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.1,
            longitude=144.1,
        )
        coordinator._first_containment_check = False
        coordinator._previous_containment_state = {
            incident.id: ContainmentState(
                was_containing=True,
                alert_level=incident.alert_level,
                alert_text=incident.alert_text,
            )
        }
        coordinator._previously_containing_incidents = {incident.id: incident}
        partial = CoordinatorData(
            incidents=[incident],
            containing_incidents=[],
            feed_incomplete=True,
            instance_type=INSTANCE_TYPE_ZONE,
            location_available=True,
            current_latitude=-37.1,
            current_longitude=144.1,
        )
        with patch.object(coordinator, "_fire_exited_polygon_event") as exited:
            coordinator._fire_containment_events(partial)
            exited.assert_not_called()
        assert coordinator._previous_containment_state[incident.id]["was_containing"]
        complete = replace(partial, feed_incomplete=False)
        with patch.object(coordinator, "_fire_exited_polygon_event") as exited:
            coordinator._fire_containment_events(complete)
            exited.assert_called_once()
        assert coordinator._previous_containment_state[incident.id]["was_containing"] is False

    async def test_partial_feed_preserves_previous_containment_snapshot(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """A partial feed does not report the missing state's polygon as exited."""
        lat, lon = -37.10359805304484, 144.11629199981692
        response = TestIssue122OverlappingStateBoxes._response(
            "nsw",
            [TestIssue122OverlappingStateBoxes._emergency("kept-alert", 144.12, -37.10)],
            [_make_feature("kept-alert", "nsw")],
        )
        calls = 0

        async def fake_fetch(state: str) -> dict:
            nonlocal calls
            calls += 1
            if calls > 1 and state == "nsw":
                raise ABCEmergencyConnectionError("temporary failure")
            if calls > 1:
                return TestIssue122OverlappingStateBoxes._response("vic", [], [])
            return response

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=lat,
            longitude=lon,
        )
        from dataclasses import replace

        from custom_components.abcemergency.const import ContainmentState

        first = await coordinator._async_update_data()
        incident = first.incidents[0]
        first = replace(
            first,
            containing_incidents=[incident],
            inside_polygon=True,
            inside_advice=True,
        )
        coordinator._first_containment_check = False
        coordinator._previous_containment_state = {
            incident.id: ContainmentState(
                was_containing=True,
                alert_level=incident.alert_level,
                alert_text=incident.alert_text,
            )
        }
        previous = dict(coordinator._previous_containment_state)
        previous_incidents = dict(coordinator._previously_containing_incidents)
        data_with_location_missing = replace(first, location_available=False)
        with patch.object(coordinator, "_fire_exited_polygon_event") as exited:
            coordinator._fire_containment_events(data_with_location_missing)
            assert coordinator._previous_containment_state.keys() >= previous.keys()

        with (
            patch.object(coordinator, "_fire_exited_polygon_event") as exited,
            patch.object(coordinator, "_fire_inside_polygon_event") as inside,
        ):
            coordinator.data = first
            second = await coordinator._async_update_data()
            assert second.feed_incomplete
            assert coordinator._previous_containment_state[incident.id]["was_containing"] is True
            assert {i.id for i in second.incidents} >= {i.id for i in first.incidents}
            assert second.highest_alert_level == first.highest_alert_level
            assert second.highest_official_warning_tier == first.highest_official_warning_tier
            assert second.highest_hazard_severity == first.highest_hazard_severity
            assert second.inside_polygon is True
            assert coordinator._previous_containment_state.keys() >= previous.keys()
            assert coordinator._previously_containing_incidents.keys() >= previous_incidents.keys()
            exited.assert_not_called()
            inside.assert_called()


class TestIssue122PartialStateFailure:
    """Issue #122 review: one failed state must not discard successful state data."""

    @staticmethod
    def _vic_only_response() -> dict:
        emergency = TestIssue122OverlappingStateBoxes._emergency(
            "AUREMER-vic-partial", 144.13, -37.11
        )
        return TestIssue122OverlappingStateBoxes._response(
            "vic",
            [emergency],
            [_make_feature("AUREMER-vic-partial", "vic")],
        )

    async def test_zone_mode_keeps_successful_state_when_other_state_fails(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """NSW fails, VIC succeeds: VIC incidents are kept and the NSW failure is logged."""
        lat, lon = -37.10359805304484, 144.11629199981692
        vic_response = self._vic_only_response()

        async def fake_fetch(state: str) -> dict:
            if state == "nsw":
                raise ABCEmergencyConnectionError("nsw down")
            return vic_response

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=lat,
            longitude=lon,
        )

        with caplog.at_level("WARNING"):
            data = await coordinator._async_update_data()

        assert [i.id for i in data.incidents] == ["AUREMER-vic-partial"]
        assert "configured state" in caplog.text
        assert "nsw" not in caplog.text
        assert "AUREMER-vic-partial" not in caplog.text
        assert (
            len([record for record in caplog.records if record.name.endswith("coordinator")]) == 1
        )

    async def test_person_mode_keeps_successful_state_when_other_state_fails(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_person: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Person: VIC API error, NSW succeeds: NSW incidents are kept and VIC is logged."""
        lat, lon = -37.10359805304484, 144.11629199981692
        hass.states.async_set("person.john", "home", {"latitude": lat, "longitude": lon})
        nsw_emergency = TestIssue122OverlappingStateBoxes._emergency(
            "AUREMER-nsw-partial", 144.12, -37.10
        )
        nsw_response = TestIssue122OverlappingStateBoxes._response(
            "nsw",
            [nsw_emergency],
            [_make_feature("AUREMER-nsw-partial", "nsw")],
        )

        async def fake_fetch(state: str) -> dict:
            if state == "vic":
                raise ABCEmergencyAPIError("vic api")
            return nsw_response

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_person,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.john",
        )

        with caplog.at_level("WARNING"):
            data = await coordinator._async_update_data()

        assert [i.id for i in data.incidents] == ["AUREMER-nsw-partial"]
        assert data.feed_complete is False
        assert "configured state" in caplog.text
        assert "vic" not in caplog.text
        assert (
            len([record for record in caplog.records if record.name.endswith("coordinator")]) == 1
        )

    async def test_zone_mode_marks_feed_incomplete_when_one_state_fails(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """A successful empty state does not hide another state's fetch failure."""
        lat, lon = -37.10359805304484, 144.11629199981692
        empty_response = TestIssue122OverlappingStateBoxes._response("vic", [], [])

        async def fake_fetch(state: str) -> dict:
            if state == "nsw":
                raise ABCEmergencyConnectionError("nsw down")
            return empty_response

        mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=lat,
            longitude=lon,
        )

        data = await coordinator._async_update_data()

        assert data.feed_complete is False
        assert data.nearby_count == 0

    async def test_zone_mode_raises_when_every_state_fails(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """All requested states fail: UpdateFailed is raised."""
        mock_client.async_get_emergencies_by_state = AsyncMock(
            side_effect=ABCEmergencyConnectionError("down")
        )
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.10359805304484,
            longitude=144.11629199981692,
        )

        with pytest.raises(UpdateFailed, match="Connection error"):
            await coordinator._async_update_data()


class TestIssue122DedupeAcrossStates:
    """Issue #122 review: an incident returned by two state fetches appears once."""

    async def test_incident_returned_by_two_states_is_deduplicated(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Untagged responses keep all emergencies, so the shared ID repeats and is skipped."""
        shared = TestIssue122OverlappingStateBoxes._emergency("AUREMER-shared", 144.12, -37.10)
        untagged = TestIssue122OverlappingStateBoxes._response("nsw", [shared], [])
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=untagged)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-37.10359805304484,
            longitude=144.11629199981692,
        )

        data = await coordinator._async_update_data()

        assert mock_client.async_get_emergencies_by_state.await_count == 2
        assert [i.id for i in data.incidents] == ["AUREMER-shared"]


_ALL_RADIUS_KEYS = (
    CONF_RADIUS_BUSHFIRE,
    CONF_RADIUS_EARTHQUAKE,
    CONF_RADIUS_STORM,
    CONF_RADIUS_FLOOD,
    CONF_RADIUS_FIRE,
    CONF_RADIUS_HEAT,
    CONF_RADIUS_OTHER,
)


def _zone_entry_with_radii(overrides: dict[str, int]) -> MockConfigEntry:
    """Build a zone config entry with every radius set and the given overrides."""
    data: dict[str, object] = {
        CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
        CONF_ZONE_NAME: "Radius test",
        CONF_LATITUDE: -33.8688,
        CONF_LONGITUDE: 151.2093,
        **dict.fromkeys(_ALL_RADIUS_KEYS, 50),
        **overrides,
    }
    return MockConfigEntry(domain=DOMAIN, data=data, unique_id="abc_emergency_zone_radius")


class TestRadiusAwareStateFetch:
    """Issue #122 blocker: the state feed follows the configured radius."""

    async def test_yass_large_radius_fetches_vic_feed(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Yass with a 150 km bushfire radius must fetch the VIC feed too."""
        entry = _zone_entry_with_radii({CONF_RADIUS_BUSHFIRE: 150})
        empty = {
            "emergencies": [],
            "features": [],
            "mapBound": [],
            "stateName": "x",
            "incidentsNumber": 0,
            "stateCount": 0,
        }
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            entry,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-34.85,
            longitude=148.91,
        )
        await coordinator._async_update_data()

        fetched = {c.args[0] for c in mock_client.async_get_emergencies_by_state.call_args_list}
        assert "vic" in fetched

    async def test_narrow_radius_zone_does_not_fetch_far_vic(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
    ) -> None:
        """Sydney with a 25 km radius fetches NSW only."""
        entry = _zone_entry_with_radii(dict.fromkeys(_ALL_RADIUS_KEYS, 25))
        empty = {
            "emergencies": [],
            "features": [],
            "mapBound": [],
            "stateName": "x",
            "incidentsNumber": 0,
            "stateCount": 0,
        }
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty)

        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            entry,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        await coordinator._async_update_data()

        fetched = {c.args[0] for c in mock_client.async_get_emergencies_by_state.call_args_list}
        assert fetched == {"nsw"}


class TestFeedCompleteFlag:
    """Coordinator marks partial zone feeds incomplete (issue #226)."""

    async def test_unparsed_emergency_marks_feed_incomplete(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """An emergency that cannot be located marks the zone feed incomplete."""
        bad = {
            **sample_api_response["emergencies"][0],
            "id": "AUREMER-no-location",
            "geometry": {"type": "LineString", "coordinates": [[150.0, -33.0]]},
        }
        nsw_feature = {"id": "AUREMER-no-location", "properties": {"state": "nsw"}}
        response = {
            **sample_api_response,
            "emergencies": [*sample_api_response["emergencies"], bad],
            "features": [*sample_api_response["features"], nsw_feature],
        }
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        data = await coordinator._async_update_data()
        assert data.feed_complete is False
        assert data.location_available is True

    async def test_complete_zone_feed_is_marked_complete(
        self,
        hass: HomeAssistant,
        mock_client: MagicMock,
        mock_config_entry_zone: MockConfigEntry,
        sample_api_response: dict,
    ) -> None:
        """A zone feed with every emergency parsed stays complete."""
        mock_client.async_get_emergencies_by_state = AsyncMock(return_value=sample_api_response)
        coordinator = ABCEmergencyCoordinator(
            hass,
            mock_client,
            mock_config_entry_zone,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=-33.8688,
            longitude=151.2093,
        )
        data = await coordinator._async_update_data()
        assert data.feed_complete is True
