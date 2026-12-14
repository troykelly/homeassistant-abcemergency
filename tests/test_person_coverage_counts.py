"""Person counts must not read zero where nothing was checked (issue #287).

Every test drives a loaded config entry with a synthetic person and feed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.dashboard_state import (
    dashboard_state_unknown_attributes,
    proven_count,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.models import CoordinatorData

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from homeassistant.core import HomeAssistant, State

PERSON = "person.synthetic"
SYDNEY = (-33.8688, 151.2093)
ALBURY = (-36.0737, 146.9135)  # Radius reaches both NSW and Victoria.
AUCKLAND = (-36.8485, 174.7633)

COUNT_KEYS = (
    "incidents_total",
    "incidents_nearby",
    "bushfires",
    "floods",
    "storms",
    "emergency_warnings",
    "watch_and_acts",
    "advices",
)
POSITIVE_KEYS = ("incidents_total", "incidents_nearby", "bushfires", "emergency_warnings")
ZERO_KEYS = tuple(key for key in COUNT_KEYS if key not in POSITIVE_KEYS)


def _warning(point: tuple[float, float]) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "id": "SYN-1",
        "headline": "Synthetic Bushfire",
        "to": "/emergency/warning/SYN-1",
        "alertLevelInfoPrepared": {"text": "Emergency", "level": "extreme", "style": "extreme"},
        "emergencyTimestampPrepared": {
            "date": now,
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": now,
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bush Fire", "size": None, "status": "Going", "source": "Synthetic"},
        "geometry": {"type": "Point", "coordinates": [point[1], point[0]]},
    }


class _Feed:
    """Synthetic state feeds; no request leaves the test."""

    def __init__(self) -> None:
        self.warnings: list[dict[str, Any]] = []
        self.failing: set[str] = set()
        self.requests = 0

    async def fetch(self, state: str) -> dict[str, Any]:
        self.requests += 1
        if state in self.failing:
            raise ABCEmergencyConnectionError("synthetic outage")
        emergencies = list(self.warnings) if state == "nsw" else []
        return {
            "emergencies": emergencies,
            "features": [],
            "mapBound": None,
            "stateName": state,
            "incidentsNumber": len(emergencies),
            "stateCount": len(emergencies),
        }


class _Person:
    """A loaded person entry with its synthetic person and feed."""

    def __init__(self, hass: HomeAssistant, feed: _Feed, entry: MockConfigEntry) -> None:
        self.hass = hass
        self.feed = feed
        self.entry = entry

    def place(self, point: tuple[float, float] | None, state: str = "not_home") -> None:
        attributes = {} if point is None else {"latitude": point[0], "longitude": point[1]}
        self.hass.states.async_set(PERSON, state, attributes)

    async def refresh(self) -> None:
        await self.hass.data[DOMAIN][self.entry.entry_id].async_refresh()
        await self.hass.async_block_till_done()

    async def move(self, point: tuple[float, float] | None, state: str = "not_home") -> None:
        self.place(point, state)
        await self.refresh()

    def entity(self, key: str, platform: str = "sensor") -> State:
        entity_id = er.async_get(self.hass).async_get_entity_id(
            platform, DOMAIN, f"{self.entry.entry_id}_{key}"
        )
        assert entity_id is not None
        state = self.hass.states.get(entity_id)
        assert state is not None
        return state

    def counts(self, keys: tuple[str, ...] = COUNT_KEYS) -> dict[str, str]:
        return {key: self.entity(key).state for key in keys}

    def assert_no_zero_count(self) -> None:
        for key in (*COUNT_KEYS, "warning_state"):
            attributes = self.entity(key).attributes
            for name in ("containing_count", "inside_count", "nearby_count"):
                assert attributes.get(name) != 0, (key, name)
            assert attributes.get("inside_polygon") is not False, key


@pytest.fixture
async def load(hass: HomeAssistant) -> AsyncIterator[Any]:
    """Load a person entry starting at a given point."""
    feed = _Feed()
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state.side_effect = feed.fetch

        async def _load(point: tuple[float, float] | None, state: str = "not_home") -> _Person:
            entry = MockConfigEntry(
                domain=DOMAIN,
                title="ABC Emergency (Synthetic)",
                data={
                    CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                    CONF_PERSON_ENTITY_ID: PERSON,
                    CONF_PERSON_NAME: "Synthetic",
                },
                unique_id="synthetic-person",
                version=3,
            )
            person = _Person(hass, feed, entry)
            person.place(point, state)
            entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
            return person

        yield _load


async def test_initially_outside_reads_unknown_then_inside_restores(load: Any) -> None:
    """No count reads 0 outside coverage, and a return reads normal values."""
    person = await load(AUCKLAND)

    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNKNOWN)
    person.assert_no_zero_count()
    assert person.feed.requests == 0

    await person.move(SYDNEY)

    assert person.counts() == dict.fromkeys(COUNT_KEYS, "0")
    assert person.entity("incidents_total").attributes["containing_count"] == 0
    assert person.entity("incidents_total").attributes["inside_polygon"] is False
    assert person.entity("warning_state").attributes["inside_count"] == 0


async def test_earlier_warning_is_not_cleared_by_leaving_coverage(load: Any) -> None:
    """A seen warning becomes unknown outside coverage, never zero."""
    person = await load(SYDNEY)
    person.feed.warnings = [_warning(SYDNEY)]
    await person.refresh()
    assert person.counts(POSITIVE_KEYS) == dict.fromkeys(POSITIVE_KEYS, "1")
    exits: list[object] = []
    person.hass.bus.async_listen("abc_emergency_exited_polygon", exits.append)

    await person.move(AUCKLAND)

    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNKNOWN)
    person.assert_no_zero_count()
    assert exits == []
    assert person.entity("active_alert", "binary_sensor").state == STATE_UNAVAILABLE

    await person.move(SYDNEY)

    assert person.counts(POSITIVE_KEYS) == dict.fromkeys(POSITIVE_KEYS, "1")
    assert person.counts(ZERO_KEYS) == dict.fromkeys(ZERO_KEYS, "0")
    assert person.entity("active_alert", "binary_sensor").state == "on"


async def test_gps_loss_keeps_entities_unavailable_until_recovery(load: Any) -> None:
    """Missing coordinates never produce a zero, before or after a warning."""
    person = await load(SYDNEY)

    await person.move(None, STATE_UNAVAILABLE)

    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)
    attributes = person.entity("warning_state").attributes
    assert attributes["inside_count"] is None
    assert attributes["nearby_count"] is None

    person.feed.warnings = [_warning(SYDNEY)]
    await person.move(SYDNEY)

    assert person.counts(POSITIVE_KEYS) == dict.fromkeys(POSITIVE_KEYS, "1")


async def _below_one(person: _Person) -> list[str]:
    """Run a real numeric_state and template automation on the total count."""
    hass = person.hass
    fired: list[str] = []
    hass.bus.async_listen("synthetic_clear", lambda event: fired.append(event.data["by"]))
    entity_id = person.entity("incidents_total").entity_id
    triggers = {
        "numeric": {"platform": "numeric_state", "entity_id": entity_id, "below": 1},
        "template": {
            "platform": "template",
            "value_template": (
                f"{{{{ is_number(states('{entity_id}')) and states('{entity_id}') | int < 1 }}}}"
            ),
        },
    }
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "alias": name,
                    "trigger": trigger,
                    "action": {"event": "synthetic_clear", "event_data": {"by": name}},
                }
                for name, trigger in triggers.items()
            ]
        },
    )
    await hass.async_block_till_done()
    return fired


@pytest.mark.parametrize("state", [STATE_UNAVAILABLE, STATE_UNKNOWN])
@pytest.mark.parametrize("stale", [SYDNEY, AUCKLAND])
async def test_unusable_person_with_stale_coordinates_is_lost_gps(
    load: Any, state: str, stale: tuple[float, float]
) -> None:
    """Old coordinates of an unusable person never clear a known warning."""
    person = await load(SYDNEY)
    person.feed.warnings = [_warning(SYDNEY)]
    await person.refresh()
    fired = await _below_one(person)
    person.feed.warnings = []
    requests = person.feed.requests

    await person.move(stale, state)

    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)
    assert person.entity("emergency_warning", "binary_sensor").state == STATE_UNAVAILABLE
    assert person.entity("warning_state").state == STATE_UNKNOWN
    person.assert_no_zero_count()
    assert person.feed.requests == requests
    assert fired == []

    person.feed.warnings = [_warning(SYDNEY)]
    await person.move(SYDNEY)

    assert person.counts(POSITIVE_KEYS) == dict.fromkeys(POSITIVE_KEYS, "1")
    assert person.entity("emergency_warning", "binary_sensor").state == "on"
    assert fired == []

    # Only a complete, located, empty check is a real clear.
    person.feed.warnings = []
    await person.refresh()

    assert person.counts() == dict.fromkeys(COUNT_KEYS, "0")
    assert sorted(fired) == ["numeric", "template"]


@pytest.mark.parametrize("state", [STATE_UNAVAILABLE, STATE_UNKNOWN])
async def test_first_setup_with_unusable_person_reads_no_zero(load: Any, state: str) -> None:
    """A first check cannot use old coordinates either."""
    person = await load(SYDNEY, state)

    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)
    person.assert_no_zero_count()
    assert person.feed.requests == 0

    await person.move(SYDNEY)

    assert person.counts() == dict.fromkeys(COUNT_KEYS, "0")


@pytest.mark.parametrize("gap", ["outside", "partial", "outage"])
async def test_gap_after_a_warning_never_fires_a_clear(load: Any, gap: str) -> None:
    """Leaving coverage or losing feeds does not satisfy a below-one trigger."""
    person = await load(ALBURY)
    person.feed.warnings = [_warning(ALBURY)]
    await person.refresh()
    fired = await _below_one(person)
    person.feed.warnings = []

    if gap == "outside":
        await person.move(AUCKLAND)
    else:
        person.feed.failing = {"nsw"} if gap == "partial" else {"nsw", "vic"}
        await person.refresh()

    assert person.counts(("incidents_total",))["incidents_total"] != "0"
    assert fired == []

    person.feed.failing = set()
    person.feed.warnings = [_warning(ALBURY)]
    await person.move(ALBURY)

    assert person.counts(POSITIVE_KEYS) == dict.fromkeys(POSITIVE_KEYS, "1")
    assert fired == []


async def test_failed_poll_shows_no_zero_and_recovers(load: Any) -> None:
    """A total outage hides counts; recovery writes them again."""
    person = await load(SYDNEY)
    person.feed.failing = {"nsw"}

    await person.refresh()

    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)
    attributes = person.entity("warning_state").attributes
    assert attributes["inside_count"] is None
    assert attributes["nearby_count"] is None

    person.feed.failing = set()
    await person.refresh()

    assert person.counts() == dict.fromkeys(COUNT_KEYS, "0")


async def test_incomplete_feed_has_no_unproven_zero(load: Any) -> None:
    """With one border feed lost, an empty result is unknown."""
    person = await load(ALBURY)
    person.feed.failing = {"vic"}

    await person.refresh()

    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNKNOWN)
    person.assert_no_zero_count()

    person.feed.failing = set()
    await person.refresh()

    assert person.counts() == dict.fromkeys(COUNT_KEYS, "0")


async def test_incomplete_feed_retains_known_warning_and_counts(load: Any) -> None:
    """Known positives stay while the other counts become unknown."""
    person = await load(ALBURY)
    person.feed.warnings = [_warning(ALBURY)]
    await person.refresh()
    assert person.counts(POSITIVE_KEYS) == dict.fromkeys(POSITIVE_KEYS, "1")

    # The warning's own feed is the one that is lost.
    person.feed.warnings = []
    person.feed.failing = {"nsw"}
    await person.refresh()

    assert person.counts(POSITIVE_KEYS) == dict.fromkeys(POSITIVE_KEYS, "1")
    assert person.counts(ZERO_KEYS) == dict.fromkeys(ZERO_KEYS, STATE_UNKNOWN)
    person.assert_no_zero_count()
    assert person.entity("emergency_warning", "binary_sensor").state == "on"
    assert person.entity("nearest_incident").state == "0.0"

    person.feed.failing = set()
    await person.refresh()

    assert person.counts() == dict.fromkeys(COUNT_KEYS, "0")


@pytest.mark.parametrize("instance_type", [INSTANCE_TYPE_ZONE, INSTANCE_TYPE_STATE])
def test_zone_and_state_counts_are_unchanged(instance_type: str) -> None:
    """Only person entries turn an unproven zero into unknown."""
    data = CoordinatorData(instance_type=instance_type, feed_incomplete=True)

    assert proven_count(data, 0) == 0
    assert dashboard_state_unknown_attributes(instance_type)["inside_count"] == 0
