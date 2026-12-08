"""Issue #124: stale geo registry rows of this config entry are pruned at startup."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntryDisabler
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
)
from custom_components.abcemergency.geo_location import _get_instance_source

ENTRY_ID = "issue124_startup_nsw"
OTHER_ENTRY_ID = "issue124_other_entry"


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
    """Create a state-mode NSW config entry with a fixed entry ID."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
        entry_id=ENTRY_ID,
        version=3,
    )


def _seed_orphan(hass: HomeAssistant, entry: MockConfigEntry, incident_id: str) -> str:
    """Seed a geo registry row for this entry that no live incident backs (stale)."""
    registry = er.async_get(hass)
    unique_id = f"{_get_instance_source(entry)}_{incident_id}"
    registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        unique_id,
        config_entry=entry,
        suggested_object_id=f"{_get_instance_source(entry)}_{incident_id}",
    )
    return unique_id


def _geo_unique_ids(hass: HomeAssistant) -> set[str]:
    """Return unique_ids of all geo_location registry rows of this integration."""
    return {
        row.unique_id
        for row in er.async_get(hass).entities.values()
        if row.platform == DOMAIN and row.domain == "geo_location"
    }


async def _setup(hass: HomeAssistant, entry: MockConfigEntry, feed: list[str]) -> None:
    """Set up the entry against a feed carrying the given incident IDs."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_cls:
        client_cls.return_value.async_get_emergencies_by_state = AsyncMock(return_value=_feed(feed))
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


async def test_seeded_orphan_restored_before_setup_is_removed_on_initial_update(
    hass: HomeAssistant,
) -> None:
    """A stale row restored before setup is removed; live incidents keep rows."""
    entry = _entry()
    entry.add_to_hass(hass)
    orphan = _seed_orphan(hass, entry, "AUREMER-OLD")
    assert orphan in _geo_unique_ids(hass)

    await _setup(hass, entry, ["AUREMER-1"])

    ids = _geo_unique_ids(hass)
    assert orphan not in ids
    assert any(uid.endswith("AUREMER-1") for uid in ids)


async def test_restart_keeps_registry_clean_across_repeated_cycles(
    hass: HomeAssistant,
) -> None:
    """Each restart prunes a freshly seeded stale row; repeated cycles stay clean."""
    entry = _entry()
    entry.add_to_hass(hass)
    for cycle in range(3):
        orphan = _seed_orphan(hass, entry, f"AUREMER-OLD-{cycle}")
        await _setup(hass, entry, ["AUREMER-1"])
        assert orphan not in _geo_unique_ids(hass), f"cycle {cycle} kept orphan"
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_ownership_filter_preserves_unrelated_and_disabled_rows(
    hass: HomeAssistant,
) -> None:
    """Other integrations, other entries, disabled and user-owned rows are kept."""
    entry = _entry()
    entry.add_to_hass(hass)
    other = MockConfigEntry(domain=DOMAIN, entry_id=OTHER_ENTRY_ID, unique_id="other")
    other.add_to_hass(hass)
    registry = er.async_get(hass)

    foreign_platform = registry.async_get_or_create(
        "geo_location", "other_integration", "foreign-1", config_entry=entry
    )
    other_entry = registry.async_get_or_create(
        "geo_location", DOMAIN, "other_entry_marker", config_entry=other
    )
    disabled = registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        f"{_get_instance_source(entry)}_AUREMER-DISABLED",
        config_entry=entry,
        disabled_by=RegistryEntryDisabler.USER,
    )
    user_owned = registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        f"{_get_instance_source(entry)}_AUREMER-USER",
        config_entry=entry,
        entity_category=EntityCategory.DIAGNOSTIC,
    )
    registry.async_update_entity(user_owned.entity_id, name="My marker")

    await _setup(hass, entry, ["AUREMER-1"])

    ids = _geo_unique_ids(hass)
    assert other_entry.unique_id in ids
    assert disabled.unique_id in ids
    assert user_owned.unique_id in ids
    assert registry.async_get(foreign_platform.entity_id) is not None
    assert registry.async_get(other_entry.entity_id) is not None
