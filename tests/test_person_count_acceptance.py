"""Outside coverage is not a checked empty feed (#287).

Owner decision (23 Dec 2026): the eight warning count sensors of a Person
outside the supported area are ``unknown``. A copied trigger from exactly
``"0"`` to ``"1"`` can miss a warning that is active on return; a numeric
``above: 0`` trigger does not.
"""

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import yaml
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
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
# Location-only sensors do not exist for a State entry.
STATE_COUNTS = tuple(key for key in COUNTS if key != "incidents_nearby")
UNKNOWN = ("unknown",) * len(COUNTS)
UNAVAILABLE = ("unavailable",) * len(COUNTS)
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
    assert outside == UNKNOWN


class UncheckedClear(AssertionError):
    """A real state trigger fired on departure rather than on a checked empty."""


@pytest.mark.parametrize("prior_warning", [False, True])
async def test_trip_count_automation(hass: HomeAssistant, prior_warning: bool) -> None:
    """A fix must account for existing from-zero triggers on return to coverage.

    Accepted by the owner: an exact ``"0"`` to ``"1"`` trigger stays silent on
    return, because the count goes from ``unknown`` to ``1``. The documented
    replacement, ``numeric_state`` ``above: 0``, runs exactly once.
    """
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
        hass.bus.async_listen("test_count_warning_above", record)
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
                        "alias": "Migrated fire alert",
                        "trigger": {
                            "platform": "numeric_state",
                            "entity_id": entity_id,
                            "above": 0,
                        },
                        "action": {"event": "test_count_warning_above"},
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
        # The exact from-"0" trigger cannot match unknown -> 1 (accepted effect).
        assert seen == ["test_count_warning_above"]
        fetch.return_value = _response()
        await _refresh(hass, entry)
        assert seen == ["test_count_warning_above", "test_count_clear"]
        if prior_warning and departure == ["test_count_clear"]:
            raise UncheckedClear("Bushfires 1 → 0 ran the clear action without a feed check")
        assert not departure


async def test_failed_check_on_return_is_not_zero(hass: HomeAssistant) -> None:
    """A failed first check after return shows unavailable, never an artificial 0."""
    entry = _person_entry()
    fetch = AsyncMock(return_value=_response(_emergency()))
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = fetch
        _place_person(hass, 51.5, -0.12)
        await _load(hass, entry)
        assert _counts(hass, entry) == UNKNOWN
        fetch.side_effect = ABCEmergencyConnectionError("synthetic")
        _place_person(hass, LATITUDE, LONGITUDE)
        await _refresh(hass, entry)
        assert _counts(hass, entry) == UNAVAILABLE
        fetch.side_effect = None
        await _refresh(hass, entry)
        assert _counts(hass, entry) == ADVICE


@pytest.mark.parametrize("prior_warning", [False, True])
@pytest.mark.parametrize("gps_gap", [False, True])
async def test_incomplete_check_on_return_is_not_zero(
    hass: HomeAssistant, prior_warning: bool, gps_gap: bool
) -> None:
    """An incomplete check can show what it found, but cannot turn unknown into 0."""
    entry = _person_entry()
    fetch = AsyncMock(return_value=_response(_emergency()) if prior_warning else _response())
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = fetch
        _place_person(hass, LATITUDE, LONGITUDE)
        await _load(hass, entry)
        _place_person(hass, 51.5, -0.12)
        await _refresh(hass, entry)
        assert _counts(hass, entry) == UNKNOWN
        if gps_gap:
            _place_person(hass, None, None)
            await _refresh(hass, entry)
            assert _counts(hass, entry) == UNAVAILABLE
        _place_person(hass, LATITUDE, LONGITUDE)
        fetch.return_value = _response(MALFORMED)
        for _ in range(2):
            await _refresh(hass, entry)
            assert _counts(hass, entry) == UNKNOWN
        fetch.return_value = _response(MALFORMED, _emergency())
        await _refresh(hass, entry)
        assert _counts(hass, entry) == tuple("1" if n == "1" else "unknown" for n in ADVICE)
        fetch.return_value = _response()
        await _refresh(hass, entry)
        assert _counts(hass, entry) == EMPTY
        # A later incomplete check cannot confirm that 0 either (#477).
        fetch.return_value = _response(MALFORMED)
        await _refresh(hass, entry)
        assert _counts(hass, entry) == UNKNOWN


async def test_gps_loss_abroad_then_jitter_stays_unknown(hass: HomeAssistant) -> None:
    """GPS loss is unavailable; a later fix abroad, even 50 m away, is unknown again."""
    entry = _person_entry()
    fetch = AsyncMock(return_value=_response())
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = fetch
        _place_person(hass, 51.5, -0.12)
        await _load(hass, entry)
        _place_person(hass, None, None)
        await _refresh(hass, entry)
        assert _counts(hass, entry) == UNAVAILABLE
        _place_person(hass, 51.5004, -0.12)
        await _refresh(hass, entry)
        assert _counts(hass, entry) == UNKNOWN
        fetch.assert_not_called()


async def test_counts_inside_coverage_are_unchanged(hass: HomeAssistant) -> None:
    """Inside coverage: partial feeds keep positives (unconfirmed 0 is unknown, #477),
    failures and GPS loss are unavailable."""
    entry = _person_entry()
    fetch = AsyncMock(return_value=_response(_emergency()))
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = fetch
        _place_person(hass, LATITUDE, LONGITUDE)
        await _load(hass, entry)
        assert _counts(hass, entry) == ADVICE
        fetch.return_value = _response(MALFORMED)
        await _refresh(hass, entry)
        # The retained Advice stays counted; an unconfirmed 0 is unknown (#477).
        assert _counts(hass, entry) == tuple("1" if n == "1" else "unknown" for n in ADVICE)
        fetch.side_effect = ABCEmergencyConnectionError("synthetic")
        await _refresh(hass, entry)
        assert _counts(hass, entry) == UNAVAILABLE
        fetch.side_effect = None
        fetch.return_value = _response()
        await _refresh(hass, entry)
        assert _counts(hass, entry) == EMPTY
        _place_person(hass, None, None)
        await _refresh(hass, entry)
        assert _counts(hass, entry) == UNAVAILABLE


async def test_state_entry_empty_feed_stays_zero(hass: HomeAssistant) -> None:
    """Scope guard: a State entry's checked empty feed is still a real 0."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
    )
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = AsyncMock(return_value=_response())
        await _load(hass, entry)
    registry = er.async_get(hass)
    for key in STATE_COUNTS:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        assert entity_id is not None
        state = hass.states.get(entity_id)
        assert state is not None
        assert state.state == "0"


async def test_zone_outside_every_state_never_publishes_counts(hass: HomeAssistant) -> None:
    """A Zone outside coverage retries setup instead of showing 0 (report only)."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Thames",
            CONF_LATITUDE: 51.5,
            CONF_LONGITUDE: -0.12,
        },
    )
    fetch = AsyncMock(return_value=_response())
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = fetch
        await _load(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    fetch.assert_not_called()
    registry = er.async_get(hass)
    for key in COUNTS:
        assert registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}") is None


def test_docs_explain_unknown_counts_and_trigger_change() -> None:
    """The guide shows the from-"0" trigger and its numeric replacement (#287)."""
    root = Path(__file__).parents[1]
    guide = (root / "docs" / "entities.md").read_text()
    section = guide.split("## Counts for a Person outside Australia", 1)[1].split("\n## ", 1)[0]
    blocks = [yaml.safe_load(chunk.split("```", 1)[0]) for chunk in section.split("```yaml")[1:]]
    assert blocks[0]["trigger"][0] == {
        "platform": "state",
        "entity_id": "sensor.abc_emergency_alex_bushfires",
        "from": "0",
        "to": "1",
    }
    assert blocks[1]["trigger"][0] == {
        "platform": "numeric_state",
        "entity_id": "sensor.abc_emergency_alex_bushfires",
        "above": 0,
    }
    assert "int(0)" in section
    changelog = (root / "CHANGELOG.md").read_text().split("## [Unreleased]", 1)[1]
    # #477 now owns the first advisory item; the #287 item must still say this.
    items = changelog.split("### Safety advisory", 1)[1].split("\n### ", 1)[0].split("\n- ")
    advisory = next(item for item in items if "#287" in item)
    assert "above: 0" in advisory
