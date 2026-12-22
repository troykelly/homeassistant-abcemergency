"""Outside coverage is not a checked empty feed (#287). Run with --runxfail."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import DOMAIN

from .test_diagnostics_coverage import (
    LATITUDE,
    LONGITUDE,
    _emergency,
    _load,
    _person_entry,
    _place_person,
    _refresh,
    _response,
)

COUNTS = (
    "incidents_total",
    "incidents_nearby",
    "bushfires",
    "floods",
    "storms",
    "emergency_warnings",
    "watch_and_acts",
    "advices",
)
EMPTY = ("0",) * len(COUNTS)
ADVICE = ("1", "1", "1", "0", "0", "0", "0", "1")


class UncheckedZero(AssertionError):
    """All eight counts looked exactly like a checked empty feed."""


def _counts(hass: HomeAssistant, entry: MockConfigEntry) -> tuple[str, ...]:
    registry = er.async_get(hass)
    counts: list[str] = []
    for key in COUNTS:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        assert entity_id is not None
        state = hass.states.get(entity_id)
        assert state is not None
        counts.append(state.state)
    return tuple(counts)


@pytest.mark.parametrize("prior", ["none", "empty", "warning"])
@pytest.mark.xfail(strict=True, raises=UncheckedZero, reason="#287: unchecked counts read zero")
async def test_outside_counts_and_return(hass: HomeAssistant, prior: str) -> None:
    """No request abroad, then a real check on return, including a genuine empty."""
    entry = _person_entry()
    fetch = AsyncMock(return_value=_response(_emergency()) if prior == "warning" else _response())
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = fetch
        if prior != "none":
            _place_person(hass, LATITUDE, LONGITUDE)
            await _load(hass, entry)
            assert _counts(hass, entry) == (ADVICE if prior == "warning" else EMPTY)
            fetch.reset_mock()
        _place_person(hass, 51.5, -0.12)
        if prior == "none":
            await _load(hass, entry)
        else:
            await _refresh(hass, entry)
        fetch.assert_not_called()
        outside = _counts(hass, entry)
        fetch.return_value = _response(_emergency("NEW"))
        _place_person(hass, LATITUDE, LONGITUDE)
        await _refresh(hass, entry)
        fetch.assert_awaited()
        assert _counts(hass, entry) == ADVICE
        fetch.return_value = _response()
        await _refresh(hass, entry)
        assert _counts(hass, entry) == EMPTY
    if outside == EMPTY:
        raise UncheckedZero(f"{prior} → outside: {dict(zip(COUNTS, outside, strict=True))}")
    assert "0" not in outside


class UncheckedClear(AssertionError):
    """A real state trigger fired on departure rather than on a checked empty."""


@pytest.mark.parametrize(
    "prior_warning",
    [
        False,
        pytest.param(
            True,
            marks=pytest.mark.xfail(
                strict=True, raises=UncheckedClear, reason="#287: leaving coverage fires clear"
            ),
        ),
    ],
)
async def test_trip_count_automation(hass: HomeAssistant, prior_warning: bool) -> None:
    """A fix must account for existing from-zero triggers on return to coverage."""
    entry = _person_entry()
    fetch = AsyncMock(return_value=_response(_emergency()) if prior_warning else _response())
    seen: list[str] = []

    @callback
    def record(event: Event) -> None:
        seen.append(event.event_type)

    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = fetch
        _place_person(hass, LATITUDE, LONGITUDE)
        await _load(hass, entry)
        assert _counts(hass, entry) == (ADVICE if prior_warning else EMPTY)
        entity_id = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_bushfires"
        )
        assert entity_id is not None
        hass.bus.async_listen("test_count_warning", record)
        hass.bus.async_listen("test_count_clear", record)
        assert await async_setup_component(
            hass,
            "automation",
            {
                "automation": [
                    {
                        "alias": "Existing fire alert",
                        "trigger": {
                            "platform": "state",
                            "entity_id": entity_id,
                            "from": "0",
                            "to": "1",
                        },
                        "action": {"event": "test_count_warning"},
                    },
                    {
                        "alias": "Existing fire clear",
                        "trigger": {
                            "platform": "state",
                            "entity_id": entity_id,
                            "from": "1",
                            "to": "0",
                        },
                        "action": {"event": "test_count_clear"},
                    },
                ]
            },
        )
        await hass.async_block_till_done()
        fetch.reset_mock()
        _place_person(hass, 51.5, -0.12)
        await _refresh(hass, entry)
        fetch.assert_not_called()
        departure = seen.copy()
        seen.clear()
        fetch.return_value = _response(_emergency("NEW"))
        _place_person(hass, LATITUDE, LONGITUDE)
        await _refresh(hass, entry)
        assert _counts(hass, entry) == ADVICE
        assert seen == ["test_count_warning"]
        fetch.return_value = _response()
        await _refresh(hass, entry)
        assert seen == ["test_count_warning", "test_count_clear"]
        if prior_warning and departure == ["test_count_clear"]:
            raise UncheckedClear("Bushfires 1 → 0 ran the clear action without a feed check")
        assert not departure
