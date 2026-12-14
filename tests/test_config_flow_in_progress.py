"""A second setup flow for a target whose first setup is still open (#273)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.data_entry_flow import FlowResultType

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from homeassistant.config_entries import ConfigFlowResult
    from homeassistant.core import HomeAssistant


@pytest.fixture(autouse=True)
def no_requests_or_setup() -> Generator[None]:
    """Keep the flow away from the live feed and from entry setup."""
    with (
        patch("custom_components.abcemergency.config_flow.ABCEmergencyClient") as client,
        patch("custom_components.abcemergency.async_setup_entry", return_value=True),
    ):
        client.return_value.async_get_emergencies_by_state = AsyncMock(return_value={})
        yield


async def _submit_target(
    hass: HomeAssistant, instance_type: str, target: dict[str, object]
) -> ConfigFlowResult:
    """Start a user flow and submit the target step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_INSTANCE_TYPE: instance_type}
    )
    return await hass.config_entries.flow.async_configure(result["flow_id"], target)


@pytest.mark.parametrize(
    ("instance_type", "target"),
    [
        (INSTANCE_TYPE_PERSON, {CONF_PERSON_ENTITY_ID: "person.alex"}),
        (
            INSTANCE_TYPE_ZONE,
            {
                CONF_ZONE_NAME: "Holiday Shack",
                "location": {CONF_LATITUDE: -33.8688, CONF_LONGITUDE: 151.2093},
            },
        ),
    ],
)
async def test_second_flow_aborts_while_first_is_open(
    hass: HomeAssistant, instance_type: str, target: dict[str, object]
) -> None:
    """The second flow stops, creates nothing and leaves the first one usable."""
    first = await _submit_target(hass, instance_type, target)
    assert first["type"] is FlowResultType.FORM

    second = await _submit_target(hass, instance_type, target)

    assert second["type"] is FlowResultType.ABORT
    assert second["reason"] == "already_in_progress"
    assert hass.config_entries.async_entries(DOMAIN) == []
    assert [flow["flow_id"] for flow in hass.config_entries.flow.async_progress()] == [
        first["flow_id"]
    ]

    result = await hass.config_entries.flow.async_configure(
        first["flow_id"], {"radius_mode": "separate"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_closing_the_first_flow_allows_a_new_one(hass: HomeAssistant) -> None:
    """Closing the open setup removes the block."""
    target = {CONF_PERSON_ENTITY_ID: "person.alex"}
    first = await _submit_target(hass, INSTANCE_TYPE_PERSON, target)
    hass.config_entries.flow.async_abort(first["flow_id"])

    again = await _submit_target(hass, INSTANCE_TYPE_PERSON, target)

    assert again["type"] is FlowResultType.FORM


async def test_state_flow_creates_in_one_step(hass: HomeAssistant) -> None:
    """A state flow has no open form after its target, so a second one is configured."""
    first = await _submit_target(hass, INSTANCE_TYPE_STATE, {CONF_STATE: "nsw"})
    second = await _submit_target(hass, INSTANCE_TYPE_STATE, {CONF_STATE: "nsw"})

    assert first["type"] is FlowResultType.CREATE_ENTRY
    assert second["reason"] == "already_configured"
