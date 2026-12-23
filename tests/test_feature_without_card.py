"""Map data without its list entry is a gap, not a complete check (#476)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.abcemergency.const import DOMAIN

from .test_malformed_feed import _card, _feature, _feed, _load, _poll, _respond
from .test_malformed_feed import fetch as fetch

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator


@pytest.fixture(params=["zone", "person", "state"])
async def loaded(
    hass: HomeAssistant,
    fetch: AsyncMock,
    request: pytest.FixtureRequest,
) -> ABCEmergencyCoordinator:
    """Load one entry of each mode after a complete empty check."""
    if request.param == "person":
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    _respond(fetch, _feed())
    config = request.getfixturevalue(f"mock_config_entry_data_{request.param}")
    return await _load(hass, config)


def _active(hass: HomeAssistant, coordinator: ABCEmergencyCoordinator) -> str:
    entry_id = coordinator.config_entry.entry_id
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry_id}_active_alert"
    )
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    return state.state


@pytest.mark.parametrize("alert_type", ["warning", "incident"])
async def test_feature_without_card_is_not_a_complete_check(
    hass: HomeAssistant,
    fetch: AsyncMock,
    loaded: ABCEmergencyCoordinator,
    alert_type: str,
) -> None:
    """Nothing may read off because an incident arrived only as map data."""
    assert _active(hass, loaded) == "off"
    checked = loaded.data.last_successful_feed_check
    orphan = _feature("orphan", alertType=alert_type, alertLevel="Emergency")

    _respond(fetch, _feed(features=[orphan]))
    await _poll(hass, loaded)
    assert loaded.data.feed_incomplete
    assert _active(hass, loaded) == "unavailable"
    assert loaded.data.last_successful_feed_check == checked
    # No incident, tier or place is invented from the map data.
    assert not loaded.data.incidents and not loaded.data.containing_incidents
    assert loaded.data.total_count == 0

    _respond(fetch, _feed(_card("orphan"), features=[orphan]))
    await _poll(hass, loaded)
    assert not loaded.data.feed_incomplete
    assert _active(hass, loaded) == "on"


async def test_known_warning_is_kept_beside_a_feature_without_card(
    hass: HomeAssistant, fetch: AsyncMock, loaded: ABCEmergencyCoordinator
) -> None:
    """The gap does not hide or clear a warning that did arrive."""
    paired = [_card("known"), _feature("known", alertType="warning")]
    orphan = _feature("orphan", alertType="warning")
    _respond(fetch, _feed(paired[0], features=[paired[1], orphan]))
    await _poll(hass, loaded)
    assert loaded.data.feed_incomplete and _active(hass, loaded) == "on"
    assert [incident.id for incident in loaded.data.incidents] == ["known"]

    # The known warning disappears while the gap remains: not a proven end.
    _respond(fetch, _feed(features=[orphan]))
    await _poll(hass, loaded)
    assert loaded.data.feed_incomplete and _active(hass, loaded) == "on"

    _respond(fetch, _feed())
    await _poll(hass, loaded)
    assert not loaded.data.feed_incomplete and _active(hass, loaded) == "off"


@pytest.mark.parametrize("case", ["other_state", "repeated", "no_features"])
async def test_ordinary_feeds_stay_complete(
    hass: HomeAssistant, fetch: AsyncMock, loaded: ABCEmergencyCoordinator, case: str
) -> None:
    """Shapes seen in the live feed do not hold the check."""
    card = _card("known")
    feature = _feature("known", alertType="warning")
    feeds = {
        # A neighbouring state is filtered out whether or not it has a card.
        "other_state": _feed(card, features=[feature, _feature("far", state="WA")]),
        "repeated": _feed(card, features=[feature, dict(feature)]),
        "no_features": _feed(card),
    }
    _respond(fetch, feeds[case])
    await _poll(hass, loaded)
    assert not loaded.data.feed_incomplete and _active(hass, loaded) == "on"
