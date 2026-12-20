"""Person reminders cannot follow a retained polygon beyond its edge (#278)."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from homeassistant.core import Event, HomeAssistant, callback

from .test_malformed_feed import _card, _feed, _load, _poll, _respond
from .test_malformed_feed import fetch as fetch


@pytest.mark.parametrize("outage", [False, True])
@pytest.mark.parametrize("tier", ["Emergency", ""])
async def test_partial_repeat_checks_each_polygon_at_current_fix(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_person: dict[str, object],
    outage: bool,
    tier: str,
) -> None:
    """Keep warnings until recovery, but only repeat those covering this fix."""

    def move(step: int) -> None:
        hass.states.async_set(
            "person.john", "home", {"latitude": -33.8688 + step * 0.0007, "longitude": 151.2093}
        )

    def area(name: str, north: float, south: float) -> dict[str, object]:
        return _card(
            name,
            tier,
            geometry={
                "type": "Polygon",
                "coordinates": [
                    [[151, north], [155, north], [155, south], [151, south], [151, north]]
                ],
            },
        )

    old = area("old", -33.8685, -35)
    new = area("new", -33, -33.8685)
    move(0)
    _respond(fetch, _feed(old))
    coordinator = await _load(hass, mock_config_entry_data_person)
    events: list[Event] = []

    @callback
    def record(event: Event) -> None:
        events.append(event)

    for kind in ("inside", "entered", "exited"):
        hass.bus.async_listen(f"abc_emergency_{kind}_polygon", record)

    # Each step is under 100 m. First acquire a second warning on a
    # partial poll, then lose both reports, then walk back into the first.
    for index, step in enumerate((1, 2, 3, 2, 1, 0)):
        move(step)
        rows = [new] if index == 0 else []
        _respond(fetch, _feed(*rows) if outage else _feed(*rows, {}), outage=outage)
        await _poll(hass, coordinator)
        data = coordinator.data
        assert data is not None and data.feed_incomplete and data.nearby_count == 0
        assert {report.id for report in data.containing_incidents} == {"old", "new"}
    assert all(
        event.data["monitored_latitude"] is event.data["monitored_longitude"] is None
        for event in events
    )
    assert [(event.event_type, event.data["incident_id"]) for event in events] == [
        ("abc_emergency_entered_polygon", "new"),
        *[("abc_emergency_inside_polygon", "new")] * 5,
        ("abc_emergency_inside_polygon", "old"),
    ]
    events.clear()
    _respond(fetch, _feed(old, new))
    await _poll(hass, coordinator)
    assert [(event.event_type, event.data["incident_id"]) for event in events] == [
        ("abc_emergency_exited_polygon", "new"),
        ("abc_emergency_inside_polygon", "old"),
    ]
