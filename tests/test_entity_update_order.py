"""Sensors publish before the binary sensors that automations trigger on (#245).

Blueprints trigger on a binary sensor and then read ``notification_incident``
from the nearest incident sensor. If the binary sensor is written first, the
notification describes the previous refresh, or no incident at all.
"""

from __future__ import annotations

import asyncio
from unittest.mock import patch

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import sensor

from .test_blueprint_notifications import (
    UNTIERED_EXTREME,
    _entity,
    _response,
    _start,
)

pytest_plugins = ["tests.test_blueprint_notifications"]


async def test_slow_sensor_platform_still_publishes_before_binary_sensors(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Platform setup timing must not decide which entity is written first."""
    original_setup = sensor.async_setup_entry

    async def slow_setup(
        hass: HomeAssistant, entry: MockConfigEntry, add_entities: AddEntitiesCallback
    ) -> None:
        await asyncio.sleep(0.05)
        await original_setup(hass, entry, add_entities)

    with (
        patch.object(sensor, "async_setup_entry", slow_setup),
        patch("custom_components.abcemergency.ABCEmergencyClient") as client_class,
    ):
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        nearest = _entity(hass, zone_entry, "sensor", "nearest_incident")
        alert = _entity(hass, zone_entry, "binary_sensor", "active_alert")
        seen: list[object] = []

        @callback
        def capture(event: Event[EventStateChangedData]) -> None:
            """Read the sensor at the moment the alert turns on."""
            new_state = event.data["new_state"]
            if event.data["entity_id"] == alert and new_state and new_state.state == "on":
                state = hass.states.get(nearest)
                assert state is not None
                seen.append(state.attributes.get("notification_incident"))

        hass.bus.async_listen("state_changed", capture)
        await feed.poll(_response(UNTIERED_EXTREME))

    assert len(seen) == 1
    assert isinstance(seen[0], dict)
    assert seen[0]["headline"] == "Storm hazard Hornsby"
