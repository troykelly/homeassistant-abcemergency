"""Tests for the ABC Emergency Reconfigure flow (#143).

Reconfigure lets a user replace the monitored state, zone location, or
person entity of an existing config entry without deleting and recreating
it. The entry's entry_id (and therefore entity identity) must be preserved,
so existing automations that reference the entities keep working.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_RADIUS_BUSHFIRE,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@pytest.fixture
def mock_api_client() -> AsyncMock:
    """Mock ABC Emergency API client used by the state reconfigure step."""
    with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
        mock_client = mock.return_value
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={
                "emergencies": [],
                "features": [],
                "mapBound": [[140.0, -38.0], [154.0, -28.0]],
                "stateName": "vic",
                "incidentsNumber": 0,
                "stateCount": 0,
            }
        )
        yield mock


class TestReconfigureState:
    """Reconfigure flow for a state instance."""

    async def test_shows_current_state_and_preserves_entry_id(
        self,
        hass: HomeAssistant,
        mock_api_client: AsyncMock,
    ) -> None:
        """The reconfigure form opens with the existing target preselected."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
            unique_id="abc_emergency_state_nsw",
            title="ABC Emergency (New South Wales)",
        )
        entry.add_to_hass(hass)
        original_entry_id = entry.entry_id

        result = await entry.start_reconfigure_flow(hass)

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "reconfigure_state"
        # Current target is shown to the user via suggested/default value.
        schema = result["data_schema"].schema
        state_key = next(k for k in schema if k == CONF_STATE)
        assert state_key.description == {"suggested_value": "nsw"}

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATE: "vic"},
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"

        updated = hass.config_entries.async_get_entry(original_entry_id)
        assert updated is not None
        assert updated.entry_id == original_entry_id, "entry_id (entity identity) must be preserved"
        assert updated.data[CONF_STATE] == "vic"
        assert updated.unique_id == "abc_emergency_state_vic"

    async def test_duplicate_target_does_not_change_entry(
        self,
        hass: HomeAssistant,
        mock_api_client: AsyncMock,
    ) -> None:
        """Replacing with a state already monitored by another entry aborts cleanly."""
        other = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "vic"},
            unique_id="abc_emergency_state_vic",
        )
        other.add_to_hass(hass)

        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATE: "vic"},
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"

        unchanged = hass.config_entries.async_get_entry(entry.entry_id)
        assert unchanged is not None
        assert unchanged.data[CONF_STATE] == "nsw", "entry must be unchanged on duplicate target"
        assert unchanged.unique_id == "abc_emergency_state_nsw"

    async def test_reselecting_same_state_is_allowed(
        self,
        hass: HomeAssistant,
        mock_api_client: AsyncMock,
    ) -> None:
        """Submitting the current state again (no-op replacement) succeeds."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATE: "nsw"},
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"


class TestReconfigureZone:
    """Reconfigure flow for a zone (property) instance."""

    async def test_shows_current_location_and_preserves_entry_id(
        self,
        hass: HomeAssistant,
    ) -> None:
        """The reconfigure form opens with the existing location preselected."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
                CONF_RADIUS_BUSHFIRE: 50,
            },
            unique_id="abc_emergency_zone_home",
            title="ABC Emergency (Home)",
        )
        entry.add_to_hass(hass)
        original_entry_id = entry.entry_id

        result = await entry.start_reconfigure_flow(hass)

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "reconfigure_zone"
        schema = result["data_schema"].schema
        location_key = next(k for k in schema if k == "location")
        assert location_key.default() == {
            "latitude": -33.8688,
            "longitude": 151.2093,
        }

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Home",
                "location": {"latitude": -37.8136, "longitude": 144.9631},
            },
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"

        updated = hass.config_entries.async_get_entry(original_entry_id)
        assert updated is not None
        assert updated.entry_id == original_entry_id
        assert updated.data[CONF_LATITUDE] == -37.8136
        assert updated.data[CONF_LONGITUDE] == 144.9631
        # Radii are preserved, not reset.
        assert updated.data[CONF_RADIUS_BUSHFIRE] == 50

    async def test_rejects_unsupported_location_without_changing_entry(
        self,
        hass: HomeAssistant,
    ) -> None:
        """A point outside ABC Emergency coverage is rejected; the entry is unchanged."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
        )
        entry.add_to_hass(hass)

        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Home",
                "location": {"latitude": 51.5074, "longitude": -0.1278},
            },
        )

        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "unsupported_location"}

        unchanged = hass.config_entries.async_get_entry(entry.entry_id)
        assert unchanged is not None
        assert unchanged.data[CONF_LATITUDE] == -33.8688


class TestReconfigurePerson:
    """Reconfigure flow for a person instance."""

    async def test_shows_current_person_and_preserves_entry_id(
        self,
        hass: HomeAssistant,
    ) -> None:
        """The reconfigure form opens with the existing person preselected."""
        hass.states.async_set("person.jane", "home", {"friendly_name": "Jane"})

        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                CONF_PERSON_ENTITY_ID: "person.john",
                CONF_PERSON_NAME: "John",
                CONF_RADIUS_BUSHFIRE: 50,
            },
            unique_id="abc_emergency_person_person_john",
            title="ABC Emergency (John)",
        )
        entry.add_to_hass(hass)
        original_entry_id = entry.entry_id

        result = await entry.start_reconfigure_flow(hass)

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "reconfigure_person"
        schema = result["data_schema"].schema
        person_key = next(k for k in schema if k == CONF_PERSON_ENTITY_ID)
        assert person_key.description == {"suggested_value": "person.john"}

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PERSON_ENTITY_ID: "person.jane"},
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"

        updated = hass.config_entries.async_get_entry(original_entry_id)
        assert updated is not None
        assert updated.entry_id == original_entry_id
        assert updated.data[CONF_PERSON_ENTITY_ID] == "person.jane"
        assert updated.data[CONF_PERSON_NAME] == "Jane"
        assert updated.unique_id == "abc_emergency_person_person_jane"
        # Radii are preserved, not reset.
        assert updated.data[CONF_RADIUS_BUSHFIRE] == 50

    async def test_duplicate_person_does_not_change_entry(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Replacing with a person already monitored by another entry aborts cleanly."""
        other = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                CONF_PERSON_ENTITY_ID: "person.jane",
                CONF_PERSON_NAME: "Jane",
            },
            unique_id="abc_emergency_person_person_jane",
        )
        other.add_to_hass(hass)

        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                CONF_PERSON_ENTITY_ID: "person.john",
                CONF_PERSON_NAME: "John",
            },
            unique_id="abc_emergency_person_person_john",
        )
        entry.add_to_hass(hass)

        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PERSON_ENTITY_ID: "person.jane"},
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"

        unchanged = hass.config_entries.async_get_entry(entry.entry_id)
        assert unchanged is not None
        assert unchanged.data[CONF_PERSON_ENTITY_ID] == "person.john"
