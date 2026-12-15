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
import yaml
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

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

    from homeassistant.core import Event, HomeAssistant, ServiceCall, State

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
CAUTION = "> **Caution:** Do not rely on this example to show that you are safe."
WITHDRAWN = "> **Withdrawn: do not install or copy this.**"
NOTICES = (CAUTION, WITHDRAWN)
READS = re.compile(r"abc_?emergency|warning_state|incidents|!input", re.IGNORECASE)
# The shapes by which an example can treat missing information as "nothing":
# a fallback branch, a default, a test for off/none/0, or a numeric fallback.
ABSENCE = re.compile(
    r"{%-? *else\b|\belse +['\"]|^ *default:|['\"](off|none|0)['\"]"
    r"|(state|to|from): *(off|none|0) *$|== *0\b|below: *1\b|int\(0|float\(999"
    r"|\| *(length|count)\b|all[ -]clear|\bNo (active|emergenc|incident|warning|alert|nearby)",
    re.IGNORECASE | re.MULTILINE,
)


def _markdown() -> list[Path]:
    return [ROOT / "README.md", ROOT / "examples/README.md", *sorted((ROOT / "docs").glob("*.md"))]


def _blocks(lines: list[str]) -> list[tuple[int, str]]:
    """Return (opening fence index, body) for every fenced block."""
    found: list[tuple[int, str]] = []
    start: int | None = None
    for number, line in enumerate(lines):
        if not line.lstrip().startswith("```"):
            continue
        if start is None:
            start = number
        else:
            found.append((start, "\n".join(lines[start + 1 : number])))
            start = None
    return found


def _above(lines: list[str], at: int) -> str:
    return next((text for text in reversed(lines[:at]) if text.strip()), "").strip()


def test_every_example_with_an_absence_path_has_a_notice() -> None:
    missing: list[str] = []
    for path in _markdown():
        lines = path.read_text(encoding="utf-8").splitlines()
        for start, body in _blocks(lines):
            shaped = READS.search(body) and ABSENCE.search(body)
            if shaped and not _above(lines, start).startswith(NOTICES):
                missing.append(f"{path.relative_to(ROOT)}:{start + 1}")

    assert missing == []


@pytest.mark.parametrize(
    ("document", "heading"),
    [
        ("docs/automations.md", "## All-Clear Notification"),
        ("docs/automations.md", "## Smart Light Alerts"),
        ("docs/automations.md", "## Basic Alert Notification"),
        ("docs/containment-safety.md", "### Exited Emergency Zone"),
        ("docs/dashboard-walkthrough.md", "## Part A"),
        ("docs/dashboard-walkthrough.md", "## Part B"),
        ("docs/scripts.md", "## Emergency Briefing Script"),
        ("docs/scripts.md", "## Family Location Check"),
        ("docs/scripts.md", "## Emergency Mode Activation"),
        ("docs/scripts.md", "## Emergency Info Summary"),
        ("docs/advanced.md", "### Nearest Incident Summary Sensor"),
        ("docs/advanced.md", "### Family Safety Status Sensor"),
        ("docs/advanced.md", "### Emergency Status Card"),
        ("docs/advanced.md", "### Filter by Alert Level"),
        ("docs/advanced.md", "## Template Sensors"),
        ("docs/scripts.md", "## Script Dashboard Card"),
        ("docs/troubleshooting.md", "### Template Errors in Notifications"),
        ("examples/README.md", "## Usage"),
    ],
)
def test_clear_reporting_examples_are_withdrawn(document: str, heading: str) -> None:
    text = (ROOT / document).read_text(encoding="utf-8")
    start = text.index("\n" + heading)
    end = re.search(r"\n## |\n---\n", text[start + 4 :])
    section = text[start : start + 4 + end.start()] if end else text[start:]
    before_first_block = section.split("```", 1)[0]

    assert WITHDRAWN in before_first_block


def test_prose_tables_have_a_notice() -> None:
    for document, anchor in (
        ("docs/entities.md", "| Scenario | emergency_warning |"),
        ("docs/entities.md", "| Machine state | Displayed English label |"),
    ):
        lines = (ROOT / document).read_text(encoding="utf-8").splitlines()
        at = next(i for i, line in enumerate(lines) if line.strip().startswith(anchor))

        assert any(line.strip().startswith(CAUTION) for line in lines[max(at - 3, 0) : at])


@pytest.mark.parametrize(
    "example", ["examples/cards/alert_status_card.yaml", "examples/dashboard_emergency_map.yaml"]
)
def test_example_files_carry_the_caution(example: str) -> None:
    assert (ROOT / example).read_text("utf-8").startswith("# Withdrawn: do not install")


def test_entity_guide_does_not_overstate_values() -> None:
    text = DOC.read_text(encoding="utf-8")

    assert "`off` = No alert\n" not in text
    assert "currently has a usable location" not in text
    assert "it can be an old position" in text


def test_none_is_not_described_as_complete() -> None:
    assert "complete empty snapshot" not in DOC.read_text(encoding="utf-8")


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


def _example(document: str, heading: str, marker: str) -> str:
    """The first fenced block after a heading that contains the marker."""
    text = (ROOT / document).read_text(encoding="utf-8").split(heading, 1)[1]
    return next(body for _, body in _blocks(text.splitlines()) if marker in body)


async def test_filter_example_says_no_emergency_without_data(load: Any) -> None:
    person = await load(SYDNEY)
    await person.move(AUCKLAND)
    card = yaml.safe_load(
        _example("docs/advanced.md", "### Filter by Alert Level", "No Emergency Warning")
    )
    content = card["content"].replace(
        "sensor.abc_emergency_home_emergency_warnings",
        person.entity("emergency_warnings").entity_id,
    )

    rendered = Template(content, person.hass).async_render()

    assert "No Emergency Warning level incidents." in rendered


async def test_all_clear_automation_fires_while_the_person_is_in_a_warning(load: Any) -> None:
    """The documented trigger, when the person moves into a warning during a check."""
    person = await load(ALBURY)
    person.feed.warnings = [_covering_warning(ALBURY)]
    await person.refresh()
    active = person.entity("active_alert", "binary_sensor").entity_id
    assert person.hass.states.get(active).state == "on"
    block = _example("docs/automations.md", "## All-Clear Notification", "All Clear")
    triggers = yaml.safe_load(block)["automation"][0]["trigger"]
    triggers[0]["entity_id"] = active
    ran: list[object] = []
    person.hass.bus.async_listen("synthetic_clear", callback(lambda event: ran.append(event)))
    assert await async_setup_component(
        person.hass,
        "automation",
        {"automation": {"trigger": triggers, "action": {"event": "synthetic_clear"}}},
    )
    person.feed.warnings = [_covering_warning(SYDNEY)]
    mock = person.hass.data[DOMAIN][person.entry.entry_id]._client
    fetch = mock.async_get_emergencies_by_state.side_effect

    async def move(state: str) -> dict[str, Any]:
        person.place(SYDNEY)
        return await fetch(state)

    mock.async_get_emergencies_by_state.side_effect = move
    await person.refresh()
    await person.hass.async_block_till_done()

    assert len(ran) == 1


def _nearest_card(person: _Person) -> str:
    """The dashboard's Nearest Incident card, bound to the loaded entity."""
    dashboard = yaml.safe_load(
        (ROOT / "examples/dashboard_emergency_map.yaml").read_text(encoding="utf-8")
    )
    pending = [card for view in dashboard["views"] for card in view["cards"]]
    while pending:
        card = pending.pop()
        pending.extend(card.get("cards", []))
        if card.get("title") == "Nearest Incident":
            content: str = card["content"]
            placeholder = "sensor.abc_emergency_your_zone_nearest_incident"
            assert placeholder in content
            return content.replace(placeholder, person.entity("nearest_incident").entity_id)
    raise AssertionError("no Nearest Incident card")


async def test_dashboard_card_says_nothing_nearby_beside_an_emergency(load: Any) -> None:
    """At 0 km the documented card reports nothing although a warning covers the point."""
    person = await load(SYDNEY)
    warning = _covering_warning(SYDNEY)
    point = {"type": "Point", "coordinates": [SYDNEY[1], SYDNEY[0]]}
    warning["geometry"] = {"type": "GeometryCollection", "geometries": [point, warning["geometry"]]}
    person.feed.warnings = [warning]
    await person.refresh()
    assert float(person.entity("nearest_incident").state) == 0
    assert person.entity("emergency_warning", "binary_sensor").state == "on"

    rendered = Template(_nearest_card(person), person.hass).async_render()

    assert "No nearby incidents detected" in rendered


async def test_dashboard_card_says_nothing_nearby_without_coverage(load: Any) -> None:
    person = await load(SYDNEY)
    person.feed.warnings = [_covering_warning(SYDNEY)]
    await person.refresh()
    await person.move(AUCKLAND)

    rendered = Template(_nearest_card(person), person.hass).async_render()

    assert "No nearby incidents detected" in rendered


def test_no_page_still_recommends_a_withdrawn_example() -> None:
    walkthrough = (ROOT / "docs/dashboard-walkthrough.md").read_text(encoding="utf-8")

    assert "remain valid and unmodified" not in walkthrough
    assert "smart light alerts" not in (ROOT / "README.md").read_text(encoding="utf-8")
    for page in ("docs/entities.md", "docs/dashboard-maps.md"):
        lines = (ROOT / page).read_text(encoding="utf-8").split("\n")
        at = next(i for i, line in enumerate(lines) if "(dashboard-walkthrough.md)" in line)

        assert "withdrawn" in " ".join(lines[max(at - 2, 0) : at + 4])


ISSUES = "https://github.com/troykelly/homeassistant-abcemergency/issues/"
UNSAFE_BLUEPRINTS = ("light_alert", "basic_alert", "tts_announcement")


def _page(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _prose(name: str) -> str:
    """A page without its fenced blocks: what it tells the reader to do."""
    return re.sub(r"^ *```.*?^ *```", "", _page(name), flags=re.MULTILINE | re.DOTALL)


@pytest.mark.parametrize("blueprint", UNSAFE_BLUEPRINTS)
def test_no_page_offers_an_unsafe_blueprint_import(blueprint: str) -> None:
    offered = [
        path.name
        for path in _markdown()
        for line in path.read_text(encoding="utf-8").splitlines()
        if "blueprint_import" in line and f"abc_emergency_{blueprint}" in line
    ]

    assert offered == []


def test_examples_readme_gives_no_install_steps_for_withdrawn_files() -> None:
    prose = _prose("examples/README.md")

    for instruction in (
        "any card file",
        "Add to your",
        "Restart Home Assistant",
        "You must update",
    ):
        assert instruction not in prose
    assert "1. Copy `dashboard_emergency_map.yaml`" not in prose
    for name in ("dashboard_emergency_map", "alert_status_card", "incident_summary_card"):
        path = next(ROOT.glob(f"examples/**/{name}.yaml"))
        assert path.read_text(encoding="utf-8").startswith("# Withdrawn: do not install")


def test_walkthrough_gives_no_build_steps() -> None:
    prose = _prose("docs/dashboard-walkthrough.md")

    for instruction in ("Add card", "Copy this into", "Tile name", "\nBuild a "):
        assert instruction not in prose


def test_scripts_guide_gives_no_setup_for_withdrawn_scripts() -> None:
    prose = _prose("docs/scripts.md")

    for instruction in ("Then say", "Create a routine", "Create a dashboard card", "**Usage:**"):
        assert instruction not in prose


def test_warning_triggered_examples_that_name_the_nearest_incident_say_so() -> None:
    """The nearest incident need not be the one whose warning fired."""
    level = re.compile(
        r"binary_sensor\.abc_emergency_\w*(emergency_warning|watch_and_act|advice|active_alert)"
    )
    missing: list[str] = []
    for path in _markdown():
        lines = path.read_text(encoding="utf-8").splitlines()
        for start, body in _blocks(lines):
            if level.search(body) and NEAREST_TEXT.search(body):
                above = _above(lines, start)
                if not (above.startswith(WITHDRAWN) or "nearest incident" in above):
                    missing.append(f"{path.relative_to(ROOT)}:{start + 1}")

    assert missing == []


def test_left_the_area_messages_say_they_can_be_wrong() -> None:
    missing: list[str] = []
    for path in _markdown():
        lines = path.read_text(encoding="utf-8").splitlines()
        for start, body in _blocks(lines):
            above = _above(lines, start)
            if "You have left" in body and not (
                above.startswith(WITHDRAWN) or "can be wrong" in above
            ):
                missing.append(f"{path.relative_to(ROOT)}:{start + 1}")

    assert missing == []
    relief = _page("docs/containment-safety.md").split("### Exited Emergency Zone", 1)[1]
    assert WITHDRAWN in relief.split("```", 1)[0]


def test_every_notice_links_the_known_gaps_and_keeps_emergency_guidance() -> None:
    for path in _markdown():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(NOTICES):
                assert f"{ISSUES}282" in line, path.name
                assert f"{ISSUES}293" in line, path.name
                assert "call 000" in line, path.name


# Text that names whichever incident is nearest. `notification_incident` is the
# incident the integration selected for the warning, so it is not matched.
NEAREST_TEXT = re.compile(
    r"states\(\s*'sensor\.abc_emergency_\w*nearest_incident'"
    r"|state_attr\(\s*'sensor\.abc_emergency_\w*nearest_incident',\s*'(?!notification_incident)"
)
SENDS = re.compile(r"notify\.|tts\.|message:|title:|value1|binary_sensor\.abc_emergency_")
IMPERATIVE = re.compile(
    r"^(Add|Create|Use|Activate|Monitor|Copy|Adjust|Announce|Handle|Notify|Get|Check|Send|In Home"
    r"|First|Then|Trigger|Alert|Increase|Different)\b"
)


def _unsafe(body: str) -> bool:
    """Whether an example can name another incident, or announce an exit or all-clear."""
    nearest = NEAREST_TEXT.search(body) and SENDS.search(body) and "numeric_state" not in body
    return bool(nearest) or "You have left" in body or "for all-clear." in body


def test_unsafe_messages_are_withdrawn_without_setup_directions() -> None:
    missing: list[str] = []
    directions: list[str] = []
    for path in _markdown():
        lines = path.read_text(encoding="utf-8").splitlines()
        for start, body in _blocks(lines):
            if not _unsafe(body):
                continue
            where = f"{path.relative_to(ROOT)}:{start + 1}"
            above = [text.strip() for text in lines[:start] if text.strip()]
            if not above[-1].startswith(WITHDRAWN):
                missing.append(where)
            elif IMPERATIVE.match(above[-2]):
                directions.append(f"{where} {above[-2]}")

    assert missing == []
    assert directions == []


@pytest.mark.parametrize("document", ["docs/automations.md", "docs/containment-safety.md"])
def test_exit_blueprint_is_not_offered_for_import(document: str) -> None:
    row = next(line for line in _page(document).splitlines() if "**Exited Zone Alert**" in line)

    assert "blueprint_import" not in row
    assert "Withdrawn" in row


@pytest.mark.parametrize("document", ["README.md", "docs/dashboard-maps.md", "docs/entities.md"])
def test_companion_card_gap_is_stated(document: str) -> None:
    assert "An empty companion card is not an all-clear" in _page(document)


def test_counts_are_described_as_reported() -> None:
    for document in ("README.md", "docs/entities.md", "docs/getting-started.md"):
        text = _page(document)
        for claim in ("Total active incidents", "count of all active", "Active bushfire"):
            assert claim not in text, f"{document}: {claim}"


def test_withdrawn_walkthrough_is_not_offered_as_production_ready() -> None:
    assert "production use" not in _page("docs/dashboard-walkthrough.md")


async def test_relief_alert_says_left_when_the_warning_is_withdrawn(load: Any) -> None:
    person = await load(SYDNEY)
    person.feed.warnings = [_covering_warning(SYDNEY)]
    await person.refresh()
    exits: list[Event] = []
    person.hass.bus.async_listen(
        "abc_emergency_exited_polygon", callback(lambda event: exits.append(event))
    )

    person.feed.warnings = []
    await person.refresh()
    await person.hass.async_block_till_done()

    block = _example("docs/containment-safety.md", "### Exited Emergency Zone", "You have left")
    message = yaml.safe_load(block)["automation"][0]["action"][0]["data"]["message"]
    trigger = {"event": {"data": exits[0].data}}
    rendered = Template(message, person.hass).async_render({"trigger": trigger})
    assert "You have left: Synthetic Bushfire" in rendered


# What a message claims, whatever trigger fires it.
NEAREST_SENDS = re.compile(r"notify|tts|message|payload")
URGENT = re.compile(
    r"IMMEDIATE|immediately|evacuat|(?-i:DANGER)|warning zone|Watch and Act Zone"
    r"|New \w+ Warning|Take action",
    re.IGNORECASE,
)
OFFICIAL = re.compile(
    r"emergency_warning|watch_and_act|official_warning_tier|notification_incident"
    r"|trigger\.event\.data\.(new_)?alert_(level|text)|highest_alert_level"
)
BUTTONS = re.compile(r"CALL_000|MARK_SAFE|ACTIVATE_EMERGENCY|category: emergency_alert")
NOT_OFFICIAL = "not from an official warning"


def _claims(body: str) -> list[str]:
    """Why an example must not be offered as it stands."""
    found = []
    selected = "notification_incident" in body and not NEAREST_TEXT.search(body)
    if "nearest_incident" in body and NEAREST_SENDS.search(body) and not selected:
        found.append("nearest")
    if BUTTONS.search(body):
        found.append("buttons")
    if re.search(r"""title: ['"]Emergency Warning['"]""", body) and not re.search(
        r"emergency_warning|== 'Emergency Warning'", body
    ):
        found.append("fixed tier")
    if re.search(r"""title: ['"](WATCH AND ACT|EMERGENCY WARNING)['"]""", body) and not re.search(
        r"platform:|trigger", body
    ):
        found.append("fixed tier")
    # incidents[0] is in source order, so it need not be the most serious.
    if "incidents[0]" in body and re.search(r"inside_polygon|inside_emergency_zone", body):
        found.append("first incident")
    if re.search(r"New \w+ Warning", body):
        found.append("calls an incident a warning")
    if re.search(r"INSIDE \w+ WARNING ZONE|inside a \w+ warning zone", body, re.IGNORECASE):
        found.append("calls an area a warning")
    return found


def test_examples_with_unsupported_claims_are_withdrawn() -> None:
    offered = []
    for path in _markdown():
        lines = path.read_text(encoding="utf-8").splitlines()
        for start, body in _blocks(lines):
            if (why := _claims(body)) and not _above(lines, start).startswith(WITHDRAWN):
                offered.append(f"{path.relative_to(ROOT)}:{start + 1} {why}")

    assert offered == []


def test_urgent_wording_without_an_official_tier_is_marked() -> None:
    unmarked = []
    for path in _markdown():
        lines = path.read_text(encoding="utf-8").splitlines()
        for start, body in _blocks(lines):
            above = _above(lines, start)
            if (
                READS.search(body)
                and URGENT.search(body)
                and NEAREST_SENDS.search(body)
                and not OFFICIAL.search(body)
                and not (above.startswith(WITHDRAWN) or NOT_OFFICIAL in above)
            ):
                unmarked.append(f"{path.relative_to(ROOT)}:{start + 1}")

    assert unmarked == []


def _minor_beside_emergency(point: tuple[float, float]) -> list[dict[str, Any]]:
    """An Emergency Warning covering the point and a nearer-centred minor fire."""
    lat, lon = point
    warning = _covering_warning(point)
    ring = [(-0.05, -0.01), (0.05, -0.01), (0.05, 0.2), (-0.05, 0.2), (-0.05, -0.01)]
    warning["geometry"]["coordinates"] = [[[lon + x, lat + y] for x, y in ring]]
    minor = _warning((lat + 0.002, lon))
    minor.update(
        id="SYN-2",
        headline="Synthetic Minor Fire",
        alertLevelInfoPrepared={"text": "", "level": "minor", "style": "minor"},
    )
    return [warning, minor]


def _bind(value: Any, names: dict[str, str]) -> Any:
    text = yaml.safe_dump(value)
    for placeholder, real in names.items():
        text = text.replace(placeholder, real)
    return yaml.safe_load(text)


async def _automate(person: _Person, automations: list[dict[str, Any]]) -> list[ServiceCall]:
    calls = async_mock_service(person.hass, "notify", "mobile_app_your_phone")
    assert await async_setup_component(person.hass, "automation", {"automation": automations})
    await person.hass.async_block_till_done()
    return calls


async def test_withdrawn_tiered_example_names_the_selected_warning(load: Any) -> None:
    person = await load(SYDNEY)
    block = _example("docs/automations.md", "## Tiered Notifications", "notification_incident")
    names = {
        f"{domain}.abc_emergency_home_{key}": person.entity(key, domain).entity_id
        for domain, key in (
            ("sensor", "nearest_incident"),
            ("binary_sensor", "emergency_warning"),
            ("binary_sensor", "watch_and_act"),
            ("binary_sensor", "advice"),
        )
    }
    calls = await _automate(person, _bind(yaml.safe_load(block)["automation"], names))

    person.feed.warnings = _minor_beside_emergency(SYDNEY)
    await person.refresh()
    await person.hass.async_block_till_done()

    assert [call.data["title"] for call in calls] == ["EMERGENCY WARNING"]
    assert "Synthetic Bushfire" in calls[0].data["message"]
    assert "Minor" not in calls[0].data["message"]


async def test_distance_example_orders_evacuation_for_an_untiered_minor_fire(load: Any) -> None:
    person = await load(SYDNEY)
    block = _example("docs/automations.md", "## Distance-Based Escalation", "IMMEDIATE DANGER")
    names = {
        "sensor.abc_emergency_home_nearest_incident": person.entity("nearest_incident").entity_id
    }
    calls = await _automate(person, _bind(yaml.safe_load(block)["automation"], names))
    minor = _minor_beside_emergency((SYDNEY[0] + 0.034, SYDNEY[1]))[1]

    person.feed.warnings = [minor]
    await person.refresh()
    await person.hass.async_block_till_done()

    assert "IMMEDIATE DANGER" in [call.data["title"] for call in calls]


def test_notices_do_not_misdescribe_the_selected_warning() -> None:
    for path in _markdown():
        lines = path.read_text(encoding="utf-8").splitlines()
        for start, body in _blocks(lines):
            if "notification_incident" in body and not NEAREST_TEXT.search(body):
                assert "those of the nearest incident" not in _above(lines, start), path.name


async def test_family_message_can_name_a_minor_fire_inside_an_emergency(load: Any) -> None:
    person = await load(SYDNEY)
    minor = _covering_warning(SYDNEY)
    minor.update(
        id="SYN-0",
        headline="Synthetic Minor Fire",
        alertLevelInfoPrepared={"text": "", "level": "minor", "style": "minor"},
    )
    person.feed.warnings = [minor, _covering_warning(SYDNEY)]
    await person.refresh()
    entity = person.entity("inside_polygon", "binary_sensor")
    assert entity.attributes["highest_alert_level"] == "extreme"
    block = _example("docs/automations.md", "### Family Member Inside Emergency Zone", "Dad is")
    message = yaml.safe_load(block)["automation"][0]["action"][0]["data"]["message"]
    message = message.replace("binary_sensor.abc_emergency_dad_inside_polygon", entity.entity_id)

    rendered = Template(message, person.hass).async_render()

    assert "Synthetic Minor Fire" in rendered
    assert "Synthetic Bushfire" not in rendered


def test_no_withdrawn_example_opens_with_a_direction() -> None:
    directed = []
    for path in _markdown():
        lines = path.read_text(encoding="utf-8").splitlines()
        for start, _ in _blocks(lines):
            above = [text.strip() for text in lines[:start] if text.strip()]
            if above and above[-1].startswith(WITHDRAWN) and IMPERATIVE.match(above[-2]):
                directed.append(f"{path.relative_to(ROOT)}:{start + 1} {above[-2]}")

    assert directed == []


# Nothing that acts is offered: no import, no copyable alert, no delivery promise.
ACTS = re.compile(
    r"^\s*-?\s*(?:service|action|actions|sequence|trigger):|type: notify|call_service\("
    r"|server-state-changed|notify\.|blueprint:",
    re.MULTILINE,
)
PROMISES = re.compile(
    r"Instant mobile|one click|One-click|bypass(?:es)? (?:Do Not Disturb|All|all)"
    r"|Bypasses all|ready-to-use|real-time alerting|Critical for life-safety"
    r"|safety automations|\*\*Critical:\*\* Alerts",
)
OFFICIAL_ROUTE = "follow your state or territory emergency service and its official warnings"


def test_no_page_offers_any_blueprint_import() -> None:
    offered = [
        path.name
        for path in _markdown()
        if re.search(r"blueprint_import|redirect/blueprints", path.read_text(encoding="utf-8"))
    ]

    assert offered == []


def test_every_example_that_acts_is_withdrawn() -> None:
    """The one exception reports only that the data is unavailable."""
    offered = []
    for path in _markdown():
        lines = path.read_text(encoding="utf-8").splitlines()
        for start, body in _blocks(lines):
            if (
                ACTS.search(body)
                and re.search(r"abc_?emergency|emergency|warning", body, re.IGNORECASE)
                and not re.search(r"to: [\"']?unavailable", body)
                and not _above(lines, start).startswith(WITHDRAWN)
            ):
                offered.append(f"{path.relative_to(ROOT)}:{start + 1}")

    assert offered == []


def test_readme_holds_no_automation_to_copy() -> None:
    lines = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()

    assert [start for start, body in _blocks(lines) if ACTS.search(body)] == []


def test_no_page_promises_delivery_or_advertises_alerting() -> None:
    promised = [
        f"{path.relative_to(ROOT)}:{number}"
        for path in _markdown()
        if path.name != "CHANGELOG.md"
        for number, line in enumerate(_prose(str(path.relative_to(ROOT))).splitlines(), 1)
        if PROMISES.search(line)
    ]

    assert promised == []


@pytest.mark.parametrize(
    "document", ["README.md", "docs/automations.md", "docs/containment-safety.md"]
)
def test_the_only_route_offered_is_official_warnings_and_000(document: str) -> None:
    text = " ".join(_page(document).split())

    assert OFFICIAL_ROUTE in text
    assert "call 000" in text


def _slug(heading: str) -> str:
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading.strip().lower())
    return re.sub(r"[^\w\- ]", "", text.replace("`", "")).replace(" ", "-")


def _anchors(path: Path) -> dict[str, str]:
    """Each heading anchor on a page, with the text of its section."""
    lines = path.read_text(encoding="utf-8").splitlines()
    fenced = {
        n for start, body in _blocks(lines) for n in range(start, start + body.count("\n") + 2)
    }
    heads = [
        (n, len(line) - len(line.lstrip("#")), line.lstrip("#"))
        for n, line in enumerate(lines)
        if n not in fenced and re.match(r"#{1,6} ", line)
    ]
    found: dict[str, str] = {}
    seen: dict[str, int] = {}
    for index, (n, level, title) in enumerate(heads):
        end = next((m for m, other, _ in heads[index + 1 :] if other <= level), len(lines))
        slug = _slug(title)
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        found[f"{slug}-{count}" if count else slug] = "\n".join(lines[n:end])
    return found


def test_every_relative_link_resolves_and_withdrawn_targets_are_labelled() -> None:
    broken = []
    for path in _markdown():
        if path.name in ("CHANGELOG.md", "CLAUDE.md"):
            continue
        for line in _prose(str(path.relative_to(ROOT))).splitlines():
            for target in re.findall(r"\]\((?!https?:|mailto:)([^)\s]+)\)", line):
                name, _, anchor = target.partition("#")
                page = (path.parent / name).resolve() if name else path
                if not page.exists():
                    broken.append(f"{path.name}: {target}")
                elif anchor and page.suffix == ".md":
                    section = _anchors(page).get(anchor)
                    if section is None:
                        broken.append(f"{path.name}: {target}")
                    elif WITHDRAWN in section and "withdrawn" not in line.lower():
                        broken.append(f"{path.name}: unlabelled {target}")

    assert broken == []


async def test_emergency_blueprint_repeats_feed_instructions_and_builds_a_link(load: Any) -> None:
    person = await load(SYDNEY)
    person.feed.warnings = [_covering_warning(SYDNEY) | {"to": ""}]
    await person.refresh()
    sensor = person.entity("inside_emergency_warning", "binary_sensor")
    incidents = [dict(sensor.attributes["incidents"][0], instructions="Synthetic unverified order")]
    source = (ROOT / "blueprints/automation/abc_emergency_inside_emergency_warning.yaml").read_text(
        "utf-8"
    )
    variables = yaml.load(source.replace("!input ", ""), Loader=yaml.SafeLoader)["variables"]
    values = {"incidents": [dict(incidents[0], warning_url=None)]}

    url = Template(variables["warning_url"], person.hass).async_render(values)
    said = Template(variables["warning_instructions"], person.hass).async_render(values)

    assert url == "https://www.abc.net.au/emergency/warning/SYN-1"
    assert said == "Synthetic unverified order"


async def test_tiered_example_says_nothing_about_a_warning_already_active(load: Any) -> None:
    person = await load(SYDNEY)
    person.feed.warnings = _minor_beside_emergency(SYDNEY)
    await person.refresh()
    assert person.entity("emergency_warning", "binary_sensor").state == "on"
    block = _example("docs/automations.md", "## Tiered Notifications", "notification_incident")
    names = {
        f"{domain}.abc_emergency_home_{key}": person.entity(key, domain).entity_id
        for domain, key in (
            ("sensor", "nearest_incident"),
            ("binary_sensor", "emergency_warning"),
            ("binary_sensor", "watch_and_act"),
            ("binary_sensor", "advice"),
        )
    }

    calls = await _automate(person, _bind(yaml.safe_load(block)["automation"], names))
    await person.refresh()

    assert calls == []


def test_periodic_reminder_blueprint_says_to_keep_monitoring() -> None:
    source = (ROOT / "blueprints/automation/abc_emergency_periodic_zone_reminder.yaml").read_text(
        "utf-8"
    )

    assert "Continue to monitor" in source


# Prose, not only examples, must not send anyone to build an alert on this data.
DIRECTS = re.compile(
    r"\b(?:set up|configure|create|layer|send|use)\b(?![^.|]{0,20}radi)[^.|]{0,45}"
    r"\b(?:alerts?|notifications?|push|TTS|sirens?|lights?|automations)\b"
    r"|\bget (?:notified|alerted)\b|\bautomate your\b|\bkeep(?:ing)? you[^.]*\bsafe\b"
    r"|\btells you when\b|\bknow (?:exactly|when|if)\b|real-time [^.<]*\balerts\b"
    r"|remain the fallback|use multiple channels|test your automations|ensure your automations"
    r"|avoid notification spam|for (?:less )?(?:urgent|critical) (?:updates|warnings|alerts)"
    r"|\bget alerts\b|\btrack alerts\b|\balerts (?:within|for)\b|\balerting when\b|\btrigger on\b"
    r"|fast enough for emergency",
    re.IGNORECASE,
)
DENIES = re.compile(r"\b(?:no|not|never|cannot|withdrawn)\b", re.IGNORECASE)
RISK = "This documentation has no tested way to send you a warning."


def test_no_prose_directs_anyone_to_build_alerts() -> None:
    directed = []
    for path in _markdown():
        if path.name in ("CHANGELOG.md", "CLAUDE.md", "CONTRIBUTING.md"):
            continue
        for line in _prose(str(path.relative_to(ROOT))).splitlines():
            for sentence in re.split(r"(?<=[.!?:])\s+", line):
                if DIRECTS.search(sentence) and not DENIES.search(sentence):
                    directed.append(f"{path.relative_to(ROOT)}: {sentence.strip()[:90]}")

    assert directed == []


@pytest.mark.parametrize(
    "document",
    [
        "README.md",
        "docs/getting-started.md",
        "docs/automations.md",
        "docs/containment-safety.md",
        "docs/notifications.md",
    ],
)
def test_setup_pages_state_the_risk_and_the_official_route(document: str) -> None:
    text = " ".join(line.lstrip("> ") for line in _page(document).splitlines())

    for needed in (RISK, OFFICIAL_ROUTE, "https://www.abc.net.au/emergency", "call 000"):
        assert needed in text


def test_setup_guide_keeps_the_warning_sensors_discoverable() -> None:
    steps = _page("docs/getting-started.md").split("## Next Steps", 1)[1].split("\n## ", 1)[0]

    assert "entities.md#binary-sensors" in steps
    assert "notifications.md" not in steps


async def test_integration_alone_shows_a_warning_and_notifies_nobody(load: Any) -> None:
    person = await load(SYDNEY)
    services = ("mobile_app_your_phone", "persistent_notification")
    calls = [async_mock_service(person.hass, "notify", name) for name in services]
    created = async_mock_service(person.hass, "persistent_notification", "create")

    person.feed.warnings = [_covering_warning(SYDNEY)]
    await person.refresh()

    assert person.entity("emergency_warning", "binary_sensor").state == "on"
    assert calls == [[], []]
    assert created == []


def test_in_page_html_links_resolve() -> None:
    broken = [
        f"{path.name}: #{anchor}"
        for path in _markdown()
        for anchor in re.findall(r'href="#([^"]*)"', path.read_text(encoding="utf-8"))
        if anchor not in _anchors(path)
    ]

    assert broken == []


@pytest.mark.parametrize(
    ("document", "heading", "marker"),
    [
        ("docs/advanced.md", "### Warning Level Gauge", "type: gauge"),
        ("docs/dashboard-maps.md", "### Show Map Only When Alerts Exist", "active_alert"),
        ("docs/dashboard-maps.md", "### Show Different Maps", "emergency_warning"),
        ("docs/dashboard-walkthrough.md", "### Optional: escalation strip", "type: alert"),
    ],
)
def test_cards_that_can_look_safe_are_marked(document: str, heading: str, marker: str) -> None:
    lines = (ROOT / document).read_text(encoding="utf-8").splitlines()
    first = next(n for n, line in enumerate(lines) if line.startswith(heading))
    start = next(n for n, body in _blocks(lines) if n > first and marker in body)

    assert _above(lines, start).startswith((WITHDRAWN, CAUTION))


def test_index_makes_no_life_safety_claim() -> None:
    for name in ("README.md", "docs/README.md"):
        assert not re.search(r"life-safety|evacuation checklist|Critical:", _page(name)), name


SETS_UP_DELIVERY = re.compile(
    r"register the app|enable notifications|notification permission|Critical Alerts\"?$"
    r"|Enable in iOS|Recreate channel|apps/apps\.yaml|notify\.mobile_app|Importable",
    re.IGNORECASE | re.MULTILINE,
)


def test_no_page_sets_up_or_tests_delivery() -> None:
    found = [
        f"{path.name}: {match.group()}"
        for path in _markdown()
        if path.name not in ("CHANGELOG.md", "CLAUDE.md")
        for match in SETS_UP_DELIVERY.finditer(_prose(str(path.relative_to(ROOT))))
    ]

    assert found == []


def test_notifications_page_is_withdrawn_and_holds_nothing_to_copy() -> None:
    text = _page("docs/notifications.md")

    assert "```" not in text
    assert "withdrawn" in text.lower()
    for needed in (OFFICIAL_ROUTE, "https://www.abc.net.au/emergency", "call 000"):
        assert needed in " ".join(line.lstrip("> ") for line in text.splitlines())


def test_appdaemon_app_is_not_offered() -> None:
    text = _page("docs/advanced.md")

    assert "module: emergency_monitor" not in text
    assert "The activation step has been removed" in text


def test_troubleshooting_does_not_present_a_run_as_detection() -> None:
    section = _page("docs/troubleshooting.md").split("## Automation Issues", 1)[1]

    assert "does not show that a warning would be detected" in " ".join(section.split())


@pytest.mark.parametrize(
    "document", ["docs/entities.md", "docs/automations.md", "docs/containment-safety.md"]
)
def test_escalated_is_not_presented_as_proof_of_danger_or_tier(document: str) -> None:
    text = _page(document)

    assert "`true` only when the confirmed" not in text
    assert "not proof that danger or a confirmed warning level rose or fell" in text
    assert "issues/296" in text


@pytest.mark.parametrize(
    ("before", "after", "escalated"), [("extreme", "minor", True), ("minor", "extreme", False)]
)
async def test_untiered_hazard_change_reports_the_opposite_direction(
    load: Any, before: str, after: str, escalated: bool
) -> None:
    person = await load(SYDNEY)
    changes: list[Event] = []
    person.hass.bus.async_listen(
        "abc_emergency_containment_severity_changed",
        callback(lambda event: changes.append(event)),
    )
    for level in (before, before, after):
        incident = _covering_warning(SYDNEY)
        incident["alertLevelInfoPrepared"] = {"text": "", "level": level, "style": level}
        person.feed.warnings = [incident]
        await person.refresh()

    assert [event.data["escalated"] for event in changes] == [escalated]


def test_no_notice_points_to_a_withdrawn_example_as_an_alternative() -> None:
    for path in _markdown():
        for line in path.read_text(encoding="utf-8").splitlines():
            assert "Tiered Notifications example describes" not in line, path.name


def test_documentation_index_gives_the_official_route() -> None:
    text = " ".join(line.lstrip("> ") for line in _page("docs/README.md").splitlines())

    for needed in (RISK, OFFICIAL_ROUTE, "https://www.abc.net.au/emergency", "call 000"):
        assert needed in text


def test_appdaemon_section_is_marked_before_any_of_its_steps() -> None:
    section = _page("docs/advanced.md").split("## AppDaemon Integration", 1)[1]

    assert section.strip().startswith(WITHDRAWN)
