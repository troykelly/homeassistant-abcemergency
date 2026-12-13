"""Issue #124 safety gate: the registry sweep runs only on a confirmed, complete feed.

A startup sweep that trusts a failed, empty or partial feed deletes valid rows.
A sweep must also never delete a row the user customized.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntryDisabler
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.api import ABCEmergencyConnectionError
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
)
from custom_components.abcemergency.geo_location import _get_instance_source

ENTRY_ID = "issue124_safety_nsw"
OTHER_ENTRY_ID = "issue124_safety_other"
LIVE = "AUREMER-LIVE"
STALE = "AUREMER-STALE"


def _feed(incident_ids: list[str], state: str = "nsw") -> dict[str, Any]:
    """Build a minimal emergencySearch payload with the given incident IDs."""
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
        "stateName": state,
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


def _uid(entry: MockConfigEntry, incident_id: str) -> str:
    """Return the managed unique_id of a geo row for an incident."""
    return f"{_get_instance_source(entry)}_{incident_id}"


def _seed(hass: HomeAssistant, entry: MockConfigEntry, incident_id: str) -> er.RegistryEntry:
    """Seed a managed geo registry row for this entry, as a restored row would be."""
    return er.async_get(hass).async_get_or_create(
        "geo_location",
        DOMAIN,
        _uid(entry, incident_id),
        config_entry=entry,
        suggested_object_id=_uid(entry, incident_id),
    )


def _geo_unique_ids(hass: HomeAssistant) -> set[str]:
    """Return unique_ids of all geo_location registry rows of this integration."""
    return {
        row.unique_id
        for row in er.async_get(hass).entities.values()
        if row.platform == DOMAIN and row.domain == "geo_location"
    }


async def _setup_with(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    *,
    feed: dict[str, Any] | None = None,
    error: Exception | None = None,
) -> None:
    """Set up the entry; the client returns the feed, or raises the given error."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_cls:
        method = AsyncMock(side_effect=error) if error is not None else AsyncMock(return_value=feed)
        client_cls.return_value.async_get_emergencies_by_state = method
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


async def test_failed_initial_feed_preserves_orphan(hass: HomeAssistant) -> None:
    """A failed first fetch must not sweep a valid row (no confirmed feed)."""
    entry = _entry()
    entry.add_to_hass(hass)
    orphan = _seed(hass, entry, STALE)

    await _setup_with(hass, entry, error=ABCEmergencyConnectionError("offline"))

    assert orphan.unique_id in _geo_unique_ids(hass)


async def test_empty_initial_feed_preserves_orphan(hass: HomeAssistant) -> None:
    """An empty first feed is not proof that the incident cleared."""
    entry = _entry()
    entry.add_to_hass(hass)
    orphan = _seed(hass, entry, STALE)

    await _setup_with(hass, entry, feed=_feed([]))

    assert orphan.unique_id in _geo_unique_ids(hass)


async def test_state_filtered_empty_feed_preserves_orphan(hass: HomeAssistant) -> None:
    """A feed whose processed list is emptied by the state filter must not sweep.

    The raw response has an entry, but its feature maps it to another state, so
    the processed feed is empty. That is not proof the managed row has cleared.
    """
    entry = _entry()
    entry.add_to_hass(hass)
    orphan = _seed(hass, entry, STALE)
    foreign = _feed([LIVE])
    foreign["features"] = [{"id": LIVE, "properties": {"state": "vic"}}]

    await _setup_with(hass, entry, feed=foreign)

    assert orphan.unique_id in _geo_unique_ids(hass)


async def test_successful_nonempty_feed_preserves_omitted_live_id(hass: HomeAssistant) -> None:
    """A successful nonempty snapshot cannot prove an omitted ID is cleared."""
    entry = _entry()
    entry.add_to_hass(hass)
    omitted_live = _seed(hass, entry, STALE)

    await _setup_with(hass, entry, feed=_feed([LIVE]))

    assert omitted_live.unique_id in _geo_unique_ids(hass)
    assert _uid(entry, LIVE) in _geo_unique_ids(hass)


async def test_customized_rows_are_preserved(hass: HomeAssistant) -> None:
    """A stale-looking row with user customization is never deleted."""
    entry = _entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)

    custom_entity_id = registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        _uid(entry, "AUREMER-CUSTOM-ID"),
        config_entry=entry,
        suggested_object_id="my_custom_marker",
    )
    custom_options = registry.async_get_or_create(
        "geo_location", DOMAIN, _uid(entry, "AUREMER-OPTIONS"), config_entry=entry
    )
    registry.async_update_entity_options(custom_options.entity_id, DOMAIN, {"hidden": True})
    custom_labels = registry.async_get_or_create(
        "geo_location", DOMAIN, _uid(entry, "AUREMER-LABELS"), config_entry=entry
    )
    registry.async_update_entity(custom_labels.entity_id, labels={"fire-watch"})
    custom_name = registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        _uid(entry, "AUREMER-NAMED"),
        config_entry=entry,
        entity_category=EntityCategory.DIAGNOSTIC,
    )
    registry.async_update_entity(custom_name.entity_id, name="My marker")

    await _setup_with(hass, entry, feed=_feed([LIVE]))

    ids = _geo_unique_ids(hass)
    assert custom_entity_id.unique_id in ids
    assert custom_options.unique_id in ids
    assert custom_labels.unique_id in ids
    assert custom_name.unique_id in ids


async def test_unrelated_and_disabled_rows_are_preserved(hass: HomeAssistant) -> None:
    """Other integrations, other entries and disabled rows are never swept."""
    entry = _entry()
    entry.add_to_hass(hass)
    other = MockConfigEntry(domain=DOMAIN, entry_id=OTHER_ENTRY_ID, unique_id="other")
    other.add_to_hass(hass)
    registry = er.async_get(hass)

    foreign = registry.async_get_or_create(
        "geo_location", "other_integration", "foreign-1", config_entry=entry
    )
    other_row = registry.async_get_or_create(
        "geo_location", DOMAIN, "other_entry_marker", config_entry=other
    )
    disabled = registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        _uid(entry, "AUREMER-DISABLED"),
        config_entry=entry,
        disabled_by=RegistryEntryDisabler.USER,
    )

    await _setup_with(hass, entry, feed=_feed([LIVE]))

    ids = _geo_unique_ids(hass)
    assert other_row.unique_id in ids
    assert disabled.unique_id in ids
    assert registry.async_get(foreign.entity_id) is not None


async def test_user_service_removes_only_unmodified_unavailable_markers(
    hass: HomeAssistant,
) -> None:
    """The user action removes restored orphan rows but keeps all other rows."""
    entry = _entry()
    entry.add_to_hass(hass)
    other = MockConfigEntry(domain=DOMAIN, entry_id=OTHER_ENTRY_ID, unique_id="other")
    other.add_to_hass(hass)
    registry = er.async_get(hass)
    orphan = _seed(hass, entry, STALE)
    customized = registry.async_get_or_create(
        "geo_location", DOMAIN, _uid(entry, "CUSTOM"), config_entry=entry
    )
    registry.async_update_entity(customized.entity_id, name="My marker")
    disabled = registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        _uid(entry, "DISABLED"),
        config_entry=entry,
        disabled_by=RegistryEntryDisabler.USER,
    )
    foreign_entry = registry.async_get_or_create(
        "geo_location", DOMAIN, "other-entry-marker", config_entry=other
    )
    foreign_platform = registry.async_get_or_create(
        "geo_location", "other_integration", "foreign-marker", config_entry=entry
    )

    await _setup_with(hass, entry, feed=_feed([LIVE]))
    hass.states.async_set(orphan.entity_id, "unavailable", {"restored": True})
    hass.states.async_set(customized.entity_id, "unavailable", {"restored": True})
    hass.states.async_set(disabled.entity_id, "unavailable", {"restored": True})
    hass.states.async_set(foreign_entry.entity_id, "unavailable", {"restored": True})
    hass.states.async_set(foreign_platform.entity_id, "unavailable", {"restored": True})

    await hass.services.async_call(
        DOMAIN,
        "cleanup_stale_markers",
        {
            "config_entry_id": entry.entry_id,
            "confirm_absence_is_ambiguous": True,
        },
        blocking=True,
    )

    assert registry.async_get(orphan.entity_id) is None
    assert registry.async_get(customized.entity_id) is not None
    assert registry.async_get(disabled.entity_id) is not None
    assert registry.async_get(foreign_entry.entity_id) is not None
    assert registry.async_get(foreign_platform.entity_id) is not None
    assert any(
        row.platform == DOMAIN and row.domain == "geo_location" and row.unique_id.endswith(LIVE)
        for row in registry.entities.values()
    )


async def test_user_service_does_nothing_when_feed_is_incomplete(hass: HomeAssistant) -> None:
    """A confirmed partial feed is not evidence that omitted markers cleared."""
    entry = _entry()
    entry.add_to_hass(hass)
    orphan = _seed(hass, entry, STALE)

    await _setup_with(hass, entry, feed=_feed([LIVE]))
    hass.states.async_set(orphan.entity_id, "unavailable", {"restored": True})
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.data.feed_incomplete = True

    await hass.services.async_call(
        DOMAIN,
        "cleanup_stale_markers",
        {"config_entry_id": entry.entry_id, "confirm_absence_is_ambiguous": True},
        blocking=True,
    )

    assert er.async_get(hass).async_get(orphan.entity_id) is not None


async def test_user_service_does_nothing_when_feed_failed(hass: HomeAssistant) -> None:
    """Unavailable coordinator data must not be interpreted as a complete feed."""
    entry = _entry()
    entry.add_to_hass(hass)
    orphan = _seed(hass, entry, STALE)
    await _setup_with(hass, entry, feed=_feed([LIVE]))
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.last_update_success = False

    await hass.services.async_call(
        DOMAIN,
        "cleanup_stale_markers",
        {"config_entry_id": entry.entry_id, "confirm_absence_is_ambiguous": True},
        blocking=True,
    )

    assert er.async_get(hass).async_get(orphan.entity_id) is not None


async def test_user_service_keeps_unavailable_non_restored_marker(hass: HomeAssistant) -> None:
    """An unavailable state without restore metadata is not proof of an orphan."""
    entry = _entry()
    entry.add_to_hass(hass)
    row = _seed(hass, entry, STALE)

    await _setup_with(hass, entry, feed=_feed([LIVE]))
    hass.states.async_set(row.entity_id, "unavailable", {})

    await hass.services.async_call(
        DOMAIN,
        "cleanup_stale_markers",
        {
            "config_entry_id": entry.entry_id,
            "confirm_absence_is_ambiguous": True,
        },
        blocking=True,
    )

    assert er.async_get(hass).async_get(row.entity_id) is not None


async def test_live_incident_row_is_kept(hass: HomeAssistant) -> None:
    """A live incident's managed row is never removed by the sweep."""
    entry = _entry()
    entry.add_to_hass(hass)
    _seed(hass, entry, LIVE)

    await _setup_with(hass, entry, feed=_feed([LIVE]))

    assert _uid(entry, LIVE) in _geo_unique_ids(hass)


async def test_failed_refresh_after_success_preserves_orphan(hass: HomeAssistant) -> None:
    """A failed later refresh must not sweep a row the last good feed did not clear."""
    entry = _entry()
    entry.add_to_hass(hass)
    await _setup_with(hass, entry, feed=_feed([LIVE]))
    orphan = _seed(hass, entry, STALE)
    assert orphan.unique_id in _geo_unique_ids(hass)

    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator._client.async_get_emergencies_by_state = AsyncMock(
        side_effect=ABCEmergencyConnectionError("offline")
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert orphan.unique_id in _geo_unique_ids(hass)
