"""HA entity publication of warning_state for an incomplete feed (issue #226)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    DOMAIN,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.dashboard_state import DASHBOARD_STATE_UNKNOWN
from custom_components.abcemergency.sensor import (
    LOCATION_SENSOR_DESCRIPTIONS,
    ABCEmergencySensor,
)

ZONE_LAT = -33.8688
ZONE_LON = 151.2093


def _nsw_emergency(emergency_id: str, geometry: dict) -> dict:
    """Build a minimal NSW emergency with the given geometry."""
    return {
        "id": emergency_id,
        "headline": f"Headline {emergency_id}",
        "to": f"/emergency/warning/{emergency_id}",
        "alertLevelInfoPrepared": {"text": "", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {
            "date": "2025-12-06T03:00:00+00:00",
            "formattedTime": "2:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": "2025-12-06T03:30:00.00+00:00",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": None, "size": None, "status": "Active", "source": "NSW RFS"},
        "geometry": geometry,
    }


def _feed(*emergencies: dict) -> dict:
    """Build an API response with one NSW feature per emergency."""
    return {
        "emergencies": list(emergencies),
        "features": [{"id": e["id"], "properties": {"state": "nsw"}} for e in emergencies],
        "mapBound": [[149.0, -35.0], [152.0, -32.0]],
        "stateName": "nsw",
        "incidentsNumber": len(emergencies),
        "stateCount": len(emergencies),
    }


def _warning_state_description() -> object:
    """Return the warning_state location sensor description."""
    return next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "warning_state")


async def test_incomplete_zone_feed_publishes_unknown_warning_state(
    hass: HomeAssistant,
) -> None:
    """An unparsed emergency makes the published warning_state unknown, not none."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_LATITUDE: ZONE_LAT, CONF_LONGITUDE: ZONE_LON},
        unique_id="home",
    )
    entry.add_to_hass(hass)

    client = MagicMock()
    # The feed has one emergency whose geometry cannot be located.
    client.async_get_emergencies_by_state = AsyncMock(
        return_value=_feed(
            _nsw_emergency(
                "AUREMER-bad",
                {"type": "LineString", "coordinates": [[150.0, -33.0]]},
            )
        )
    )

    coordinator = ABCEmergencyCoordinator(
        hass,
        client,
        entry,
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=ZONE_LAT,
        longitude=ZONE_LON,
    )
    data = await coordinator._async_update_data()

    coordinator.data = data
    desc = _warning_state_description()
    sensor = ABCEmergencySensor(coordinator, entry, desc)

    assert sensor.native_value == DASHBOARD_STATE_UNKNOWN
    assert sensor.native_value != "none"

    attrs = sensor.extra_state_attributes
    assert attrs is not None
    assert attrs["feed_complete"] is False
    assert attrs["location_available"] is True
