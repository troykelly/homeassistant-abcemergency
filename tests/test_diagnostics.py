"""Tests for the redacted config entry diagnostics download."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from unittest.mock import MagicMock

from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
    AlertLevel,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.abcemergency.models import (
    Coordinate,
    CoordinatorData,
    EmergencyIncident,
)

# Identifiable values that must never appear in the serialized download.
SECRET_LATITUDE = -33.8688
SECRET_LONGITUDE = 151.2093
SECRET_ZONE_NAME = "Quokka Lane Home"
SECRET_PERSON_NAME = "Alice Zanzibar"
SECRET_PERSON_ENTITY = "person.alice_zanzibar"
SECRET_INCIDENT_ID = "AUREMER-SECRET-999"
SECRET_HEADLINE = "Bushfire at 42 Wallaby Crescent"


def _incident() -> EmergencyIncident:
    """Return an incident carrying identifiable coordinates and text."""
    return EmergencyIncident(
        id=SECRET_INCIDENT_ID,
        headline=SECRET_HEADLINE,
        alert_level=AlertLevel.EMERGENCY,
        alert_text="Emergency",
        event_type="Bushfire",
        event_icon="fire",
        status="Out of control",
        size="500 ha",
        source="NSW Rural Fire Service",
        location=Coordinate(latitude=-33.9111, longitude=151.2222),
        updated=datetime(2025, 1, 15, 10, 30, 0, tzinfo=UTC),
        distance_km=10.5,
        bearing=180.0,
        direction="S",
    )


def _make_entry(data: Mapping[str, str | float]) -> MockConfigEntry:
    """Return a config entry with the given data."""
    return MockConfigEntry(domain=DOMAIN, data=data, unique_id="unique-diag")


def _make_coordinator(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    instance_type: str,
) -> ABCEmergencyCoordinator:
    """Return a real coordinator registered for the entry."""
    entry.add_to_hass(hass)
    client = MagicMock()
    if instance_type == INSTANCE_TYPE_STATE:
        coordinator = ABCEmergencyCoordinator(
            hass, client, entry, instance_type=INSTANCE_TYPE_STATE, state="nsw"
        )
    elif instance_type == INSTANCE_TYPE_ZONE:
        coordinator = ABCEmergencyCoordinator(
            hass,
            client,
            entry,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=SECRET_LATITUDE,
            longitude=SECRET_LONGITUDE,
        )
    else:
        coordinator = ABCEmergencyCoordinator(
            hass,
            client,
            entry,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id=SECRET_PERSON_ENTITY,
        )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    return coordinator


def _assert_redacted(diagnostics: dict[str, object]) -> None:
    """Assert the download is JSON serializable and free of identifiable values."""
    serialized = json.dumps(diagnostics)
    for secret in (
        str(SECRET_LATITUDE),
        str(SECRET_LONGITUDE),
        "-33.9111",
        "151.2222",
        SECRET_ZONE_NAME,
        SECRET_PERSON_NAME,
        SECRET_PERSON_ENTITY,
        SECRET_INCIDENT_ID,
        SECRET_HEADLINE,
        "Wallaby",
    ):
        assert secret not in serialized


class TestDiagnosticsStateMode:
    """Diagnostics for state mode."""

    async def test_reports_status_fields(self, hass: HomeAssistant) -> None:
        """State mode reports mode, state code, refresh status and counts."""
        entry = _make_entry({CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"})
        coordinator = _make_coordinator(hass, entry, INSTANCE_TYPE_STATE)
        coordinator.data = CoordinatorData(
            incidents=[_incident()],
            total_count=1,
            incidents_by_type={"Bushfire": 1},
            instance_type=INSTANCE_TYPE_STATE,
        )
        coordinator.last_update_success = True

        result = await async_get_config_entry_diagnostics(hass, entry)

        json.dumps(result)
        assert result["integration_version"]
        assert result["instance_type"] == INSTANCE_TYPE_STATE
        assert result["selected_state"] == "nsw"
        assert result["loaded"] is True
        assert result["last_refresh_succeeded"] is True
        assert result["total_count"] == 1
        assert result["incidents_by_type"] == {"Bushfire": 1}
        _assert_redacted(result)

    async def test_reports_failed_refresh(self, hass: HomeAssistant) -> None:
        """A failed refresh is reported with the last known counts."""
        entry = _make_entry({CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"})
        coordinator = _make_coordinator(hass, entry, INSTANCE_TYPE_STATE)
        coordinator.data = None
        coordinator.last_update_success = False

        result = await async_get_config_entry_diagnostics(hass, entry)

        json.dumps(result)
        assert result["last_refresh_succeeded"] is False
        assert result["total_count"] is None
        _assert_redacted(result)


class TestDiagnosticsZoneMode:
    """Diagnostics for zone mode."""

    async def test_redacts_coordinates_and_zone_name(self, hass: HomeAssistant) -> None:
        """Zone coordinates and name never appear in the download."""
        entry = _make_entry(
            {
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: SECRET_ZONE_NAME,
                CONF_LATITUDE: SECRET_LATITUDE,
                CONF_LONGITUDE: SECRET_LONGITUDE,
            }
        )
        coordinator = _make_coordinator(hass, entry, INSTANCE_TYPE_ZONE)
        coordinator.data = CoordinatorData(
            incidents=[_incident()],
            total_count=1,
            nearby_count=1,
            instance_type=INSTANCE_TYPE_ZONE,
            current_latitude=SECRET_LATITUDE,
            current_longitude=SECRET_LONGITUDE,
            containing_incidents=[_incident()],
            inside_polygon=True,
        )
        coordinator.last_update_success = True

        result = await async_get_config_entry_diagnostics(hass, entry)

        json.dumps(result)
        assert result["instance_type"] == INSTANCE_TYPE_ZONE
        assert result["selected_state"] is None
        assert result["nearby_count"] == 1
        assert result["containing_count"] == 1
        assert result["inside_polygon"] is True
        assert result["location_available"] is True
        _assert_redacted(result)


class TestDiagnosticsPersonMode:
    """Diagnostics for person mode."""

    async def test_reports_location_unavailable_without_identity(self, hass: HomeAssistant) -> None:
        """Person mode reports location availability without the person identity."""
        entry = _make_entry(
            {
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                CONF_PERSON_ENTITY_ID: SECRET_PERSON_ENTITY,
                CONF_PERSON_NAME: SECRET_PERSON_NAME,
            }
        )
        coordinator = _make_coordinator(hass, entry, INSTANCE_TYPE_PERSON)
        coordinator.data = CoordinatorData(
            instance_type=INSTANCE_TYPE_PERSON,
            location_available=False,
        )
        coordinator.last_update_success = True

        result = await async_get_config_entry_diagnostics(hass, entry)

        json.dumps(result)
        assert result["instance_type"] == INSTANCE_TYPE_PERSON
        assert result["location_available"] is False
        assert result["last_refresh_succeeded"] is True
        _assert_redacted(result)


class TestDiagnosticsNotLoaded:
    """Diagnostics when the entry has no running coordinator."""

    async def test_reports_not_loaded(self, hass: HomeAssistant) -> None:
        """An entry without a coordinator reports loaded as false."""
        entry = _make_entry({CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"})
        entry.add_to_hass(hass)

        result = await async_get_config_entry_diagnostics(hass, entry)

        json.dumps(result)
        assert result["loaded"] is False
        assert result["last_refresh_succeeded"] is None
        assert result["integration_version"]
        _assert_redacted(result)
