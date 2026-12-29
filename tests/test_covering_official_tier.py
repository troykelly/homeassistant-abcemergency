"""The highest official tier includes warnings that cover the location (#482)."""

from __future__ import annotations

from pathlib import Path

import pytest

from .test_covering_counts import _cover
from .test_diagnostics_coverage import MALFORMED
from .test_light_and_all_clear_automations import _FIX, _PERSON, _Scenario, hass_storage, scenario
from .test_notification_incident import _emergency, _response

__all__ = ["hass_storage", "scenario"]

BOTH = pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)


def _near(tier: str, level: str, incident_id: str = "near") -> dict[str, object]:
    record = _emergency(incident_id, "Local", "Bushfire", level, tier, _FIX["latitude"])
    record["geometry"] = {"type": "Point", "coordinates": [_FIX["longitude"], _FIX["latitude"]]}
    return record


def _tier(run: _Scenario) -> str:
    return run.state("sensor", "highest_official_warning_tier")


@BOTH
@pytest.mark.parametrize("nearby", [False, True])
async def test_distant_covering_tier_is_the_highest(scenario: _Scenario, nearby: bool) -> None:
    """A nearby Advice cannot hide an Emergency Warning area over the location."""
    others = [_near("Advice", "moderate")] if nearby else []
    await scenario.poll(_response(_cover(), *others))
    assert not scenario.coordinator.data.feed_incomplete
    assert scenario.coordinator.data.nearby_count == len(others)
    assert _tier(scenario) == "Emergency Warning"
    await scenario.poll(_response(*others))
    assert _tier(scenario) == ("Advice" if nearby else "unknown")


@BOTH
async def test_nearby_tier_still_counts(scenario: _Scenario) -> None:
    """A higher nearby warning stays the highest beside a lower covering one."""
    await scenario.poll(_response(_cover("Advice", "moderate"), _near("Emergency", "extreme")))
    assert _tier(scenario) == "Emergency Warning"


@BOTH
@pytest.mark.parametrize("reverse", [False, True])
async def test_lower_report_with_the_same_id_does_not_hide_the_tier(
    scenario: _Scenario, reverse: bool
) -> None:
    reports = [_cover(), _near("Advice", "moderate", "cover")]
    await scenario.poll(_response(*(reports[::-1] if reverse else reports)))
    assert scenario.coordinator.data.conflicting_source_ids == {"cover"}
    assert _tier(scenario) == "Emergency Warning"


@BOTH
async def test_hazard_severity_is_never_a_tier(scenario: _Scenario) -> None:
    """An extreme hazard over the location has no official tier."""
    await scenario.poll(_response(_cover("", "extreme")))
    assert scenario.state("sensor", "highest_hazard_severity") == "extreme"
    assert _tier(scenario) == "unknown"


@BOTH
async def test_gap_keeps_the_tier_until_a_complete_miss(scenario: _Scenario) -> None:
    await scenario.poll(_response(_cover()))
    await scenario.poll(_response(MALFORMED))
    assert scenario.coordinator.data.feed_incomplete
    assert _tier(scenario) == "Emergency Warning"
    if scenario.coordinator.instance_type == "person":
        scenario.hass.states.async_set(_PERSON, "unavailable")
        await scenario.poll(_response(_cover()))
        assert _tier(scenario) == "unavailable"
        scenario.hass.states.async_set(_PERSON, "home", _FIX)
        await scenario.poll(_response(_cover()))
        assert _tier(scenario) == "Emergency Warning"
    await scenario.poll(_response())
    assert _tier(scenario) == "unknown"


def test_guide_describes_the_sensor() -> None:
    guide = (Path(__file__).parents[1] / "docs/entities.md").read_text(encoding="utf-8")
    section = guide.split("#### highest_official_warning_tier", 1)[1].split("\n#### ", 1)[0]
    assert "cover the location" in section and "hazard severity" in section
    assert "`unknown`" in section and "never an all-clear" in section
