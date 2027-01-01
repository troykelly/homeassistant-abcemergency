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
from .test_issue253_data_check import Feed, _entry, _find, _refresh, _setup, feed
from .test_light_and_all_clear_automations import _FIX, _PERSON, _Scenario, hass_storage, scenario
from .test_notification_incident import _emergency, _response
from .test_person_polygon_acceptance import _distant_cover

__all__ = ["feed", "hass_storage", "scenario"]

ROOT = Path(__file__).parents[1]
PREFIX = "abc_emergency_your_zone_"
SOURCE = "**Check official warnings now.** [ABC Emergency](https://www.abc.net.au/emergency)"
QUIET = "NO INCIDENTS LISTED NEAR OR COVERING THIS LOCATION"
STATE_QUIET = "NO INCIDENTS LISTED IN THIS STATE"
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
    if UNCONFIRMED in text:
        assert text.startswith(SOURCE)
        assert all(head.endswith(UNCONFIRMED) for head in _heads(text))
        assert not any(
            order in text
            for order in (
                "Take immediate action.",
                "Take action now.",
                "Stay informed.",
                "Check the source instructions now.",
            )
        )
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
    await _poll(scenario, _distant_cover(), _record(tier, severity))
    _project(scenario)
    check = _alias("sensor", "data_check")
    warning_state = hass.states.get(_alias("sensor", "warning_state"))
    assert warning_state is not None and warning_state.attributes["feed_complete"] is True
    assert hass.states.is_state(check, "complete")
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

    await _poll(scenario, MALFORMED)
    _project(scenario)
    partial = _render(hass)
    assert partial.startswith(SOURCE)
    assert _heads(partial) == [heading + UNCONFIRMED for heading in expected]
    assert order not in partial

    await _poll(scenario, _record(tier, severity))
    _project(scenario)
    assert hass.states.is_state(check, "complete")
    tier_only = _render(hass)
    assert _heads(tier_only) == [tier.upper()]
    assert order in tier_only


@pytest.mark.parametrize("scenario", ["person"], indirect=True)
async def test_person_empty_then_location_lost(scenario: _Scenario) -> None:
    """A verified empty check differs from missing GPS, even with a retained warning."""
    hass = scenario.hass
    await _poll(scenario)
    _project(scenario)
    assert hass.states.is_state(_alias("sensor", "data_check"), "complete")
    quiet = _render(hass)
    assert _heads(quiet) == [QUIET]
    assert "This does not confirm that you are safe." in quiet

    await _poll(scenario, _record(TIERS[0], "extreme"))
    hass.states.async_set(_PERSON, "unavailable")
    await _poll(scenario)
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


def _verified(*records: dict[str, object]) -> dict[str, object]:
    """Supply acquisition metadata for the one state monitored by the synthetic fix."""
    return _response(*records) | {"stateName": "vic", "stateCount": len(records)}


async def _poll(scenario: _Scenario, *records: dict[str, object]) -> None:
    def answer(state: str) -> dict[str, object]:
        return _verified(*records) if state == "vic" else _verified() | {"stateName": state}

    scenario.client.async_get_emergencies_by_state.side_effect = answer
    await scenario.poll(_response())


def _overlap() -> dict[str, object]:
    record = _record(TIERS[0], "extreme")
    record["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            record["geometry"],
            cast(dict[str, list[object]], _distant_cover()["geometry"])["geometries"][1],
        ],
    }
    return record


@pytest.mark.parametrize("scenario", ["zone", "person"], indirect=True)
async def test_overlap_projections(scenario: _Scenario) -> None:
    """One warning can appear in both lists without being two distinct incidents."""
    hass = scenario.hass
    record = _overlap()
    await _poll(scenario, record)
    _project(scenario)
    assert scenario.state("sensor", "data_check") == "complete"
    total = hass.states.get(_alias("sensor", "total_incidents"))
    inside = hass.states.get(_alias("binary_sensor", "inside_emergency_zone"))
    assert total is not None and inside is not None
    (near,) = total.attributes["incidents"]
    (cover,) = inside.attributes["incidents"]
    assert near["id"] == cover["id"] == record["id"]
    assert near["official_warning_tier"] == cover["official_warning_tier"] == TIERS[0]
    assert near["hazard_severity"] == cover["hazard_severity"] == "extreme"
    assert near["warning_freshness"] == cover["warning_freshness"] == "current"
    current = _render(hass)
    assert _heads(current) == [TIERS[0].upper()]
    assert "Take immediate action." in current

    for entity in (total, inside):
        for rows in (
            [near, near],
            [{**near, "warning_freshness": "stale"}],
            [{**near, "hazard_severity": "severe"}],
            [{**near, "official_warning_tier": None}],
            [{**near, "official_warning_tier": "Advice"}],
        ):
            hass.states.async_set(
                entity.entity_id, entity.state, {**entity.attributes, "incidents": rows}
            )
            if len(rows) == 2:
                # Keep per-list counts consistent to isolate duplicate-ID rejection.
                warning_id = _alias("sensor", "warning_state")
                warning = hass.states.get(warning_id)
                assert warning is not None
                count = "nearby_count" if entity is total else "inside_count"
                hass.states.async_set(warning_id, warning.state, {**warning.attributes, count: 2})
                if entity is inside:
                    for original in (inside.entity_id, total.entity_id):
                        aliased = hass.states.get(original)
                        assert aliased is not None
                        hass.states.async_set(
                            aliased.entity_id,
                            aliased.state,
                            {**aliased.attributes, "containing_count": 2},
                        )
            uncertain = _render(hass)
            assert _heads(uncertain)[0] == TIERS[0].upper() + UNCONFIRMED
            assert "for this hazard" not in uncertain
            _project(scenario)

    await _poll(scenario, MALFORMED)
    _project(scenario)
    assert scenario.state("sensor", "data_check") == "incomplete"
    assert _heads(_render(hass)) == [TIERS[0].upper() + UNCONFIRMED]

    await _poll(scenario)
    conflict = dict(
        record, alertLevelInfoPrepared={"text": "Advice", "level": "moderate", "style": "moderate"}
    )
    await _poll(scenario, record, conflict)
    _project(scenario)
    assert scenario.coordinator.data.conflicting_source_ids == {record["id"]}
    assert scenario.state("sensor", "data_check") == "incomplete"
    text = _render(hass)
    assert _heads(text) == [TIERS[0].upper() + UNCONFIRMED]
    assert "for this hazard" not in text


@pytest.mark.parametrize("scenario", ["zone"], indirect=True)
@pytest.mark.parametrize("bad", ["unknown", "unavailable"])
@pytest.mark.parametrize("key", ["active_alert", *FLAGS, "highest_hazard_severity"])
async def test_single_fault_on_verified_empty(scenario: _Scenario, key: str, bad: str) -> None:
    """Even one unavailable switch or severity invalidates the empty projection."""
    hass = scenario.hass
    await _poll(scenario)
    _project(scenario)
    assert _heads(_render(hass)) == [QUIET]
    alias = _alias("sensor" if key == "highest_hazard_severity" else "binary_sensor", key)
    # HA unknown is the normal empty severity, unlike a missing entity.
    if key == "highest_hazard_severity" and bad == "unknown":
        hass.states.async_remove(alias)
    else:
        hass.states.async_set(alias, bad)
    assert _heads(_render(hass)) == [UNKNOWN]


@pytest.mark.parametrize("scenario", ["zone"], indirect=True)
@pytest.mark.parametrize("check", ["stale", "failed"])
async def test_bad_check_with_recent_timestamp(scenario: _Scenario, check: str) -> None:
    """A recent success cannot override a failed or stale Data Check."""
    hass = scenario.hass
    for records in ([], [_record(TIERS[0], "extreme")]):
        await _poll(scenario, *records)
        _project(scenario)
        assert _heads(_render(hass)) == ([TIERS[0].upper()] if records else [QUIET])
        hass.states.async_set(_alias("sensor", "data_check"), check)
        text = _render(hass)
        assert text.startswith(SOURCE)
        assert _heads(text) == ([TIERS[0].upper() + UNCONFIRMED] if records else [UNKNOWN])
        assert ("out of date" if check == "stale" else "last check failed") in text


@pytest.mark.parametrize("scenario", ["zone", "person"], indirect=True)
@pytest.mark.parametrize("tier", ["Advice", "Watch and Act"])
async def test_distant_tiered_cover(scenario: _Scenario, tier: str) -> None:
    """A covering warning is not an untiered extreme even when no centre is nearby."""
    record = _distant_cover()
    record["alertLevelInfoPrepared"] = {"text": tier, "level": "extreme", "style": "extreme"}
    await _poll(scenario, record)
    _project(scenario)
    assert scenario.state("sensor", "incidents_nearby") == "0"
    assert scenario.state("binary_sensor", "inside_polygon") == "on"
    assert scenario.state("sensor", "highest_hazard_severity") == "extreme"
    text = _render(scenario.hass)
    assert _heads(text) == [tier.upper()]
    assert "for this hazard" not in text


async def test_state_current_and_quiet(
    hass: HomeAssistant, feed: Feed, enable_custom_integrations: None
) -> None:
    """A real State entry needs neither GPS nor a containing list."""
    entry = _entry("state")
    await _setup(hass, entry)
    for records in ([], [_ordinary("distant")], [_record(TIERS[0], "extreme")]):
        feed.answers["nsw"] = _verified(*records) | {"stateName": "nsw"}
        await _refresh(hass, entry)
        assert _find(hass, entry, "data_check").state == "complete"
        for domain, keys in KEYS.items():
            for suffix, key in keys.items():
                if key in ("warning_state", "inside_polygon", "nearest_incident"):
                    continue
                state = _find(hass, entry, key, domain)
                hass.states.async_set(_alias(domain, suffix), state.state, state.attributes)
        heading = (
            TIERS[0].upper()
            if records and records[0]["id"] == TIERS[0]
            else "INCIDENT REPORTED"
            if records
            else STATE_QUIET
        )
        text = _render(hass)
        assert _heads(text) == [heading]
        assert ("Take immediate action." in text) is (heading == TIERS[0].upper())


def _ordinary(place: str) -> dict[str, object]:
    incident = _record("Information", "minor")
    if place != "nearby":
        point = {"type": "Point", "coordinates": [_FIX["longitude"], _FIX["latitude"] + 3.6]}
        incident["geometry"] = (
            point
            if place == "distant"
            else {
                "type": "GeometryCollection",
                "geometries": [
                    point,
                    cast(dict[str, list[object]], _distant_cover()["geometry"])["geometries"][1],
                ],
            }
        )
    return incident


@pytest.mark.parametrize("scenario", ["zone", "person"], indirect=True)
@pytest.mark.parametrize("place", ["distant", "nearby", "covering", "empty", "distant-warning"])
async def test_local_distance_scope(scenario: _Scenario, place: str) -> None:
    """State totals cannot stand in for either local projection."""
    hass = scenario.hass
    records = [] if place == "empty" else [_ordinary(place)]
    if place == "distant-warning":
        records[0]["geometry"] = _ordinary("distant")["geometry"]
        records[0]["alertLevelInfoPrepared"] = {
            "text": TIERS[0],
            "level": "extreme",
            "style": "extreme",
        }
    await _poll(scenario, *records)
    _project(scenario)
    assert scenario.state("sensor", "data_check") == "complete"
    assert scenario.state("sensor", "incidents_total") == str(len(records))
    assert scenario.state("sensor", "incidents_nearby") == ("1" if place == "nearby" else "0")
    assert scenario.state("binary_sensor", "inside_polygon") == (
        "on" if place == "covering" else "off"
    )
    text = _render(hass)
    if place in ("nearby", "covering"):
        assert _heads(text) == ["INCIDENT REPORTED"]
    else:
        assert _heads(text) == [QUIET]
        assert "This does not confirm that you are safe." in text
        total = _alias("sensor", "total_incidents")
        snapshot = hass.states.get(total)
        assert snapshot is not None
        for missing in ("unknown", "unavailable", "-1", "not-a-count"):
            hass.states.async_set(total, missing, snapshot.attributes)
            assert _heads(_render(hass)) == [UNKNOWN]
        hass.states.async_set(total, snapshot.state, {})
        assert _heads(_render(hass)) == [UNKNOWN]
