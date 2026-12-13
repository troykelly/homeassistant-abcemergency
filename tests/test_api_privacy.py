"""Privacy regression tests for API request logging."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.abcemergency.api as api_module
from custom_components.abcemergency.api import ABCEmergencyClient
from custom_components.abcemergency.const import INSTANCE_TYPE_STATE
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.exceptions import (
    ABCEmergencyAPIError,
    ABCEmergencyConnectionError,
)


@pytest.fixture(autouse=True)
def reset_rate_limit_cooldown() -> None:
    """Isolate shared API cooldown state between privacy tests."""
    api_module._RATE_LIMIT_UNTIL = None


class UnstringifiableResponse(dict[str, object]):
    """Response that fails if code renders its contents for diagnostics."""

    def __str__(self) -> str:
        raise AssertionError("response payload was stringified")


class AsyncContextManager:
    """Simple async response context manager."""

    def __init__(self, response: AsyncMock) -> None:
        self.response = response

    async def __aenter__(self) -> AsyncMock:
        return self.response

    async def __aexit__(self, *args: object) -> None:
        return None


def make_client(response: AsyncMock) -> ABCEmergencyClient:
    """Create an API client that returns a mocked response context."""
    session = MagicMock(spec=aiohttp.ClientSession)
    session.get = MagicMock(return_value=AsyncContextManager(response))
    return ABCEmergencyClient(session)


@pytest.mark.parametrize("level", [logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR])
async def test_request_logs_do_not_render_payload_or_query(
    caplog: pytest.LogCaptureFixture, level: int
) -> None:
    """Successful API calls never log payloads or location-bearing query data."""
    response = AsyncMock()
    response.json = AsyncMock(return_value=UnstringifiableResponse({"secret": "payload-sentinel"}))
    response.raise_for_status = MagicMock()
    client = make_client(response)

    with caplog.at_level(level):
        await client.async_get_emergencies_by_geohash(["secret-geohash"])

    output = caplog.text
    assert "payload-sentinel" not in output
    assert "secret-geohash" not in output
    assert "geohashes=" not in output
    if level == logging.DEBUG:
        assert "Received successful ABC Emergency response" in output
    else:
        assert output == ""


@pytest.mark.parametrize("level", [logging.WARNING, logging.ERROR])
async def test_http_error_log_omits_query_and_exception_text(
    caplog: pytest.LogCaptureFixture, level: int
) -> None:
    """HTTP failure logs retain status without URL, query, or exception detail."""
    response = AsyncMock()
    response.raise_for_status = MagicMock(
        side_effect=aiohttp.ClientResponseError(
            request_info=MagicMock(),
            history=(),
            status=503,
            message="secret-geohash response body",
        )
    )
    client = make_client(response)

    with caplog.at_level(level), pytest.raises(ABCEmergencyAPIError):
        await client.async_get_emergencies_by_geohash(["secret-geohash"])

    output = caplog.text
    assert output == ""
    assert "secret-geohash" not in output
    assert "response body" not in output
    assert "https://" not in output


@pytest.mark.parametrize(
    ("failure", "expected_error", "safe_message"),
    [
        (TimeoutError("secret coordinate"), ABCEmergencyConnectionError, "Timeout"),
        (aiohttp.ClientError("secret query URL"), ABCEmergencyConnectionError, "Connection error"),
        (
            aiohttp.ClientResponseError(MagicMock(), (), status=429, message="secret body"),
            ABCEmergencyAPIError,
            "ABC Emergency rate limit reached",
        ),
    ],
)
async def test_request_failure_categories_are_preserved_without_private_details(
    caplog: pytest.LogCaptureFixture,
    failure: Exception,
    expected_error: type[Exception],
    safe_message: str,
) -> None:
    """Failures retain their error category but omit exception details."""
    response = AsyncMock()
    response.raise_for_status = MagicMock(side_effect=failure)
    client = make_client(response)

    with caplog.at_level(logging.DEBUG), pytest.raises(expected_error) as caught:
        await client.async_get_emergencies_by_geohash(["secret-geohash"])

    assert safe_message in str(caught.value)
    assert "secret" not in str(caught.value)
    assert "secret" not in caplog.text
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


async def test_timeout_logs_once_and_next_success_recovers(
    hass: HomeAssistant,
    mock_config_entry_data_state: dict[str, object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A repeated failure logs once per state; a later success resets that state."""
    session = MagicMock(spec=aiohttp.ClientSession)
    timed_out = AsyncMock()
    timed_out.raise_for_status = MagicMock(side_effect=TimeoutError("private details"))
    healthy = AsyncMock()
    healthy.raise_for_status = MagicMock()
    healthy.json = AsyncMock(return_value={"emergencies": [], "features": [], "stateName": "nsw"})
    responses = [timed_out, timed_out, healthy, timed_out]
    session.get = MagicMock(side_effect=[AsyncContextManager(response) for response in responses])
    client = ABCEmergencyClient(session)

    coordinator = ABCEmergencyCoordinator(
        hass,
        client,
        MockConfigEntry(
            domain="abcemergency",
            data=mock_config_entry_data_state,
            unique_id="privacy-state",
        ),
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )

    with caplog.at_level(logging.ERROR):
        for _ in range(2):
            with pytest.raises(UpdateFailed):
                await coordinator._update_state_mode()
        assert len(caplog.records) == 1
        await coordinator._update_state_mode()
        with pytest.raises(UpdateFailed):
            await coordinator._update_state_mode()

    assert len(caplog.records) == 2
    assert "timeout" in caplog.text
    assert "private details" not in caplog.text
    assert "nsw" not in caplog.text
