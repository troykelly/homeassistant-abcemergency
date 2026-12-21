"""Partial feed retention must not rescan every polygon for every downgrade (#278)."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import HomeAssistant

from .test_malformed_feed import _card, _feed, _load, _respond
from .test_malformed_feed import fetch as fetch


@pytest.mark.parametrize("person", [True, False])
async def test_bulk_partial_downgrade(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    mock_config_entry_data_person: dict[str, object],
    person: bool,
) -> None:
    """Count ID comparisons rather than imposing a machine-specific time limit."""
    comparisons = 0

    class MeasuredID(str):
        __hash__ = str.__hash__

        def __eq__(self, other: object) -> bool:
            nonlocal comparisons
            comparisons += 1
            return super().__eq__(other)

    if person:
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    config = mock_config_entry_data_person if person else mock_config_entry_data_zone
    card = _card("seed", "", headline="Earlier extreme")
    card["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[151, -33], [155, -33], [155, -35], [151, -35], [151, -33]]],
    }
    _respond(fetch, _feed(card))
    coordinator = await _load(hass, config)
    seed = coordinator.data
    assert seed is not None and not seed.incidents
    (original,) = seed.containing_incidents
    assert original.hazard_severity == "extreme"
    size = 256
    earlier = [replace(original, id=MeasuredID(str(i))) for i in range(size)]
    observed = [
        replace(
            original,
            id=MeasuredID(str(i)),
            headline="New observation",
            hazard_severity="minor" if i % 2 else "extreme",
        )
        for i in reversed(range(1, size + 1))
    ]
    previous = replace(seed, containing_incidents=earlier)
    partial = replace(seed, containing_incidents=observed, feed_incomplete=True)
    result = coordinator._preserve_incomplete_snapshot(previous, partial)
    assert comparisons < 20 * size
    expected = [earlier[int(item.id)] if int(item.id) % 2 else item for item in observed]
    expected.append(earlier[0])
    assert all(a is b for a, b in zip(result.containing_incidents, expected, strict=True))
    assert result.inside_polygon and not result.incidents
