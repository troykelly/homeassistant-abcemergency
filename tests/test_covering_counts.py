"""Count sensors include covering warnings, and an unconfirmed 0 is unknown (#477).

Owner decisions (24 December 2026):

1. For Zone and Person entries the level counts (Emergency Warnings, Watch and
   Acts, Advices) and the type counts (Bushfires, Floods, Storms) count every
   incident that is nearby or whose area covers the location, each once.
   Nearby Incidents stays nearby-only, in its count and in its list.
2. A count reads ``0`` only after a complete check. An incomplete check shows
   a positive count but an unconfirmed ``0`` is ``unknown``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.models import EmergencyIncident

from .test_diagnostics_coverage import (
    LATITUDE,
    LONGITUDE,
    MALFORMED,
    _load,
    _person_entry,
    _place_person,
    _refresh,
    _zone_entry,
)
from .test_diagnostics_coverage import _emergency as _advice_card
from .test_diagnostics_coverage import _response as _nsw_response
from .test_distant_invalid_polygon import FAR, Ring, square
from .test_light_and_all_clear_automations import (
    _FIX,
    _PERSON,
    _Scenario,
    hass_storage,
    scenario,
)
from .test_notification_incident import _emergency, _response

__all__ = ["hass_storage", "scenario"]

COUNTS = (
    "incidents_total",
    "incidents_nearby",
    "bushfires",
    "floods",
    "storms",
    "emergency_warnings",
    "watch_and_acts",
    "advices",
)
STATE_COUNTS = tuple(key for key in COUNTS if key != "incidents_nearby")
LISTED = ("id", "headline", "official_warning_tier", "distance_km", "direction")
LISTED_FLAGS = ("contains_point", "has_polygon")
# A box over the fix. Its reported centre is about 234 km north, outside every radius.
_BOX = [[[143, -38], [145, -38], [145, -34], [143, -34], [143, -38]]]


def _cover(
    tier: str = "Emergency",
    level: str = "extreme",
    label: str = "Flood",
    incident_id: str = "cover",
) -> dict[str, Any]:
    """A warning whose area covers the fix while its centre is far outside the radius."""
    record = _emergency(incident_id, "Large area", label, level, tier, -35.0)
    record["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [144.1, -35.0]},
            {"type": "Polygon", "coordinates": _BOX},
        ],
    }
    return record


def _near(
    tier: str = "Advice", level: str = "moderate", label: str = "Flood", incident_id: str = "near"
) -> dict[str, Any]:
    """A point report at the fix: nearby, never covering."""
    record = _emergency(incident_id, "Nearby report", label, level, tier, _FIX["latitude"])
    record["geometry"] = {"type": "Point", "coordinates": [_FIX["longitude"], _FIX["latitude"]]}
    return record


def _near_and_covering() -> dict[str, Any]:
    """One report that is nearby and also covers the fix."""
    record = _emergency("both", "Local area", "Bushfire", "extreme", "Emergency", _FIX["latitude"])
    lon, lat = _FIX["longitude"], _FIX["latitude"]
    record["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [lon, lat]},
            {
                "type": "Polygon",
                "coordinates": [
                    [
                        [lon - 0.1, lat - 0.1],
                        [lon + 0.1, lat - 0.1],
                        [lon + 0.1, lat + 0.1],
                        [lon - 0.1, lat + 0.1],
                        [lon - 0.1, lat - 0.1],
                    ]
                ],
            },
        ],
    }
    return record


def _counts(run: _Scenario) -> dict[str, str]:
    return {key: run.state("sensor", key) for key in COUNTS}


def _attributes(run: _Scenario, key: str) -> dict[str, Any]:
    state = run.hass.states.get(run.entity("sensor", key))
    assert state is not None
    return dict(state.attributes)


def _listed_ids(run: _Scenario, key: str) -> list[str]:
    return [incident["id"] for incident in _attributes(run, key)["incidents"]]


ZERO = dict.fromkeys(COUNTS, "0")


def _expect(**changes: str) -> dict[str, str]:
    return {**ZERO, **changes}


@pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)
async def test_distant_covering_warning_is_counted(scenario: _Scenario) -> None:
    """A covering Emergency Warning counts in its level and type, not in Nearby Incidents."""
    await scenario.poll(_response(_cover()))
    assert not scenario.coordinator.data.feed_incomplete
    assert scenario.state("binary_sensor", "emergency_warning") == "on"
    assert _counts(scenario) == _expect(incidents_total="1", floods="1", emergency_warnings="1")
    for key in ("floods", "emergency_warnings"):
        attributes = _attributes(scenario, key)
        (incident,) = attributes["incidents"]
        assert incident["id"] == "cover" and incident["contains_point"] is True
        assert incident["official_warning_tier"] == "Emergency Warning"
        assert incident["has_polygon"] is True and incident["distance_km"] > 200
        assert len(attributes["entity_ids"]) == 1
        assert attributes["containing_count"] == 1
    # Nearby Incidents stays nearby-only, in its count and in its list.
    nearby = _attributes(scenario, "incidents_nearby")
    assert nearby["incidents"] == [] and nearby["entity_ids"] == []
    assert _listed_ids(scenario, "advices") == [] and _listed_ids(scenario, "storms") == []


@pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)
async def test_nearby_and_covering_incident_counts_once(scenario: _Scenario) -> None:
    """One report that is nearby and covering, and its exact repeat, count once."""
    record = _near_and_covering()
    await scenario.poll(_response(record, dict(record)))
    assert not scenario.coordinator.data.feed_incomplete
    assert _counts(scenario) == _expect(
        incidents_total="1", incidents_nearby="1", bushfires="1", emergency_warnings="1"
    )
    assert _listed_ids(scenario, "emergency_warnings") == ["both"]
    assert _listed_ids(scenario, "bushfires") == ["both"]
    assert _listed_ids(scenario, "incidents_nearby") == ["both"]


@pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)
async def test_untiered_covering_extreme_is_not_an_emergency_warning(scenario: _Scenario) -> None:
    """Levels come only from the published tier, never from hazard severity."""
    await scenario.poll(_response(_cover(tier="", level="extreme")))
    assert not scenario.coordinator.data.feed_incomplete
    assert _counts(scenario) == _expect(incidents_total="1", floods="1")
    assert scenario.state("sensor", "highest_hazard_severity") == "extreme"


@pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)
@pytest.mark.parametrize("covering_tier", ["Emergency", "Advice"])
@pytest.mark.parametrize("reverse", [False, True])
async def test_reports_sharing_an_id_count_once_at_the_higher_tier(
    scenario: _Scenario, covering_tier: str, reverse: bool
) -> None:
    """A lower report with the same ID never hides a covering Emergency Warning.

    Two different reports under one ID make the check incomplete (#282), so the
    tier that loses reads ``unknown``, not ``0``.
    """
    levels = {"Emergency": "extreme", "Advice": "moderate"}
    nearby_tier = "Advice" if covering_tier == "Emergency" else "Emergency"
    records = [
        _cover(tier=covering_tier, level=levels[covering_tier], incident_id="same"),
        _near(tier=nearby_tier, level=levels[nearby_tier], incident_id="same"),
    ]
    await scenario.poll(_response(*(records[::-1] if reverse else records)))
    data = scenario.coordinator.data
    assert data.feed_incomplete and data.conflicting_source_ids == {"same"}
    assert _counts(scenario) == {
        "incidents_total": "1",
        "incidents_nearby": "1",
        "bushfires": "unknown",
        "floods": "1",
        "storms": "unknown",
        "emergency_warnings": "1",
        "watch_and_acts": "unknown",
        "advices": "unknown",
    }
    (shown,) = _attributes(scenario, "emergency_warnings")["incidents"]
    assert shown["id"] == "same" and shown["official_warning_tier"] == "Emergency Warning"
    assert shown["contains_point"] is (covering_tier == "Emergency")
    assert _attributes(scenario, "advices")["incidents"] == []
    assert scenario.state("binary_sensor", "emergency_warning") == "on"


@pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)
async def test_covering_warning_kept_through_a_gap_until_a_complete_miss(
    scenario: _Scenario,
) -> None:
    """After an incomplete check the covering warning stays counted; a complete miss clears it."""
    hass = scenario.hass
    await scenario.poll(_response(_cover()))
    expected = _expect(incidents_total="1", floods="1", emergency_warnings="1")
    assert _counts(scenario) == expected

    await scenario.poll(_response(MALFORMED))
    assert scenario.coordinator.data.feed_incomplete
    gap = {key: "unknown" if value == "0" else value for key, value in expected.items()}
    assert _counts(scenario) == gap
    assert _listed_ids(scenario, "emergency_warnings") == ["cover"]

    if scenario.coordinator.instance_type == "person":
        hass.states.async_set(_PERSON, "unavailable")
        await scenario.poll(_response())
        assert set(_counts(scenario).values()) == {"unavailable"}
        hass.states.async_set(_PERSON, "home", _FIX)
        await scenario.poll(_response(_cover()))
        assert _counts(scenario) == expected

    await scenario.poll(_response())
    assert not scenario.coordinator.data.feed_incomplete
    assert _counts(scenario) == ZERO
    assert _listed_ids(scenario, "emergency_warnings") == []


@pytest.mark.parametrize("scenario", ["person"], indirect=True)
@pytest.mark.parametrize("complete", [False, True])
async def test_person_who_moves_out_of_the_area_is_not_counted(
    scenario: _Scenario, complete: bool
) -> None:
    """A warning that covered the old fix is not kept for a new fix outside its area."""
    hass = scenario.hass
    await scenario.poll(_response(_cover()))
    assert scenario.state("sensor", "emergency_warnings") == "1"
    # North of the box and about 167 km from its centre: neither covering nor nearby.
    hass.states.async_set(_PERSON, "home", {"latitude": -33.5, "longitude": 144.1})
    await scenario.poll(_response(_cover()) if complete else _response(MALFORMED, _cover()))
    assert not scenario.coordinator.data.inside_polygon
    readings = _counts(scenario)
    assert readings["incidents_total"] == "1"
    blank = "0" if complete else "unknown"
    assert {key: value for key, value in readings.items() if key != "incidents_total"} == {
        key: blank for key in COUNTS if key != "incidents_total"
    }
    assert _listed_ids(scenario, "emergency_warnings") == []


@pytest.mark.parametrize("scenario", ["person"], indirect=True)
async def test_person_abroad_then_back_inside_the_area(scenario: _Scenario) -> None:
    """Abroad nothing is checked; on return a complete check counts the covering warning."""
    hass = scenario.hass
    await scenario.poll(_response(_cover()))
    hass.states.async_set(_PERSON, "not_home", {"latitude": 51.5, "longitude": -0.12})
    await scenario.poll(_response(_cover()))
    assert set(_counts(scenario).values()) == {"unknown"}
    for key in COUNTS:
        attributes = _attributes(scenario, key)
        assert attributes["incidents"] == [] and attributes["entity_ids"] == []
    hass.states.async_set(_PERSON, "home", _FIX)
    await scenario.poll(_response(_cover()))
    assert _counts(scenario) == _expect(incidents_total="1", floods="1", emergency_warnings="1")


@pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)
async def test_unconfirmed_zero_is_unknown_and_keeps_its_attributes(scenario: _Scenario) -> None:
    """Unknown counts stay available with their lists; failures stay unavailable."""
    client = scenario.client.async_get_emergencies_by_state
    assert _counts(scenario) == ZERO

    await scenario.poll(_response(MALFORMED))
    assert set(_counts(scenario).values()) == {"unknown"}
    for key in COUNTS:
        attributes = _attributes(scenario, key)
        assert attributes["incidents"] == [] and attributes["entity_ids"] == []

    await scenario.poll(_response(MALFORMED, _near()))
    readings = _counts(scenario)
    assert readings == {
        **dict.fromkeys(COUNTS, "unknown"),
        "incidents_total": "1",
        "incidents_nearby": "1",
        "floods": "1",
        "advices": "1",
    }
    (incident,) = _attributes(scenario, "incidents_nearby")["incidents"]
    for field in LISTED:
        assert incident[field] is not None, field
    for field in LISTED_FLAGS:
        assert incident[field] is False, field
    assert len(_attributes(scenario, "incidents_nearby")["entity_ids"]) == 1
    assert _attributes(scenario, "bushfires")["incidents"] == []

    client.side_effect = ABCEmergencyConnectionError("synthetic")
    await scenario.poll(_response())
    assert set(_counts(scenario).values()) == {"unavailable"}
    client.side_effect = None

    await scenario.poll(_response())
    assert _counts(scenario) == ZERO


async def test_state_entry_unconfirmed_zero_is_unknown(hass: HomeAssistant) -> None:
    """State entries follow the same rule: a 0 needs a complete check."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
    )
    fetch = AsyncMock(return_value=_nsw_response())

    def readings() -> tuple[str, ...]:
        registry = er.async_get(hass)
        values: list[str] = []
        for key in STATE_COUNTS:
            entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
            assert entity_id is not None
            state = hass.states.get(entity_id)
            assert state is not None
            if state.state != "unavailable":
                assert isinstance(state.attributes["incidents"], list)
            values.append(state.state)
        return tuple(values)

    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = fetch
        await _load(hass, entry)
        assert readings() == ("0",) * len(STATE_COUNTS)
        fetch.return_value = _nsw_response(MALFORMED)
        await _refresh(hass, entry)
        assert readings() == ("unknown",) * len(STATE_COUNTS)
        fetch.return_value = _nsw_response(MALFORMED, _advice_card())
        await _refresh(hass, entry)
        assert readings() == ("1", "1", "unknown", "unknown", "unknown", "unknown", "1")
        fetch.side_effect = ABCEmergencyConnectionError("synthetic")
        await _refresh(hass, entry)
        assert readings() == ("unavailable",) * len(STATE_COUNTS)
        fetch.side_effect = None
        fetch.return_value = _nsw_response()
        await _refresh(hass, entry)
        assert readings() == ("0",) * len(STATE_COUNTS)


def _held(*rings: Ring) -> dict[str, object]:
    """An Advice bushfire whose reported centre is about 280 km east of the location."""
    card = _advice_card("BROKEN")
    card["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [LONGITUDE + 3, LATITUDE]},
            *({"type": "Polygon", "coordinates": [ring]} for ring in rings),
        ],
    }
    return card


@pytest.mark.parametrize("person", [False, True])
async def test_distant_self_intersecting_hold_keeps_the_count(
    hass: HomeAssistant, person: bool
) -> None:
    """A held boundary (#253) keeps a covering warning counted; a reload cannot show 0."""
    around = square(LONGITUDE - 0.05, LATITUDE - 0.05, 0.1)
    entry = _person_entry() if person else _zone_entry()
    if person:
        _place_person(hass, LATITUDE, LONGITUDE)
    fetch = AsyncMock(return_value=_nsw_response(_held(around)))

    def reading(key: str) -> str:
        entity_id = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_{key}"
        )
        assert entity_id is not None
        state = hass.states.get(entity_id)
        assert state is not None
        return state.state

    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = fetch
        await _load(hass, entry)
        assert (reading("advices"), reading("bushfires"), reading("incidents_nearby")) == (
            "1",
            "1",
            "0",
        )
        fetch.return_value = _nsw_response(_held(FAR))
        await _refresh(hass, entry)
        data = hass.data[DOMAIN][entry.entry_id].data
        assert data.polygon_rejected and data.feed_incomplete
        assert (reading("advices"), reading("bushfires"), reading("incidents_nearby")) == (
            "1",
            "1",
            "unknown",
        )
        # A reload forgets the snapshot. The hold keeps the check incomplete: never 0.
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.data[DOMAIN][entry.entry_id].data.polygon_rejected
        assert (reading("advices"), reading("bushfires")) == ("unknown", "unknown")
        # A usable boundary away from the location settles it.
        fetch.return_value = _nsw_response(_held(square(LONGITUDE + 3, LATITUDE)))
        await _refresh(hass, entry)
        assert hass.data[DOMAIN][entry.entry_id].data.feed_complete
        assert (reading("advices"), reading("bushfires")) == ("0", "0")


def test_docs_and_changelog_describe_the_change() -> None:
    """The guide and release notes say what each count includes and when it is unknown."""
    root = Path(__file__).parents[1]
    guide = (root / "docs" / "entities.md").read_text(encoding="utf-8")
    section = guide.split("## When a count reads unknown", 1)[1].split("\n## ", 1)[0]
    assert "#477" in section and "int(0)" in section and "above: 0" in section
    nearby = guide.split("#### incidents_nearby", 1)[1].split("\n#### ", 1)[0]
    assert "covers the location" in nearby and "not listed" in nearby
    for key in ("bushfires", "floods", "storms", "emergency_warnings", "watch_and_acts", "advices"):
        block = guide.split(f"#### {key}", 1)[1].split("\n#### ", 1)[0]
        assert "covers the location" in block, key
        assert "complete check" in block, key
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = changelog.split("\n## [Unreleased]\n", 1)[1].split("\n## ", 1)[0]
    safety = unreleased.split("\n### Safety advisory\n", 1)[1].split("\n### ", 1)[0]
    (advisory,) = (bullet for bullet in safety.split("\n- ")[1:] if "#477" in bullet)
    assert "#477" in advisory and "above: 0" in advisory and "int(0)" in advisory
    fixed = unreleased.split("\n### Fixed\n", 1)[1].split("\n### ", 1)[0]
    assert "#477" in fixed


@pytest.mark.parametrize("scenario", ["person", "zone"], indirect=True)
async def test_diagnostics_type_counts_match_the_sensors(scenario: _Scenario) -> None:
    """Diagnostics count by type the same incidents as the sensors, each once."""
    from custom_components.abcemergency.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    entry = scenario.hass.config_entries.async_get_entry(scenario.entry_id)
    assert entry is not None
    record = _near_and_covering()
    await scenario.poll(_response(_cover(), record, dict(record)))
    assert not scenario.coordinator.data.feed_incomplete
    assert scenario.coordinator.data.incidents_by_type == {"Flood": 1, "Bushfire": 1}
    report = await async_get_config_entry_diagnostics(scenario.hass, entry)
    # "Flood" is not a listed event label, so diagnostics report it as unrecognised.
    assert report["incidents_by_type"] == {"unrecognised": 1, "Bushfire": 1}
    assert report["nearby_count"] == 1 and report["containing_count"] == 2


async def test_same_report_nearby_and_covering_is_not_ranked_against_itself(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ranking writes out whole boundaries: skip it for one report in both lists (#477)."""
    ranked: list[str] = []
    original = EmergencyIncident.__repr__

    def spy(incident: EmergencyIncident) -> str:
        ranked.append(incident.id)
        return original(incident)

    entry = _zone_entry()
    warning = _advice_card()
    warning["geometry"] = {
        "type": "Polygon",
        "coordinates": [
            [
                [LONGITUDE - 0.1, LATITUDE - 0.1],
                [LONGITUDE + 0.1, LATITUDE - 0.1],
                [LONGITUDE + 0.1, LATITUDE + 0.1],
                [LONGITUDE - 0.1, LATITUDE + 0.1],
                [LONGITUDE - 0.1, LATITUDE - 0.1],
            ]
        ],
    }
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = AsyncMock(
            return_value=_nsw_response(warning)
        )
        await _load(hass, entry)
        monkeypatch.setattr(EmergencyIncident, "__repr__", spy)
        await _refresh(hass, entry)
    data = hass.data[DOMAIN][entry.entry_id].data
    assert len(data.incidents) == len(data.containing_incidents) == 1
    assert data.incidents_by_type == {"Bushfire": 1}
    assert not ranked
