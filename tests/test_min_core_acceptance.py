"""Acceptance test for the declared minimum Home Assistant Core (#133).

CI runs this module against the release artefact installed on the Core
version declared in hacs.json, and again on the current pinned Core. It
imports the config flow, creates an entry through the UI flow, performs a
mocked first refresh, opens the options flow and unloads the entry.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

EMPTY_STATE_RESPONSE = {
    "emergencies": [],
    "features": [],
    "mapBound": [[140.0, -38.0], [154.0, -28.0]],
    "stateName": "nsw",
    "incidentsNumber": 0,
    "stateCount": 0,
}


async def test_config_flow_entry_first_refresh_and_unload(hass: HomeAssistant) -> None:
    """Import the flow, create an entry, refresh it with a mock API and unload it."""
    from custom_components.abcemergency import config_flow

    assert issubclass(config_flow.ABCEmergencyConfigFlow, config_entries.ConfigFlow)

    with (
        patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as flow_client,
        patch("custom_components.abcemergency.ABCEmergencyClient") as setup_client,
    ):
        flow_client.return_value.async_get_emergencies_by_state = AsyncMock(
            return_value=EMPTY_STATE_RESPONSE
        )
        refresh = AsyncMock(return_value=EMPTY_STATE_RESPONSE)
        setup_client.return_value.async_get_emergencies_by_state = refresh

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_STATE: "nsw"}
        )
        await hass.async_block_till_done()

        assert result["type"] is FlowResultType.CREATE_ENTRY
        entry = result["result"]
        assert entry.state is ConfigEntryState.LOADED
        refresh.assert_awaited_with("nsw")

        options = await hass.config_entries.options.async_init(entry.entry_id)
        assert options["type"] is FlowResultType.ABORT
        assert options["reason"] == "no_options_state"

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED
    assert entry.entry_id not in hass.data[DOMAIN]
