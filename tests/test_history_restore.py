"""Regression tests for issue #132: incident history restore and retention.

Covers real entry setup with stored history, merging of last-seen
timestamps across polls, retention expiry, and storage removal on
permanent entry removal (not on reload).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Event, HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
)
from custom_components.abcemergency.coordinator import (
    STORAGE_KEY_PREFIX,
    ABCEmergencyCoordinator,
)

NEW_INCIDENT_EVENT = "abc_emergency_new_incident"
ENTRY_ID = "history_entry"


def _emergency(incident_id: str) -> dict[str, object]:
    """Build a minimal emergency record for a NSW bushfire."""
    return {
        "id": incident_id,
        "headline": f"Bushfire {incident_id}",
        "to": f"/emergency/warning/{incident_id}",
        "alertLevelInfoPrepared": {"text": "Emergency", "level": "extreme", "style": "extreme"},
        "emergencyTimestampPrepared": {
            "date": "2025-12-06T05:34:00+00:00",
            "formattedTime": "4:34:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": "2025-12-06T05:53:02.97994+00:00",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {
            "type": "Bush Fire",
            "size": "500 ha",
            "status": "Out of control",
            "source": "NSW Rural Fire Service",
        },
        "geometry": {
            "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            "type": "GeometryCollection",
            "geometries": [{"type": "Point", "coordinates": [151.0, -33.87]}],
        },
    }


def _response(*incident_ids: str) -> dict[str, object]:
    """Build an API response holding the given incidents."""
    emergencies = [_emergency(i) for i in incident_ids]
    features = [
        {
            "type": "Feature",
            "id": i,
            "geometry": {"type": "Point", "coordinates": [151.0, -33.87]},
            "properties": {"id": i, "state": "nsw", "headline": i, "alertType": "warning"},
        }
        for i in incident_ids
    ]
    return {
        "emergencies": emergencies,
        "features": features,
        "mapBound": [[140.0, -38.0], [154.0, -28.0]],
        "stateName": "nsw",
        "incidentsNumber": len(incident_ids),
        "stateCount": len(incident_ids),
    }


def _seed_storage(
    hass_storage: dict[str, object],
    seen: dict[str, str],
) -> None:
    """Seed the entry's v2 history store with the given timestamps."""
    key = f"{STORAGE_KEY_PREFIX}_{ENTRY_ID}"
    hass_storage[key] = {
        "version": 2,
        "minor_version": 1,
        "key": key,
        "data": {"seen_incidents": seen},
    }


def _state_entry() -> MockConfigEntry:
    """Create a state-mode config entry with a fixed entry id."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
        title="NSW Emergencies",
        entry_id=ENTRY_ID,
    )


def _record_new_incidents(hass: HomeAssistant) -> list[str]:
    """Record incident ids fired on the new-incident event."""
    fired: list[str] = []

    def _listener(event: Event[object]) -> None:
        fired.append(str(event.data["incident_id"]))

    hass.bus.async_listen(NEW_INCIDENT_EVENT, _listener)
    return fired


async def test_setup_restores_stored_history_and_announces_only_new(
    hass: HomeAssistant,
    hass_storage: dict[str, object],
) -> None:
    """Stored A plus feed A+B announces only B on real entry setup."""
    now = datetime.now(UTC).isoformat()
    _seed_storage(hass_storage, {"AUREMER-A": now})
    entry = _state_entry()
    entry.add_to_hass(hass)
    fired = _record_new_incidents(hass)

    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        client = client_class.return_value
        client.async_get_emergencies_by_state = AsyncMock(
            return_value=_response("AUREMER-A", "AUREMER-B")
        )
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert fired == ["AUREMER-B"]


async def test_empty_first_refresh_persists_then_restart_announces_new_incident(
    hass: HomeAssistant,
    hass_storage: dict[str, object],
) -> None:
    """Persist empty history so a later restart can announce its first incident."""
    entry = _state_entry()
    entry.add_to_hass(hass)
    fired = _record_new_incidents(hass)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        client = client_class.return_value
        client.async_get_emergencies_by_state = AsyncMock(return_value=_response())
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        key = f"{STORAGE_KEY_PREFIX}_{ENTRY_ID}"
        assert key in hass_storage
        await hass.config_entries.async_unload(entry.entry_id)
        client.async_get_emergencies_by_state = AsyncMock(return_value=_response("AUREMER-A"))
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert fired == ["AUREMER-A"]


async def test_fresh_install_setup_announces_nothing(
    hass: HomeAssistant,
    hass_storage: dict[str, object],
) -> None:
    """A fresh install with no stored history stays quiet on first refresh."""
    entry = _state_entry()
    entry.add_to_hass(hass)
    fired = _record_new_incidents(hass)

    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        client = client_class.return_value
        client.async_get_emergencies_by_state = AsyncMock(
            return_value=_response("AUREMER-A", "AUREMER-B")
        )
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert fired == []


async def test_absent_then_returning_incident_within_retention_not_reannounced(
    hass: HomeAssistant,
    hass_storage: dict[str, object],
) -> None:
    """A seen, absent for a poll, then back within retention is not new again."""
    entry = _state_entry()
    entry.add_to_hass(hass)
    fired = _record_new_incidents(hass)
    client = MagicMock()
    coordinator = ABCEmergencyCoordinator(
        hass,
        client,
        entry,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )
    await coordinator.async_load_seen_incidents()

    client.async_get_emergencies_by_state = AsyncMock(return_value=_response("AUREMER-A"))
    await coordinator._async_update_data()
    client.async_get_emergencies_by_state = AsyncMock(return_value=_response())
    await coordinator._async_update_data()
    client.async_get_emergencies_by_state = AsyncMock(return_value=_response("AUREMER-A"))
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert fired == []


async def test_expired_incident_returning_after_retention_is_announced(
    hass: HomeAssistant,
    hass_storage: dict[str, object],
    freezer: FrozenDateTimeFactory,
) -> None:
    """An incident absent past the 30 day retention is announced when it returns."""
    entry = _state_entry()
    entry.add_to_hass(hass)
    fired = _record_new_incidents(hass)
    client = MagicMock()
    coordinator = ABCEmergencyCoordinator(
        hass,
        client,
        entry,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )
    await coordinator.async_load_seen_incidents()

    client.async_get_emergencies_by_state = AsyncMock(return_value=_response("AUREMER-A"))
    await coordinator._async_update_data()
    freezer.tick(timedelta(days=31))
    client.async_get_emergencies_by_state = AsyncMock(return_value=_response())
    await coordinator._async_update_data()
    client.async_get_emergencies_by_state = AsyncMock(return_value=_response("AUREMER-A"))
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert fired == ["AUREMER-A"]


async def test_permanent_removal_clears_entry_storage_but_reload_keeps_it(
    hass: HomeAssistant,
    hass_storage: dict[str, object],
) -> None:
    """Unload keeps the entry history; permanent removal clears it."""
    now = datetime.now(UTC).isoformat()
    key = f"{STORAGE_KEY_PREFIX}_{ENTRY_ID}"
    _seed_storage(hass_storage, {"AUREMER-A": now})
    entry = _state_entry()
    entry.add_to_hass(hass)

    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        client = client_class.return_value
        client.async_get_emergencies_by_state = AsyncMock(return_value=_response("AUREMER-A"))
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    assert key in hass_storage

    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        client = client_class.return_value
        started = asyncio.Event()
        release = asyncio.Event()

        async def pending_refresh(_: str) -> dict[str, object]:
            started.set()
            await release.wait()
            return _response("AUREMER-late")

        client.async_get_emergencies_by_state = AsyncMock(return_value=_response())
        await hass.config_entries.async_setup(entry.entry_id)
        coordinator = hass.data[DOMAIN][ENTRY_ID]
        client.async_get_emergencies_by_state = AsyncMock(side_effect=pending_refresh)
        update_task = hass.async_create_task(coordinator._async_update_data())
        await started.wait()
        await hass.config_entries.async_remove(entry.entry_id)
        release.set()
        await update_task
        assert key not in hass_storage
        await hass.async_block_till_done()

    assert key not in hass_storage
