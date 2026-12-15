"""The documented guard for a person's zero count, on a loaded entry (issue #287).

Every test drives a synthetic person and feed. Entity states are those of the
integration as it is; only the documented condition is under test.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
import yaml
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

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

        async def _load(point: tuple[float, float] | None) -> _Person:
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
            person.place(point)
            entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
            return person

        yield _load


DOC = Path(__file__).parents[1] / "docs" / "entities.md"
HEADING = "### A person's zero count is not always a clear result"


def _documented_condition() -> dict[str, Any]:
    section = DOC.read_text(encoding="utf-8").split(HEADING, 1)[1]
    block = section.split("```yaml\n", 1)[1].split("```", 1)[0]
    return yaml.safe_load(block)["condition"]


async def _passes(person: _Person) -> bool:
    """Whether an automation with the documented condition runs its action now."""
    conditions = _documented_condition()
    real = {
        "sensor.abc_emergency_dad_warning_state": person.entity("warning_state").entity_id,
        "sensor.abc_emergency_dad_incidents_total": person.entity("incidents_total").entity_id,
    }
    for part in conditions:
        part["entity_id"] = real[part["entity_id"]]
    ran: list[object] = []
    person.hass.bus.async_listen("synthetic_ran", callback(lambda event: ran.append(event)))
    assert await async_setup_component(
        person.hass,
        "automation",
        {
            "automation": {
                "trigger": {"platform": "event", "event_type": "synthetic_check"},
                "condition": conditions,
                "action": {"event": "synthetic_ran"},
            }
        },
    )
    await person.hass.async_block_till_done()
    person.hass.bus.async_fire("synthetic_check")
    await person.hass.async_block_till_done()
    return bool(ran)


async def test_guard_passes_for_a_proven_zero(load: Any) -> None:
    person = await load(SYDNEY)

    assert person.entity("incidents_total").state == "0"
    assert await _passes(person)


@pytest.mark.parametrize("gap", ["outside", "partial"])
async def test_guard_rejects_an_unproven_zero(load: Any, gap: str) -> None:
    person = await load(SYDNEY if gap == "outside" else ALBURY)
    if gap == "outside":
        await person.move(AUCKLAND)
    else:
        person.feed.failing = {"vic"}
        await person.refresh()

    assert person.entity("incidents_total").state == "0"
    assert not await _passes(person)


async def test_guard_rejects_a_warning(load: Any) -> None:
    person = await load(SYDNEY)
    person.feed.warnings = [_warning(SYDNEY)]
    await person.refresh()

    assert not await _passes(person)
