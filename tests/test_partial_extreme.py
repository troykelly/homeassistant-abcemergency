"""An information label must not hide a covering extreme hazard (#278)."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from homeassistant.core import HomeAssistant

from .test_malformed_feed import _card, _feed, _load, _poll, _respond
from .test_malformed_feed import fetch as fetch


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("outage", [False, True])
@pytest.mark.parametrize("distant", [False, True])
async def test_partial_extreme_replaces_information(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    mock_config_entry_data_person: dict[str, object],
    person: bool,
    outage: bool,
    distant: bool,
) -> None:
    """Read real containment details, including polygons with no nearby marker."""
    if person:
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    config = mock_config_entry_data_person if person else mock_config_entry_data_zone
    minor = _card("same", alertLevelInfoPrepared={"text": "", "level": "minor"})
    if distant:
        minor["geometry"] = {
            "type": "Polygon",
            "coordinates": [[[151, -33], [155, -33], [155, -35], [151, -35], [151, -33]]],
        }
    extreme = {
        **minor,
        "alertLevelInfoPrepared": {"text": "", "level": "extreme"},
        "headline": "New extreme hazard",
    }
    _respond(fetch, _feed(minor))
    coordinator = await _load(hass, config)

    def check_details(severity: str, headline: str) -> None:
        data = coordinator.data
        assert data is not None and data.nearby_count == int(not distant)
        assert len(data.containing_incidents) == 1
        inside = next(
            state
            for state in hass.states.async_all("binary_sensor")
            if state.attributes.get("containing_count") == 1
        )
        assert inside.state == "on"
        (report,) = inside.attributes["incidents"]
        assert report["hazard_severity"] == severity
        assert report["headline"] == headline
        assert report["official_warning_tier"] is None
        if not distant:
            (nearby,) = data.incidents
            assert nearby is data.containing_incidents[0]
            assert not data.unmatched_containment_marker_ids
        assert (
            not data.inside_advice
            and not data.inside_watch_and_act
            and not data.inside_emergency_warning
        )

    check_details("minor", "Synthetic same")
    _respond(fetch, _feed(extreme) if outage else _feed(extreme, {}), outage=outage)
    await _poll(hass, coordinator)
    assert coordinator.data is not None and coordinator.data.feed_incomplete
    check_details("extreme", "New extreme hazard")
    _respond(fetch, _feed(minor))
    await _poll(hass, coordinator)
    assert coordinator.data.feed_complete
    check_details("minor", "Synthetic same")


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("outage", [False, True])
@pytest.mark.parametrize("distant", [False, True])
@pytest.mark.parametrize("severity", ["minor", "moderate", "severe", "", "unrecognised"])
async def test_partial_information_does_not_clear_covering_extreme(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    mock_config_entry_data_person: dict[str, object],
    person: bool,
    outage: bool,
    distant: bool,
    severity: str,
) -> None:
    """An incomplete poll cannot establish an extreme polygon's downgrade (#278)."""
    if person:
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    config = mock_config_entry_data_person if person else mock_config_entry_data_zone
    extreme = _card("same", "", headline="Previous extreme")
    if distant:
        extreme["geometry"] = {
            "type": "Polygon",
            "coordinates": [[[151, -33], [155, -33], [155, -35], [151, -35], [151, -33]]],
        }
    downgrade = {
        **extreme,
        "headline": "Updated information",
        "alertLevelInfoPrepared": {"text": "", "level": severity},
    }
    _respond(fetch, _feed(extreme))
    coordinator = await _load(hass, config)
    entity = next(
        state.entity_id
        for state in hass.states.async_all("binary_sensor")
        if state.attributes.get("containing_count") == 1
    )
    for _ in range(2):
        _respond(fetch, _feed(downgrade) if outage else _feed(downgrade, {}), outage=outage)
        await _poll(hass, coordinator)
        data = coordinator.data
        assert data is not None and data.feed_incomplete and data.nearby_count == int(not distant)
        inside = hass.states.get(entity)
        assert inside is not None and inside.state == "on"
        (report,) = inside.attributes["incidents"]
        assert report["hazard_severity"] == "extreme" and report["headline"] == "Previous extreme"
        assert report["official_warning_tier"] is None and not data.inside_advice
        if not distant:
            (near,) = data.incidents
            if outage:
                assert near.headline == "Updated information"
                assert data.unmatched_containment_marker_ids == {"same"}
                assert not inside.attributes["containing_entity_ids"]
            else:
                assert near is data.containing_incidents[0]
                assert not data.unmatched_containment_marker_ids
    _respond(fetch, _feed(downgrade))
    await _poll(hass, coordinator)
    assert coordinator.data is not None and coordinator.data.feed_complete
    inside = hass.states.get(entity)
    assert inside is not None
    (report,) = inside.attributes["incidents"]
    assert report["hazard_severity"] == severity and report["headline"] == "Updated information"

    _respond(fetch, _feed(extreme))
    await _poll(hass, coordinator)
    advice = {**downgrade, "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate"}}
    _respond(fetch, _feed(advice) if outage else _feed(advice, {}), outage=outage)
    await _poll(hass, coordinator)
    assert coordinator.data.feed_incomplete and coordinator.data.inside_advice
    (winner,) = coordinator.data.containing_incidents
    assert winner.official_warning_tier == "Advice" and winner.hazard_severity == "moderate"


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("distant", [False, True])
async def test_same_poll_covering_extreme(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    mock_config_entry_data_person: dict[str, object],
    person: bool,
    reverse: bool,
    distant: bool,
) -> None:
    """Prefer a covering extreme over information, but not over an explicit tier."""
    if person:
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    config = mock_config_entry_data_person if person else mock_config_entry_data_zone
    minor = _card("same", alertLevelInfoPrepared={"text": "", "level": "minor"})
    extreme = _card("same", "", headline="Z covering extreme")
    if distant:
        extreme["geometry"] = {
            "type": "Polygon",
            "coordinates": [[[151, -33], [155, -33], [155, -35], [151, -35], [151, -33]]],
        }
    rows = [minor, extreme]
    _respond(fetch, _feed(*(rows[::-1] if reverse else rows)))
    coordinator = await _load(hass, config)
    data = coordinator.data
    assert data is not None and data.feed_incomplete and data.conflicting_source_ids == {"same"}
    (cover,) = data.containing_incidents
    assert cover.hazard_severity == "extreme" and cover.headline == "Z covering extreme"
    assert cover.official_warning_tier is None and not data.inside_advice
    (near,) = data.incidents
    assert data.nearby_count == 1
    if distant:
        assert near.headline == "Synthetic same"
        assert data.unmatched_containment_marker_ids == {"same"}
        assert data.nearest_incident is near
    else:
        assert near is cover and data.nearest_incident is cover
        assert not data.unmatched_containment_marker_ids
    inside = next(
        state
        for state in hass.states.async_all("binary_sensor")
        if state.attributes.get("containing_count") == 1
    )
    (report,) = inside.attributes["incidents"]
    assert report["headline"] == cover.headline and report["hazard_severity"] == "extreme"

    advice = _card("same", alertLevelInfoPrepared={"text": "Advice", "level": "moderate"})
    _respond(fetch, _feed(extreme, advice))
    await _poll(hass, coordinator)
    assert coordinator.data is not None and coordinator.data.feed_incomplete
    (winner,) = coordinator.data.containing_incidents
    assert winner.official_warning_tier == "Advice" and winner.hazard_severity == "moderate"


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("covering_minor", [False, True])
async def test_nearby_extreme_not_hidden_by_information(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    mock_config_entry_data_person: dict[str, object],
    person: bool,
    reverse: bool,
    covering_minor: bool,
) -> None:
    """Nearby details must back the extreme aggregate without borrowing a polygon (#281)."""
    if person:
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    config = mock_config_entry_data_person if person else mock_config_entry_data_zone
    point = {"type": "Point", "coordinates": [151.21, -33.86]}
    minor = _card("same", alertLevelInfoPrepared={"text": "", "level": "minor"})
    if not covering_minor:
        minor["geometry"] = point
    extreme = _card("same", "", headline="Nearby extreme", geometry=point)
    rows = [minor, extreme]
    _respond(fetch, _feed(minor))
    coordinator = await _load(hass, config)
    _respond(fetch, _feed(*(rows[::-1] if reverse else rows)))
    await _poll(hass, coordinator)
    data = coordinator.data
    assert data is not None and data.feed_incomplete and data.conflicting_source_ids == {"same"}
    assert data.highest_hazard_severity == "extreme" and data.nearby_count == 1
    (near,) = data.incidents
    assert near.hazard_severity == "extreme" and near.headline == "Nearby extreme"
    assert near.official_warning_tier is None and not near.contains_point
    assert data.nearest_incident is near
    assert data.inside_polygon is covering_minor
    if covering_minor:
        (inside,) = data.containing_incidents
        assert inside.hazard_severity == "minor" and inside.contains_point
        assert data.unmatched_containment_marker_ids == {"same"}
    nearby = next(
        state
        for state in hass.states.async_all("sensor")
        if "inside_polygon" in state.attributes and "incidents" in state.attributes
    )
    (report,) = nearby.attributes["incidents"]
    assert report["hazard_severity"] == "extreme" and not report["contains_point"]

    advice = _card(
        "same", geometry=point, alertLevelInfoPrepared={"text": "Advice", "level": "moderate"}
    )
    _respond(fetch, _feed(extreme, advice))
    await _poll(hass, coordinator)
    assert coordinator.data is not None and coordinator.data.feed_incomplete
    (winner,) = coordinator.data.incidents
    assert winner.official_warning_tier == "Advice"
