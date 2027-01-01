"""Exercise five standalone Markdown examples and guard the banner withdrawal."""

from __future__ import annotations

import re
from collections.abc import Iterator
from html import unescape
from pathlib import Path
from string import punctuation

import pytest
import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL_URL = "https://www.abc.net.au/emergency/warning/fixture-487"
GENERAL_URL = "https://www.abc.net.au/emergency"
OFFICIAL_LINK = ("Open official ABC warning", OFFICIAL_URL)
GENERAL_LINK = ("ABC Emergency", GENERAL_URL)
HOSTILE = (
    "Synthetic **West** | [link](https://test.invalid)\r\n\n"
    "# _A_ {{ 1 }} <b>B</b> &amp; https://test.invalid/asset?a=b&c=d "
    "alpha@example.invalid Café END"
)


@pytest.fixture(scope="module")
def markdown_examples() -> dict[str, str]:
    """Read YAML as published, including the wrappers in the Markdown fences."""
    (status,) = _markdown_bodies(
        yaml.safe_load((ROOT / "examples/cards/alert_status_card.yaml").read_text()),
    )
    examples = {"status": status}
    for path, markers in (
        (
            "docs/advanced.md",
            {
                "iterate": "## Active Incidents",
                "contain": "# Incidents reported in your zone",
                "filter": "## Emergency Warnings",
            },
        ),
        ("docs/activity-timeline.md", {"timeline": "## Home: warnings covering now"}),
    ):
        fences = re.findall(r"^```yaml\n(.*?)\n```$", (ROOT / path).read_text(), re.M | re.S)
        for name, marker in markers.items():
            (fence,) = (fence for fence in fences if marker in fence)
            examples[name] = _find_body(yaml.safe_load(fence), marker)
    return examples


def _markdown_bodies(node: object) -> Iterator[str]:
    if isinstance(node, dict):
        if node.get("type") == "markdown":
            content = node.get("content")
            assert isinstance(content, str)
            yield content
        else:
            for value in node.values():
                yield from _markdown_bodies(value)
    elif isinstance(node, list):
        for value in node:
            yield from _markdown_bodies(value)


def _find_body(node: object, marker: str) -> str:
    (body,) = (body for body in _markdown_bodies(node) if marker in body)
    return body


def _set_incident(hass: HomeAssistant, headline: dict[str, str | None], url: str | None) -> None:
    attrs = {
        "hazard_severity": "extreme",
        "official_warning_tier": "Emergency Warning",
        "direction": "S",
        "event_type": "Bushfire",
        "alert_text": "Emergency Warning",
        "agency": "Fixture authority",
        "warning_age_text": "5 minutes ago",
        "warning_status": "Active",
        "warning_url": url,
        **headline,
    }
    entity_ids = ["geo_location.fixture"]
    hass.states.async_set(entity_ids[0], "5.0", attrs)
    for zone in ("home", "your_zone"):
        prefix = f"abc_emergency_{zone}_"
        hass.states.async_set(f"sensor.{prefix}nearest_incident", "5.0", attrs)
        hass.states.async_set(
            f"binary_sensor.{prefix}inside_emergency_zone", "on", {"incidents": [attrs]}
        )
    for key in ("active_alert", "emergency_warning", "watch_and_act", "advice"):
        hass.states.async_set(
            f"binary_sensor.abc_emergency_your_zone_{key}",
            "on" if key in ("active_alert", "emergency_warning") else "off",
        )
    hass.states.async_set("sensor.abc_emergency_your_zone_highest_hazard_severity", "extreme")
    for key in ("incidents_total", "emergency_warnings"):
        hass.states.async_set(f"sensor.abc_emergency_home_{key}", "1", {"entity_ids": entity_ids})
    hass.states.async_set(
        "binary_sensor.abc_emergency_home_inside_polygon",
        "on",
        {"containing_entity_ids": entity_ids},
    )
    hass.states.async_set("sensor.abc_emergency_home_warning_state", "1", {"feed_complete": False})


def _render(hass: HomeAssistant, body: str) -> str:
    rendered = Template(body, hass).async_render(parse_result=False, strict=True)
    assert isinstance(rendered, str)
    return rendered


def test_conditional_alert_banner_is_withdrawn() -> None:
    """Do not publish a copyable banner that can label the wrong incident."""
    advanced = (ROOT / "docs/advanced.md").read_text()
    (section,) = re.findall(
        r"^### Conditional Alert Banner\n(.*?)(?=^#{1,3} |\Z)", advanced, re.M | re.S
    )
    assert "**Do not use the Conditional Alert Banner.**" in section
    assert "Check current warnings from your emergency authority." in " ".join(section.split())
    assert "Remove any copies from your dashboards." in section
    assert not re.search(r"^ {0,3}(?:`{3,}|~{3,})", section, re.M)
    assert "type: conditional" not in section


@pytest.mark.parametrize(
    ("name", "headline_line", "fallback", "safety_text"),
    [
        ("iterate", r"^### (.+)$", "Unknown", "**Distance:** 5.0km S"),
        (
            "contain",
            r"^## (.+)$",
            "No incident name reported",
            "Check the official ABC Emergency source for current details.",
        ),
        ("filter", r"^- \*\*(.+)\*\* \(5\.0km\)$", "Unknown", "## Emergency Warnings"),
        (
            "timeline",
            r"^- \*\*Emergency Warning · Bushfire\*\*: (.+) \(current validity unknown\)<br>",
            "Unnamed incident",
            "**Feed incomplete.**",
        ),
    ],
)
@pytest.mark.parametrize("scenario", ["ordinary", "hostile", "missing", "null", "whitespace"])
async def test_headline_is_literal(
    hass: HomeAssistant,
    markdown_examples: dict[str, str],
    name: str,
    headline_line: str,
    fallback: str,
    safety_text: str,
    scenario: str,
) -> None:
    """Keep the displayed headline on one line without Markdown punctuation."""
    headlines = {
        "ordinary": "Synthetic West Ridge",
        "hostile": HOSTILE,
        "null": None,
        "whitespace": " \t \n ",
    }
    value = headlines.get(scenario)
    _set_incident(hass, {} if scenario == "missing" else {"headline": value}, OFFICIAL_URL)
    rendered = _render(hass, markdown_examples[name])
    (headline,) = re.findall(headline_line, rendered, re.M)
    assert unescape(headline) == (" ".join((value or "").split()) or fallback)
    assert not set(re.sub(r"&#\d+;", "", headline)).intersection(punctuation)
    assert safety_text in rendered
    links = re.findall(r"\[([^\]\n]+)\]\(([^)\s]+)\)", rendered)
    assert links == {"contain": [OFFICIAL_LINK], "timeline": [OFFICIAL_LINK, GENERAL_LINK]}.get(
        name, []
    )


@pytest.mark.parametrize("headline", ["Synthetic West Ridge", HOSTILE, None, " \t \n "])
async def test_status_omits_nearest_details(
    hass: HomeAssistant, markdown_examples: dict[str, str], headline: str | None
) -> None:
    """The status body never attaches a nearby headline or URL to a warning."""
    _set_incident(hass, {"headline": headline}, OFFICIAL_URL)
    rendered = _render(hass, markdown_examples["status"])
    assert "## EMERGENCY WARNING reported — current status unconfirmed" in rendered
    assert "Nearest:" not in rendered and "5.0 km" not in rendered
    assert (" ".join((headline or "").split()) or "Unnamed incident") not in unescape(rendered)
    assert re.findall(r"\[([^\]\n]+)\]\(([^)\s]+)\)", rendered) == [GENERAL_LINK]


@pytest.mark.parametrize("name", ["contain", "timeline"])
async def test_official_link_fallback(
    hass: HomeAssistant, markdown_examples: dict[str, str], name: str
) -> None:
    """Retain the no-link behavior when the individual warning has no URL."""
    _set_incident(hass, {"headline": "Synthetic West Ridge"}, None)
    rendered = _render(hass, markdown_examples[name])
    assert "Synthetic West Ridge" in rendered
    assert "Open official ABC warning" not in rendered
    if name == "contain":
        assert "**Official warning:** No official link available" in rendered
    else:
        assert f"[ABC Emergency]({GENERAL_URL}) · In danger, call 000." in rendered
