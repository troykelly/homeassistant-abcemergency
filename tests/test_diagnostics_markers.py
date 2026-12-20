"""Counts-only, read-only leftover marker report in diagnostics (issue #124).

ABC omitting an incident does not prove it cleared, so nothing here deletes a
registry row. Every protection test starts from a row that would otherwise be
counted as unmatched, so each one proves its own protection.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import CONF_STATE, DOMAIN, INSTANCE_TYPE_STATE
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.abcemergency.models import (
    Coordinate,
    CoordinatorData,
    EmergencyIncident,
)

SOURCE = "ABC Emergency (NSW)"
LIVE_ID = "AUREMER-LIVE"
GONE_ID = "AUREMER-SECRET-GONE"


def _incident(incident_id: str) -> EmergencyIncident:
    return EmergencyIncident(
        id=incident_id,
        headline="Grass fire",
        alert_level="moderate",
        alert_text="Advice",
        event_type="Bushfire",
        event_icon="fire",
        status=None,
        size=None,
        source="NSW Rural Fire Service",
        location=Coordinate(latitude=-33.9, longitude=151.2),
        updated=datetime(2025, 1, 15, tzinfo=UTC),
    )


def _data(**changes: object) -> CoordinatorData:
    values: dict[str, object] = {
        "incidents": [_incident(LIVE_ID)],
        "total_count": 1,
        "nearby_count": 1,
    }
    values.update(changes)
    return CoordinatorData(**values)  # type: ignore[arg-type]


def _setup(hass: HomeAssistant) -> tuple[MockConfigEntry, ABCEmergencyCoordinator]:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=SOURCE,
        data={CONF_STATE: "nsw"},
        unique_id="markers-diag",
    )
    entry.add_to_hass(hass)
    coordinator = ABCEmergencyCoordinator(
        hass, MagicMock(), entry, instance_type=INSTANCE_TYPE_STATE, state="nsw"
    )
    coordinator.data = _data()
    coordinator.last_update_success = True
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    return entry, coordinator


def _row(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    unique_id: str,
    *,
    object_id: str | None = None,
    original_name: str | None = "Grass fire",
    restored: bool = True,
) -> str:
    """Register a marker row and, by default, its restored unavailable state."""
    registry = er.async_get(hass)
    row = registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        unique_id,
        config_entry=entry,
        original_name=original_name,
    )
    wanted = f"geo_location.{object_id or slugify(unique_id)}"
    if row.entity_id != wanted:
        registry.async_update_entity(row.entity_id, new_entity_id=wanted)
    if restored:
        hass.states.async_set(wanted, "unavailable", {"restored": True})
    return wanted


async def _report(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, object]:
    result = await async_get_config_entry_diagnostics(hass, entry)
    report = result["marker_registry"]
    assert isinstance(report, dict)
    return report


def _expected(**counts: int) -> dict[str, object]:
    base = {
        "total": 0,
        "current": 0,
        "customised": 0,
        "assistant_settings_only": 0,
        "not_restored": 0,
        "unrecognised": 0,
        "unmatched_restored": 0,
    }
    base.update(counts)
    return dict(base)


@pytest.mark.parametrize("suffix", ["bad-hex", "ff", "", "41 42"])
async def test_invalid_scoped_identity_never_looks_unchanged(
    hass: HomeAssistant, suffix: str
) -> None:
    """Do not mistake a malformed scoped marker for a default restored row."""
    entry, _ = _setup(hass)
    _row(hass, entry, f"marker:{entry.entry_id.encode().hex()}:{suffix}")
    assert await _report(hass, entry) == _expected(total=1, unrecognised=1)


async def test_unmodified_restored_row_absent_from_feed_is_unmatched(
    hass: HomeAssistant,
) -> None:
    """The leftover row is counted, is not removed, and is not identified."""
    entry, _ = _setup(hass)
    entity_id = _row(hass, entry, f"{SOURCE}_{GONE_ID}")

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["marker_registry"] == _expected(total=1, unmatched_restored=1)
    assert er.async_get(hass).async_get(entity_id) is not None
    assert GONE_ID not in json.dumps(result)


@pytest.mark.parametrize(
    "unique_id",
    [
        f"{SOURCE}_{LIVE_ID}",
        f"abc_emergency_{LIVE_ID}",
    ],
)
async def test_rows_for_feed_incidents_are_current(hass: HomeAssistant, unique_id: str) -> None:
    """Current and v0.1.0 unique ID formats both match the feed."""
    entry, _ = _setup(hass)
    _row(hass, entry, unique_id)

    assert await _report(hass, entry) == _expected(total=1, current=1)


async def test_containing_incident_rows_are_current(hass: HomeAssistant) -> None:
    """Containing incidents outside the radius are still current."""
    entry, coordinator = _setup(hass)
    coordinator.data = _data(incidents=[], containing_incidents=[_incident(LIVE_ID)])
    _row(hass, entry, f"{SOURCE}_{LIVE_ID}")

    assert await _report(hass, entry) == _expected(total=1, current=1)


@pytest.mark.parametrize("object_id", ["grass_fire", "grass_fire_2"])
async def test_headline_entity_id_from_old_releases_is_not_a_rename(
    hass: HomeAssistant, object_id: str
) -> None:
    """Releases before 0.4.4 let HA build the entity ID from the headline."""
    entry, _ = _setup(hass)
    _row(hass, entry, f"abc_emergency_{GONE_ID}", object_id=object_id)

    assert await _report(hass, entry) == _expected(total=1, unmatched_restored=1)


@pytest.mark.parametrize(
    "change",
    [
        {"name": "My fire"},
        {"icon": "mdi:star"},
        {"area_id": "kitchen"},
        {"labels": {"keep"}},
        {"aliases": ["the big one"]},
        {"categories": {"geo_location": "keep"}},
        {"entity_category": EntityCategory.DIAGNOSTIC},
        {"hidden_by": er.RegistryEntryHider.USER},
        {"disabled_by": er.RegistryEntryDisabler.USER},
        {"new_entity_id": "geo_location.my_fire"},
    ],
    ids=lambda change: next(iter(change)),
)
async def test_each_customisation_protects_a_row(
    hass: HomeAssistant, change: dict[str, object]
) -> None:
    """Any single user change moves a row out of the unmatched count."""
    entry, _ = _setup(hass)
    entity_id = _row(hass, entry, f"{SOURCE}_{GONE_ID}")
    if "aliases" in change:
        current = er.async_get(hass).async_get(entity_id)
        assert current is not None
        change = {"aliases": type(current.aliases)([*current.aliases, "the big one"])}
    updated = er.async_get(hass).async_update_entity(entity_id, **change)  # type: ignore[arg-type]
    hass.states.async_set(updated.entity_id, "unavailable", {"restored": True})

    assert await _report(hass, entry) == _expected(total=1, customised=1)


@pytest.mark.parametrize(
    ("domain", "options", "bucket"),
    [
        ("conversation", {"should_expose": True}, "assistant_settings_only"),
        ("cloud.alexa", {"should_expose": False}, "assistant_settings_only"),
        ("conversation", {"should_expose": True, "other": 1}, "customised"),
        ("sensor", {"display_precision": 1}, "customised"),
    ],
)
async def test_entity_options_keep_a_row_out_of_unmatched(
    hass: HomeAssistant, domain: str, options: dict[str, object], bucket: str
) -> None:
    """Assist writes exposure flags itself, so report them separately.

    A user can also set that flag, so it never counts as unmatched.
    """
    entry, _ = _setup(hass)
    entity_id = _row(hass, entry, f"{SOURCE}_{GONE_ID}")
    er.async_get(hass).async_update_entity_options(entity_id, domain, options)

    assert await _report(hass, entry) == _expected(total=1, **{bucket: 1})


async def test_live_and_stateless_rows_are_not_unmatched(hass: HomeAssistant) -> None:
    """Only the restored placeholder state marks a row with no live entity."""
    entry, _ = _setup(hass)
    unavailable = _row(hass, entry, f"{SOURCE}_ONE", restored=False)
    hass.states.async_set(unavailable, "unavailable")
    _row(hass, entry, f"{SOURCE}_TWO", restored=False)

    assert await _report(hass, entry) == _expected(total=2, not_restored=2)


async def test_unknown_unique_id_format_is_unrecognised(hass: HomeAssistant) -> None:
    """An ID this integration never produced is not judged."""
    entry, _ = _setup(hass)
    _row(hass, entry, "something_else")

    assert await _report(hass, entry) == _expected(total=1, unrecognised=1)


async def test_other_entries_platforms_and_domains_are_ignored(
    hass: HomeAssistant,
) -> None:
    """Only this entry's own geo_location rows are counted."""
    entry, _ = _setup(hass)
    other = MockConfigEntry(domain=DOMAIN, data={}, unique_id="other")
    other.add_to_hass(hass)
    _row(hass, other, f"{SOURCE}_{GONE_ID}")
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", DOMAIN, "a_sensor", config_entry=entry)
    registry.async_get_or_create("geo_location", "other", "x", config_entry=entry)

    assert await _report(hass, entry) == _expected()


@pytest.mark.parametrize("failure", ["update_failed", "incomplete", "no_data", "no_location"])
async def test_unusable_snapshot_gives_total_only(hass: HomeAssistant, failure: str) -> None:
    """Without a usable feed, no row is classified."""
    entry, coordinator = _setup(hass)
    _row(hass, entry, f"{SOURCE}_{GONE_ID}")
    if failure == "update_failed":
        coordinator.last_update_success = False
    elif failure == "incomplete":
        coordinator.data = _data(feed_incomplete=True)
    elif failure == "no_location":
        coordinator.data = _data(incidents=[], location_available=False)
    else:
        coordinator.data = None  # type: ignore[assignment]

    assert await _report(hass, entry) == {"total": 1}


async def test_unloaded_entry_still_reports_total(hass: HomeAssistant) -> None:
    """The backlog size is visible even when the entry is not loaded."""
    entry, _ = _setup(hass)
    _row(hass, entry, f"{SOURCE}_{GONE_ID}")
    hass.data[DOMAIN].pop(entry.entry_id)

    assert await _report(hass, entry) == {"total": 1}
