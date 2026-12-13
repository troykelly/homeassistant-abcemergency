"""Privacy regression tests for API request logging."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from custom_components.abcemergency.api import ABCEmergencyClient
from custom_components.abcemergency.exceptions import (
    ABCEmergencyAPIError,
    ABCEmergencyConnectionError,
)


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


@pytest.mark.parametrize("level", [logging.DEBUG, logging.WARNING, logging.ERROR])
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
    assert "503" in output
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
            "HTTP error 429",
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
