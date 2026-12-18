"""Nested feature IDs and map layers in loaded entries (#352)."""

from __future__ import annotations

from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import HomeAssistant

from .test_malformed_feed import (
    INSIDE,
    NEARBY,
    _card,
    _feed,
    _load,
    _marker,
    _point,
    _poll,
    _respond,
    _sensor,
)
from .test_malformed_feed import (
    fetch as fetch,
)


def _layers(key: str, alert_type: str) -> list[dict[str, object]]:
    polygon = _card(key)["geometry"]
    return [
        {
            "type": "Feature",
            "geometry": geometry,
            "properties": {
                "state": "nsw",
                "id": key,
                "alertType": alert_type,
                "fillOpacity": opacity,
            },
        }
        for geometry, opacity in (
            (_point(), 0.0),
            ({"type": "MultiPolygon", "coordinates": [polygon["coordinates"]]}, 0.3),
        )
    ]


@pytest.mark.parametrize("reverse", [False, True])
async def test_nested_layers_preserve_card_authority(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
) -> None:
    """Only card geometry determines containment; markers cannot create or erase it."""
    layers = (
        _layers("covered", "warning")
        + _layers("point", "warning")
        + _layers("single", "warning")[:1]
    )
    cards = [
        _card("covered"),
        _card("point", geometry=_point()),
        _card("single", geometry=_point()),
    ]
    response = _feed(*cards, features=layers[::-1] if reverse else layers)
    original = deepcopy(response)
    _respond(fetch, response)
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert not coordinator.data.feed_incomplete
    assert not coordinator.data.ambiguous_ids
    assert coordinator.data.total_count == 3
    assert [item.id for item in coordinator.data.containing_incidents] == ["covered"]
    assert _sensor(hass, NEARBY) == _sensor(hass, INSIDE) == "on"
    assert _marker(hass, "covered")["has_polygon"]
    assert not _marker(hass, "point")["has_polygon"]
    assert response == original
    _respond(fetch, _feed(*cards, features=list(reversed(response["features"]))))
    await _poll(hass, coordinator)
    assert not coordinator.data.feed_incomplete
    assert [item.id for item in coordinator.data.containing_incidents] == ["covered"]
    assert _sensor(hass, INSIDE) == "on"


@pytest.mark.parametrize("reverse", [False, True])
async def test_nested_layers_preserve_negative_authority(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
) -> None:
    layers = _layers("covered", "other")
    _respond(fetch, _feed(_card("covered"), features=layers[::-1] if reverse else layers))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert not coordinator.data.feed_incomplete
    assert coordinator.data.containing_incidents[0].official_warning_tier is None
    assert _sensor(hass, INSIDE) != "on"
    assert _sensor(hass, NEARBY) != "on"
