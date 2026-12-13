"""Failure-log transition tests for Issue #248."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import DOMAIN, INSTANCE_TYPE_ZONE
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.exceptions import (
    ABCEmergencyAPIError,
    ABCEmergencyConnectionError,
)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ABCEmergencyConnectionError("private detail"), "ABCEmergencyConnectionError"),
        (ABCEmergencyAPIError("private detail", status=503), "HTTP 503"),
    ],
)
async def test_repeated_full_outages_log_once_then_recovery_resets(
    hass: HomeAssistant,
    mock_config_entry_data_zone: dict[str, object],
    error: Exception,
    expected: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A repeated total outage is logged once, then once after recovery."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=mock_config_entry_data_zone,
        unique_id="issue248-failure-logging",
    )
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        entry,
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=-33.0,
        longitude=151.0,
    )
    failed = AsyncMock(side_effect=error)
    healthy = AsyncMock(return_value={"emergencies": [], "features": []})
    coordinator._client.async_get_emergencies_by_state = failed
    states = ["nsw"]

    with caplog.at_level("WARNING"):
        for _ in range(3):
            with pytest.raises(UpdateFailed):
                await coordinator._fetch_states_filtered(states)
        records = [r for r in caplog.records if r.name.endswith("coordinator")]
        assert len(records) == 1
        assert expected in records[0].getMessage()
        assert "private detail" not in caplog.text

        coordinator._client.async_get_emergencies_by_state = healthy
        assert await coordinator._fetch_states_filtered(states) == ([], [], True)
        coordinator._client.async_get_emergencies_by_state = failed
        with pytest.raises(UpdateFailed):
            await coordinator._fetch_states_filtered(states)

    records = [r for r in caplog.records if r.name.endswith("coordinator")]
    assert len(records) == 2
    if isinstance(error, ABCEmergencyAPIError):
        assert "HTTP 503" in records[0].getMessage()


async def test_mixed_api_error_statuses_keep_healthy_state_data(
    hass: HomeAssistant,
    mock_config_entry_data_zone: dict[str, object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Mixed HTTP and statusless API errors are ordered safely; healthy feeds survive."""
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        MockConfigEntry(
            domain=DOMAIN,
            data=mock_config_entry_data_zone,
            unique_id="issue248-mixed-error-logging",
        ),
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=-33.0,
        longitude=151.0,
    )

    async def fetch(state: str) -> dict[str, list[object]]:
        if state == "nsw":
            raise ABCEmergencyAPIError("HTTP error 503", status=503)
        if state == "vic":
            raise ABCEmergencyAPIError("invalid response")
        return {"emergencies": [], "features": []}

    coordinator._client.async_get_emergencies_by_state = AsyncMock(side_effect=fetch)
    with caplog.at_level("WARNING"):
        result = await coordinator._fetch_states_filtered(["nsw", "vic", "qld"])

    assert result == ([], [], False)
    assert coordinator._last_feed_incomplete
    records = [r for r in caplog.records if r.name.endswith("coordinator")]
    assert len(records) == 1
    assert "configured state(s)" in records[0].getMessage()
    assert "private" not in caplog.text


async def test_single_state_http_status_is_logged_safely(
    hass: HomeAssistant,
    mock_config_entry_data_state: dict[str, object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Single-state HTTP errors include status but no private payload."""
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        MockConfigEntry(
            domain=DOMAIN,
            data=mock_config_entry_data_state,
            unique_id="issue248-single-http",
        ),
        instance_type="state",
        state="nsw",
    )
    with caplog.at_level("ERROR"):
        coordinator._log_single_api_failure("api", 503)
    assert "HTTP 503" in caplog.text
    assert "nsw" not in caplog.text


async def test_partial_failure_signature_stays_suppressed_until_recovered(
    hass: HomeAssistant,
    mock_config_entry_data_zone: dict[str, object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The same partial outage over multiple polls yields one summary log."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=mock_config_entry_data_zone,
        unique_id="issue248-partial-logging",
    )
    coordinator = ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        entry,
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=-33.0,
        longitude=151.0,
    )

    async def fetch(state: str) -> dict[str, list[object]]:
        if state == "nsw":
            raise ABCEmergencyConnectionError("private nsw")
        return {"emergencies": [], "features": []}

    coordinator._client.async_get_emergencies_by_state = AsyncMock(side_effect=fetch)
    with caplog.at_level("WARNING"):
        for _ in range(3):
            assert (await coordinator._fetch_states_filtered(["nsw", "vic"])) == ([], [], False)

    records = [r for r in caplog.records if r.name.endswith("coordinator")]
    assert len(records) == 1
    assert "private nsw" not in caplog.text
