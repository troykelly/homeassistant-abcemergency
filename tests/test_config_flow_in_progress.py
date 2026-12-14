"""A second setup flow for a target whose first setup is still open (#273)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, MAJOR_VERSION, MINOR_VERSION
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.translation import async_get_translations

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

INTEGRATION = Path(__file__).parents[1] / "custom_components" / DOMAIN
# The text that passed the design review for #273.
MESSAGE = (
    "Setup for this person or location is still active, even if you cannot see its dialog. "
    "Look in other browser tabs and devices. If you find the dialog, finish setup there, or "
    "cancel it with the X button and then start again. If you cannot find it, this message "
    "cannot cancel it. Closing this message or trying again does not clear it."
)
CORE_MESSAGE = (
    "This is already being configured. Finish the existing configuration before starting again."
)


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


@pytest.mark.parametrize("name", ["strings.json", "translations/en.json"])
def test_in_progress_message_is_plain_text(name: str) -> None:
    """A custom integration gets no key references expanded, so the text is literal."""
    strings = json.loads((INTEGRATION / name).read_text())

    assert strings["config"]["abort"]["already_in_progress"] == MESSAGE


async def test_message_the_dialog_shows(hass: HomeAssistant) -> None:
    """Older Core shows the integration message; newer Core overrides it with its own."""
    target = {CONF_PERSON_ENTITY_ID: "person.alex"}
    await _submit_target(hass, INSTANCE_TYPE_PERSON, target)

    second = await _submit_target(hass, INSTANCE_TYPE_PERSON, target)

    # The frontend looks the reason up in this domain.
    domain = second.get("translation_domain", DOMAIN)
    translations = await async_get_translations(hass, "en", "config", [domain])
    shown = translations[f"component.{domain}.config.abort.{second['reason']}"]
    if (MAJOR_VERSION, MINOR_VERSION) >= (2026, 10):
        assert (domain, shown) == ("homeassistant", CORE_MESSAGE)
    elif (MAJOR_VERSION, MINOR_VERSION) <= (2026, 2):
        assert (domain, shown) == (DOMAIN, MESSAGE)
    else:  # pragma: no cover - no test lane runs a Core between these
        pytest.fail("Check which translation domain this Core sends")
