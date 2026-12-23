"""Native #278 acceptance for hazards that cover a location from a distant centre."""

from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import async_capture_events

from .test_diagnostics_coverage import MALFORMED
from .test_light_and_all_clear_automations import (
    _FIX,
    _PERSON,
    _Scenario,
    hass_storage,
    scenario,
)
from .test_notification_incident import _emergency, _response

__all__ = ["hass_storage", "scenario"]


def test_entity_guide_explains_the_distant_centre_exception() -> None:
    """Do not describe proximity readings as complete coverage of a location."""
    guide = (Path(__file__).parents[1] / "docs/entities.md").read_text(encoding="utf-8")
    hazard = guide.split("#### highest_hazard_severity", 1)[1].split("\n#### ", 1)[0]
    assert "Zone and Person" in hazard and "cover the location" in hazard
    assert "Inside Emergency Zone" in hazard and "not proof of safety" in hazard
    active = guide.split("### active_alert", 1)[1].split("### emergency_warning", 1)[0]
    person_mode = active.split("- **Person mode:**", 1)[1].split("\n", 1)[0]
    assert "inside any incident polygon" in person_mode
    assert "Never use OFF as an all-clear" in active
    hierarchy = guide.split("## Binary Sensor Hierarchy", 1)[1].split("| Scenario", 1)[0]
    assert "nearby" in hierarchy and "all four" not in hierarchy


def _distant_cover() -> dict[str, object]:
    """An untiered extreme area over the fix, with its centre outside the radius."""
    cover = _emergency("cover", "Large area", "Flood", "extreme", "", -35.0)
    cover["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [144.1, -35.0]},
            {
                "type": "Polygon",
                "coordinates": [[[143, -38], [145, -38], [145, -34], [143, -34], [143, -38]]],
            },
        ],
    }
    return cover


@pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)
@pytest.mark.parametrize("nearby", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
async def test_distant_untiered_extreme(scenario: _Scenario, nearby: bool, reverse: bool) -> None:
    """Keep proximity, containment, hazard and official tier separate through replacement."""
    hass = scenario.hass
    person = hass.states.get(_PERSON)
    assert person is not None
    entered = async_capture_events(hass, "abc_emergency_entered_polygon")
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    cover = _distant_cover()
    minor = _emergency("near", "Local incident", "Bushfire", "minor", "", _FIX["latitude"])
    minor["geometry"] = {"type": "Point", "coordinates": [_FIX["longitude"], _FIX["latitude"]]}
    far = _emergency("far", "Remote incident", "Bushfire", "minor", "", -35.0)
    far["geometry"] = {"type": "Point", "coordinates": [144.1, -35.0]}
    others = [minor if nearby else far]
    records = [cover, *others]
    if reverse:
        records.reverse()
    state = scenario.state
    await scenario.poll(_response(*others))
    assert state("binary_sensor", "active_alert") == ("on" if nearby else "off")
    observed = []
    for _ in range(2):
        await scenario.poll(_response(*records))
        assert not scenario.coordinator.data.feed_incomplete
        assert state("binary_sensor", "inside_polygon") == "on"
        assert state("sensor", "warning_state") == "inside"
        assert state("sensor", "incidents_nearby") == str(int(nearby))
        assert state("sensor", "highest_official_warning_tier") == "unknown"
        for key in ("advice", "watch_and_act", "emergency_warning"):
            assert state("binary_sensor", key) == "off"
        inside = hass.states.get(scenario.entity("binary_sensor", "inside_polygon"))
        (incident,) = inside.attributes["incidents"]
        assert incident["id"] == "cover" and incident["hazard_severity"] == "extreme"
        assert incident["official_warning_tier"] is None
        observed.append(
            (state("binary_sensor", "active_alert"), state("sensor", "highest_hazard_severity"))
        )
        assert len(entered) == 1 and not exited
    await scenario.poll(_response(*others))
    assert state("binary_sensor", "inside_polygon") == "off"
    assert state("binary_sensor", "active_alert") == ("on" if nearby else "off")
    assert state("sensor", "highest_hazard_severity") == ("minor" if nearby else "unknown")
    assert len(entered) == len(exited) == 1
    assert hass.states.get(_PERSON) is person
    assert observed == [("on", "extreme")] * 2


@pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)
async def test_covering_hazard_is_kept_until_a_complete_miss(scenario: _Scenario) -> None:
    """A gap in the feed or the fix never lowers the alert or the hazard severity."""
    hass = scenario.hass
    state = scenario.state
    person = scenario.coordinator.instance_type == "person"

    def readings() -> tuple[str, str]:
        return state("binary_sensor", "active_alert"), state("sensor", "highest_hazard_severity")

    assert readings() == ("off", "unknown")
    await scenario.poll(_response(_distant_cover()))
    assert readings() == ("on", "extreme")

    await scenario.poll(_response(MALFORMED))
    assert scenario.coordinator.data.feed_incomplete
    assert readings() == ("on", "extreme")

    if person:
        hass.states.async_set(_PERSON, "unavailable")
        await scenario.poll(_response())
        assert readings() == ("unavailable", "unavailable")
        hass.states.async_set(_PERSON, "home", _FIX)
        await scenario.poll(_response(_distant_cover()))
        assert readings() == ("on", "extreme")

    await scenario.poll(_response())
    assert not scenario.coordinator.data.feed_incomplete
    assert readings() == ("off", "unknown")


@pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)
@pytest.mark.parametrize("reverse", [False, True])
async def test_covering_extreme_is_not_hidden_by_a_report_with_the_same_id(
    scenario: _Scenario, reverse: bool
) -> None:
    """Read severity before one report per ID is chosen for display (#278)."""
    advice = _distant_cover()
    advice["alertLevelInfoPrepared"] = {"text": "Advice", "level": "moderate", "style": "moderate"}
    records = [_distant_cover(), advice]
    await scenario.poll(_response(*(records[::-1] if reverse else records)))
    data = scenario.coordinator.data
    assert data.conflicting_source_ids == {"cover"}
    (shown,) = data.containing_incidents
    assert shown.hazard_severity == "moderate" and shown.official_warning_tier == "Advice"
    assert scenario.state("sensor", "highest_hazard_severity") == "extreme"
