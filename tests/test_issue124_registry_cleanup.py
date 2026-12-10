"""Reproduce issue #124: cleared incidents must not survive as registry orphans."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
)

ENTRY_ID = "issue124_state_nsw"


def _feed(incident_ids: list[str]) -> dict[str, Any]:
    """Build a minimal NSW emergencySearch payload with the given incident IDs."""
    now = datetime.now(UTC).isoformat()
    emergencies = [
        {
            "id": incident_id,
            "headline": f"Bushfire {incident_id}",
            "to": f"/emergency/warning/{incident_id}",
            "alertLevelInfoPrepared": {"text": "Emergency", "level": "extreme", "style": "extreme"},
            "emergencyTimestampPrepared": {
                "date": now,
                "formattedTime": "12:00:00 pm AEDT",
                "prefix": "Effective from",
                "updatedTime": now,
            },
            "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
            "cardBody": {
                "type": "Bush Fire",
                "size": "10 ha",
                "status": "Going",
                "source": "NSW RFS",
            },
            "geometry": {"type": "Point", "coordinates": [151.2, -33.9]},
        }
        for incident_id in incident_ids
    ]
    return {
        "emergencies": emergencies,
        "features": [],
        "mapBound": [[150.0, -34.5], [152.5, -33.0]],
        "stateName": "nsw",
        "incidentsNumber": len(emergencies),
        "stateCount": len(emergencies),
    }


def _entry() -> MockConfigEntry:
    """Create a state-mode NSW config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
        entry_id=ENTRY_ID,
        version=3,
    )


def _geo_registry_ids(hass: HomeAssistant) -> set[str]:
    """Return unique_ids of geo_location registry entries for this entry."""
    registry = er.async_get(hass)
    return {
        entry.unique_id
        for entry in registry.entities.values()
        if entry.platform == DOMAIN and entry.domain == "geo_location"
    }


async def test_omitted_live_incident_keeps_registry_row(hass: HomeAssistant) -> None:
    """An incident omitted from a successful partial snapshot stays registered."""
    entry = _entry()
    entry.add_to_hass(hass)

    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_cls:
        client = client_cls.return_value
        client.async_get_emergencies_by_state = AsyncMock(
            return_value=_feed(["AUREMER-1", "AUREMER-2"])
        )
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        live_before = _geo_registry_ids(hass)
        assert any(uid.endswith("AUREMER-1") for uid in live_before)
        assert any(uid.endswith("AUREMER-2") for uid in live_before)

        # The successful snapshot omits AUREMER-2; the API gives no completeness guarantee.
        client.async_get_emergencies_by_state = AsyncMock(return_value=_feed(["AUREMER-1"]))
        coordinator = hass.data[DOMAIN][entry.entry_id]
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    retained = {uid for uid in _geo_registry_ids(hass) if uid.endswith("AUREMER-2")}
    assert retained, "a successful partial snapshot must not delete an omitted live ID"
