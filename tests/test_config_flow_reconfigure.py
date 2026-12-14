"""Tests for the ABC Emergency Reconfigure flow (#143).

Reconfigure lets a user replace the monitored state, zone location, or
person entity of an existing config entry without deleting and recreating
it. The entry's entry_id (and therefore entity identity) must be preserved,
so existing automations that reference the entities keep working.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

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
from custom_components.abcemergency.exceptions import (
    ABCEmergencyAPIError,
    ABCEmergencyConnectionError,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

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


@pytest.fixture
async def stub_setup(hass: HomeAssistant) -> AsyncGenerator[AsyncMock]:
    """Replace integration setup for tests that cover only the flow.

    A successful reconfigure schedules a reload. Settle it here, while the
    stub is still in place.
    """
    with patch(
        "custom_components.abcemergency.async_setup_entry",
        return_value=True,
    ) as setup:
        yield setup
        await hass.async_block_till_done()


@pytest.fixture(autouse=True)
async def no_real_requests(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Fail any test that reaches the real API, including during a reload."""
    with patch(
        "custom_components.abcemergency.api.ABCEmergencyClient._async_request",
        side_effect=ABCEmergencyConnectionError("tests must not call the real API"),
    ) as real_request:
        yield
        await hass.async_block_till_done()
    real_request.assert_not_called()


@pytest.mark.usefixtures("stub_setup")
class TestReconfigureState:
    """Reconfigure flow for a state instance."""

    async def test_shows_current_state_and_preserves_entry_id(
        self,
        hass: HomeAssistant,
        mock_api_client: AsyncMock,
        stub_setup: AsyncMock,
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

        await hass.async_block_till_done()
        stub_setup.assert_awaited_once()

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

    async def test_connection_error_shows_error_and_keeps_entry(
        self,
        hass: HomeAssistant,
    ) -> None:
        """A connectivity failure during reconfigure shows an error and leaves the entry alone."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
            mock.return_value.async_get_emergencies_by_state = AsyncMock(
                side_effect=ABCEmergencyConnectionError("Connection failed")
            )

            result = await entry.start_reconfigure_flow(hass)
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_STATE: "vic"},
            )

        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "cannot_connect"}
        unchanged = hass.config_entries.async_get_entry(entry.entry_id)
        assert unchanged is not None
        assert unchanged.data[CONF_STATE] == "nsw"

    async def test_api_error_shows_error_and_keeps_entry(
        self,
        hass: HomeAssistant,
    ) -> None:
        """An API error during reconfigure shows an error and leaves the entry alone."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
            mock.return_value.async_get_emergencies_by_state = AsyncMock(
                side_effect=ABCEmergencyAPIError("API error")
            )

            result = await entry.start_reconfigure_flow(hass)
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_STATE: "vic"},
            )

        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "api_error"}
        unchanged = hass.config_entries.async_get_entry(entry.entry_id)
        assert unchanged is not None
        assert unchanged.data[CONF_STATE] == "nsw"

    async def test_unexpected_error_shows_unknown_and_keeps_entry(
        self,
        hass: HomeAssistant,
    ) -> None:
        """An unexpected error during reconfigure shows 'unknown' and leaves the entry alone.

        Also exercises the form re-render with the just-submitted state as the
        suggested value (the ``current_state = state`` branch) once errors
        are present.
        """
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
            mock.return_value.async_get_emergencies_by_state = AsyncMock(
                side_effect=RuntimeError("Unexpected")
            )

            result = await entry.start_reconfigure_flow(hass)
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_STATE: "vic"},
            )

        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "unknown"}
        schema = result["data_schema"].schema
        state_key = next(k for k in schema if k == CONF_STATE)
        assert state_key.description == {"suggested_value": "vic"}
        unchanged = hass.config_entries.async_get_entry(entry.entry_id)
        assert unchanged is not None
        assert unchanged.data[CONF_STATE] == "nsw"


@pytest.mark.usefixtures("stub_setup")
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
        # Replacing the zone name must update its derived unique_id too
        # (review finding BLOCKING 1), since the name did not change here
        # the unique_id stays the same.
        assert updated.unique_id == "abc_emergency_zone_home"

    async def test_renaming_zone_updates_unique_id(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Renaming a zone must update its derived unique_id (review BLOCKING 1)."""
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
        original_entry_id = entry.entry_id

        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Holiday House",
                "location": {"latitude": -37.8136, "longitude": 144.9631},
            },
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"

        updated = hass.config_entries.async_get_entry(original_entry_id)
        assert updated is not None
        assert updated.data[CONF_ZONE_NAME] == "Holiday House"
        assert updated.unique_id == "abc_emergency_zone_holiday_house"

    async def test_duplicate_zone_name_does_not_change_entry(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Renaming a zone to a name another entry already owns aborts cleanly.

        Review finding BLOCKING 1: without a duplicate check, a zone could
        take another entry's zone name/unique_id and the entry would change
        anyway. This must abort with ``already_configured`` and leave the
        entry being reconfigured untouched.
        """
        other = MockConfigEntry(
            domain=DOMAIN,
            version=3,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Holiday House",
                CONF_LATITUDE: -37.8136,
                CONF_LONGITUDE: 144.9631,
            },
            unique_id="abc_emergency_zone_holiday_house",
        )
        other.add_to_hass(hass)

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
                CONF_ZONE_NAME: "Holiday House",
                "location": {"latitude": -33.8688, "longitude": 151.2093},
            },
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"

        unchanged = hass.config_entries.async_get_entry(entry.entry_id)
        assert unchanged is not None
        assert unchanged.data[CONF_ZONE_NAME] == "Home", (
            "entry must be unchanged on duplicate target"
        )
        assert unchanged.data[CONF_LATITUDE] == -33.8688
        assert unchanged.unique_id == "abc_emergency_zone_home"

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

    async def test_empty_zone_name_shows_error_without_changing_entry(
        self,
        hass: HomeAssistant,
    ) -> None:
        """A blank zone name is rejected; the entry is unchanged."""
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
                CONF_ZONE_NAME: "   ",
                "location": {"latitude": -33.8688, "longitude": 151.2093},
            },
        )

        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "name_required"}

        unchanged = hass.config_entries.async_get_entry(entry.entry_id)
        assert unchanged is not None
        assert unchanged.data[CONF_ZONE_NAME] == "Home"


@pytest.mark.usefixtures("stub_setup")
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
        await hass.async_block_till_done()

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

    async def test_uses_entity_registry_name_when_present(
        self,
        hass: HomeAssistant,
    ) -> None:
        """A registered person entity's registry name is used, not friendly_name."""
        ent_reg = er.async_get(hass)
        ent_reg.async_get_or_create(
            "person",
            "abcemergency_test",
            "jane",
            suggested_object_id="jane",
            config_entry=None,
        )
        entry_registration = ent_reg.async_get("person.jane")
        assert entry_registration is not None
        updated_registration = entry_registration.__class__(
            **{
                **{
                    attribute: getattr(entry_registration, attribute)
                    for attribute in entry_registration.__slots__
                    if attribute not in {"domain", "_cache", "__weakref__"}
                },
                "name": "Registry Jane",
            }
        )
        ent_reg.entities[entry_registration.entity_id] = updated_registration
        hass.states.async_set("person.jane", "home", {"friendly_name": "State Jane"})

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
        assert result["reason"] == "reconfigure_successful"

        updated = hass.config_entries.async_get_entry(entry.entry_id)
        assert updated is not None
        # The registry name must win over the state's friendly_name.
        assert updated.data[CONF_PERSON_NAME] == "Registry Jane"
        await hass.async_block_till_done()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=60))
        await hass.async_block_till_done()

    async def test_falls_back_to_entity_id_when_no_name_available(
        self,
        hass: HomeAssistant,
    ) -> None:
        """With no registry entry and no friendly_name, derive a name from the entity_id."""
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
            {CONF_PERSON_ENTITY_ID: "person.unregistered_guest"},
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"

        updated = hass.config_entries.async_get_entry(entry.entry_id)
        assert updated is not None
        assert updated.data[CONF_PERSON_NAME] == "Unregistered Guest"


class TestReconfigurePreservesEntityIdentity:
    """Review finding BLOCKING 2: renaming an entry via Reconfigure must not
    rename its existing geo_location/sensor/binary_sensor entities.

    config_flow.py updates the entry *title* on a successful reconfigure
    (state, zone and person all do this), and before the fix,
    geo_location.py (and sensor.py/binary_sensor.py) derived their
    unique_id/entity_id prefix from that live title. These tests assert the
    actual entity_id in the state machine/registry before and after
    reconfiguring, not just a helper function's return value, since that is
    what an automation actually references.
    """

    async def test_zone_rename_does_not_change_geo_location_entity_id(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Renaming a zone must not rename its geo_location marker (review BLOCKING 2).

        Sensors and binary_sensors are already stable across Reconfigure
        because their unique_id is keyed on ``config_entry.entry_id`` (see
        ``ABCEmergencyEntity.__init__`` via ``_attr_unique_id =
        f"{config_entry.entry_id}_{description.key}"``), so a sensor-only
        assertion passes even on the pre-fix code and does not catch the
        bug. The geo_location platform is the one that keyed its
        unique_id/entity_id on the live, Reconfigure-mutable entry title
        (``_get_instance_source`` returning ``entry.title``), so this test
        creates a real incident marker and checks *its* entity_id and
        unique_id survive a title-changing reconfigure, read through
        ``hass.states`` and the entity registry - exactly what an
        automation referencing the marker depends on.
        """
        from pytest_homeassistant_custom_component.common import MockConfigEntry as MCE

        from custom_components.abcemergency.const import (
            CONF_RADIUS_EARTHQUAKE,
            CONF_RADIUS_FIRE,
            CONF_RADIUS_FLOOD,
            CONF_RADIUS_HEAT,
            CONF_RADIUS_OTHER,
            CONF_RADIUS_STORM,
            DEFAULT_RADIUS_BUSHFIRE,
            DEFAULT_RADIUS_EARTHQUAKE,
            DEFAULT_RADIUS_FIRE,
            DEFAULT_RADIUS_FLOOD,
            DEFAULT_RADIUS_HEAT,
            DEFAULT_RADIUS_OTHER,
            DEFAULT_RADIUS_STORM,
        )

        entry = MCE(
            domain=DOMAIN,
            version=3,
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
            title="ABC Emergency (Home)",
        )
        entry.add_to_hass(hass)

        # One nearby bushfire so the geo_location platform creates a marker
        # entity for it (an empty feed creates no geo_location entities at
        # all, which cannot exercise this bug).
        api_response_one_incident = {
            "emergencies": [
                {
                    "id": "AUREMER-NEARBY",
                    "headline": "Bushfire Near Home",
                    "to": "/emergency/warning/AUREMER-NEARBY",
                    "alertLevelInfoPrepared": {
                        "text": "Advice",
                        "level": "moderate",
                        "style": "moderate",
                    },
                    "emergencyTimestampPrepared": {
                        "date": "2026-01-01T00:00:00+00:00",
                        "formattedTime": "12:00:00 pm AEDT",
                        "prefix": "Effective from",
                        "updatedTime": "2026-01-01T00:00:00+00:00",
                    },
                    "eventLabelPrepared": {
                        "icon": "fire",
                        "labelText": "Bushfire",
                    },
                    "cardBody": {
                        "type": "Bush Fire",
                        "size": "10 ha",
                        "status": "Going",
                        "source": "NSW RFS",
                    },
                    "geometry": {
                        "type": "Point",
                        "coordinates": [151.22, -33.88],
                    },
                }
            ],
            "features": [],
            "mapBound": [[151.0, -34.0], [151.5, -33.5]],
            "stateName": "nsw",
            "incidentsNumber": 1,
            "stateCount": 1,
        }

        with patch("custom_components.abcemergency.ABCEmergencyClient") as mock_client_class:
            mock_client = mock_client_class.return_value
            mock_client.async_get_emergencies_by_state = AsyncMock(
                return_value=api_response_one_incident
            )

            await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()

        # The marker's entity_id/unique_id before reconfigure. Found by
        # scanning the geo_location domain rather than hardcoding the
        # expected id, so the assertion is driven by what is actually in
        # the state machine, not by a guess that happens to match.
        ent_reg = er.async_get(hass)

        def find_marker_entity_id() -> str:
            matches = [
                state.entity_id
                for state in hass.states.async_all("geo_location")
                if state.attributes.get("event_type") == "Bushfire"
            ]
            assert len(matches) == 1, f"expected exactly one marker, found {matches}"
            return matches[0]

        marker_entity_id_before = find_marker_entity_id()
        registry_entry_before = ent_reg.async_get(marker_entity_id_before)
        assert registry_entry_before is not None
        marker_unique_id_before = registry_entry_before.unique_id

        # Sanity: the marker's unique_id/entity_id are keyed on the current
        # (pre-rename) title, not just "abc_emergency_...".
        assert "home" in marker_entity_id_before

        # Reconfigure: rename the zone (title changes to "ABC Emergency (Treehouse)").
        with patch("custom_components.abcemergency.ABCEmergencyClient") as mock_client_class:
            mock_client = mock_client_class.return_value
            mock_client.async_get_emergencies_by_state = AsyncMock(
                return_value=api_response_one_incident
            )

            result = await entry.start_reconfigure_flow(hass)
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {
                    CONF_ZONE_NAME: "Treehouse",
                    "location": {"latitude": -33.8688, "longitude": 151.2093},
                },
            )
            assert result["type"] is FlowResultType.ABORT
            assert result["reason"] == "reconfigure_successful"
            await hass.async_block_till_done()

        # The title did change (sanity check this test exercises the rename).
        updated_entry = hass.config_entries.async_get_entry(entry.entry_id)
        assert updated_entry is not None
        assert updated_entry.title == "ABC Emergency (Treehouse)"
        assert updated_entry.data[CONF_ZONE_NAME] == "Treehouse"

        # The marker's identity (entity_id + unique_id) must be unchanged
        # even though the entry title changed (review BLOCKING 2). Under
        # the pre-fix code, geo_location._get_instance_source returned the
        # live entry.title, so after this rename a *new* entity_id
        # (geo_location.abc_emergency_treehouse_auremer_nearby, unique_id
        # "ABC Emergency (Treehouse)_AUREMER-NEARBY") is created for the
        # same incident, while the old entity_id is left behind as a
        # stale "unavailable; restored=True" placeholder in
        # ``hass.states`` rather than disappearing outright - so merely
        # checking ``hass.states.get(old_id) is not None`` would pass
        # even under the buggy pre-fix logic. The correct check is that
        # the *live* marker for this incident (state not "unavailable")
        # is still served under the original entity_id/unique_id, and
        # that no second live marker exists under a different id.
        state_after = hass.states.get(marker_entity_id_before)
        assert state_after is not None, (
            "geo_location marker entity_id must survive a Reconfigure title change"
        )
        assert state_after.state != "unavailable", (
            "the marker at the original entity_id must still be the live entity, "
            "not a stale 'restored' placeholder left behind by a renamed entity_id"
        )
        registry_entry_after = ent_reg.async_get(marker_entity_id_before)
        assert registry_entry_after is not None
        assert registry_entry_after.unique_id == marker_unique_id_before

        live_markers_after = [
            state.entity_id
            for state in hass.states.async_all("geo_location")
            if state.attributes.get("event_type") == "Bushfire" and state.state != "unavailable"
        ]
        assert live_markers_after == [marker_entity_id_before], (
            "exactly one live marker must exist, under the original entity_id; "
            f"found {live_markers_after}"
        )

    async def test_pre_existing_entry_without_entity_source_keeps_identity(
        self,
        hass: HomeAssistant,
    ) -> None:
        """An entry created before #143 added CONF_ENTITY_SOURCE still keeps
        its entity identity across Reconfigure: the field is frozen from the
        current title on first setup after upgrade (backward-compatible
        path, review BLOCKING 2).
        """
        from pytest_homeassistant_custom_component.common import MockConfigEntry as MCE

        from custom_components.abcemergency.const import CONF_ENTITY_SOURCE

        entry = MCE(
            domain=DOMAIN,
            version=3,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
            title="ABC Emergency (Home)",
        )
        entry.add_to_hass(hass)
        assert CONF_ENTITY_SOURCE not in entry.data, "fixture must simulate a pre-upgrade entry"

        api_response_empty = {
            "emergencies": [],
            "features": [],
            "mapBound": None,
            "stateName": "nsw",
            "incidentsNumber": 0,
            "stateCount": 0,
        }

        with patch("custom_components.abcemergency.ABCEmergencyClient") as mock_client_class:
            mock_client = mock_client_class.return_value
            mock_client.async_get_emergencies_by_state = AsyncMock(return_value=api_response_empty)

            await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()

        migrated_entry = hass.config_entries.async_get_entry(entry.entry_id)
        assert migrated_entry is not None
        assert migrated_entry.data[CONF_ENTITY_SOURCE] == "ABC Emergency (Home)"

        total_entity_id = "sensor.abc_emergency_home_total_incidents"
        assert hass.states.get(total_entity_id) is not None

        with patch("custom_components.abcemergency.ABCEmergencyClient") as mock_client_class:
            mock_client = mock_client_class.return_value
            mock_client.async_get_emergencies_by_state = AsyncMock(return_value=api_response_empty)

            result = await entry.start_reconfigure_flow(hass)
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {
                    CONF_ZONE_NAME: "Treehouse",
                    "location": {"latitude": -33.8688, "longitude": 151.2093},
                },
            )
            assert result["type"] is FlowResultType.ABORT
            assert result["reason"] == "reconfigure_successful"
            await hass.async_block_till_done()

        updated_entry = hass.config_entries.async_get_entry(entry.entry_id)
        assert updated_entry is not None
        assert updated_entry.title == "ABC Emergency (Treehouse)"

        # Identity frozen at the pre-upgrade title survives the rename.
        assert hass.states.get(total_entity_id) is not None


class TestCoreSchemaBackend:
    """The schema library must be the one Core's data entry flow uses (PR #243)."""

    def test_follows_core_flow_module_not_installed_packages(self) -> None:
        """Core on voluptuous with probatio installed must select voluptuous."""
        from types import ModuleType

        import voluptuous
        from homeassistant import data_entry_flow

        from custom_components.abcemergency import config_flow

        expected = getattr(data_entry_flow, "probatio", None) or data_entry_flow.vol
        assert config_flow.vol is expected
        assert config_flow._core_schema_backend(data_entry_flow) is expected

        old_core = ModuleType("old_core")
        old_core.vol = voluptuous  # type: ignore[attr-defined]
        assert config_flow._core_schema_backend(old_core) is voluptuous

        new_core = ModuleType("new_core")
        marker = ModuleType("probatio")
        new_core.probatio = marker  # type: ignore[attr-defined]
        new_core.vol = voluptuous  # type: ignore[attr-defined]
        assert config_flow._core_schema_backend(new_core) is marker
