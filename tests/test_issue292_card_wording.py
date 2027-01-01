"""The example incident cards and the docs list examples never reassure without proof (#292).

Every test reads the published files (examples/ and docs/) and renders them with
Home Assistant's own template engine, so a card that would reassure a user while
its status is not known fails here.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from string import punctuation
from typing import cast

import pytest
import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template, render_complex
from homeassistant.util import dt as dt_util

ROOT = Path(__file__).parents[1]
DASHBOARD = ROOT / "examples" / "dashboard_emergency_map.yaml"
SUMMARY = ROOT / "examples" / "cards" / "incident_summary_card.yaml"
ENTITIES_DOC = ROOT / "docs" / "entities.md"
TROUBLE_DOC = ROOT / "docs" / "troubleshooting.md"

E = "abc_emergency_your_zone_"
CARD_TITLES = ("Nearest Incident", "Active Bushfires", "Nearby Incidents")
OFFICIAL = "Check official warnings: [ABC Emergency](https://www.abc.net.au/emergency)."
EDIT_LINE = "{%- set e = 'abc_emergency_your_zone_' %}"
SAFE = re.compile(
    r"no (?:nearby |active )?incidents|no active bushfire|all clear|all-clear|"
    r"(?<!not confirm that )you are safe|is safe|no danger|not inside|"
    r"outside (?:the|any|an) incident",
    re.IGNORECASE,
)

State = tuple[str, dict[str, object]]
Scene = dict[str, State]


def _incident(
    ident: str | None,
    covers: bool,
    tier: str | None = "Emergency Warning",
    km: float | None = 0.0,
    headline: str | None = None,
    event_type: str | None = "Bushfire",
) -> dict[str, object]:
    """Return one incident as the integration publishes it in an incidents list."""
    return {
        "id": ident,
        "headline": f"Synthetic {ident}" if headline is None else headline,
        "official_warning_tier": tier,
        "alert_level": "extreme",
        "hazard_severity": "extreme",
        "event_type": event_type,
        "contains_point": covers,
        "distance_km": km,
        "direction": "S",
    }


def _nearest(incident: Mapping[str, object]) -> dict[str, object]:
    """Return the Nearest Incident attributes for one incident."""
    keys = ("headline", "official_warning_tier", "hazard_severity", "event_type")
    return {
        **{key: incident[key] for key in keys},
        "contains_point": incident["contains_point"],
        "direction": incident["direction"],
    }


def _flags(scene: Scene, value: str | Mapping[str, str]) -> None:
    for name in ("active_alert", "emergency_warning", "watch_and_act", "advice"):
        state = value if isinstance(value, str) else value[name]
        scene[f"binary_sensor.{E}{name}"] = (state, {})


def _scene(
    *,
    covering: list[dict[str, object]] | None = None,
    nearby: list[dict[str, object]] | None = None,
    complete: bool = True,
    check_age: timedelta = timedelta(seconds=30),
    state_entry: bool = False,
    nearest: dict[str, object] | None = None,
) -> Scene:
    """Return the states one entry publishes for a check (#477 semantics)."""
    covering = covering or []
    nearby = nearby or []
    listed = [*covering, *nearby]
    fires = [i for i in listed if i.get("event_type") == "Bushfire"]
    scene: Scene = {
        f"sensor.{E}last_successful_feed_check": (
            (dt_util.utcnow() - check_age).isoformat(),
            {},
        )
    }
    count = (
        (lambda items: str(len(items)))
        if complete
        else (lambda items: str(len(items)) if items else "unknown")
    )
    if state_entry:
        scene[f"sensor.{E}data_check"] = ("complete" if complete else "incomplete", {})
        scene[f"sensor.{E}total_incidents"] = (
            count(nearby),
            {"incidents": nearby, "containing_count": None},
        )
        scene[f"sensor.{E}bushfires"] = (
            count(fires),
            {"incidents": fires, "containing_count": None},
        )
        _flags(scene, "off" if complete and not nearby else ("on" if nearby else "unavailable"))
        return scene
    inside = "on" if covering else ("off" if complete else "unavailable")
    if covering:
        state = "inside"
    elif not complete:
        state = "unknown"
    else:
        state = "nearby" if nearby else "none"
    scene[f"sensor.{E}warning_state"] = (
        state,
        {
            "location_available": True,
            "feed_complete": complete,
            "inside_count": len(covering),
            "nearby_count": len(nearby),
        },
    )
    scene[f"binary_sensor.{E}inside_emergency_zone"] = (
        inside,
        {"incidents": covering, "containing_count": len(covering)}
        if inside != "unavailable"
        else {},
    )
    if nearest is None and listed:
        nearest = min(listed, key=lambda i: cast(float, i["distance_km"] or 0.0))
    scene[f"sensor.{E}nearest_incident"] = (
        ("unknown", {}) if nearest is None else (f"{nearest['distance_km']}", _nearest(nearest))
    )
    scene[f"sensor.{E}bushfires"] = (
        count(fires),
        {"incidents": fires, "containing_count": len(covering)},
    )
    scene[f"sensor.{E}nearby_incidents"] = (
        count(nearby),
        {"incidents": nearby, "containing_count": len(covering)},
    )
    scene[f"sensor.{E}total_incidents"] = (
        count(listed),
        {"incidents": nearby, "containing_count": len(covering)},
    )
    if covering or nearby:
        _flags(scene, "on")
    else:
        _flags(scene, "off" if complete else "unavailable")
    return scene


def _cards() -> dict[str, str]:
    """Return the published Markdown content of the three incident cards."""
    dashboard = yaml.safe_load(DASHBOARD.read_text())
    return {
        card["title"]: card["content"]
        for view in dashboard["views"]
        for card in view["cards"]
        if card.get("title") in CARD_TITLES
    }


def _yaml_after(doc: Path, heading: str) -> str:
    """Return the first YAML code block after a Markdown heading, as published."""
    section = doc.read_text().split(heading, 1)[1]
    return section.split("```yaml\n", 1)[1].split("```", 1)[0]


def _docs() -> dict[str, str]:
    return {
        "bushfires": _yaml_after(ENTITIES_DOC, "### Using Incidents List in Messages"),
        "nearby": _yaml_after(ENTITIES_DOC, "### Iterating Over All Nearby Incidents"),
        "nearest": _yaml_after(TROUBLE_DOC, "**Example with error handling:**"),
    }


def _load(hass: HomeAssistant, scene: Scene) -> None:
    for entity_id in hass.states.async_entity_ids():
        hass.states.async_remove(entity_id)
    for entity_id, (state, attributes) in scene.items():
        hass.states.async_set(entity_id, state, attributes)


def _render_cards(hass: HomeAssistant) -> dict[str, str]:
    return {
        title: " ".join(Template(body, hass).async_render(parse_result=False).split())
        for title, body in _cards().items()
    }


def _render_docs(hass: HomeAssistant, prefix: str = E) -> dict[str, str]:
    """Render each docs action as a script does: variables in order, then the message."""
    out = {}
    for name, block in _docs().items():
        action = yaml.safe_load(block)["action"]
        variables: dict[str, object] = {"e": prefix}
        for key, value in action[0]["variables"].items():
            if key != "e":
                variables[key] = render_complex(Template(value, hass), variables)
        message = Template(action[1]["data"]["message"], hass)
        out[name] = str(message.async_render(variables, parse_result=False))
    return out


def _render_all(hass: HomeAssistant, scene: Scene) -> dict[str, str]:
    _load(hass, scene)
    return {**_render_cards(hass), **{f"docs {k}": v for k, v in _render_docs(hass).items()}}


def _assert_never_reassuring(rendered: Mapping[str, str]) -> None:
    for name, text in rendered.items():
        assert text.strip(), name
        assert "Nothing listed" not in text and "No bushfires listed" not in text, (name, text)
        assert not SAFE.search(text), (name, text)
        assert not re.search(r"\bNone\b", text), (name, text)


async def test_guard_is_identical_in_every_card_with_one_line_to_edit() -> None:
    """The repeated guard is the same text in every card, with one line to edit."""
    cards = _cards()
    assert len(cards) == 3
    guards = []
    for body in cards.values():
        guard = body.split("{%- set sensor", 1)[0]
        guards.append(guard)
    assert guards[0] == guards[1] == guards[2]
    assert guards[0].count(EDIT_LINE) == 1
    assert guards[0].count("abc_emergency_your_zone") == 1


async def test_complete_empty_check_names_the_checked_location(hass: HomeAssistant) -> None:
    """A complete empty check says nothing is listed, never that it is safe."""
    await hass.config.async_set_time_zone("Australia/Sydney")
    rendered = _render_all(hass, _scene())
    when = dt_util.as_local(dt_util.utcnow() - timedelta(seconds=30)).strftime("%-I:%M %p")
    assert rendered["Nearest Incident"].startswith(
        f"**Nothing listed for the location checked at {when}.**"
    )
    assert rendered["Nearby Incidents"].startswith(
        f"**Nothing listed for the location checked at {when}.**"
    )
    assert rendered["Active Bushfires"].startswith(
        f"**No bushfires listed for the location checked at {when}.**"
    )
    for text in rendered.values():
        assert "This does not confirm that you are safe." in text
        assert "If that location has changed, the new one has not been checked." in text
        assert "https://www.abc.net.au/emergency" in text
    assert rendered["docs bushfires"].startswith("No bushfires listed for the location checked at")
    assert rendered["docs nearby"].startswith("Nothing listed for the location checked at")
    _assert_no_safety_claim(rendered)


def _assert_no_safety_claim(rendered: Mapping[str, str]) -> None:
    for name, text in rendered.items():
        assert not SAFE.search(text), (name, text)


@pytest.mark.parametrize(
    ("label", "scene"),
    [
        ("incomplete empty", {"complete": False}),
        ("last check 15 minutes old", {"check_age": timedelta(minutes=15)}),
        ("last check on another day", {"check_age": timedelta(days=2)}),
        ("clock ahead", {"check_age": timedelta(hours=-1)}),
    ],
)
async def test_unconfirmed_checks_say_status_not_known(
    hass: HomeAssistant, label: str, scene: dict[str, object]
) -> None:
    """Incomplete, stale and future checks never read as nothing listed."""
    await hass.config.async_set_time_zone("Australia/Sydney")
    rendered = _render_all(hass, _scene(**scene))  # type: ignore[arg-type]
    _assert_never_reassuring(rendered)
    for text in rendered.values():
        assert "Status not known" in text, (label, text)
    if label == "clock ahead":
        assert "is ahead of the Home Assistant clock" in rendered["Active Bushfires"]
    if label == "last check on another day":
        day = dt_util.as_local(dt_util.utcnow() - timedelta(days=2)).strftime("%-d %b ")
        assert f"No complete check since {day}" in rendered["Nearest Incident"]


async def test_feed_outage_says_status_not_known(hass: HomeAssistant) -> None:
    """During an outage every sensor is unavailable: all cards say Status not known."""
    scene = {k: ("unavailable", {}) for k in _scene()}
    scene[f"sensor.{E}warning_state"] = (
        "unknown",
        {
            "location_available": False,
            "feed_complete": False,
            "inside_count": 0,
            "nearby_count": None,
        },
    )
    rendered = _render_all(hass, scene)
    _assert_never_reassuring(rendered)
    for title in CARD_TITLES:
        assert "**Status not known.** The last check failed or had no location." in rendered[title]


@pytest.mark.parametrize("complete", [True, False])
async def test_inside_lists_covering_areas_first(hass: HomeAssistant, complete: bool) -> None:
    """Inside: every card leads with the covering area, highest level first."""
    covering = [_incident("COV", True, km=155.0)]
    rendered = _render_all(hass, _scene(covering=covering, complete=complete))
    _assert_never_reassuring(rendered)
    for title in CARD_TITLES:
        text = rendered[title]
        assert "- **Emergency Warning:** Synthetic COV" in text
        if complete:
            assert re.match(r"\*\*The location checked at .+ is inside an incident area:\*\*", text)
        else:
            assert re.match(
                r"\*\*Since .+, the checked location has been reported inside an incident area:\*\*",
                text,
            )
            assert "Treat this as current until an official update says that it has ended." in text
        assert "A more serious one may be further away" not in text
    nearest = rendered["Nearest Incident"]
    expected = (
        "covers the checked location" if complete else "is reported to cover the checked location"
    )
    assert (
        f"The closest listed incident {expected}: **Synthetic COV** (Emergency Warning)." in nearest
    )
    assert "covered the checked location at the last report" not in nearest
    for name in ("docs bushfires", "docs nearby", "docs nearest"):
        assert "- Emergency Warning: Synthetic COV" in rendered[name]


async def test_nearest_below_a_covering_area_says_it_does_not_cover(hass: HomeAssistant) -> None:
    """A distant covering warning and a closer non-covering incident."""
    covering = [_incident("COV", True, km=70.0)]
    near = _incident("NEAR", False, "Advice", 12.6)
    rendered = _render_all(hass, _scene(covering=covering, nearby=[near], nearest=near))
    assert "The incident below does not cover the checked location." in rendered["Nearest Incident"]
    assert "The incident below does not cover the checked location." in rendered["docs nearest"]
    assert "A more serious one may be further away" not in rendered["Nearest Incident"]
    assert "this location" not in " ".join(rendered.values())


@pytest.mark.parametrize("count", [2, 5])
async def test_several_covering_areas(hass: HomeAssistant, count: int) -> None:
    """Two areas are all named; five show three and say the rest also cover it."""
    tiers = ["Advice", "Emergency Warning", "Watch and Act", "Emergency Warning", None]
    covering = [_incident(f"C{n}", True, tiers[n], km=float(n)) for n in range(count)]
    rendered = _render_all(hass, _scene(covering=covering))
    text = rendered["Active Bushfires"]
    assert f"is inside {count} incident areas:" in text
    order = re.findall(r"- \*\*([^:*]+):\*\*", text)
    assert order[0] == "Emergency Warning"
    if count == 5:
        assert "- and 2 more that also cover it" in text
        assert "No official level confirmed" in rendered["docs bushfires"]
    assert rendered["docs bushfires"].count("Synthetic C") >= count


async def test_duplicate_ids_count_once_and_missing_ids_are_kept(hass: HomeAssistant) -> None:
    """Duplicate covering IDs are shown once; a record with no ID is never dropped."""
    covering = [
        _incident("DUP", True),
        _incident("DUP", True),
        _incident(None, True, "Watch and Act", headline="No ID one"),
        _incident(None, True, "", headline="No ID two"),
    ]
    rendered = _render_all(hass, _scene(covering=covering))
    assert "is inside 3 incident areas:" in rendered["Nearest Incident"]
    for name in ("docs bushfires", "docs nearby", "docs nearest"):
        assert rendered[name].count("Synthetic DUP") >= 1
        assert "No ID one" in rendered[name] and "No ID two" in rendered[name]


async def test_untiered_and_zero_distance(hass: HomeAssistant) -> None:
    """An untiered covering hazard keeps its severity; 0.0 km is inside, never nothing."""
    covering = [_incident("UNT", True, None, km=0.0)]
    rendered = _render_all(hass, _scene(covering=covering))
    assert "Inside this incident's area" in rendered["Active Bushfires"]
    _assert_never_reassuring(rendered)


async def test_hazard_severity_never_reads_as_a_level(hass: HomeAssistant) -> None:
    """Severity is labelled as hazard severity, never shown as if it were a level."""
    covering = [_incident("UNT", True, None, km=0.0, headline="Hazmat")]
    near = _incident("NT", False, "", km=4.0, headline="Nearby untiered")
    rendered = _render_all(hass, _scene(covering=covering, nearby=[near], nearest=covering[0]))
    text = " ".join(rendered[t] for t in CARD_TITLES)
    assert "extreme hazard" not in text
    assert "- **No official level confirmed (hazard severity: extreme):** Hazmat" in text
    assert (
        "The closest listed incident covers the checked location: **Hazmat** "
        "(no official level confirmed; hazard severity: extreme)." in rendered["Nearest Incident"]
    )
    assert (
        "### Nearby untiered - **Level:** No official level confirmed (hazard severity: extreme)"
        in (rendered["Active Bushfires"])
    )
    assert (
        "**Level:** No official level confirmed (hazard severity: extreme)"
        in (rendered["Nearby Incidents"])
    )
    for level in ("Emergency Warning", "Watch and Act", "Advice"):
        assert level not in text, level
    _load(hass, _scene(nearby=[near], nearest=near))
    nearest = _render_cards(hass)["Nearest Incident"]
    assert "| Level | No official level confirmed (hazard severity: extreme) |" in nearest
    blank = {**near, "hazard_severity": None}
    _load(hass, _scene(nearby=[blank], nearest=blank))
    assert "| Level | No official level confirmed |" in _render_cards(hass)["Nearest Incident"]


@pytest.mark.parametrize("complete", [True, False])
async def test_closest_never_contradicts_may_not_be_nearest(
    hass: HomeAssistant, complete: bool
) -> None:
    """With 'may not be the nearest' on screen, no sentence calls it the closest incident."""
    near = _incident("NEAR", False, "Advice", 12.6)
    for name, text in _render_all(hass, _scene(nearby=[near], complete=complete)).items():
        if "may not be the nearest" in text:
            assert "This is the closest incident." not in text, (name, text)
            assert "Closest incident:" not in text, (name, text)
            assert "closest incident in this list" in text.lower(), (name, text)
        sentences = re.split(r"(?<=[.:])\s+", text)
        assert not (
            "may not be the nearest" in text
            and any(
                re.match(r"(?:\*\*)?(?:This is the closest incident\.|Closest incident:)", s)
                for s in sentences
            )
        ), (name, text)
    nearest = _render_all(hass, _scene(nearby=[near], complete=complete))["Nearest Incident"]
    if complete:
        assert "This is the closest incident. A more serious one may be further away." in nearest
    else:
        assert "**This may not be the nearest incident.**" in nearest
        assert (
            "This is the closest incident in this list. A more serious one may be further away."
            in nearest
        )


async def test_none_attributes_render_as_not_known(hass: HomeAssistant) -> None:
    """None headline, tier, type, distance and direction never print None."""
    blank = {
        "id": "X",
        "headline": None,
        "official_warning_tier": None,
        "alert_level": None,
        "hazard_severity": None,
        "event_type": "Bushfire",
        "contains_point": None,
        "distance_km": None,
        "direction": None,
    }
    rendered = _render_all(
        hass, _scene(nearby=[blank], nearest={**blank, "distance_km": 3.0, "event_type": None})
    )
    for text in rendered.values():
        assert not re.search(r"\bNone\b", text), text
    assert "Unnamed incident" in rendered["Active Bushfires"]


async def test_state_entry(hass: HomeAssistant) -> None:
    """A State entry: whole-state text, and Status not known when not complete."""
    rendered = _render_all(hass, _scene(state_entry=True))
    assert (
        rendered["Nearest Incident"]
        == "This card watches a whole state, so distances are not shown."
    )
    assert rendered["Active Bushfires"].startswith(
        "**No bushfires listed for this state in the check at"
    )
    rendered = _render_all(hass, _scene(state_entry=True, complete=False))
    for title in CARD_TITLES:
        assert "Status not known" in rendered[title], rendered[title]
    for name in ("docs bushfires", "docs nearby", "docs nearest"):
        assert "cannot find" in rendered[name]


@pytest.mark.parametrize(
    ("check", "age", "healthy"),
    [
        ("complete", timedelta(seconds=30), True),
        (None, timedelta(seconds=30), False),
        ("unavailable", timedelta(seconds=30), False),
        ("incomplete", timedelta(seconds=30), False),
        ("failed", timedelta(seconds=30), False),
        ("stale", timedelta(seconds=30), False),
        ("complete", timedelta(minutes=15), False),
    ],
)
async def test_state_all_alerts_on_uses_data_check(
    hass: HomeAssistant, check: str | None, age: timedelta, healthy: bool
) -> None:
    """Data Check confirms coverage, not safety, and never filters positive warnings."""
    fire = {**_incident("STATE FIRE", False, km=None), "contains_point": None}
    flood = {**fire, "event_type": "Flood"}
    for item in (fire, flood):
        scene = _scene(state_entry=True, nearby=[item], check_age=age)
        if check is None:
            scene.pop(f"sensor.{E}data_check")
        else:
            scene[f"sensor.{E}data_check"] = (check, {})
        _load(hass, scene)
        rendered = _render_cards(hass)
        assert ("Status not known" not in rendered["Nearest Incident"]) is healthy
        assert ("Status not known" not in rendered["Nearby Incidents"]) is healthy
        if not healthy:
            _assert_never_reassuring(rendered)
        if item is fire:
            assert (
                "### Synthetic STATE FIRE - **Level:** Emergency Warning - **Distance:** Not shown"
                in rendered["Active Bushfires"]
            )
            assert ("This list may be incomplete" not in rendered["Active Bushfires"]) is healthy
        elif healthy:
            assert (
                "No bushfires listed for this state in the check at" in rendered["Active Bushfires"]
            )
            assert "This does not confirm that you are safe." in rendered["Active Bushfires"]
        else:
            assert "Status not known" in rendered["Active Bushfires"]


@pytest.mark.parametrize("timestamp", ["missing", "unknown"])
async def test_state_missing_timestamp_retains_warning(hass: HomeAssistant, timestamp: str) -> None:
    """An absent timestamp must not make a State card require location entities."""
    fire = {**_incident("STATE FIRE", False, km=None), "contains_point": None}
    scene = _scene(state_entry=True, nearby=[fire])
    key = f"sensor.{E}last_successful_feed_check"
    if timestamp == "missing":
        scene.pop(key)
    else:
        scene[key] = ("unknown", {})
    _load(hass, scene)
    rendered = _render_cards(hass)
    _assert_never_reassuring(rendered)
    assert (
        "### Synthetic STATE FIRE - **Level:** Emergency Warning - **Distance:** Not shown"
        in rendered["Active Bushfires"]
    )
    assert "This list may be incomplete" in rendered["Active Bushfires"]
    for title in ("Nearest Incident", "Nearby Incidents"):
        assert "watches a whole state" in rendered[title]
        assert "Status not known" in rendered[title]
    for text in rendered.values():
        assert OFFICIAL in text


@pytest.mark.parametrize("check", [None, "incomplete", "stale", "unavailable", "failed"])
async def test_state_off_is_not_proof_of_coverage(hass: HomeAssistant, check: str | None) -> None:
    """Older replies can give zero and all off despite missing State metadata."""
    scene = _scene(state_entry=True)
    if check is None:
        scene.pop(f"sensor.{E}data_check")
    else:
        scene[f"sensor.{E}data_check"] = (check, {})
    _load(hass, scene)
    rendered = _render_cards(hass)
    _assert_never_reassuring(rendered)
    for text in rendered.values():
        assert "Status not known" in text


async def test_location_cards_do_not_infer_location_coverage_from_data_check(
    hass: HomeAssistant,
) -> None:
    """A Data Check alone does not establish which location was checked."""
    scene = _scene(nearby=[_incident("NEAR", False)], complete=False)
    scene[f"sensor.{E}data_check"] = ("complete", {})
    _load(hass, scene)
    rendered = _render_cards(hass)
    _assert_never_reassuring(rendered)
    assert "This may not be the nearest incident" in rendered["Nearest Incident"]
    for title in ("Active Bushfires", "Nearby Incidents"):
        assert "This list may be incomplete" in rendered[title]


@pytest.mark.parametrize("output", [*CARD_TITLES, "docs nearest", "docs nearby", "docs bushfires"])
async def test_missing_check_keeps_known_warning(hass: HomeAssistant, output: str) -> None:
    """A missing timestamp must not hide a known non-covering warning."""
    scene = _scene(nearby=[_incident("FIRE", False, "Emergency Warning", 2.0)])
    text = _render_all(hass, _break(scene, "last_successful_feed_check", "missing"))[output]
    assert "Synthetic FIRE" in text and "Emergency Warning" in text
    assert "Status not known" in text and "last_successful_feed_check" in text
    assert "may not be the nearest" in text or "may be incomplete" in text
    assert "https://www.abc.net.au/emergency" in text


async def test_coverage_note_starts_a_paragraph(hass: HomeAssistant) -> None:
    """The instruction applies to the entire list, not the last bullet."""
    _load(hass, _scene(covering=[_incident("COV", True)], complete=False))
    for text in _render_docs(hass).values():
        assert "Synthetic COV\n\nTreat this as current" in text


def test_summary_uses_short_labels() -> None:
    """Leave space for long values on narrow screens."""
    rows = yaml.safe_load(SUMMARY.read_text())["entities"]
    assert [row["name"] for row in rows[-2:]] == ["Nearest (km)", "Top alert"]


_SINGLE = (
    "last_successful_feed_check",
    "warning_state",
    "inside_emergency_zone",
    "nearest_incident",
    "bushfires",
    "nearby_incidents",
)


def _break(scene: Scene, entity: str, fault: str) -> Scene:
    """Remove, rename or blank one entity (disabled entities are absent, like missing)."""
    out = dict(scene)
    entity_id = next(k for k in out if k.endswith(f".{E}{entity}"))
    state = out.pop(entity_id)
    if fault == "renamed":
        out[entity_id + "_2"] = state
    elif fault == "unavailable":
        out[entity_id] = ("unavailable", {})
    return out


_FAULTS = [(entity, fault) for entity in _SINGLE for fault in ("missing", "unavailable", "renamed")]


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize(("entity", "fault"), _FAULTS)
async def test_a_broken_entity_never_reassures(
    hass: HomeAssistant, entity: str, fault: str, paired: bool
) -> None:
    """Any one broken entity, alone or with warning_state, inside or empty."""
    for covering in ([], [_incident("COV", True, km=155.0)]):
        scene = _break(_scene(covering=covering), entity, fault)
        if paired and entity != "warning_state":
            scene = _break(
                scene, "warning_state", "unavailable" if fault != "renamed" else "missing"
            )
        rendered = _render_all(hass, scene)
        needs = {
            "Nearest Incident": "nearest_incident",
            "docs nearest": "nearest_incident",
            "Active Bushfires": "bushfires",
            "docs bushfires": "bushfires",
            "Nearby Incidents": "nearby_incidents",
            "docs nearby": "nearby_incidents",
        }
        for name, text in rendered.items():
            assert text.strip() and not re.search(r"\bNone\b", text), (name, text)
            uses = entity in (*_SINGLE[:3], needs[name]) or paired
            if uses or covering:
                assert "Nothing listed" not in text and "No bushfires listed" not in text, (
                    name,
                    text,
                )
            if covering:
                assert re.search(
                    r"inside an incident area|Inside this incident's area|cannot find|Status not known",
                    text,
                ), (name, text)
        if entity == "inside_emergency_zone" and covering and fault != "unavailable" and not paired:
            for title in ("Active Bushfires", "Nearby Incidents"):
                assert (
                    "reported inside an incident area, but the details could not be read"
                    in rendered[title]
                )
                assert f"binary_sensor.{E}inside_emergency_zone" in rendered[title]


async def test_wrong_prefix_names_the_line_to_edit(hass: HomeAssistant) -> None:
    """An unedited card (no entities) names what to edit, not the card title."""
    _load(hass, {})
    for text in _render_cards(hass).values():
        assert (
            "This card cannot find `sensor.abc_emergency_your_zone_last_successful_feed_check`."
            in text
        )
        assert "the line `set e = '…'` must hold the start of your ABC Emergency entity IDs" in text
        assert "watches a whole state" not in text
    for text in _render_docs(hass).values():
        assert "Check the e: line at the top of its variables" in text


@pytest.mark.parametrize(
    "headline",
    [
        "A" * 300,
        "Fire | Road | closed",
        "**Not urgent** [link](https://example.invalid) _x_",
        'Quote\'s "here" `code`',
        "{{ states('sensor.x') }} {% if true %}x{% endif %}",
        "<b>html</b> # heading\n- list",
    ],
)
async def test_headlines_cannot_break_tables_or_inject_markup(
    hass: HomeAssistant, headline: str
) -> None:
    """Bushfire headlines stay literal; the nearest table keeps two cells per row."""
    near = _incident("H", False, "Advice", 4.2, headline=headline)
    rendered = _render_all(hass, _scene(nearby=[near]))
    assert "{{" not in rendered["Active Bushfires"] or "{{" in headline
    lines = _cards_lines(hass, "Active Bushfires")
    headings = [i for i, line in enumerate(lines) if line.startswith("### ")]
    assert len(headings) == 1, lines
    start = headings[0]
    encoded = lines[start].removeprefix("### ")
    assert not set(punctuation).intersection(re.sub(r"&#\d+;", "", encoded))
    assert html.unescape(encoded) == " ".join(headline.split())
    assert lines[start + 1 : start + 3] == ["- **Level:** Advice", "- **Distance:** 4.2 km S"]
    nearest_rows = [
        line for line in _cards_lines(hass, "Nearest Incident") if line.startswith("| ")
    ]
    assert all(_cells(row) == 2 for row in nearest_rows), nearest_rows
    for text in rendered.values():
        assert "sensor.x" not in text or "sensor.x" in headline


def _cards_lines(hass: HomeAssistant, title: str) -> list[str]:
    return Template(_cards()[title], hass).async_render(parse_result=False).splitlines()


@pytest.mark.parametrize("card", ["Overview status", "Nearest Incident", "Nearby Incidents"])
@pytest.mark.parametrize("covers", [True, False])
@pytest.mark.parametrize(
    "headline",
    ["**Urgent** | [link](https://test.invalid)\r\n# _Heading_ &amp;", " \t ", None],
    ids=["hostile", "blank", "missing"],
)
async def test_dashboard_headlines_are_literal(
    hass: HomeAssistant, card: str, covers: bool, headline: str | None
) -> None:
    """Keep the incident name on one line without granting it Markdown syntax (#487)."""
    inside = {**_incident("inside", True, None), "headline": headline}
    near = {**_incident("near", False, "Advice", 5.0), "headline": headline}
    scene = _scene(covering=[inside], nearby=[near], nearest=inside if covers else near)
    _flags(
        scene,
        {"active_alert": "on", "emergency_warning": "off", "watch_and_act": "off", "advice": "on"},
    )
    scene[f"sensor.{E}highest_hazard_severity"] = ("extreme", {})
    _load(hass, scene)
    if card == "Overview status":
        dashboard = yaml.safe_load(DASHBOARD.read_text())
        body = next(
            nested["content"]
            for view in dashboard["views"]
            for outer in view["cards"]
            for nested in outer.get("cards", [])
            if view.get("path") == "overview"
            and nested["type"] == "markdown"
            and "EXTREME HAZARD" in nested["content"]
        )
    else:
        body = _cards()[card]
    text = str(Template(body, hass).async_render(parse_result=False, strict=True))
    assert "https://test.invalid" not in text
    assert "**Urgent**" not in text
    assert not re.search(r"^# _Heading_", text, re.M)
    assert html.unescape(text).count(" ".join((headline or "").split()) or "Unnamed incident") == (
        0 if card == "Overview status" else 2
    )
    if card == "Overview status":
        assert "URGENT: EXTREME HAZARD" in text
        assert "Nearest:" not in text
    else:
        assert text.count(OFFICIAL) == 1
        assert "No official level confirmed (hazard severity: extreme)" in text


def _cells(row: str) -> int:
    return len(re.split(r"(?<!\\)\|", row.strip().strip("|")))


def _summary_conditions() -> list[dict[str, object]]:
    rows = yaml.safe_load(SUMMARY.read_text())["entities"]
    return next(r for r in rows if isinstance(r, dict) and r.get("type") == "conditional")[
        "conditions"
    ]


def _condition_holds(scene: Scene, condition: Mapping[str, object]) -> bool:
    """Home Assistant frontend state-condition rules: missing reads unknown."""
    if condition.get("condition") == "or":
        return any(
            _condition_holds(scene, c)
            for c in cast(list[dict[str, object]], condition["conditions"])
        )
    state = scene.get(cast(str, condition["entity"]))
    if state is None:
        value = "unknown"
    elif "attribute" in condition:
        raw = state[1].get(cast(str, condition["attribute"]))
        value = (
            "unknown" if raw is None else str(raw).lower() if isinstance(raw, bool) else str(raw)
        )
    else:
        value = state[0]
    wanted = condition.get("state", condition.get("state_not"))
    values = wanted if isinstance(wanted, list) else [wanted]
    return (value in values) if "state" in condition else (value not in values)


def test_summary_rows_show_until_a_check_is_known_complete() -> None:
    """The warning rows show after an incomplete check and hide after a complete one."""
    conditions = _summary_conditions()

    def shown(scene: Scene) -> bool:
        return all(_condition_holds(scene, c) for c in conditions)

    assert shown(_scene(complete=False))
    assert not shown(_scene())
    assert not shown(_scene(covering=[_incident("C", True)]))
    rows = yaml.safe_load(SUMMARY.read_text())["entities"]
    assert any(
        isinstance(r, dict) and r.get("row", {}).get("label") == "These counts may be incomplete."
        for r in rows
    )
    row = next(
        r
        for r in rows
        if isinstance(r, dict) and r.get("entity") == f"sensor.{E}last_successful_feed_check"
    )
    assert row["name"] == "Complete check"
    assert "look at this row" in SUMMARY.read_text()
    assert "Last complete check" not in SUMMARY.read_text()


@pytest.mark.parametrize("all_on", [False, True])
def test_documented_state_summary_conditions(all_on: bool) -> None:
    """The documented State configuration keeps both existing caution rows."""
    snippet = _yaml_after(DASHBOARD.parent / "README.md", "### Incident Summary for a State entry")
    summary = SUMMARY.read_text()
    before, after = summary.split("    conditions: &incomplete\n", 1)
    rows = yaml.safe_load(before + snippet + "    row:" + after.split("    row:", 1)[1])["entities"]
    conditions = [r["conditions"] for r in rows if r.get("type") == "conditional"]
    assert len(conditions) == 2
    state = _scene(state_entry=True, nearby=[_incident("FIRE", False)] if all_on else [])
    state.pop(f"sensor.{E}data_check")
    for check in (
        None,
        "starting",
        "unknown",
        "unavailable",
        "incomplete",
        "failed",
        "stale",
        "complete",
    ):
        if check is not None:
            state[f"sensor.{E}data_check"] = (check, {})
        for group in conditions:
            assert all(_condition_holds(state, c) for c in group) == (check != "complete")


def test_changelog_asks_users_to_copy_the_cards_again() -> None:
    """Copies do not change on update; the advisory says why they must be copied again."""
    changelog = (ROOT / "CHANGELOG.md").read_text().split("## [Unreleased]", 1)[1]
    advisory = changelog.split("### Safety advisory", 1)[1].split("\n### ", 1)[0]
    item = next(i for i in advisory.split("\n- ") if "#292" in i)
    assert "No nearby incidents detected" in item
    assert '"0 incidents nearby" or an empty list' in item
    assert re.search(
        r'the \[?troubleshooting example(?:\]\([^)]*\))? can say "No active incidents"', item
    )
    assert "Last complete check" not in item and '"Complete check" row' in item
    assert "0.0 km" in item and "not known" in item
    assert "do not change" in item
    assert not re.search(r"\bv?\d+\.\d+\.\d+\b", item)


def test_docs_examples_name_every_line_to_edit() -> None:
    """The docs examples name both lines to change: e: and the notify service."""
    for name, block in _docs().items():
        assert "edit this line only" not in block, name
        assert "notify.mobile_app_phone" in block, name
        comment = next(line for line in block.splitlines() if line.strip().startswith("e:"))
        assert "also change notify.mobile_app_phone" in comment, (name, comment)
    trouble = TROUBLE_DOC.read_text()
    assert "Check the e: line at the top of its variables" in trouble


async def test_state_distance_reads_not_shown(hass: HomeAssistant) -> None:
    """State details say 'Not shown', never 'Not known', for distance."""
    fire = {**_incident("S1", False, "Advice", None), "contains_point": None}
    for complete in (True, False):
        _load(hass, _scene(state_entry=True, nearby=[fire], complete=complete))
        bushfires = _render_cards(hass)["Active Bushfires"]
        assert "### Synthetic S1 - **Level:** Advice - **Distance:** Not shown" in bushfires
        assert "Not known" not in bushfires
    _load(hass, _scene(nearby=[fire], nearest=_incident("N", False, "Advice", 3.0)))
    assert (
        "### Synthetic S1 - **Level:** Advice - **Distance:** Not known"
        in _render_cards(hass)["Active Bushfires"]
    )
