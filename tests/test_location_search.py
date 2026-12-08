"""Tests for the ABC Emergency locality (suburb/postcode) search (#142)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from custom_components.abcemergency.api import ABCEmergencyClient
from custom_components.abcemergency.exceptions import (
    ABCEmergencyAPIError,
    ABCEmergencyConnectionError,
)


class _Ctx:
    """Async context manager returning a mock response."""

    def __init__(self, response: AsyncMock) -> None:
        """Store the response."""
        self._response = response

    async def __aenter__(self) -> AsyncMock:
        """Return the response."""
        return self._response

    async def __aexit__(self, *args: object) -> None:
        """Do nothing on exit."""


def _response(payload: dict[str, object]) -> AsyncMock:
    """Build a mock aiohttp response returning payload as JSON."""
    response = AsyncMock()
    response.json = AsyncMock(return_value=payload)
    response.raise_for_status = MagicMock()
    return response


@pytest.fixture
def mock_session() -> MagicMock:
    """Create a mock aiohttp session."""
    return MagicMock(spec=aiohttp.ClientSession)


@pytest.fixture
def client(mock_session: MagicMock) -> ABCEmergencyClient:
    """Create a client backed by the mock session."""
    return ABCEmergencyClient(mock_session)


def _location(
    suburb: str,
    state: str,
    postcode: str,
    lat: str,
    long: str,
) -> dict[str, object]:
    """Build one API locality record."""
    return {
        "id": f"aurora://location/{suburb}{postcode}",
        "suburb": suburb,
        "state": {"id": state, "__typename": "State"},
        "postcode": postcode,
        "lat": lat,
        "long": long,
    }


async def test_search_requests_locality_endpoint_with_query(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """The lookup calls locationSearch with the query text."""
    mock_session.get = MagicMock(
        return_value=_Ctx(_response({"locations": {"byLocalitySearch": []}}))
    )

    await client.async_search_localities("Newtown")

    url = mock_session.get.call_args.args[0]
    assert "/locationSearch?" in url
    assert "searchQuery=Newtown" in url


async def test_duplicate_suburb_names_are_all_returned_with_state_and_postcode(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """Duplicate suburb names stay distinct so the user can disambiguate."""
    payload = {
        "locations": {
            "byLocalitySearch": [
                _location("Richmond", "nsw", "2753", "-33.6", "150.75"),
                _location("Richmond", "vic", "3121", "-37.82", "144.99"),
                _location("Richmond", "qld", "4740", "-22.1", "146.1"),
            ]
        }
    }
    mock_session.get = MagicMock(return_value=_Ctx(_response(payload)))

    results = await client.async_search_localities("Richmond")

    assert [(r["suburb"], r["state"], r["postcode"]) for r in results] == [
        ("Richmond", "nsw", "2753"),
        ("Richmond", "vic", "3121"),
        ("Richmond", "qld", "4740"),
    ]


async def test_postcode_search_returns_matching_locality(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """A postcode query returns its locality with its state."""
    payload = {
        "locations": {
            "byLocalitySearch": [_location("Sydney", "nsw", "2000", "-33.8688", "151.2093")]
        }
    }
    mock_session.get = MagicMock(return_value=_Ctx(_response(payload)))

    results = await client.async_search_localities("2000")

    assert len(results) == 1
    assert results[0]["postcode"] == "2000"
    assert results[0]["state"] == "nsw"


async def test_string_coordinates_convert_to_floats(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """String lat/long values become float latitude/longitude."""
    payload = {
        "locations": {
            "byLocalitySearch": [_location("Sydney", "nsw", "2000", "-33.8688", "151.2093")]
        }
    }
    mock_session.get = MagicMock(return_value=_Ctx(_response(payload)))

    results = await client.async_search_localities("Sydney")

    assert results[0]["latitude"] == pytest.approx(-33.8688)
    assert results[0]["longitude"] == pytest.approx(151.2093)


async def test_records_with_invalid_coordinates_are_skipped(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """A locality whose coordinates are not numbers is dropped, not guessed."""
    payload = {
        "locations": {
            "byLocalitySearch": [
                _location("Broken", "nsw", "2000", "", "151.0"),
                _location("Good", "nsw", "2001", "-33.0", "151.0"),
            ]
        }
    }
    mock_session.get = MagicMock(return_value=_Ctx(_response(payload)))

    results = await client.async_search_localities("x")

    assert [r["suburb"] for r in results] == ["Good"]


async def test_records_without_state_id_are_skipped(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """A locality without a usable state id is dropped."""
    bad = _location("Nostate", "nsw", "2000", "-33.0", "151.0")
    bad["state"] = "nsw"
    payload = {"locations": {"byLocalitySearch": [bad]}}
    mock_session.get = MagicMock(return_value=_Ctx(_response(payload)))

    assert await client.async_search_localities("Nostate") == []


async def test_non_dict_records_are_skipped(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """Non-object entries in byLocalitySearch are ignored."""
    payload = {
        "locations": {
            "byLocalitySearch": [
                "junk",
                _location("Good", "nsw", "2001", "-33.0", "151.0"),
            ]
        }
    }
    mock_session.get = MagicMock(return_value=_Ctx(_response(payload)))

    results = await client.async_search_localities("x")

    assert [r["suburb"] for r in results] == ["Good"]


async def test_no_results_returns_empty_list(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """An empty locality list yields an empty result."""
    mock_session.get = MagicMock(
        return_value=_Ctx(_response({"locations": {"byLocalitySearch": []}}))
    )

    assert await client.async_search_localities("Nowhereville") == []


async def test_missing_locations_key_returns_empty_list(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """A response without the locations key yields an empty result."""
    mock_session.get = MagicMock(return_value=_Ctx(_response({})))

    assert await client.async_search_localities("Nowhereville") == []


async def test_non_list_locality_results_return_empty_list(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """A byLocalitySearch value that is not a list yields an empty result."""
    payload = {"locations": {"byLocalitySearch": "unexpected"}}
    mock_session.get = MagicMock(return_value=_Ctx(_response(payload)))

    assert await client.async_search_localities("x") == []


async def test_non_dict_locations_return_empty_list(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """A locations value that is not an object yields an empty result."""
    mock_session.get = MagicMock(return_value=_Ctx(_response({"locations": "unexpected"})))

    assert await client.async_search_localities("x") == []


async def test_timeout_raises_connection_error(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """A timeout surfaces as a connection error."""
    mock_session.get = MagicMock(side_effect=TimeoutError())

    with pytest.raises(ABCEmergencyConnectionError):
        await client.async_search_localities("Sydney")


async def test_http_error_raises_api_error(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """An HTTP error from the locality endpoint surfaces as an API error."""
    response = _response({})
    response.raise_for_status = MagicMock(
        side_effect=aiohttp.ClientResponseError(
            request_info=MagicMock(), history=(), status=500, message="boom"
        )
    )
    mock_session.get = MagicMock(return_value=_Ctx(response))

    with pytest.raises(ABCEmergencyAPIError):
        await client.async_search_localities("Sydney")


@pytest.mark.parametrize(
    ("lat", "long"),
    [
        ("nan", "151.2093"),
        ("-33.8688", "nan"),
        ("inf", "151.2093"),
        ("-33.8688", "-inf"),
        ("Infinity", "151.2093"),
        ("-33.8688", "-Infinity"),
    ],
)
async def test_non_finite_coordinates_are_dropped(
    client: ABCEmergencyClient,
    mock_session: MagicMock,
    lat: str,
    long: str,
) -> None:
    """NaN and infinite coordinates never reach the locality result list."""
    payload = {"locations": {"byLocalitySearch": [_location("Sydney", "nsw", "2000", lat, long)]}}
    mock_session.get = MagicMock(return_value=_Ctx(_response(payload)))

    assert await client.async_search_localities("Sydney") == []


@pytest.mark.parametrize(
    ("lat", "long"),
    [
        ("90.0001", "151.2093"),
        ("-90.0001", "151.2093"),
        ("-33.8688", "180.0001"),
        ("-33.8688", "-180.0001"),
        ("-33.8688", "482.884394"),
    ],
)
async def test_out_of_range_coordinates_are_dropped(
    client: ABCEmergencyClient,
    mock_session: MagicMock,
    lat: str,
    long: str,
) -> None:
    """Latitude outside [-90, 90] or longitude outside [-180, 180] is rejected."""
    payload = {"locations": {"byLocalitySearch": [_location("Sydney", "nsw", "2000", lat, long)]}}
    mock_session.get = MagicMock(return_value=_Ctx(_response(payload)))

    assert await client.async_search_localities("Sydney") == []


async def test_boundary_coordinates_are_kept(
    client: ABCEmergencyClient, mock_session: MagicMock
) -> None:
    """Exact range limits are valid coordinates."""
    payload = {
        "locations": {
            "byLocalitySearch": [
                _location("North", "nsw", "2000", "90", "180"),
                _location("South", "nsw", "2001", "-90", "-180"),
            ]
        }
    }
    mock_session.get = MagicMock(return_value=_Ctx(_response(payload)))

    results = await client.async_search_localities("x")

    assert [(r["latitude"], r["longitude"]) for r in results] == [(90.0, 180.0), (-90.0, -180.0)]
