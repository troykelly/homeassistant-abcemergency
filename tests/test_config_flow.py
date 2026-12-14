"""Tests for ABC Emergency config flow."""

from __future__ import annotations

import asyncio
import importlib
from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import web
from homeassistant import config_entries
from homeassistant.components import sensor
from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler
from homeassistant.const import (
    CONF_LATITUDE,
    CONF_LONGITUDE,
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    EVENT_STATE_CHANGED,
    __version__,
)
from homeassistant.core import Event, EventStateChangedData, callback
from homeassistant.data_entry_flow import FlowResultType, InvalidData, UnknownFlow
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import async_get_platforms
from homeassistant.helpers.http import current_request
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.abcemergency import PLATFORMS
from custom_components.abcemergency.config_flow import ABCEmergencyConfigFlow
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
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.exceptions import (
    ABCEmergencyAPIError,
    ABCEmergencyConnectionError,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator

    from homeassistant.config_entries import ConfigFlowResult
    from homeassistant.core import HomeAssistant


async def _submit_duplicate(
    hass: HomeAssistant, flow_id: str, user_input: dict[str, object]
) -> asyncio.Task[ConfigFlowResult]:
    """Submit again while the first submit runs; the duplicate must wait for it."""
    task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, user_input))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    return task


async def _assert_silent(task: asyncio.Task[ConfigFlowResult]) -> None:
    """The reply is HTTP 400 with no errors, which the dialog shows as nothing."""
    with pytest.raises(InvalidData) as err:
        await task
    assert err.value.schema_errors == {}


async def _disconnect(task: asyncio.Task[ConfigFlowResult]) -> None:
    """Cancel a request as Home Assistant does when the client goes away."""
    task.cancel()
    await asyncio.wait({task})


async def _saved_entry_ids(hass: HomeAssistant, hass_storage: dict[str, object]) -> list[str]:
    """Write pending storage and return the entry IDs that a restart would load."""
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    saved = hass_storage["core.config_entries"]["data"]["entries"]
    return [entry["entry_id"] for entry in saved if entry["domain"] == DOMAIN]


@pytest.fixture
def mock_setup_entry(hass: HomeAssistant) -> AsyncMock:
    """Mock setting up a config entry."""
    from custom_components.abcemergency.const import DOMAIN

    async def mock_setup(hass_instance: HomeAssistant, entry: ConfigEntry) -> bool:
        """Mock setup that initializes hass.data."""
        hass_instance.data.setdefault(DOMAIN, {})
        # Create a mock coordinator for the entry
        hass_instance.data[DOMAIN][entry.entry_id] = MagicMock()
        return True

    with patch(
        "custom_components.abcemergency.async_setup_entry",
        side_effect=mock_setup,
    ) as mock:
        yield mock


@pytest.fixture
def mock_api_client() -> AsyncMock:
    """Mock ABC Emergency API client."""
    with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
        mock_client = mock.return_value
        mock_client.async_get_emergencies_by_state = AsyncMock(
            return_value={
                "emergencies": [],
                "features": [],
                "mapBound": [[140.0, -38.0], [154.0, -28.0]],
                "stateName": "nsw",
                "incidentsNumber": 0,
                "stateCount": 0,
            }
        )
        yield mock


class TestConfigFlowUserStep:
    """Test the user step of config flow (instance type selection)."""

    async def test_form_is_shown(self, hass: HomeAssistant) -> None:
        """Test that the form is shown on first load."""
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "user"

    async def test_selecting_state_proceeds_to_state_step(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test selecting state instance type proceeds to state step."""
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE},
        )

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "state"

    async def test_selecting_zone_proceeds_to_zone_name_step(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test selecting zone instance type proceeds to zone_name step."""
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
        )

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "zone_name"

    async def test_selecting_person_proceeds_to_person_step(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test selecting person instance type proceeds to person step."""
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON},
        )

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "person"


class TestConfigFlowStateStep:
    """Test the state step of config flow."""

    async def test_state_selection_creates_entry(
        self,
        hass: HomeAssistant,
        mock_api_client: AsyncMock,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test selecting a state creates an entry."""
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE},
        )
        assert result["step_id"] == "state"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATE: "nsw"},
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["title"] == "ABC Emergency (New South Wales)"
        assert result["data"][CONF_INSTANCE_TYPE] == INSTANCE_TYPE_STATE
        assert result["data"][CONF_STATE] == "nsw"

    async def test_state_replay_during_api_validation_returns_unknown_flow(
        self, hass: HomeAssistant, mock_setup_entry: AsyncMock
    ) -> None:
        """A second request cannot race the state API validation."""
        fetch_started = asyncio.Event()
        release_fetch = asyncio.Event()

        async def slow_fetch(state: str) -> dict[str, object]:
            fetch_started.set()
            await release_fetch.wait()
            return {
                "emergencies": [],
                "features": [],
                "mapBound": [[140.0, -38.0], [154.0, -28.0]],
                "stateName": state,
                "incidentsNumber": 0,
                "stateCount": 0,
            }

        with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
            mock.return_value.async_get_emergencies_by_state = slow_fetch
            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE}
            )
            flow_id = result["flow_id"]
            first_task = asyncio.create_task(
                hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})
            )
            await fetch_started.wait()
            duplicate = await _submit_duplicate(hass, flow_id, {CONF_STATE: "tas"})
            release_fetch.set()
            result = await first_task
            await _assert_silent(duplicate)

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert len(hass.config_entries.async_entries(DOMAIN)) == 1

    async def test_connection_error_shows_error(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test connection error shows appropriate error message."""
        with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
            mock_client = mock.return_value
            mock_client.async_get_emergencies_by_state = AsyncMock(
                side_effect=ABCEmergencyConnectionError("Connection failed")
            )

            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE},
            )

            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_STATE: "nsw"},
            )

            assert result["type"] is FlowResultType.FORM
            assert result["errors"] == {"base": "cannot_connect"}

    async def test_api_error_shows_error(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test API error shows appropriate error message."""
        with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
            mock_client = mock.return_value
            mock_client.async_get_emergencies_by_state = AsyncMock(
                side_effect=ABCEmergencyAPIError("API error")
            )

            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE},
            )

            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_STATE: "vic"},
            )

            assert result["type"] is FlowResultType.FORM
            assert result["errors"] == {"base": "api_error"}

    async def test_unexpected_error_shows_unknown(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test unexpected error shows unknown error message."""
        with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
            mock_client = mock.return_value
            mock_client.async_get_emergencies_by_state = AsyncMock(
                side_effect=RuntimeError("Unexpected")
            )

            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE},
            )

            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_STATE: "qld"},
            )

            assert result["type"] is FlowResultType.FORM
            assert result["errors"] == {"base": "unknown"}

    async def test_duplicate_state_aborts(
        self,
        hass: HomeAssistant,
        mock_api_client: AsyncMock,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test that configuring same state twice aborts."""
        # Complete first entry
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATE: "nsw"},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY

        # Try to configure same state again
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATE: "nsw"},
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"


class TestConfigFlowZoneSteps:
    """Test the zone configuration flow."""

    async def test_zone_name_empty_shows_error(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test zone name empty shows error."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
        )
        assert result["step_id"] == "zone_name"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "",  # Empty name
                "location": {"latitude": -33.8688, "longitude": 151.2093},
            },
        )

        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "name_required"}

    async def test_zone_name_step_proceeds_to_radius(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test zone_name step proceeds to zone_radius."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
        )
        assert result["step_id"] == "zone_name"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Home",
                "location": {"latitude": -33.8688, "longitude": 151.2093},
            },
        )

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "zone_radius_mode"

    async def test_zone_flow_creates_entry(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test complete zone flow creates entry."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Home",
                "location": {"latitude": -33.8688, "longitude": 151.2093},
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {},  # Use default radii
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["title"] == "ABC Emergency (Home)"
        assert result["data"][CONF_INSTANCE_TYPE] == INSTANCE_TYPE_ZONE
        assert result["data"][CONF_ZONE_NAME] == "Home"
        assert result["data"][CONF_LATITUDE] == -33.8688
        assert result["data"][CONF_LONGITUDE] == 151.2093
        assert result["data"][CONF_RADIUS_BUSHFIRE] == DEFAULT_RADIUS_BUSHFIRE
        assert result["data"][CONF_RADIUS_EARTHQUAKE] == DEFAULT_RADIUS_EARTHQUAKE
        assert result["data"][CONF_RADIUS_STORM] == DEFAULT_RADIUS_STORM
        assert result["data"][CONF_RADIUS_FLOOD] == DEFAULT_RADIUS_FLOOD
        assert result["data"][CONF_RADIUS_FIRE] == DEFAULT_RADIUS_FIRE
        assert result["data"][CONF_RADIUS_HEAT] == DEFAULT_RADIUS_HEAT
        assert result["data"][CONF_RADIUS_OTHER] == DEFAULT_RADIUS_OTHER

    async def test_zone_replay_during_setup_returns_unknown_flow(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """A replay during slow entry setup does not abort the successful submit."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093
        setup_started = asyncio.Event()
        setup_release = asyncio.Event()

        async def slow_setup(hass_instance: HomeAssistant, entry: ConfigEntry) -> bool:
            setup_started.set()
            await setup_release.wait()
            return True

        mock_setup_entry.side_effect = slow_setup
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Slow Zone",
                "location": {"latitude": -33.8688, "longitude": 151.2093},
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "all"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_all": 20}
        )
        flow_id = result["flow_id"]
        first_task = asyncio.create_task(
            hass.config_entries.flow.async_configure(flow_id, {"radius_action": "confirm"})
        )
        await setup_started.wait()
        duplicate = await _submit_duplicate(hass, flow_id, {"radius_action": "confirm"})
        setup_release.set()
        result = await first_task
        await _assert_silent(duplicate)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert len(hass.config_entries.async_entries(DOMAIN)) == 1

    async def test_zone_concurrent_different_targets_are_independent(
        self, hass: HomeAssistant, mock_setup_entry: AsyncMock
    ) -> None:
        """Separate zone flows retain independent creation claims."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093
        flows: list[str] = []
        for name, latitude in (("North", -33.0), ("South", -34.0)):
            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {
                    CONF_ZONE_NAME: name,
                    "location": {"latitude": latitude, "longitude": 151.0},
                },
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {"radius_mode": "all"}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {"radius_all": 20}
            )
            flows.append(result["flow_id"])
        results = await asyncio.gather(
            *(
                hass.config_entries.flow.async_configure(flow_id, {"radius_action": "confirm"})
                for flow_id in flows
            )
        )
        assert all(result["type"] is FlowResultType.CREATE_ENTRY for result in results)
        assert len(hass.config_entries.async_entries(DOMAIN)) == 2

    async def test_zone_duplicate_added_before_final_submit_aborts(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """A duplicate entry that appears before the final submit is not created again."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Race Zone",
                "location": {"latitude": -33.8688, "longitude": 151.2093},
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "all"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_all": 20}
        )
        assert result["step_id"] == "zone_radius_review"

        MockConfigEntry(
            domain=DOMAIN,
            title="ABC Emergency (Race Zone)",
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE, CONF_ZONE_NAME: "Race Zone"},
            unique_id="abc_emergency_zone_race_zone",
        ).add_to_hass(hass)

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_action": "confirm"}
        )
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"
        assert len(hass.config_entries.async_entries(DOMAIN)) == 1

    async def test_zone_custom_radii(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test zone flow with custom radii."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Office",
                "location": {"latitude": -37.8136, "longitude": 144.9631},
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_RADIUS_BUSHFIRE: 100,
                CONF_RADIUS_EARTHQUAKE: 150,
                CONF_RADIUS_STORM: 100,
                CONF_RADIUS_FLOOD: 50,
                CONF_RADIUS_FIRE: 20,
                CONF_RADIUS_HEAT: 120,
                CONF_RADIUS_OTHER: 40,
            },
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_RADIUS_BUSHFIRE] == 100
        assert result["data"][CONF_RADIUS_EARTHQUAKE] == 150

    async def test_duplicate_zone_name_aborts(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test that configuring same zone name twice aborts."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093

        # Complete first zone entry
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Home",
                "location": {"latitude": -33.8688, "longitude": 151.2093},
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY

        # Try to configure same zone name again
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Home",
                "location": {"latitude": -34.0, "longitude": 151.0},
            },
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"


class TestConfigFlowPersonSteps:
    """Test the person configuration flow."""

    async def test_person_step_requires_entity(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test person step shows form."""
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON},
        )

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "person"

    async def test_person_name_from_entity_registry(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test person name is taken from entity registry when available."""
        from homeassistant.helpers import entity_registry as er

        # Create entity in registry with a custom name
        ent_reg = er.async_get(hass)
        ent_reg.async_get_or_create(
            domain="person",
            platform="test",
            unique_id="registry_person",
            suggested_object_id="registry_person",
        )
        # Update the entity entry with a name
        entity_entry = ent_reg.async_get("person.registry_person")
        if entity_entry:
            ent_reg.async_update_entity(
                "person.registry_person",
                name="Registry Name",
            )

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PERSON_ENTITY_ID: "person.registry_person"},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {},
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_PERSON_NAME] == "Registry Name"

    async def test_person_name_from_entity_id_fallback(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test person name falls back to entity_id when no other name available."""
        # Create person entity with no friendly_name attribute and no registry name
        hass.states.async_set(
            "person.some_user",
            "home",
            {},  # No friendly_name attribute
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PERSON_ENTITY_ID: "person.some_user"},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {},
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        # Name should be extracted from entity_id: "some_user" -> "Some User"
        assert result["data"][CONF_PERSON_NAME] == "Some User"

    async def test_person_flow_creates_entry(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test complete person flow creates entry."""
        # Create a mock person entity
        hass.states.async_set(
            "person.john",
            "home",
            {"friendly_name": "John", "latitude": -33.8688, "longitude": 151.2093},
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PERSON_ENTITY_ID: "person.john"},
        )
        assert result["step_id"] == "person_radius_mode"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {},  # Use default radii
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["title"] == "ABC Emergency (John)"
        assert result["data"][CONF_INSTANCE_TYPE] == INSTANCE_TYPE_PERSON
        assert result["data"][CONF_PERSON_ENTITY_ID] == "person.john"
        assert result["data"][CONF_PERSON_NAME] == "John"
        assert result["data"][CONF_RADIUS_BUSHFIRE] == DEFAULT_RADIUS_BUSHFIRE

    async def test_person_concurrent_final_submits_create_once(
        self, hass: HomeAssistant, mock_setup_entry: AsyncMock
    ) -> None:
        """Repeated person final submission during setup cannot create twice."""
        hass.states.async_set("person.concurrent", "home", {"friendly_name": "Concurrent"})
        setup_started = asyncio.Event()
        setup_release = asyncio.Event()

        async def slow_setup(hass_instance: HomeAssistant, entry: ConfigEntry) -> bool:
            setup_started.set()
            await setup_release.wait()
            return True

        mock_setup_entry.side_effect = slow_setup
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PERSON_ENTITY_ID: "person.concurrent"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "all"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_all": 20}
        )
        flow_id = result["flow_id"]
        first_task = asyncio.create_task(
            hass.config_entries.flow.async_configure(flow_id, {"radius_action": "confirm"})
        )
        await setup_started.wait()
        duplicate = await _submit_duplicate(hass, flow_id, {"radius_action": "confirm"})
        setup_release.set()
        result = await first_task
        await _assert_silent(duplicate)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert len(hass.config_entries.async_entries(DOMAIN)) == 1

    async def test_person_custom_radii(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test person flow with custom radii."""
        hass.states.async_set(
            "person.jane",
            "home",
            {"friendly_name": "Jane", "latitude": -33.8688, "longitude": 151.2093},
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PERSON_ENTITY_ID: "person.jane"},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_RADIUS_BUSHFIRE: 80,
                CONF_RADIUS_EARTHQUAKE: 120,
                CONF_RADIUS_STORM: 90,
                CONF_RADIUS_FLOOD: 40,
                CONF_RADIUS_FIRE: 15,
                CONF_RADIUS_HEAT: 110,
                CONF_RADIUS_OTHER: 35,
            },
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_RADIUS_BUSHFIRE] == 80

    async def test_duplicate_person_aborts(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test that configuring same person twice aborts."""
        hass.states.async_set(
            "person.john",
            "home",
            {"friendly_name": "John", "latitude": -33.8688, "longitude": 151.2093},
        )

        # Complete first person entry
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PERSON_ENTITY_ID: "person.john"},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY

        # Try to configure same person again
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PERSON_ENTITY_ID: "person.john"},
        )

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"


class TestOptionsFlow:
    """Test options flow."""

    async def test_options_flow_aborts_for_state(
        self,
        hass: HomeAssistant,
        mock_api_client: AsyncMock,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test options flow aborts for state instances."""
        # Create state entry
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATE: "nsw"},
        )

        # Get the config entry
        entry = hass.config_entries.async_entries(DOMAIN)[0]

        # Start options flow
        result = await hass.config_entries.options.async_init(entry.entry_id)

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "no_options_state"

    async def test_options_flow_for_zone(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test options flow for zone instances."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093

        # Create zone entry
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Home",
                "location": {"latitude": -33.8688, "longitude": 151.2093},
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {},
        )

        # Get the config entry
        entry = hass.config_entries.async_entries(DOMAIN)[0]

        # Start options flow
        result = await hass.config_entries.options.async_init(entry.entry_id)

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "radius_mode"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        assert result["step_id"] == "radius"

        # Update radius values
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_RADIUS_BUSHFIRE: 100,
                CONF_RADIUS_EARTHQUAKE: 200,
                CONF_RADIUS_STORM: 150,
                CONF_RADIUS_FLOOD: 60,
                CONF_RADIUS_FIRE: 25,
                CONF_RADIUS_HEAT: 150,
                CONF_RADIUS_OTHER: 50,
            },
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_RADIUS_BUSHFIRE] == 100
        assert result["data"][CONF_RADIUS_EARTHQUAKE] == 200

    async def test_options_flow_for_person(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """Test options flow for person instances."""
        hass.states.async_set(
            "person.john",
            "home",
            {"friendly_name": "John", "latitude": -33.8688, "longitude": 151.2093},
        )

        # Create person entry
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PERSON_ENTITY_ID: "person.john"},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {},
        )

        # Get the config entry
        entry = hass.config_entries.async_entries(DOMAIN)[0]

        # Start options flow
        result = await hass.config_entries.options.async_init(entry.entry_id)

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "radius_mode"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        assert result["step_id"] == "radius"

        # Update radius values
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_RADIUS_BUSHFIRE: 75,
                CONF_RADIUS_EARTHQUAKE: 125,
                CONF_RADIUS_STORM: 80,
                CONF_RADIUS_FLOOD: 35,
                CONF_RADIUS_FIRE: 12,
                CONF_RADIUS_HEAT: 90,
                CONF_RADIUS_OTHER: 30,
            },
        )

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_RADIUS_BUSHFIRE] == 75


class TestConfigFlowZoneCoverage:
    """Test that zone coordinates outside supported coverage are rejected."""

    async def test_zone_outside_coverage_shows_error_and_creates_no_entry(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """A point outside Australia keeps the form open and creates no entry (#139)."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "London",
                "location": {"latitude": 51.5074, "longitude": -0.1278},
            },
        )

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "zone_name"
        assert result["errors"] == {"base": "unsupported_location"}

    async def test_zone_corrected_to_supported_point_completes_setup(
        self,
        hass: HomeAssistant,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """After a rejected point, a supported point completes setup in the same flow (#139)."""
        hass.config.latitude = -33.8688
        hass.config.longitude = 151.2093

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Home",
                "location": {"latitude": 51.5074, "longitude": -0.1278},
            },
        )
        assert result["errors"] == {"base": "unsupported_location"}

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ZONE_NAME: "Home",
                "location": {"latitude": -33.8688, "longitude": 151.2093},
            },
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "zone_radius_mode"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"radius_mode": "separate"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_LATITUDE] == -33.8688


def _warning_feed(level: str) -> dict[str, object]:
    """Return a synthetic feed with one bushfire warning."""
    text = {"extreme": "Emergency", "moderate": "Advice"}[level]
    incident = {
        "id": "AUREMER-test1",
        "headline": "Synthetic fire",
        "to": "/emergency/warning/AUREMER-test1",
        "alertLevelInfoPrepared": {"text": text, "level": level, "style": level},
        "emergencyTimestampPrepared": {
            "date": "2025-12-06T05:34:00+00:00",
            "formattedTime": "4:34:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": "2025-12-06T05:53:02+00:00",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {
            "type": "Bush Fire",
            "size": "5 ha",
            "status": "Out of control",
            "source": "Synthetic",
        },
        "geometry": {
            "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            "type": "GeometryCollection",
            "geometries": [{"type": "Point", "coordinates": [151.0, -33.87]}],
        },
    }
    return {**_feed("nsw"), "emergencies": [incident], "incidentsNumber": 1, "stateCount": 1}


def _feed(state: str) -> dict[str, object]:
    """Return an empty synthetic feed."""
    return {
        "emergencies": [],
        "features": [],
        "mapBound": [[140.0, -38.0], [154.0, -28.0]],
        "stateName": state,
        "incidentsNumber": 0,
        "stateCount": 0,
    }


class _HeldFeed:
    """A synthetic feed that answers when the test releases it."""

    def __init__(self, error: Exception | None = None) -> None:
        """Initialize the held feed."""
        self.error = error
        self.calls: list[str] = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def fetch(self, state: str) -> dict[str, object]:
        """Wait for release, then answer or fail."""
        self.calls.append(state)
        self.started.set()
        await self.release.wait()
        if self.error is not None:
            raise self.error
        return _feed(state)


@pytest.fixture
def held_feed() -> Generator[_HeldFeed]:
    """Replace the API client of the config flow with a held synthetic feed."""
    feed = _HeldFeed()
    with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
        mock.return_value.async_get_emergencies_by_state = feed.fetch
        yield feed


async def _state_flow(hass: HomeAssistant) -> str:
    """Start a flow and go to the state step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE}
    )
    return result["flow_id"]


def _unique_id(hass: HomeAssistant, flow_id: str) -> str | None:
    """Return the unique ID that a flow in progress holds."""
    return hass.config_entries.flow.async_get(flow_id)["context"].get("unique_id")


@pytest.mark.usefixtures("mock_setup_entry")
class TestDuplicateSubmit:
    """A repeated submit joins the first one (#272)."""

    async def test_duplicate_does_not_fetch_or_change_the_target(
        self, hass: HomeAssistant, held_feed: _HeldFeed
    ) -> None:
        """Only the first submit validates and creates."""
        flow_id = await _state_flow(hass)
        first = hass.async_create_task(
            hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})
        )
        await held_feed.started.wait()
        duplicate = await _submit_duplicate(hass, flow_id, {CONF_STATE: "tas"})
        assert _unique_id(hass, flow_id) == "abc_emergency_state_nsw"
        held_feed.release.set()

        assert (await first)["type"] is FlowResultType.CREATE_ENTRY
        await _assert_silent(duplicate)
        assert held_feed.calls == ["nsw"]
        assert [e.unique_id for e in hass.config_entries.async_entries(DOMAIN)] == [
            "abc_emergency_state_nsw"
        ]

    async def test_duplicate_gets_the_first_error_and_retry_works(
        self, hass: HomeAssistant, held_feed: _HeldFeed
    ) -> None:
        """An API error reaches both requests; the claim and unique ID are released."""
        held_feed.error = ABCEmergencyConnectionError("synthetic")
        flow_id = await _state_flow(hass)
        first = hass.async_create_task(
            hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})
        )
        await held_feed.started.wait()
        duplicate = await _submit_duplicate(hass, flow_id, {CONF_STATE: "nsw"})
        held_feed.release.set()

        for result in (await first, await duplicate):
            assert result["type"] is FlowResultType.FORM
            assert result["step_id"] == "state"
            assert result["errors"] == {"base": "cannot_connect"}
        assert held_feed.calls == ["nsw"]
        assert _unique_id(hass, flow_id) is None

        held_feed.error = None
        result = await hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "tas"})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["result"].unique_id == "abc_emergency_state_tas"

    async def test_cancelled_first_submit_releases_without_creating(
        self, hass: HomeAssistant, held_feed: _HeldFeed
    ) -> None:
        """A duplicate of a cancelled submit creates nothing and a retry works."""
        flow_id = await _state_flow(hass)
        first = hass.async_create_task(
            hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})
        )
        await held_feed.started.wait()
        duplicate = await _submit_duplicate(hass, flow_id, {CONF_STATE: "nsw"})
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first

        result = await duplicate
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "state"
        assert not result["errors"]
        assert _unique_id(hass, flow_id) is None
        assert not hass.config_entries.async_entries(DOMAIN)

        held_feed.release.set()
        result = await hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "tas"})
        assert result["type"] is FlowResultType.CREATE_ENTRY

    async def test_closing_the_dialog_ends_both_requests_without_an_entry(
        self, hass: HomeAssistant, held_feed: _HeldFeed
    ) -> None:
        """A removed flow creates nothing and releases the joined request."""
        flow_id = await _state_flow(hass)
        first = hass.async_create_task(
            hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})
        )
        await held_feed.started.wait()
        duplicate = await _submit_duplicate(hass, flow_id, {CONF_STATE: "nsw"})
        hass.config_entries.flow.async_abort(flow_id)
        held_feed.release.set()

        # The user closed the dialog, so nothing shows these replies.
        for task in (first, duplicate):
            with pytest.raises(UnknownFlow):
                await task
        assert not hass.config_entries.async_entries(DOMAIN)

    async def test_duplicate_of_an_aborting_submit(
        self, hass: HomeAssistant, held_feed: _HeldFeed
    ) -> None:
        """When the first submit aborts, only it reports the abort."""
        MockConfigEntry(domain=DOMAIN, unique_id="abc_emergency_state_nsw").add_to_hass(hass)
        flow_id = await _state_flow(hass)
        release = asyncio.Event()
        set_unique_id = ABCEmergencyConfigFlow.async_set_unique_id

        async def held_set_unique_id(flow: ABCEmergencyConfigFlow, unique_id: str) -> None:
            await release.wait()
            await set_unique_id(flow, unique_id)

        with patch.object(ABCEmergencyConfigFlow, "async_set_unique_id", held_set_unique_id):
            first = hass.async_create_task(
                hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})
            )
            duplicate = await _submit_duplicate(hass, flow_id, {CONF_STATE: "nsw"})
            release.set()
            result = await first

        assert result["reason"] == "already_configured"
        await _assert_silent(duplicate)
        assert held_feed.calls == []

    async def test_separate_flows_with_different_targets_both_create(
        self, hass: HomeAssistant, held_feed: _HeldFeed
    ) -> None:
        """The claim belongs to one flow only."""
        held_feed.release.set()
        flows = [await _state_flow(hass), await _state_flow(hass)]
        results = await asyncio.gather(
            *(
                hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: state})
                for flow_id, state in zip(flows, ("nsw", "tas"), strict=True)
            )
        )
        assert [r["type"] for r in results] == [FlowResultType.CREATE_ENTRY] * 2
        assert len(hass.config_entries.async_entries(DOMAIN)) == 2

    async def test_duplicate_gets_the_first_unexpected_failure(self, hass: HomeAssistant) -> None:
        """A crash of the first submit is not replaced by a clean form."""
        flow_id = await _state_flow(hass)
        release = asyncio.Event()

        async def crash(*args: object, **kwargs: object) -> None:
            await release.wait()
            raise RuntimeError("synthetic")

        with patch(
            "custom_components.abcemergency.config_flow.ABCEmergencyConfigFlow.async_set_unique_id",
            crash,
        ):
            first = hass.async_create_task(
                hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})
            )
            duplicate = await _submit_duplicate(hass, flow_id, {CONF_STATE: "nsw"})
            release.set()
            for task in (first, duplicate):
                with pytest.raises(RuntimeError, match="synthetic"):
                    await task

        assert not hass.config_entries.async_entries(DOMAIN)

    async def test_cancelled_duplicate_does_not_disturb_the_first(
        self, hass: HomeAssistant, held_feed: _HeldFeed
    ) -> None:
        """A dropped joined request leaves the first submit running."""
        flow_id = await _state_flow(hass)
        first = hass.async_create_task(
            hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})
        )
        await held_feed.started.wait()
        duplicate = await _submit_duplicate(hass, flow_id, {CONF_STATE: "nsw"})
        duplicate.cancel()
        with pytest.raises(asyncio.CancelledError):
            await duplicate
        held_feed.release.set()

        assert (await first)["type"] is FlowResultType.CREATE_ENTRY
        assert len(hass.config_entries.async_entries(DOMAIN)) == 1

    async def test_concurrent_reconfigure_keeps_the_entry_that_took_the_target(
        self,
        hass: HomeAssistant,
        hass_storage: dict[str, object],
        held_feed: _HeldFeed,
        mock_setup_entry: AsyncMock,
    ) -> None:
        """A target taken during validation is never replaced by the new setup."""
        old = MockConfigEntry(
            domain=DOMAIN,
            unique_id="abc_emergency_state_tas",
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "tas"},
            options={"keep": 7},
            version=3,
        )
        old.add_to_hass(hass)
        flow_id = await _state_flow(hass)
        first = hass.async_create_task(
            hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})
        )
        await held_feed.started.wait()
        reconfigure = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": old.entry_id},
        )
        # The reconfigure gets its own feed, which answers at once.
        with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as client:
            client.return_value.async_get_emergencies_by_state = AsyncMock(return_value={})
            moved = await hass.config_entries.flow.async_configure(
                reconfigure["flow_id"], {CONF_STATE: "nsw"}
            )
        assert moved["reason"] == "reconfigure_successful"
        held_feed.release.set()

        assert (await first)["reason"] == "already_configured"
        await hass.async_block_till_done()
        assert hass.config_entries.async_entries(DOMAIN) == [old]
        assert old.options == {"keep": 7}
        assert await _saved_entry_ids(hass, hass_storage) == [old.entry_id]

    @pytest.mark.parametrize("retry_in_new_task", [True, False])
    async def test_first_request_lost_before_the_entry_exists_can_retry(
        self, hass: HomeAssistant, held_feed: _HeldFeed, retry_in_new_task: bool
    ) -> None:
        """A request lost between the step and the entry creates it on retry."""
        adding = asyncio.Event()

        async def stuck_add(entry: ConfigEntry) -> None:
            adding.set()
            await asyncio.Event().wait()

        held_feed.release.set()
        flow_id = await _state_flow(hass)
        configure = hass.config_entries.flow.async_configure
        with patch.object(hass.config_entries, "async_add", stuck_add):
            if retry_in_new_task:
                first = asyncio.create_task(configure(flow_id, {CONF_STATE: "nsw"}))
                await adding.wait()
                first.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await first
            else:
                with pytest.raises(TimeoutError):
                    async with asyncio.timeout(0.05):
                        await configure(flow_id, {CONF_STATE: "nsw"})

        async with asyncio.timeout(5):
            result = await configure(flow_id, {CONF_STATE: "tas"})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert [e.unique_id for e in hass.config_entries.async_entries(DOMAIN)] == [
            "abc_emergency_state_tas"
        ]

    async def test_separate_flows_with_the_same_target_create_once(
        self, hass: HomeAssistant, held_feed: _HeldFeed
    ) -> None:
        """A second dialog for the same target aborts instead of creating."""
        first_flow, second_flow = await _state_flow(hass), await _state_flow(hass)
        first = hass.async_create_task(
            hass.config_entries.flow.async_configure(first_flow, {CONF_STATE: "nsw"})
        )
        await held_feed.started.wait()
        second = await hass.config_entries.flow.async_configure(second_flow, {CONF_STATE: "nsw"})
        held_feed.release.set()

        assert second["reason"] == "already_in_progress"
        assert (await first)["type"] is FlowResultType.CREATE_ENTRY
        assert len(hass.config_entries.async_entries(DOMAIN)) == 1


class _Hold:
    """Hold one real setup stage until the test releases it."""

    def __init__(self, real: Callable[..., Awaitable[object]]) -> None:
        """Wrap the real stage."""
        self.real = real
        self.reached = asyncio.Event()
        self.release = asyncio.Event()

    def patched(self) -> Callable[..., Awaitable[object]]:
        """Return a coroutine function that waits and then runs the real stage."""

        async def held(*args: object) -> object:
            self.reached.set()
            await self.release.wait()
            return await self.real(*args)

        return held


def _stage(name: str) -> tuple[str, _Hold]:
    """Return the patch target and hold for a setup stage."""
    if name == "first_refresh":
        return (
            "custom_components.abcemergency.coordinator.ABCEmergencyCoordinator."
            "async_config_entry_first_refresh",
            _Hold(ABCEmergencyCoordinator.async_config_entry_first_refresh),
        )
    module = importlib.import_module(f"custom_components.abcemergency.{name}")
    return f"{module.__name__}.async_setup_entry", _Hold(module.async_setup_entry)


@pytest.fixture
def synthetic_feed() -> Generator[None]:
    """Answer every refresh of the real integration with an empty feed."""
    with patch(
        "custom_components.abcemergency.ABCEmergencyClient.async_get_emergencies_by_state",
        AsyncMock(return_value=_feed("nsw")),
    ):
        yield


def _live_domains(hass: HomeAssistant, entry: ConfigEntry) -> set[str]:
    """Return the platforms of an entry that have live states."""
    return {
        item.domain
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if hass.states.get(item.entity_id) is not None
    }


class _Browser:
    """A real client connection to a server that cancels like Home Assistant."""

    def __init__(
        self, hass: HomeAssistant, flow_id: str, values: dict[str, object] | None = None
    ) -> None:
        """Prepare a server whose only route submits a form (the state step)."""
        self.task: asyncio.Task[object] | None = None
        self.request: web.Request | None = None

        async def submit(request: web.Request) -> web.Response:
            current_request.set(request)
            self.task, self.request = asyncio.current_task(), request
            await hass.config_entries.flow.async_configure(flow_id, values or {CONF_STATE: "nsw"})
            return web.Response()

        app = web.Application()
        app.router.add_post("/", submit)
        self._runner = web.AppRunner(app, handler_cancellation=True)

    async def post(self) -> None:
        """Send the submit."""
        await self._runner.setup()
        await web.TCPSite(self._runner, "127.0.0.1", 0).start()
        _, self._writer = await asyncio.open_connection(*self._runner.addresses[0])
        self._writer.write(b"POST / HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n\r\n")

    async def disconnect(self) -> None:
        """Close the connection and wait until the server has seen it."""
        assert self.request is not None
        self._writer.close()
        async with asyncio.timeout(10):
            while self.request.transport is not None:
                await asyncio.sleep(0.01)

    async def close(self) -> None:
        """Wait for the handler and stop the server."""
        assert self.task is not None
        async with asyncio.timeout(10):
            await asyncio.wait({self.task})
        await self._runner.cleanup()


async def _radius_target(hass: HomeAssistant, kind: str) -> tuple[str, dict[str, object]]:
    """Start a flow and stop at the step that chooses a zone or person."""
    hass.states.async_set("person.alex", "home", {"latitude": -33.8688, "longitude": 151.2093})
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {CONF_INSTANCE_TYPE: kind})
    target: dict[str, object] = (
        {CONF_PERSON_ENTITY_ID: "person.alex"}
        if kind == "person"
        else {
            CONF_ZONE_NAME: "Weekender",
            "location": {"latitude": -33.8688, "longitude": 151.2093},
        }
    )
    return result["flow_id"], target


async def _lose_request_during(
    hass: HomeAssistant, flow_id: str, stage: str, values: dict[str, object] | None = None
) -> ConfigEntry:
    """Disconnect the creating request while the real setup is at a stage."""
    target, hold = _stage(stage)
    with patch(target, hold.patched()):
        browser = _Browser(hass, flow_id, values)
        await browser.post()
        async with asyncio.timeout(10):
            await hold.reached.wait()
        await browser.disconnect()
        await browser.close()
        hold.release.set()
        await hass.async_block_till_done()
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    return entry


async def _stop_refresh(hass: HomeAssistant) -> None:
    """Stop the refresh timers that a half set up entry leaves behind."""
    for coordinator in hass.data.get(DOMAIN, {}).values():
        coordinator.setup_interrupted = False
        await coordinator.async_shutdown()


def _is_open(hass: HomeAssistant, flow_id: str) -> bool:
    """Return True if the flow is still open."""
    return any(flow["flow_id"] == flow_id for flow in hass.config_entries.flow.async_progress())


@pytest.mark.usefixtures("synthetic_feed", "socket_enabled")
class TestDisconnectDuringRealSetup:
    """A lost creating request never removes or falsely reports an entry (#272)."""

    @pytest.mark.parametrize("stage", ["first_refresh", "geo_location", "sensor", "binary_sensor"])
    @pytest.mark.parametrize("warm", [False, True])
    @pytest.mark.parametrize("new_dialog", [False, True])
    async def test_a_new_submit_keeps_the_entry(
        self,
        hass: HomeAssistant,
        held_feed: _HeldFeed,
        stage: str,
        warm: bool,
        new_dialog: bool,
    ) -> None:
        """The next submit says so; it does not replace or report success."""
        if warm:
            assert await async_setup_component(hass, DOMAIN, {})
        held_feed.release.set()
        flow_id = await _state_flow(hass)
        entry = await _lose_request_during(hass, flow_id, stage)
        lost_flow_open = _is_open(hass, flow_id)

        def registered() -> tuple[set[str], set[str]]:
            """Return the entity and device IDs that references depend on."""
            entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
            devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
            return {item.entity_id for item in entities}, {item.id for item in devices}

        before = registered()
        if new_dialog or not lost_flow_open:
            flow_id = await _state_flow(hass)

        result = await hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})

        assert result["type"] is FlowResultType.ABORT
        # A lost flow that is still open holds the target for a new dialog.
        assert result["reason"] == (
            "already_in_progress" if new_dialog and lost_flow_open else "already_configured"
        )
        assert hass.config_entries.async_entries(DOMAIN) == [entry]
        assert registered() == before
        await _stop_refresh(hass)

    @pytest.mark.parametrize("stage", ["geo_location", "sensor", "binary_sensor"])
    async def test_entities_of_an_unfinished_entry_are_unavailable(
        self, hass: HomeAssistant, held_feed: _HeldFeed, stage: str
    ) -> None:
        """An entry whose setup stopped never reads as "no alert"."""
        for domain in (DOMAIN, *PLATFORMS):
            assert await async_setup_component(hass, domain, {})
        held_feed.release.set()
        entry = await _lose_request_during(hass, await _state_flow(hass), stage)

        def states() -> dict[str, str]:
            """Return the states of the entities of the entry."""
            return {
                item.entity_id: state.state
                for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
                if (state := hass.states.get(item.entity_id)) is not None
            }

        # Core 2024.12 can swallow the cancel and finish the setup.
        if entry.state is config_entries.ConfigEntryState.SETUP_ERROR:
            assert stage == "geo_location" or states()
            assert set(states().values()) <= {"unavailable"}
            coordinator = hass.data[DOMAIN][entry.entry_id]
            await coordinator.async_refresh()
            await hass.async_block_till_done()
            assert set(states().values()) <= {"unavailable"}
        else:
            assert "unavailable" not in {
                state for entity_id, state in states().items() if entity_id.startswith("binary_")
            }
        await _stop_refresh(hass)

    @pytest.mark.parametrize("level", ["extreme", "moderate"])
    @pytest.mark.parametrize("stage", ["sensor", "binary_sensor"])
    async def test_a_known_warning_stays_and_reload_reads_the_feed_again(
        self,
        hass: HomeAssistant,
        hass_storage: dict[str, object],
        level: str,
        stage: str,
    ) -> None:
        """Setup that stopped keeps the warning; reload repairs the same entry."""
        for domain in (DOMAIN, *PLATFORMS):
            assert await async_setup_component(hass, domain, {})
        current = AsyncMock(return_value=_warning_feed(level))
        with patch(
            "custom_components.abcemergency.ABCEmergencyClient.async_get_emergencies_by_state",
            current,
        ):
            entry = await _lose_request_during(hass, await _state_flow(hass), stage)
            if entry.state is config_entries.ConfigEntryState.LOADED:
                await _stop_refresh(hass)
                return
            registry = er.async_get(hass)

            def states() -> dict[str, str]:
                """Return the state of each entity by its registry key."""
                return {
                    item.unique_id.removeprefix(f"{entry.entry_id}_"): state.state
                    for item in er.async_entries_for_config_entry(registry, entry.entry_id)
                    if item.domain != "geo_location"
                    and (state := hass.states.get(item.entity_id)) is not None
                }

            expected = {"extreme": "extreme", "moderate": "moderate"}[level]
            warned = {"incidents_total": "1", "highest_alert_level": expected, "bushfires": "1"}
            if stage == "binary_sensor":
                shown = states()
                assert {key: shown[key] for key in warned} == warned
                assert shown["active_alert"] == "on"
            assert not {"off", "none", "0", "unknown"} & set(states().values())

            first = er.async_entries_for_config_entry(registry, entry.entry_id)[0]
            registry.async_update_entity(first.entity_id, name="Mine")
            hass.config_entries.async_update_entry(entry, options={"keep": 7})
            before = {
                item.unique_id: (item.entity_id, item.name, item.device_id)
                for item in er.async_entries_for_config_entry(registry, entry.entry_id)
            }
            old = hass.data[DOMAIN][entry.entry_id]
            warning = states()
            current.side_effect = ABCEmergencyConnectionError("synthetic")

            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()

            assert entry.state is config_entries.ConfigEntryState.SETUP_RETRY
            # Nothing that was known to be current is turned into "no alert".
            assert states() == warning

            current.side_effect = None
            current.return_value = _feed("nsw")

            assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()

            assert entry.state is config_entries.ConfigEntryState.LOADED
            assert entry.options == {"keep": 7}
            coordinator = hass.data[DOMAIN][entry.entry_id]
            assert coordinator is not old
            assert all(
                entity.coordinator is coordinator
                for platform in async_get_platforms(hass, DOMAIN)
                for entity in platform.entities.values()
                if hasattr(entity, "coordinator")
            )
            after = {
                item.unique_id: (item.entity_id, item.name, item.device_id)
                for item in er.async_entries_for_config_entry(registry, entry.entry_id)
                if item.domain != "geo_location"
            }
            assert after == {key: before[key] for key in after}
            shown = states()
            assert shown["incidents_total"] == "0"
            assert shown["active_alert"] == "off"
            assert shown["highest_alert_level"] == "none"

            current.return_value = _warning_feed("extreme")
            await coordinator.async_refresh()
            await hass.async_block_till_done()
            assert states()["highest_alert_level"] == "extreme"
            assert states()["active_alert"] == "on"
            await _stop_refresh(hass)
            assert await hass.config_entries.async_unload(entry.entry_id)

    @pytest.mark.parametrize("kind", ["zone", "person"])
    async def test_reload_keeps_the_identity_of_a_radius_entry(
        self, hass: HomeAssistant, held_feed: _HeldFeed, kind: str
    ) -> None:
        """The same entry, devices and entity IDs; no location is not "no alert"."""
        for domain in (DOMAIN, *PLATFORMS):
            assert await async_setup_component(hass, domain, {})
        held_feed.release.set()
        flow_id, target = await _radius_target(hass, kind)
        flow = hass.config_entries.flow
        await flow.async_configure(flow_id, target)
        await flow.async_configure(flow_id, {"radius_mode": "all"})
        await flow.async_configure(flow_id, {"radius_all": 20})
        entry = await _lose_request_during(
            hass, flow_id, "binary_sensor", {"radius_action": "confirm"}
        )
        registry = er.async_get(hass)

        def identity() -> dict[str, tuple[str, str | None]]:
            """Return the entity and device ID of each registry key."""
            return {
                item.unique_id: (item.entity_id, item.device_id)
                for item in er.async_entries_for_config_entry(registry, entry.entry_id)
                if item.domain != "geo_location"
            }

        before = identity()
        if kind == "person":
            hass.states.async_set("person.alex", "unknown", {})

        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()

        assert entry.state is config_entries.ConfigEntryState.LOADED
        assert hass.config_entries.async_entries(DOMAIN) == [entry]
        assert before.items() <= identity().items()
        alerts = {
            state.state
            for entity_id, _ in identity().values()
            if entity_id.startswith("binary_sensor.")
            and (state := hass.states.get(entity_id)) is not None
        }
        # Without a GPS fix a person entry must not claim there is no alert.
        assert alerts == ({"unavailable"} if kind == "person" else {"off"})
        await _stop_refresh(hass)

    @pytest.mark.parametrize("second", ["identical", "partial", "failed", "escalated"])
    @pytest.mark.parametrize("stage", ["sensor", "binary_sensor"])
    async def test_reload_continues_the_same_setup(
        self, hass: HomeAssistant, hass_storage: dict[str, object], stage: str, second: str
    ) -> None:
        """No unproven downgrade, no repeated alert, and no missed new one."""
        for domain in (DOMAIN, *PLATFORMS):
            assert await async_setup_component(hass, domain, {})
        current = AsyncMock(return_value=_warning_feed("extreme"))
        with patch(
            "custom_components.abcemergency.ABCEmergencyClient.async_get_emergencies_by_state",
            current,
        ):
            entry = await _lose_request_during(hass, await _state_flow(hass), stage)
            if entry.state is config_entries.ConfigEntryState.LOADED:
                await _stop_refresh(hass)
                return
            keys = ("active_alert", "emergency_warning", "highest_alert_level", "incidents_total")
            watched = {
                item.entity_id: state.state
                for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
                if item.unique_id.removeprefix(f"{entry.entry_id}_") in keys
                and (state := hass.states.get(item.entity_id)) is not None
            }
            assert watched
            changes: list[tuple[str, str | None]] = []
            announced: list[str] = []

            @callback
            def changed(event: Event[EventStateChangedData]) -> None:
                """Record each state change of an alert entity that already existed."""
                new = event.data["new_state"]
                if event.data["entity_id"] in watched and (
                    new is None or new.state != watched[event.data["entity_id"]]
                ):
                    changes.append((event.data["entity_id"], new.state if new else None))

            hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
            hass.bus.async_listen(
                "abc_emergency_new_incident",
                callback(lambda event: announced.append(event.data["incident_id"])),
            )
            old = hass.data[DOMAIN][entry.entry_id]
            if second == "partial":
                # The warning is gone, but a card without an ID makes the read
                # incomplete, so its absence proves nothing.
                card = _warning_feed("moderate")["emergencies"][0]
                current.return_value = {**_feed("nsw"), "emergencies": [{**card, "id": ""}]}
            elif second == "failed":
                current.side_effect = ABCEmergencyConnectionError("synthetic")
            elif second == "escalated":
                newer = _warning_feed("extreme")
                extra = {**newer["emergencies"][0], "id": "AUREMER-test2"}
                current.return_value = {**newer, "emergencies": [*newer["emergencies"], extra]}

            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()

            assert hass.data[DOMAIN][entry.entry_id] is old
            if second != "failed":
                assert await _saved_entry_ids(hass, hass_storage) == [entry.entry_id]
            expected_state = (
                config_entries.ConfigEntryState.SETUP_RETRY
                if second == "failed"
                else config_entries.ConfigEntryState.LOADED
            )
            assert entry.state is expected_state
            if second == "escalated":
                assert announced == ["AUREMER-test2"]
                assert {state for _, state in changes} == {"2"}
            else:
                assert announced == []
                assert changes == []
            await _stop_refresh(hass)

    @pytest.mark.parametrize("stage", ["sensor", "binary_sensor"])
    async def test_an_unfinished_entry_still_reports_a_new_warning(
        self, hass: HomeAssistant, stage: str
    ) -> None:
        """Polling goes on, so a warning that starts later is not missed."""
        for domain in (DOMAIN, *PLATFORMS):
            assert await async_setup_component(hass, domain, {})
        current = AsyncMock(return_value=_feed("nsw"))
        with patch(
            "custom_components.abcemergency.ABCEmergencyClient.async_get_emergencies_by_state",
            current,
        ):
            entry = await _lose_request_during(hass, await _state_flow(hass), stage)
            if entry.state is config_entries.ConfigEntryState.LOADED:
                await _stop_refresh(hass)
                return
            current.return_value = _warning_feed("extreme")

            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=700), fire_all=True)
            await hass.async_block_till_done(wait_background_tasks=True)

            states = [
                state.state
                for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
                if item.domain != "geo_location"
                and (state := hass.states.get(item.entity_id)) is not None
            ]
            assert {"on", "extreme"} & set(states)
            assert not {"off", "none"} & set(states)

            assert await hass.config_entries.async_remove(entry.entry_id)
            calls = current.await_count
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1400), fire_all=True)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert current.await_count == calls

    @pytest.mark.parametrize("stage", ["sensor", "binary_sensor"])
    async def test_disable_and_enable_of_an_unfinished_entry_brings_back_every_entity(
        self, hass: HomeAssistant, stage: str
    ) -> None:
        """Turning the entry off and on again leaves nothing silent or missing."""
        for domain in (DOMAIN, *PLATFORMS):
            assert await async_setup_component(hass, domain, {})
        current = AsyncMock(return_value=_warning_feed("extreme"))
        with patch(
            "custom_components.abcemergency.ABCEmergencyClient.async_get_emergencies_by_state",
            current,
        ):
            entry = await _lose_request_during(hass, await _state_flow(hass), stage)
            if entry.state is config_entries.ConfigEntryState.LOADED:
                await _stop_refresh(hass)
                return
            await hass.config_entries.async_set_disabled_by(
                entry.entry_id, ConfigEntryDisabler.USER
            )
            await hass.async_block_till_done()
            await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
            await hass.async_block_till_done()

            assert entry.state is config_entries.ConfigEntryState.LOADED
            items = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
            assert not [item.entity_id for item in items if item.disabled_by]
            states = {
                item.unique_id.removeprefix(f"{entry.entry_id}_"): state.state
                for item in items
                if item.domain != "geo_location" and (state := hass.states.get(item.entity_id))
            }
            assert len(states) >= 15
            assert states["active_alert"] == "on"
            assert states["highest_alert_level"] == "extreme"
            current.return_value = _feed("nsw")
            await hass.data[DOMAIN][entry.entry_id].async_refresh()
            await hass.async_block_till_done()
            active = next(item for item in items if item.unique_id.endswith("_active_alert"))
            assert hass.states.get(active.entity_id).state == "off"
            await _stop_refresh(hass)

    @pytest.mark.parametrize("action", ["disable", "reload"])
    async def test_a_user_change_survives_a_new_submit(
        self, hass: HomeAssistant, held_feed: _HeldFeed, action: str
    ) -> None:
        """What the user does with the incomplete entry stays."""
        assert await async_setup_component(hass, DOMAIN, {})
        held_feed.release.set()
        flow_id = await _state_flow(hass)
        entry = await _lose_request_during(hass, flow_id, "first_refresh")
        await _stop_refresh(hass)
        if action == "disable":
            await hass.config_entries.async_set_disabled_by(
                entry.entry_id, ConfigEntryDisabler.USER
            )
        else:
            await hass.config_entries.async_reload(entry.entry_id)
        if not _is_open(hass, flow_id):
            flow_id = await _state_flow(hass)

        result = await hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})

        assert result["reason"] == "already_configured"
        assert hass.config_entries.async_entries(DOMAIN) == [entry]
        assert (entry.disabled_by is ConfigEntryDisabler.USER) == (action == "disable")
        await _stop_refresh(hass)

    @pytest.mark.parametrize("stage", ["first_refresh", "sensor", "binary_sensor"])
    async def test_delete_and_add_recovers_once_the_lost_dialog_is_gone(
        self, hass: HomeAssistant, held_feed: _HeldFeed, stage: str
    ) -> None:
        """A lost flow that stays open holds its target until a restart.

        The entity components are loaded first, as on a running installation.
        A cancel during their first load fails them until a restart, which
        closing the flow here cannot stand in for.
        """
        for domain in (DOMAIN, *PLATFORMS):
            assert await async_setup_component(hass, domain, {})
        held_feed.release.set()
        flow_id = await _state_flow(hass)
        entry = await _lose_request_during(hass, flow_id, stage)
        await _stop_refresh(hass)
        await hass.config_entries.async_remove(entry.entry_id)
        if _is_open(hass, flow_id):
            blocked = await hass.config_entries.flow.async_configure(
                await _state_flow(hass), {CONF_STATE: "nsw"}
            )
            assert blocked["reason"] == "already_in_progress"
            assert not hass.config_entries.async_entries(DOMAIN)
            # Stands in for the restart, which drops every open flow.
            hass.config_entries.flow.async_abort(flow_id)

        result = await hass.config_entries.flow.async_configure(
            await _state_flow(hass), {CONF_STATE: "nsw"}
        )
        await hass.async_block_till_done()

        assert result["type"] is FlowResultType.CREATE_ENTRY
        added = result["result"]
        assert added.state is config_entries.ConfigEntryState.LOADED
        assert {"sensor", "binary_sensor"} <= _live_domains(hass, added)
        coordinator = hass.data[DOMAIN][added.entry_id]
        assert all(
            entity.coordinator is coordinator
            for platform in async_get_platforms(hass, DOMAIN)
            if platform.config_entry is added
            for entity in platform.entities.values()
        )
        feed_check = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{added.entry_id}_last_successful_feed_check"
        )
        assert feed_check is not None
        assert hass.states.get(feed_check).state not in ("unknown", "unavailable")
        assert await hass.config_entries.async_unload(added.entry_id)

    async def test_a_target_taken_during_a_cold_platform_load_is_not_replaced(
        self, hass: HomeAssistant, held_feed: _HeldFeed
    ) -> None:
        """No entry can move to the target between the last check and the add."""
        old = MockConfigEntry(
            domain=DOMAIN,
            unique_id="abc_emergency_state_tas",
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "tas"},
            options={"keep": 7},
            version=3,
        )
        old.add_to_hass(hass)
        held_feed.release.set()
        flow_id = await _state_flow(hass)
        reached, release = asyncio.Event(), asyncio.Event()
        real_setup = sensor.async_setup

        async def slow_setup(*args: object) -> bool:
            reached.set()
            await release.wait()
            return await real_setup(*args)

        with patch.object(sensor, "async_setup", slow_setup):
            first = asyncio.create_task(
                hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})
            )
            async with asyncio.timeout(10):
                await reached.wait()
            flow = await hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": old.entry_id},
            )
            moved = await hass.config_entries.flow.async_configure(
                flow["flow_id"], {CONF_STATE: "nsw"}
            )
            release.set()
            async with asyncio.timeout(10):
                await first
        await hass.async_block_till_done()

        assert moved["reason"] == "already_configured"
        assert hass.config_entries.async_get_entry(old.entry_id) is old
        assert old.options == {"keep": 7}
        await _stop_refresh(hass)

    @pytest.mark.parametrize("warm", [False, True])
    async def test_a_deadline_cancels_as_without_this_feature(
        self, hass: HomeAssistant, held_feed: _HeldFeed, warm: bool
    ) -> None:
        """No cancel is held back: the caller gets what Home Assistant gives."""
        if warm:
            assert await async_setup_component(hass, DOMAIN, {})
        held_feed.release.set()
        flow_id = await _state_flow(hass)
        target, hold = _stage("sensor")
        deadline = asyncio.timeout(None)

        async def submit() -> ConfigFlowResult:
            async with deadline:
                return await hass.config_entries.flow.async_configure(flow_id, {CONF_STATE: "nsw"})

        with patch(target, hold.patched()):
            first = asyncio.create_task(submit())
            async with asyncio.timeout(10):
                await hold.reached.wait()
            deadline.reschedule(asyncio.get_running_loop().time())
            async with asyncio.timeout(5):
                await asyncio.wait({first})

            # Core 2024.12 catches a cancel of an entry setup itself, but only
            # when the integration was already loaded.
            if warm and __version__.startswith("2024.12."):
                assert first.result()["type"] is FlowResultType.CREATE_ENTRY
            else:
                with pytest.raises(TimeoutError):
                    first.result()
            (entry,) = hass.config_entries.async_entries(DOMAIN)
            assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
            hold.release.set()
            await hass.async_block_till_done()
        await _stop_refresh(hass)
