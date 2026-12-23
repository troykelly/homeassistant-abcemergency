"""Native #278 acceptance: run with --runxfail to expose the outstanding gaps."""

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
    assert "Zone and Person" in hazard and "nearby incidents" in hazard
    assert "`unknown` or `minor`" in hazard and "Inside Emergency Zone" in hazard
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


class PersonAggregationGap(AssertionError):
    """Only the known hazard severity gap, after Active Alert and all controls pass."""


@pytest.mark.parametrize(
    "scenario",
    [
        pytest.param(
            "person",
            marks=pytest.mark.xfail(
                strict=True,
                raises=PersonAggregationGap,
                reason="#278: radius-only Person hazard severity",
            ),
        ),
        "zone",
    ],
    indirect=True,
)
@pytest.mark.parametrize("nearby", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
async def test_distant_untiered_extreme(scenario: _Scenario, nearby: bool, reverse: bool) -> None:
    """Keep proximity, containment, hazard and official tier separate through replacement."""
    hass = scenario.hass
    person = hass.states.get(_PERSON)
    assert person is not None
    mode = scenario.coordinator.instance_type
    assert mode in {"zone", "person"}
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
    proximity = "minor" if nearby else "unknown"
    assert [active for active, _ in observed] == ["on", "on"]
    severities = [severity for _, severity in observed]
    if mode == "zone":
        # Preserve the existing Zone contract. Its hazard sensor is proximity-only.
        assert severities == [proximity] * 2
        return
    if severities == [proximity] * 2:
        raise PersonAggregationGap(f"Expected extreme while inside, got {severities}")
    assert severities == ["extreme"] * 2


async def test_person_active_alert_stays_on_until_a_complete_miss(scenario: _Scenario) -> None:
    """A gap in the feed or the fix is never reported as Active Alert off."""
    hass = scenario.hass
    state = scenario.state
    assert state("binary_sensor", "active_alert") == "off"
    await scenario.poll(_response(_distant_cover()))
    assert state("binary_sensor", "active_alert") == "on"

    await scenario.poll(_response(MALFORMED))
    assert scenario.coordinator.data.feed_incomplete
    assert state("binary_sensor", "active_alert") == "on"

    hass.states.async_set(_PERSON, "unavailable")
    await scenario.poll(_response())
    assert state("binary_sensor", "active_alert") == "unavailable"

    hass.states.async_set(_PERSON, "home", _FIX)
    await scenario.poll(_response(_distant_cover()))
    assert state("binary_sensor", "active_alert") == "on"

    await scenario.poll(_response())
    assert not scenario.coordinator.data.feed_incomplete
    assert state("binary_sensor", "active_alert") == "off"
