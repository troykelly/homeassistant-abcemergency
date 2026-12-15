"""A zero count or `none` must not be documented as an all-clear (issue #287).

The behaviour tests drive a loaded person entry and record readings that look
clear and complete although they cannot show that the person is safe. They are the reason for
the wording; if one of these gaps is closed, revise the guide with it.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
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

    from homeassistant.core import Event, HomeAssistant, State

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
HEADING = "### A zero count or `none` does not confirm safety"
CLEAR = ("0", "none", "off")


def _section(heading: str, end: str) -> str:
    return DOC.read_text(encoding="utf-8").split(heading, 1)[1].split(end, 1)[0]


def _readings(person: _Person) -> tuple[str, str, str]:
    return (
        person.entity("incidents_total").state,
        person.entity("warning_state").state,
        person.entity("emergency_warning", "binary_sensor").state,
    )


def _claims_complete_and_located(person: _Person) -> bool:
    attributes = person.entity("warning_state").attributes
    return attributes["location_available"] is True and attributes["feed_complete"] is True


def _covering_warning(point: tuple[float, float]) -> dict[str, Any]:
    warning = _warning(point)
    lat, lon = point
    ring = [(-0.05, -0.05), (0.05, -0.05), (0.05, 0.05), (-0.05, 0.05), (-0.05, -0.05)]
    warning["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[lon + x, lat + y] for x, y in ring]],
    }
    return warning


def test_guide_offers_no_all_clear() -> None:
    section = _section(HEADING, "\n### ")

    assert "```" not in section
    for statement in (
        "None of these confirms that the person is safe",
        "`location_available` and `feed_complete` do not rule out these cases",
        "Do not build an all-clear",
        "Act on a warning when one is shown",
        "follow your state or territory emergency service",
    ):
        assert statement in section


def test_warning_state_table_does_not_promise_safety() -> None:
    section = _section("#### warning_state", "### Alert-Level Count Sensors")

    assert "not an all-clear" in section
    assert "never shows a false" not in section
    assert "**Never** reported as `none`" not in section


@pytest.mark.parametrize("state", [STATE_UNKNOWN, STATE_UNAVAILABLE])
async def test_old_coordinates_can_read_clear(load: Any, state: str) -> None:
    """The person's old position is checked and reported as complete."""
    person = await load(SYDNEY)

    await person.move(SYDNEY, state)

    assert _readings(person) == CLEAR
    assert _claims_complete_and_located(person)


async def test_gps_lost_during_a_check_can_read_clear(load: Any) -> None:
    person = await load(ALBURY)
    mock = person.hass.data[DOMAIN][person.entry.entry_id]._client
    fetch = mock.async_get_emergencies_by_state.side_effect

    async def lose_gps(state: str) -> dict[str, Any]:
        person.place(None, STATE_UNAVAILABLE)
        return await fetch(state)

    mock.async_get_emergencies_by_state.side_effect = lose_gps
    await person.refresh()

    assert _readings(person) == CLEAR
    assert _claims_complete_and_located(person)


async def test_conflicting_records_can_read_clear(load: Any) -> None:
    """One ID, two places: the record kept does not cover the person (#282)."""
    person = await load(ALBURY)
    records = {"nsw": _covering_warning(SYDNEY), "vic": _covering_warning(ALBURY)}
    mock = person.hass.data[DOMAIN][person.entry.entry_id]._client

    async def fetch(state: str) -> dict[str, Any]:
        return {"emergencies": [records[state]], "features": []}

    mock.async_get_emergencies_by_state.side_effect = fetch
    await person.refresh()

    assert _readings(person)[1:] == CLEAR[1:]
    assert _claims_complete_and_located(person)


@pytest.mark.parametrize("gap", ["outside", "partial"])
async def test_missing_coverage_reads_a_zero_count(load: Any, gap: str) -> None:
    person = await load(ALBURY)

    if gap == "outside":
        await person.move(AUCKLAND)
    else:
        person.feed.failing = {"vic"}
        await person.refresh()

    assert person.entity("incidents_total").state == "0"


async def test_move_during_a_check_can_read_clear(load: Any) -> None:
    """The result describes the point the person has already left."""
    person = await load(ALBURY)
    person.feed.warnings = [_covering_warning(SYDNEY)]
    mock = person.hass.data[DOMAIN][person.entry.entry_id]._client
    fetch = mock.async_get_emergencies_by_state.side_effect

    async def move(state: str) -> dict[str, Any]:
        person.place(SYDNEY)
        return await fetch(state)

    mock.async_get_emergencies_by_state.side_effect = move
    await person.refresh()

    assert _readings(person)[1:] == CLEAR[1:]
    assert _claims_complete_and_located(person)


async def test_listener_can_read_an_older_clear_value(load: Any) -> None:
    """Sensors update one at a time, and a listener runs between them."""
    person = await load(SYDNEY)
    person.feed.warnings = [_covering_warning(SYDNEY)]
    total = person.entity("incidents_total").entity_id
    seen: list[tuple[str, str, str]] = []

    @callback
    def read(event: Event) -> None:
        if event.data["entity_id"] == total:
            seen.append(_readings(person))

    person.hass.bus.async_listen("state_changed", read)
    await person.refresh()

    assert seen == [("1", "none", "off")]


ROOT = Path(__file__).parents[1]
CAUTION = "> **Caution:** These readings do not confirm safety"
CLAIMS_CLEAR = re.compile(
    r"""all[ -]clear|['"]Clear['"](?!,)|\bNo active (alert|emergenc|warning|incident)"""
    r"""|\bNo emergencies\b|\bNo incidents\b|check-circle|state: ["']none["']|to: ["']off["']""",
    re.IGNORECASE,
)
DENIES = re.compile(r"(not an|never|imply) .{0,20}all[ -]clear|Never announce", re.IGNORECASE)


def _markdown() -> list[Path]:
    return [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]


def _uncautioned(path: Path) -> list[int]:
    """Line numbers of fenced blocks that read as clear without a caution above."""
    lines = path.read_text(encoding="utf-8").splitlines()
    missing: list[int] = []
    start: int | None = None
    for number, line in enumerate(lines):
        if not line.lstrip().startswith("```"):
            continue
        if start is None:
            start = number
            continue
        block = [text for text in lines[start + 1 : number] if not DENIES.search(text)]
        if any(CLAIMS_CLEAR.search(text) for text in block):
            above = next((text for text in reversed(lines[:start]) if text.strip()), "")
            if not above.lstrip().startswith(CAUTION):
                missing.append(start + 1)
        start = None
    return missing


def test_every_clear_looking_example_has_a_caution_beside_it() -> None:
    missing = {path.name: found for path in _markdown() if (found := _uncautioned(path))}

    assert missing == {}


@pytest.mark.parametrize(
    ("document", "anchor"),
    [
        ("docs/entities.md", "| Scenario | emergency_warning |"),
        ("docs/dashboard-walkthrough.md", "- State `none` → Tile name"),
    ],
)
def test_clear_looking_prose_has_a_caution_beside_it(document: str, anchor: str) -> None:
    lines = [line.strip() for line in (ROOT / document).read_text("utf-8").splitlines()]
    at = next(i for i, line in enumerate(lines) if line.startswith(anchor))

    assert any(line.startswith(CAUTION) for line in lines[max(at - 3, 0) : at])


@pytest.mark.parametrize(
    "example", ["examples/cards/alert_status_card.yaml", "examples/dashboard_emergency_map.yaml"]
)
def test_example_files_carry_the_caution(example: str) -> None:
    assert (ROOT / example).read_text("utf-8").startswith("# Caution: a clear reading")


def test_entity_guide_does_not_overstate_values() -> None:
    text = DOC.read_text(encoding="utf-8")

    assert "`off` = No alert\n" not in text
    assert "currently has a usable location" not in text
    assert "it can be an old position" in text


def test_changelog_limits_the_feed_claim_to_detected_gaps() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

    assert "Incomplete incident feeds never publish a false clear" not in text
    assert "Detected gaps in incident feeds" in text


async def test_family_status_example_can_show_dad_clear(load: Any) -> None:
    """The documented template says Clear for a position that may be old."""
    person = await load(SYDNEY)
    await person.move(SYDNEY, STATE_UNKNOWN)
    source = (ROOT / "docs" / "scripts.md").read_text(encoding="utf-8")
    line = next(text for text in source.splitlines() if "Dad: {{" in text).strip()
    line = line.replace(
        "binary_sensor.abc_emergency_dad_active_alert",
        person.entity("active_alert", "binary_sensor").entity_id,
    )

    assert Template(line, person.hass).async_render().endswith("Dad: Clear")
