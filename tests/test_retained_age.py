"""Incomplete refreshes must not freeze a briefing's source age (#281)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant

from .test_malformed_feed import _card, _feed, _load, _poll, _respond
from .test_malformed_feed import fetch as fetch


@pytest.mark.parametrize("mode", ["person", "zone", "gps"])
@pytest.mark.parametrize("distant", [True, False])
async def test_retained_warning_ages(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    mock_config_entry_data_person: dict[str, object],
    mode: str,
    distant: bool,
) -> None:
    """Age retained evidence without relabelling the old snapshot or dropping its tier."""
    if mode != "zone":
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    config = mock_config_entry_data_zone if mode == "zone" else mock_config_entry_data_person
    card = _card("same", emergencyTimestampPrepared={"updatedTime": datetime.now(UTC).isoformat()})
    if distant:
        card["geometry"] = {
            "type": "Polygon",
            "coordinates": [[[151, -33], [155, -33], [155, -35], [151, -35], [151, -33]]],
        }
    _respond(fetch, _feed(card))
    coordinator = await _load(hass, config)
    original = coordinator.data
    assert original is not None
    (first,) = original.containing_incidents
    assert first.warning_age_seconds == 0 and first.warning_freshness == "current"
    _respond(fetch, _feed(), outage=True)
    if mode == "gps":
        hass.states.async_set("person.john", "unavailable", {})
        await hass.async_block_till_done()
        freezer.tick(delta=timedelta(hours=2))
        await _poll(hass, coordinator)
        assert coordinator.data is not None and not coordinator.data.location_available
        assert coordinator.data.containing_incidents == original.containing_incidents
        assert all(state.state == "unavailable" for state in hass.states.async_all("binary_sensor"))
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
        await hass.async_block_till_done()
    for seconds, label in [(10800, "current"), (10801, "stale"), (10700, "stale")]:
        assert first.updated is not None
        freezer.move_to(first.updated + timedelta(seconds=seconds))
        await _poll(hass, coordinator)
        data = coordinator.data
        assert data is not None and data.feed_incomplete
        (report,) = data.containing_incidents
        assert report.warning_age_seconds == (10800 if label == "current" else 10801)
        assert (
            report.warning_freshness == label
            and report.official_warning_tier == "Emergency Warning"
        )
        assert data.nearest_incident is report
        if not distant:
            assert data.incidents[0] is report and not data.unmatched_containment_marker_ids
        inside = next(
            state
            for state in hass.states.async_all("binary_sensor")
            if state.attributes.get("containing_count") == 1
        )
        assert inside.attributes["incidents"][0]["warning_freshness"] == label
        assert first.warning_age_seconds == 0 and first.warning_freshness == "current"
