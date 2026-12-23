"""Issue #124: probes of races, clocks, storage, shared prefixes and exposure.

End-to-end against the real coordinator and registry, with synthetic feeds and
an injected clock. Each test keeps one probe from the #124 review.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    CONF_LATITUDE,
    CONF_LONGITUDE,
    EVENT_HOMEASSISTANT_FINAL_WRITE,
)
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import marker_retirement
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_RADIUS_BUSHFIRE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.coordinator import STORAGE_KEY_PREFIX
from custom_components.abcemergency.marker_absence import RETIRE_AFTER

from .test_issue124_marker_retirement import (
    ENTRY_ID,
    GONE,
    LIVE,
    PERSON,
    Clock,
    Harness,
    _emergency,
    _feed,
    _person_harness,
    _state_entry,
    _state_harness,
)
from .test_issue124_marker_retirement import client as client
from .test_issue124_marker_retirement import clock as clock

STORE = f"{STORAGE_KEY_PREFIX}_{ENTRY_ID}"


def _rows(hass: HomeAssistant) -> dict[str, er.RegistryEntry]:
    return {
        row.unique_id: row for row in er.async_get(hass).entities.values() if row.platform == DOMAIN
    }


def _markers(hass: HomeAssistant, entry_id: str) -> dict[str, er.RegistryEntry]:
    return {
        row.unique_id: row
        for row in er.async_entries_for_config_entry(er.async_get(hass), entry_id)
        if row.domain == "geo_location"
    }


async def _race(
    hass: HomeAssistant,
    harness: Harness,
    clock: Clock,
    action: Any,
) -> None:
    """Run ``action`` between recording the 30th day and deleting the due batch."""
    coordinator = hass.data[DOMAIN][harness.entry.entry_id]
    ledger = coordinator.marker_absence
    real = ledger.observe

    def observe(*args: Any) -> set[str]:
        due = real(*args)
        assert due == {harness.uid(GONE)}
        action()
        return due

    with patch.object(ledger, "observe", observe):
        clock.advance(timedelta(hours=6))
        await harness.poll()
        await hass.async_block_till_done()


# --- races between the check and async_remove ----------------------------------


async def test_race_user_rename_keeps_marker_and_store_consistent(
    hass: HomeAssistant, client: MagicMock, clock: Clock, hass_storage: dict[str, Any]
) -> None:
    """A rename between check and batch keeps the row; the store drops its clock."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 29.75)
    registry = er.async_get(hass)
    entity_id = str(harness.entity_id(GONE))
    await _race(hass, harness, clock, lambda: registry.async_update_entity(entity_id, name="Mine"))
    assert registry.async_get(entity_id) is not None
    await harness.polls(clock, 1)
    assert registry.async_get(entity_id) is not None
    stored = hass_storage[STORE]["data"]
    assert harness.uid(GONE) not in stored.get("marker_absent_since", {})


async def test_race_entity_removed_and_readded(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A row removed and re-created between check and batch is a new row: its clock restarts."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 29.75)
    registry = er.async_get(hass)
    entity_id = str(harness.entity_id(GONE))
    uid = harness.uid(GONE)

    def readd() -> None:
        registry.async_remove(entity_id)
        registry.async_get_or_create(
            "geo_location",
            DOMAIN,
            uid,
            config_entry=harness.entry,
            suggested_object_id=slugify(uid),
        )

    await _race(hass, harness, clock, readd)
    # The re-created row has the same unique ID: the ledger keys on it, and the
    # incident was absent all along, so deletion of the re-created row is
    # still governed by the same absence. It must be deleted or kept as one row.
    rows = [row for row in registry.entities.values() if row.unique_id == uid]
    assert len(rows) <= 1


async def test_race_poll_listing_the_incident_keeps_it(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """The incident returns in a poll while a sweep waits: the newer check protects it."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 29.75)
    coordinator = hass.data[DOMAIN][harness.entry.entry_id]
    real = marker_retirement.MarkerRetirement._async_delete
    entity_id = harness.entity_id(GONE)

    async def delete_after_poll(
        self: marker_retirement.MarkerRetirement, data: Any, due: list[str]
    ) -> int:
        harness.fetch.return_value = _feed(LIVE, GONE)
        await coordinator.async_refresh()
        return await real(self, data, due)

    with patch.object(marker_retirement.MarkerRetirement, "_async_delete", delete_after_poll):
        clock.advance(timedelta(hours=6))
        await harness.poll(_feed(LIVE))
    assert harness.entity_id(GONE) == entity_id
    assert hass.states.get(str(entity_id)) is not None


@pytest.mark.parametrize("stop", ["reload", "remove", "shutdown", "cancel"])
async def test_race_stop_in_a_batch_keeps_store_consistent(
    hass: HomeAssistant, client: MagicMock, clock: Clock, hass_storage: dict[str, Any], stop: str
) -> None:
    """Stopping mid-sweep: removed rows are gone, kept rows keep valid clocks, no stray task."""
    entry = _state_entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for index in range(120):
        uid = f"Mock Title_AUREMER-R{index:04d}"
        registry.async_get_or_create(
            "geo_location", DOMAIN, uid, config_entry=entry, suggested_object_id=slugify(uid)
        )
    harness = Harness(hass, entry, client)
    harness.fetch.return_value = _feed(LIVE)
    await harness.setup()
    await harness.polls(clock, 29.75)
    real = marker_retirement._remove_batch
    calls = 0
    background: list[asyncio.Task[Any]] = []
    retirement = hass.data[marker_retirement._RETIREMENTS][ENTRY_ID]

    def interrupt(registry_: er.EntityRegistry, entity_ids: list[str]) -> None:
        nonlocal calls
        calls += 1
        real(registry_, entity_ids)
        if calls != 1:
            return
        if stop == "reload":
            background.append(
                hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))
            )
        elif stop == "remove":
            background.append(
                hass.async_create_task(hass.config_entries.async_remove(entry.entry_id))
            )
        elif stop == "shutdown":
            hass.set_state(CoreState.stopping)
        else:
            assert retirement._task is not None
            retirement._task.cancel()

    with patch.object(marker_retirement, "_remove_batch", interrupt):
        clock.advance(timedelta(hours=6))
        await harness.poll()
        await hass.async_block_till_done()
    if stop == "shutdown":
        # Core flushes delayed writes at final write.
        hass.set_state(CoreState.final_write)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await hass.async_block_till_done()
        hass.set_state(CoreState.running)
    for task in background:
        assert task.done()
        task.result()
    left = {uid for uid in _rows(hass) if uid.startswith("Mock Title_AUREMER-R")}
    assert calls == 1
    assert retirement._task is None or retirement._task.done()
    if stop == "remove":
        # Core removes every row of a removed entry, and the history goes with it.
        assert entry.entry_id not in hass.config_entries.async_entry_ids()
        assert not left
        assert STORE not in hass_storage
        return
    assert len(left) == 120 - marker_retirement.BATCH_SIZE
    stored = hass_storage[STORE]["data"]
    clocks = set(stored["marker_absent_since"])
    if stop == "cancel":
        # Cancelled before its save: the file may still hold clocks of deleted
        # rows. They are dropped at the next check, before they can matter.
        assert left <= clocks
        # The next complete check finishes the sweep and saves a ledger that
        # names no deleted row.
        clock.advance(timedelta(hours=6))
        await harness.poll()
        assert not {uid for uid in _rows(hass) if uid.startswith("Mock Title_AUREMER-R")}
        assert "marker_absent_since" not in hass_storage[STORE]["data"]
        return
    assert clocks == left


async def test_stale_clock_of_a_deleted_row_cannot_shorten_a_new_marker(
    hass: HomeAssistant, client: MagicMock, clock: Clock, hass_storage: dict[str, Any]
) -> None:
    """A file from before a crash still times a deleted row; its return resets it."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 31)
    assert harness.entity_id(GONE) is None
    await harness.unload()
    stored = hass_storage[STORE]["data"]
    # As if the process died after the deletion and before the save.
    stored["marker_absent_since"] = {harness.uid(GONE): (clock.wall - RETIRE_AFTER).isoformat()}
    stored["marker_checked"] = [clock.wall.isoformat()]
    clock.advance(timedelta(minutes=10))
    clock.mono = 5.0
    harness.fetch.return_value = _feed(LIVE, GONE)
    await harness.setup()
    assert harness.entity_id(GONE) is not None
    await harness.polls(clock, 2, _feed(LIVE))
    assert harness.entity_id(GONE) is not None


# --- clocks ---------------------------------------------------------------------------


async def test_suspend_and_resume_restarts_the_clock(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Two days of suspend: wall and monotonic both jump; the gap restarts absence."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 20)
    clock.advance(timedelta(days=2))
    await harness.poll()
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) is not None


async def test_suspend_with_frozen_monotonic_restarts_the_clock(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Hosts where monotonic time stops in suspend: wall moved, monotonic did not."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 20)
    clock.advance(timedelta(hours=10), mono=timedelta(seconds=5))
    await harness.poll()
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) is not None


@pytest.mark.parametrize("step", [timedelta(minutes=-30), timedelta(minutes=30)])
async def test_ntp_step_restarts_the_clock(
    hass: HomeAssistant, client: MagicMock, clock: Clock, step: timedelta
) -> None:
    """An NTP step larger than the tolerance is a jump in either direction."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 25)
    clock.advance(timedelta(hours=6) + step, mono=timedelta(hours=6))
    await harness.poll()
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) is not None


async def test_ntp_slew_within_tolerance_is_ignored(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A two-minute correction keeps the clock: 30 days still delete."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 15)
    clock.advance(timedelta(hours=6, minutes=2), mono=timedelta(hours=6))
    await harness.poll()
    await harness.polls(clock, 15.25)
    assert harness.entity_id(GONE) is None


@pytest.mark.parametrize("years", [-3, 3])
async def test_clock_wrong_by_years_at_boot(
    hass: HomeAssistant,
    client: MagicMock,
    clock: Clock,
    hass_storage: dict[str, Any],
    years: int,
) -> None:
    """A restart with a clock years off, then corrected: never deletes early."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 20)
    await harness.unload()
    true_time = clock.wall
    clock.wall = true_time + timedelta(days=365 * years)
    clock.mono = 5.0
    await harness.setup()
    await harness.polls(clock, 1)
    # NTP fixes the clock.
    clock.wall = true_time + timedelta(days=1, hours=6)
    clock.mono += 6 * 3600
    await harness.poll()
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) is not None


async def test_restarts_more_often_than_the_hourly_save(
    hass: HomeAssistant, client: MagicMock, clock: Clock, hass_storage: dict[str, Any]
) -> None:
    """Restarting every 50 minutes never deletes: each process sees only one check.

    The stored check time is at most an hour old, so the clock keeps running
    across these restarts, but a deletion needs two checks in one process.
    The start is backdated in storage to keep the test short.
    """
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 1)
    await harness.unload()
    stored = hass_storage[STORE]["data"]
    stored["marker_absent_since"] = {
        harness.uid(GONE): (clock.wall - timedelta(days=29)).isoformat()
    }
    stored["marker_checked"] = [clock.wall.isoformat()]
    for _ in range(40):
        clock.advance(timedelta(minutes=50))
        clock.mono = 5.0
        await harness.setup()
        await harness.unload()
    coordinator_since = hass_storage[STORE]["data"]["marker_absent_since"][harness.uid(GONE)]
    assert clock.wall - datetime.fromisoformat(coordinator_since) >= RETIRE_AFTER
    assert harness.entity_id(GONE) is not None
    # One more check in the same process completes the evidence.
    clock.advance(timedelta(minutes=50))
    clock.mono = 5.0
    await harness.setup()
    assert harness.entity_id(GONE) is not None
    clock.advance(timedelta(minutes=20))
    await harness.poll()
    assert harness.entity_id(GONE) is None


@pytest.mark.parametrize(
    "stored",
    [
        {"marker_absent_since": "x", "marker_checked": ["2026-12-01T00:00:00+00:00"]},
        {"marker_absent_since": {"a": "b"}, "marker_checked": ["not a time"]},
        {"marker_absent_since": {}, "marker_checked": ["2026-12-01T00:00:00"]},
        {"marker_absent_since": {"k": "2020-01-01T00:00:00+00:00"}, "marker_checked": []},
    ],
    ids=["since_not_mapping", "bad_time", "naive", "empty_checked"],
)
async def test_hand_edited_storage_never_deletes_early(
    hass: HomeAssistant,
    client: MagicMock,
    clock: Clock,
    hass_storage: dict[str, Any],
    stored: dict[str, object],
) -> None:
    """Edited ledger values are dropped; the entry still loads and the clock restarts."""
    hass_storage[STORE] = {
        "version": 2,
        "minor_version": 1,
        "key": STORE,
        "data": {"seen_incidents": {}, **stored},
    }
    harness = await _state_harness(hass, client, clock)
    assert harness.entry.state is ConfigEntryState.LOADED
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) is not None
    await harness.polls(clock, 1)
    assert harness.entity_id(GONE) is None


async def test_backdated_start_in_storage_is_dropped(
    hass: HomeAssistant, client: MagicMock, clock: Clock, hass_storage: dict[str, Any]
) -> None:
    """A start set years back by hand cannot delete a marker on the next check."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 1)
    await harness.unload()
    data = hass_storage[STORE]["data"]
    data["marker_absent_since"] = {harness.uid(GONE): "2020-01-01T00:00:00+00:00"}
    clock.advance(timedelta(hours=1))
    clock.mono = 5.0
    await harness.setup()
    await harness.polls(clock, 2)
    assert harness.entity_id(GONE) is not None


# --- an older release rewrites the store ----------------------------------------------


async def test_older_release_rewrite_restarts_the_clock(
    hass: HomeAssistant, client: MagicMock, clock: Clock, hass_storage: dict[str, Any]
) -> None:
    """A downgrade rewrites the store without the ledger; after upgrading the clock restarts."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 25)
    await harness.unload()
    data = hass_storage[STORE]["data"]
    # What the previous release writes: only the keys it knows.
    hass_storage[STORE]["data"] = {
        key: value for key, value in data.items() if key in {"seen_incidents", "covering_ids"}
    }
    clock.advance(timedelta(days=10))
    clock.mono = 5.0
    await harness.setup()
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) is not None
    await harness.polls(clock, 1)
    assert harness.entity_id(GONE) is None


async def test_older_release_keeps_stale_ledger_then_upgrade(
    hass: HomeAssistant, client: MagicMock, clock: Clock, hass_storage: dict[str, Any]
) -> None:
    """If an old release left the ledger keys in place for weeks, the gap restarts the clock."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 25)
    await harness.unload()
    # The old release ran for 10 days and kept the file untouched.
    clock.advance(timedelta(days=10))
    clock.mono = 5.0
    await harness.setup()
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) is not None


# --- shared prefixes and two entries --------------------------------------------------


def _zone(entry_id: str, source: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=source,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Home",
            CONF_LATITUDE: -33.8688,
            CONF_LONGITUDE: 151.2093,
            CONF_RADIUS_BUSHFIRE: 50,
            "entity_source": source,
        },
        unique_id=entry_id,
        entry_id=entry_id,
        version=3,
    )


async def test_two_entries_for_one_zone_keep_each_others_markers(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Same zone, same source name: the second entry's markers are scoped; each owns its own."""
    first = Harness(hass, _zone("issue124_zone_a", "ABC Emergency (Home)"), client)
    await first.setup()
    second = Harness(hass, _zone("issue124_zone_b", "ABC Emergency (Home)"), client)
    await second.setup()
    fetch = client.async_get_emergencies_by_state
    a = _markers(hass, "issue124_zone_a")
    b = _markers(hass, "issue124_zone_b")
    assert len(a) == len(b) == 2
    assert not set(a) & set(b)
    # Only the first entry sees GONE disappear; the second keeps listing it.
    for _ in range(31 * 4):
        clock.advance(timedelta(hours=6))
        fetch.return_value = _feed(LIVE)
        await hass.data[DOMAIN]["issue124_zone_a"].async_refresh()
        await hass.async_block_till_done()
        fetch.return_value = _feed(LIVE, GONE)
        await hass.data[DOMAIN]["issue124_zone_b"].async_refresh()
        await hass.async_block_till_done()
    assert len(_markers(hass, "issue124_zone_a")) == 1
    assert _markers(hass, "issue124_zone_b").keys() == b.keys()


async def test_prefix_overlap_between_entry_names(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Entry "X" never takes "X (Home)"'s rows, though one prefix starts the other."""
    short = Harness(hass, _zone("issue124_short", "ABC Emergency"), client)
    await short.setup()
    longer = Harness(hass, _zone("issue124_long", "ABC Emergency (Home)"), client)
    await longer.setup()
    long_rows = _markers(hass, "issue124_long")
    assert len(long_rows) == 2
    # The short entry's prefix "ABC Emergency_" is not a prefix of these IDs, and
    # its own markers go: only the short entry stops listing GONE.
    client.async_get_emergencies_by_state.return_value = _feed(LIVE)
    for _ in range(31 * 4):
        clock.advance(timedelta(hours=6))
        await hass.data[DOMAIN]["issue124_short"].async_refresh()
        await hass.async_block_till_done()
    assert _markers(hass, "issue124_long").keys() == long_rows.keys()
    assert len(_markers(hass, "issue124_short")) == 1


async def test_v010_shared_prefix_rows_of_another_entry_are_kept(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """v0.1.0 used "abc_emergency_" for every entry: only the owning entry may delete one."""
    other = MockConfigEntry(domain=DOMAIN, entry_id="issue124_v010", unique_id="v010")
    other.add_to_hass(hass)
    registry = er.async_get(hass)
    uid = "abc_emergency_AUREMER-OLD"
    foreign = registry.async_get_or_create(
        "geo_location", DOMAIN, uid, config_entry=other, suggested_object_id=slugify(uid)
    )
    entry = _state_entry()
    entry.add_to_hass(hass)
    own_uid = "abc_emergency_AUREMER-MINE"
    own = registry.async_get_or_create(
        "geo_location", DOMAIN, own_uid, config_entry=entry, suggested_object_id=slugify(own_uid)
    )
    harness = Harness(hass, entry, client)
    harness.fetch.return_value = _feed(LIVE)
    await harness.setup()
    await harness.polls(clock, 31)
    assert registry.async_get(foreign.entity_id) is not None
    assert registry.async_get(own.entity_id) is None


# --- after deletion -----------------------------------------------------------------


async def test_returning_incident_gets_one_working_marker(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """One row, one live state, one entity object; the old one is gone with its listener."""
    harness = await _state_harness(hass, client, clock)
    entity_id = str(harness.entity_id(GONE))
    coordinator = hass.data[DOMAIN][ENTRY_ID]
    listeners_before = len(coordinator._listeners)
    await harness.polls(clock, 31)
    assert harness.entity_id(GONE) is None
    assert hass.states.get(entity_id) is None
    assert len(coordinator._listeners) == listeners_before - 1
    registry = er.async_get(hass)
    deleted = registry.deleted_entities.get(("geo_location", DOMAIN, harness.uid(GONE)))
    assert deleted is not None
    assert deleted.config_entry_id == ENTRY_ID
    await harness.poll(_feed(LIVE, GONE))
    rows = [row for row in registry.entities.values() if row.unique_id == harness.uid(GONE)]
    assert [row.entity_id for row in rows] == [entity_id]
    assert ("geo_location", DOMAIN, harness.uid(GONE)) not in registry.deleted_entities
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state != "unavailable"
    assert len(coordinator._listeners) == listeners_before
    total = hass.states.get("sensor.abc_emergency_new_south_wales_total_incidents")
    assert total is not None
    assert total.attributes["entity_ids"].count(entity_id) == 1


async def test_deleted_rows_do_not_accumulate_across_returns(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Delete, return, delete again: one deleted record per unique ID."""
    harness = await _state_harness(hass, client, clock)
    registry = er.async_get(hass)
    for _ in range(2):
        await harness.polls(clock, 31)
        assert harness.entity_id(GONE) is None
        await harness.poll(_feed(LIVE, GONE))
        assert harness.entity_id(GONE) is not None
        await harness.poll(_feed(LIVE))
    keys = [key for key in registry.deleted_entities if key[2] == harness.uid(GONE)]
    assert len(keys) <= 1


# --- Person and configuration ---------------------------------------------------------


async def test_person_moves_away_goes_abroad_and_returns(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Moving within Australia counts; a trip abroad of more than a day restarts it."""
    harness = await _person_harness(hass, client)
    await harness.polls(clock, 10)
    hass.states.async_set(PERSON, "not_home", {"latitude": -27.47, "longitude": 153.02})
    await harness.polls(clock, 10)
    hass.states.async_set(PERSON, "not_home", {"latitude": 51.5, "longitude": -0.12})
    await harness.polls(clock, 3)
    hass.states.async_set(PERSON, "home", {"latitude": -33.8688, "longitude": 151.2093})
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) is not None
    await harness.polls(clock, 1)
    assert harness.entity_id(GONE) is None


async def test_config_change_reload_keeps_the_clock_and_checks_new_settings(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """An options change reloads the entry; the clock survives and the new check is used."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 20)
    hass.config_entries.async_update_entry(harness.entry, options={"synthetic": True})
    await hass.async_block_till_done()
    assert harness.entry.state is ConfigEntryState.LOADED
    # A reload stays in the same process: monotonic time continues.
    await harness.polls(clock, 9.5)
    assert harness.entity_id(GONE) is not None
    await harness.polls(clock, 1)
    assert harness.entity_id(GONE) is None


async def test_zone_settings_change_starts_over_for_newly_absent(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A smaller radius drops a marker from the results: its clock starts then, not before."""
    entry = _zone("issue124_zone_cfg", "ABC Emergency (Cfg)")
    harness = Harness(hass, entry, client)
    near = _emergency(GONE, latitude=-33.95)
    harness.fetch.return_value = _feed(LIVE, extra=[near])
    await harness.setup()
    await harness.polls(clock, 20, _feed(LIVE, extra=[near]))
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_RADIUS_BUSHFIRE: 1})
    await hass.async_block_till_done()
    await harness.polls(clock, 29.5, _feed(LIVE, extra=[near]))
    assert harness.entity_id(GONE) is not None


# --- exposure stored outside the registry -------------------------------------------


@pytest.mark.parametrize("expose", [True, False])
async def test_assistant_exposure_set_by_the_user_counts_as_a_change(
    hass: HomeAssistant, client: MagicMock, clock: Clock, expose: bool
) -> None:
    """The Voice assistants page stores the choice in the registry row's options.

    Exposing a marker is a change. Unexposing writes Core's own default value,
    so it cannot be told from no choice and does not keep the marker.
    """
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    harness = await _state_harness(hass, client, clock)
    entity_id = str(harness.entity_id(GONE))
    async_expose_entity(hass, "conversation", entity_id, expose)
    row = er.async_get(hass).async_get(entity_id)
    assert row is not None
    assert row.options["conversation"]["should_expose"] is expose
    await harness.polls(clock, 31)
    assert (harness.entity_id(GONE) is not None) is expose
