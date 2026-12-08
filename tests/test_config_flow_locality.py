"""Tests for the suburb/postcode locality lookup in zone setup (#142)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.data_entry_flow import FlowResultType

from custom_components.abcemergency.api import LocalityResult
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.exceptions import (
    ABCEmergencyAPIError,
    ABCEmergencyConnectionError,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

RICHMOND_NSW: LocalityResult = {
    "suburb": "Richmond",
    "state": "nsw",
    "postcode": "2753",
    "latitude": -33.6,
    "longitude": 150.75,
}
RICHMOND_VIC: LocalityResult = {
    "suburb": "Richmond",
    "state": "vic",
    "postcode": "3121",
    "latitude": -37.8197,
    "longitude": 144.9975,
}
HOME_POINT = {"latitude": -33.8688, "longitude": 151.2093}


@pytest.fixture
def mock_setup_entry(hass: HomeAssistant) -> AsyncMock:
    """Mock setting up a config entry."""

    async def mock_setup(hass_instance: HomeAssistant, entry: ConfigEntry) -> bool:
        """Mock setup that initializes hass.data."""
        hass_instance.data.setdefault(DOMAIN, {})
        hass_instance.data[DOMAIN][entry.entry_id] = MagicMock()
        return True

    with patch(
        "custom_components.abcemergency.async_setup_entry",
        side_effect=mock_setup,
    ) as mock:
        yield mock


@pytest.fixture
def mock_api_client() -> AsyncMock:
    """Mock ABC Emergency API client used by the config flow."""
    with patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as mock:
        mock.return_value.async_search_localities = AsyncMock(return_value=[])
        yield mock


async def _reach_zone_name(hass: HomeAssistant) -> str:
    """Start a zone flow and return its flow id at the zone_name step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE},
    )
    assert result["step_id"] == "zone_name"
    return str(result["flow_id"])


async def _submit_search(
    hass: HomeAssistant,
    flow_id: str,
    query: str,
    location: dict[str, float] | None = None,
) -> FlowResultType:
    """Submit the zone_name form with a locality query and return the result."""
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {
            CONF_ZONE_NAME: "Work",
            "location": location or HOME_POINT,
            "locality_query": query,
        },
    )
    return result


async def test_manual_map_setup_works_without_search(
    hass: HomeAssistant,
    mock_api_client: MagicMock,
) -> None:
    """An empty locality query keeps the manual map path and skips the search."""
    hass.config.latitude = -33.8688
    hass.config.longitude = 151.2093
    flow_id = await _reach_zone_name(hass)

    result = await _submit_search(hass, flow_id, "")

    mock_api_client.return_value.async_search_localities.assert_not_awaited()
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zone_radius"


async def test_duplicate_suburb_results_are_offered_for_choice(
    hass: HomeAssistant,
    mock_api_client: MagicMock,
) -> None:
    """Two localities with the same suburb name both reach the picker."""
    hass.config.latitude = -33.8688
    hass.config.longitude = 151.2093
    search = AsyncMock(return_value=[RICHMOND_NSW, RICHMOND_VIC])
    mock_api_client.return_value.async_search_localities = search
    flow_id = await _reach_zone_name(hass)

    result = await _submit_search(hass, flow_id, "Richmond")

    search.assert_awaited_once_with("Richmond")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zone_locality"


async def test_postcode_search_offers_matching_locality(
    hass: HomeAssistant,
    mock_api_client: MagicMock,
) -> None:
    """A postcode query with one match goes straight to the confirm-map step."""
    hass.config.latitude = -33.8688
    hass.config.longitude = 151.2093
    mock_api_client.return_value.async_search_localities = AsyncMock(return_value=[RICHMOND_VIC])
    flow_id = await _reach_zone_name(hass)

    result = await _submit_search(hass, flow_id, "3121")

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zone_locality"


async def test_locality_selection_then_confirm_map_sets_zone_point(
    hass: HomeAssistant,
    mock_api_client: MagicMock,
    mock_setup_entry: AsyncMock,
) -> None:
    """Picking a result previews its point; the adjusted point is stored."""
    hass.config.latitude = -33.8688
    hass.config.longitude = 151.2093
    mock_api_client.return_value.async_search_localities = AsyncMock(
        return_value=[RICHMOND_NSW, RICHMOND_VIC]
    )
    flow_id = await _reach_zone_name(hass)
    await _submit_search(hass, flow_id, "Richmond")

    result = await hass.config_entries.flow.async_configure(flow_id, {"locality": "1"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zone_locality_map"

    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {"location": {"latitude": -37.81, "longitude": 144.99}},
    )
    assert result["step_id"] == "zone_radius"

    result = await hass.config_entries.flow.async_configure(flow_id, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ZONE_NAME] == "Work"
    assert result["data"][CONF_LATITUDE] == -37.81
    assert result["data"][CONF_LONGITUDE] == 144.99


async def test_confirm_map_point_outside_coverage_is_rejected(
    hass: HomeAssistant,
    mock_api_client: MagicMock,
) -> None:
    """A confirmed point outside Australia stays on the map step with an error."""
    hass.config.latitude = -33.8688
    hass.config.longitude = 151.2093
    mock_api_client.return_value.async_search_localities = AsyncMock(return_value=[RICHMOND_VIC])
    flow_id = await _reach_zone_name(hass)
    await _submit_search(hass, flow_id, "3121")
    await hass.config_entries.flow.async_configure(flow_id, {"locality": "0"})

    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {"location": {"latitude": 51.5, "longitude": -0.12}},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zone_locality_map"
    assert result["errors"] == {"base": "unsupported_location"}


async def test_confirm_map_point_inside_coverage_reaches_radius(
    hass: HomeAssistant,
    mock_api_client: MagicMock,
) -> None:
    """A confirmed point inside Australia continues to zone_radius."""
    hass.config.latitude = -33.8688
    hass.config.longitude = 151.2093
    mock_api_client.return_value.async_search_localities = AsyncMock(return_value=[RICHMOND_VIC])
    flow_id = await _reach_zone_name(hass)
    await _submit_search(hass, flow_id, "3121")
    await hass.config_entries.flow.async_configure(flow_id, {"locality": "0"})

    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {"location": {"latitude": -37.81, "longitude": 144.99}},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zone_radius"


async def test_no_locality_results_shows_error(
    hass: HomeAssistant,
    mock_api_client: MagicMock,
) -> None:
    """An empty locality search keeps the user on zone_name with an error."""
    hass.config.latitude = -33.8688
    hass.config.longitude = 151.2093
    mock_api_client.return_value.async_search_localities = AsyncMock(return_value=[])
    flow_id = await _reach_zone_name(hass)

    result = await _submit_search(hass, flow_id, "Nowhereville")

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zone_name"
    assert result["errors"] == {"base": "no_locality_results"}


async def test_locality_timeout_shows_error(
    hass: HomeAssistant,
    mock_api_client: MagicMock,
) -> None:
    """A connection timeout during locality search shows the timeout error."""
    hass.config.latitude = -33.8688
    hass.config.longitude = 151.2093
    mock_api_client.return_value.async_search_localities = AsyncMock(
        side_effect=ABCEmergencyConnectionError("timeout")
    )
    flow_id = await _reach_zone_name(hass)

    result = await _submit_search(hass, flow_id, "Richmond")

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zone_name"
    assert result["errors"] == {"base": "locality_timeout"}


async def test_locality_api_error_shows_error(
    hass: HomeAssistant,
    mock_api_client: MagicMock,
) -> None:
    """An API error during locality search shows the API error."""
    hass.config.latitude = -33.8688
    hass.config.longitude = 151.2093
    mock_api_client.return_value.async_search_localities = AsyncMock(
        side_effect=ABCEmergencyAPIError("boom")
    )
    flow_id = await _reach_zone_name(hass)

    result = await _submit_search(hass, flow_id, "Richmond")

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zone_name"
    assert result["errors"] == {"base": "api_error"}


async def test_duplicate_zone_name_aborts_before_search(
    hass: HomeAssistant,
    mock_api_client: MagicMock,
    mock_setup_entry: AsyncMock,
) -> None:
    """A duplicate zone name aborts before any locality search runs."""
    hass.config.latitude = -33.8688
    hass.config.longitude = 151.2093
    flow_id = await _reach_zone_name(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {CONF_ZONE_NAME: "Work", "location": HOME_POINT},
    )
    result = await hass.config_entries.flow.async_configure(flow_id, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY

    flow_id = await _reach_zone_name(hass)
    search = mock_api_client.return_value.async_search_localities
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {
            CONF_ZONE_NAME: "Work",
            "location": HOME_POINT,
            "locality_query": "Richmond",
        },
    )

    search.assert_not_awaited()
    assert result["type"] is FlowResultType.ABORT
