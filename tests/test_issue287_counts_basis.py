"""Count sensors say what their number stands for, without changing it (issue #287).

Every case loads a real config entry; only the ABC client is synthetic. The
states never change: this is a diagnostic attribute, not a new clear result.
"""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

from .test_diagnostics_coverage import (
    LATITUDE,
    LONGITUDE,
    MALFORMED,
    _emergency,
    _load,
    _person_entry,
    _place_person,
    _refresh,
    _response,
    _zone_entry,
)

COUNT_KEYS = ("incidents_total", "bushfires", "floods", "storms", "emergency_warnings")


@pytest.fixture
def fetch() -> Generator[AsyncMock]:
    """Patch the ABC client with a synthetic fetch."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        mock = AsyncMock(return_value=_response())
        client.return_value.async_get_emergencies_by_state = mock
        yield mock


def _read(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> tuple[str, object]:
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    return state.state, state.attributes.get("counts_basis")


async def test_complete_check_is_latest_check_and_counts_do_not_change(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """A normal result keeps its state and says only that it is the latest check."""
    fetch.return_value = _response(_emergency())
    _place_person(hass, LATITUDE, LONGITUDE)
    entry = _person_entry()
    await _load(hass, entry)

    assert _read(hass, entry, "incidents_total") == ("1", "latest_check")
    assert _read(hass, entry, "bushfires") == ("1", "latest_check")
    assert _read(hass, entry, "floods") == ("0", "latest_check")


async def test_outside_coverage_keeps_zero_and_flags_it_unconfirmed(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """The zero stays a zero, so no `from: 0` trigger is lost, and it is marked."""
    _place_person(hass, 51.5, -0.12)
    entry = _person_entry()
    await _load(hass, entry)

    for key in COUNT_KEYS:
        state, basis = _read(hass, entry, key)
        assert state == "0"
        assert basis == "unconfirmed"


async def test_partial_feed_keeps_the_positive_count(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """A seen warning is not suppressed by the signal."""
    fetch.return_value = _response(_emergency(), MALFORMED)
    entry = _zone_entry()
    await _load(hass, entry)

    assert _read(hass, entry, "incidents_total") == ("1", "unconfirmed")


async def test_failed_check_keeps_unavailable_and_recovery_restores(
    hass: HomeAssistant, fetch: AsyncMock
) -> None:
    """A failed check stays unavailable (no new state); recovery shows the latest check."""
    fetch.return_value = _response(_emergency())
    entry = _zone_entry()
    await _load(hass, entry)
    assert _read(hass, entry, "incidents_total") == ("1", "latest_check")

    fetch.side_effect = ABCEmergencyConnectionError("down")
    await _refresh(hass, entry)
    assert _read(hass, entry, "incidents_total") == ("unavailable", None)

    fetch.side_effect = None
    await _refresh(hass, entry)
    assert _read(hass, entry, "incidents_total") == ("1", "latest_check")


async def test_state_entry_is_latest_check(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """State entries carry the same fixed code and no position."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="ABC Emergency (NSW)",
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, "state": "nsw"},
        unique_id="state-287",
    )
    await _load(hass, entry)
    assert _read(hass, entry, "incidents_total") == ("0", "latest_check")
