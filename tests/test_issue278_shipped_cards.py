"""Issue #278: the person fix must not replace a banner that the shipped cards show.

Both example dashboards pick one banner. The templates are read from the example
files and rendered against a loaded entry with a synthetic feed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template

from tests.test_issue278_person_containment import (
    BOTH_MODES,
    NEAR,
    _card,
    _feed,
    _load,
    _Loaded,
)

EXAMPLES = Path(__file__).parent.parent / "examples"
_ENTITIES = {
    "total_incidents": ("sensor", "incidents_total"),
    "nearest_incident": ("sensor", "nearest_incident"),
    "highest_hazard_severity": ("sensor", "highest_hazard_severity"),
    "active_alert": ("binary_sensor", "active_alert"),
    "emergency_warning": ("binary_sensor", "emergency_warning"),
    "watch_and_act": ("binary_sensor", "watch_and_act"),
    "advice": ("binary_sensor", "advice"),
}


def _banner_templates(node: object) -> list[str]:
    """Return every status banner in a shipped dashboard document."""
    if isinstance(node, dict):
        content = node.get("content")
        if isinstance(content, str) and "## NO ACTIVE ALERTS" in content:
            return [content]
        return [t for value in node.values() for t in _banner_templates(value)]
    if isinstance(node, list):
        return [t for value in node for t in _banner_templates(value)]
    return []


def _banner(loaded: _Loaded) -> str:
    """Return the headline that both shipped dashboards show."""
    headlines = set()
    for name in ("cards/alert_status_card.yaml", "dashboard_emergency_map.yaml"):
        (template,) = _banner_templates(yaml.safe_load((EXAMPLES / name).read_text()))
        for suffix, (platform, key) in _ENTITIES.items():
            template = template.replace(
                f"{platform}.abc_emergency_your_zone_{suffix}", loaded.entity_id(platform, key)
            )
        rendered = str(Template(template, loaded.hass).async_render(parse_result=False))
        headlines.add(
            next(line.strip() for line in rendered.splitlines() if line.strip().startswith("## "))
        )
    (headline,) = headlines
    return headline


def _tiered(card: dict[str, Any], text: str) -> dict[str, Any]:
    """Give a synthetic card an explicitly issued warning tier."""
    card["alertLevelInfoPrepared"]["text"] = text
    return card


@pytest.mark.parametrize("mode", BOTH_MODES)
async def test_covering_untiered_extreme_alone_is_an_active_incident(
    hass: HomeAssistant, mode: str
) -> None:
    """The banner is never an all-clear and claims no official tier."""
    loaded = await _load(hass, mode, _feed(_card("COVER", covering=True)))

    assert _banner(loaded) == "## ACTIVE INCIDENT"


@pytest.mark.parametrize("mode", BOTH_MODES)
async def test_covering_issued_advice_keeps_its_advice_banner(
    hass: HomeAssistant, mode: str
) -> None:
    """An issued tier is never reported as unconfirmed."""
    card = _tiered(_card("COVER", covering=True), "Advice")
    loaded = await _load(hass, mode, _feed(card))

    assert _banner(loaded) == "## ADVICE"


@pytest.mark.parametrize("mode", BOTH_MODES)
@pytest.mark.parametrize(
    ("text", "hazard", "expected"),
    [("Watch and Act", "severe", "## WATCH AND ACT"), ("Advice", "moderate", "## ADVICE")],
)
async def test_covering_incident_does_not_hide_a_nearby_official_warning(
    hass: HomeAssistant, mode: str, text: str, hazard: str, expected: str
) -> None:
    """The confirmed action of a nearby warning stays on the banner."""
    near = _tiered(_card("NEAR", hazard=hazard, covering=False, centre=NEAR), text)
    loaded = await _load(hass, mode, _feed(_card("COVER", covering=True), near))

    assert _banner(loaded) == expected
