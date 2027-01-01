"""Render both published #179 status bodies against offline Home Assistant states."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import cast

import pytest
import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

from .test_diagnostics_coverage import MALFORMED
from .test_light_and_all_clear_automations import _FIX, _PERSON, _Scenario, hass_storage, scenario
from .test_notification_incident import _emergency, _response
from .test_person_polygon_acceptance import _distant_cover

__all__ = ["hass_storage", "scenario"]

ROOT = Path(__file__).parents[1]
PREFIX = "abc_emergency_your_zone_"
SOURCE = "**Check official warnings now.** [ABC Emergency](https://www.abc.net.au/emergency)"
QUIET = "NOTHING LISTED IN THE LAST CHECK"
UNKNOWN = "STATUS UNKNOWN"
EXTREME = "URGENT: EXTREME HAZARD"
UNCONFIRMED = " reported — current status unconfirmed"
TIERS = ("Emergency Warning", "Watch and Act", "Advice")
FLAGS = ("emergency_warning", "watch_and_act", "advice")
KEYS = {
    "sensor": {
        "total_incidents": "incidents_total",
        **{
            k: k
            for k in (
                "warning_state",
                "data_check",
                "last_successful_feed_check",
                "nearest_incident",
                "highest_hazard_severity",
                "highest_official_warning_tier",
            )
        },
    },
    "binary_sensor": {
        "inside_emergency_zone": "inside_polygon",
        **{k: k for k in ("active_alert", *FLAGS)},
    },
}


def _status_stacks() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    standalone = yaml.safe_load((ROOT / "examples/cards/alert_status_card.yaml").read_text())
    dashboard = yaml.safe_load((ROOT / "examples/dashboard_emergency_map.yaml").read_text())
    overview = next(view for view in dashboard["views"] if view.get("path") == "overview")
    stack = next(card for card in overview["cards"] if card["type"] == "vertical-stack")
    return standalone["cards"], stack["cards"]


def test_status_stacks_have_no_tiles() -> None:
    """Neither status stack can display a competing Safe or Off indicator."""
    for cards in _status_stacks():
        assert [card["type"] for card in cards] == ["markdown"]


def _render(hass: HomeAssistant) -> str:
    results = [
        str(
            Template(cast(str, cards[0]["content"]), hass).async_render(
                parse_result=False,
                strict=True,
            )
        ).strip()
        for cards in _status_stacks()
    ]
    assert results[0] == results[1]
    text = results[0]
    assert text.count(SOURCE) == 1
    assert not re.search(r"all[ -]clear|no active alerts|nearest:|\bNone\b", text, re.I)
    return text


def _heads(text: str) -> list[str]:
    return re.findall(r"^## (.+)$", text, re.M)


def _alias(domain: str, suffix: str) -> str:
    return f"{domain}.{PREFIX}{suffix}"


def _project(scenario: _Scenario) -> None:
    """Copy real entity states into the IDs that the published templates expect."""
    for domain, keys in KEYS.items():
        for suffix, key in keys.items():
            entity = scenario.hass.states.get(scenario.entity(domain, key))
            assert entity is not None
            scenario.hass.states.async_set(_alias(domain, suffix), entity.state, entity.attributes)


def _record(tier: str, severity: str) -> dict[str, object]:
    record = _emergency(
        tier, "Synthetic nearby headline", "Bushfire", severity, tier, _FIX["latitude"]
    )
    record["geometry"] = {"type": "Point", "coordinates": [_FIX["longitude"], _FIX["latitude"]]}
    return record


@pytest.mark.parametrize("scenario", ["zone", "person"], indirect=True)
@pytest.mark.parametrize(
    ("tier", "severity", "order"),
    zip(
        TIERS,
        ("extreme", "severe", "moderate"),
        ("Take immediate action.", "Take action now.", "Stay informed."),
        strict=True,
    ),
)
async def test_official_tier_and_distant_untiered_extreme(
    scenario: _Scenario,
    tier: str,
    severity: str,
    order: str,
) -> None:
    """A distant covering hazard does not erase a separate official tier or vice versa."""
    hass = scenario.hass
    await scenario.poll(_response(_distant_cover(), _record(tier, severity)))
    _project(scenario)
    check = _alias("sensor", "data_check")
    warning_state = hass.states.get(_alias("sensor", "warning_state"))
    assert warning_state is not None and warning_state.attributes["feed_complete"] is True
    # The narrow poll fixture does not prove acquisition coverage. Simulate that
    # separate complete signal without changing the actual incident projections.
    hass.states.async_set(check, "complete")
    expected = [tier.upper(), EXTREME] if tier == TIERS[0] else [EXTREME, tier.upper()]
    current = _render(hass)
    assert _heads(current) == expected
    assert order in current
    assert "Check the source instructions now." in current
    assert "No official warning level confirmed for this hazard." in current
    assert "Synthetic nearby headline" not in current and "Large area" not in current

    timestamp = _alias("sensor", "last_successful_feed_check")
    hass.states.async_set(timestamp, (dt_util.utcnow() - timedelta(minutes=20)).isoformat())
    stale = _render(hass)
    assert stale.startswith(SOURCE)
    assert _heads(stale) == [heading + UNCONFIRMED for heading in expected]
    assert "out of date" in stale and order not in stale

    await scenario.poll(_response(MALFORMED))
    _project(scenario)
    partial = _render(hass)
    assert partial.startswith(SOURCE)
    assert _heads(partial) == [heading + UNCONFIRMED for heading in expected]
    assert order not in partial

    await scenario.poll(_response(_record(tier, severity)))
    _project(scenario)
    hass.states.async_set(check, "complete")
    tier_only = _render(hass)
    assert _heads(tier_only) == [tier.upper()]
    assert order in tier_only


@pytest.mark.parametrize("scenario", ["person"], indirect=True)
async def test_person_empty_then_location_lost(scenario: _Scenario) -> None:
    """A verified empty check differs from missing GPS, even with a retained warning."""
    hass = scenario.hass
    await scenario.poll(_response())
    _project(scenario)
    hass.states.async_set(_alias("sensor", "data_check"), "complete")
    quiet = _render(hass)
    assert _heads(quiet) == [QUIET]
    assert "This does not confirm that you are safe." in quiet

    await scenario.poll(_response(_record(TIERS[0], "extreme")))
    hass.states.async_set(_PERSON, "unavailable")
    await scenario.poll(_response())
    _project(scenario)
    lost = _render(hass)
    assert lost.startswith(SOURCE)
    assert _heads(lost) == [TIERS[0].upper() + UNCONFIRMED]
    assert "could not check the monitored location" in lost
    assert "Take immediate action." not in lost


async def test_state_entry_reads_untiered_extreme_from_total_incidents(hass: HomeAssistant) -> None:
    """State entries have a total list but no containment or distance entities."""
    _set_binary(hass, {"active_alert": "on", "advice": "on"})
    hass.states.async_set(
        _alias("sensor", "total_incidents"),
        "2",
        {
            "inside_polygon": None,
            "containing_count": None,
            "incidents": [
                {"id": "extreme", "hazard_severity": "extreme", "official_warning_tier": None},
                {"id": "advice", "hazard_severity": "moderate", "official_warning_tier": "Advice"},
            ],
        },
    )
    text = _render(hass)
    assert _heads(text) == [EXTREME + UNCONFIRMED, "ADVICE" + UNCONFIRMED]
    assert "No official warning level confirmed for this hazard." in text


def _set_binary(hass: HomeAssistant, values: Mapping[str, str]) -> None:
    for suffix, value in values.items():
        hass.states.async_set(_alias("binary_sensor", suffix), value)


@pytest.mark.parametrize("bad", ["missing", "unknown", "unavailable"])
async def test_missing_evidence_is_not_a_quiet_check(hass: HomeAssistant, bad: str) -> None:
    """Unproved coverage must not look quiet, even with all switches off."""
    _set_binary(hass, dict.fromkeys((*FLAGS, "active_alert"), "off"))
    if bad != "missing":
        hass.states.async_set(_alias("sensor", "highest_hazard_severity"), bad)
    text = _render(hass)
    assert text.startswith(SOURCE)
    assert _heads(text) == [UNKNOWN]


@pytest.mark.parametrize("index", range(3))
async def test_cumulative_flags_report_only_highest_known_tier(
    hass: HomeAssistant, index: int
) -> None:
    """Lower cumulative flags are not evidence of additional separate warnings."""
    _set_binary(hass, {key: "on" if n >= index else "off" for n, key in enumerate(FLAGS)})
    text = _render(hass)
    assert text.startswith(SOURCE)
    assert _heads(text) == [TIERS[index].upper() + UNCONFIRMED]


@pytest.mark.parametrize("rows", [None, [], [{"hazard_severity": "extreme"}]])
async def test_extreme_without_clear_tier_evidence(hass: HomeAssistant, rows: object) -> None:
    """Extreme stays visible without inventing an untiered incident from ambiguous data."""
    _set_binary(hass, {"active_alert": "on", "advice": "on"})
    hass.states.async_set(_alias("sensor", "highest_hazard_severity"), "extreme")
    hass.states.async_set(_alias("sensor", "total_incidents"), "1", {"incidents": rows})
    text = _render(hass)
    assert _heads(text) == [EXTREME + UNCONFIRMED, "ADVICE" + UNCONFIRMED]
    assert "link to a warning are uncertain" in text
    assert "for this hazard" not in text


async def test_incident_without_tier_or_extreme(hass: HomeAssistant) -> None:
    """A positive alert switch without details still reports an incident."""
    _set_binary(hass, {"active_alert": "on", "watch_and_act": "unavailable"})
    assert _heads(_render(hass)) == ["INCIDENT" + UNCONFIRMED]
