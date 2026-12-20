"""Incident-history lifecycle against the real Home Assistant ``Store`` (#252, #256).

The plugin's in-memory storage mock is switched off for this module, so every
test reads and writes real files below ``tmp_path``. Failures are injected at
the file write or rename boundary, which is what makes the real
``Store`` raise, log and swallow ``WriteError``.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from stat import S_IMODE
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import CoreState, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.file import WriteError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import async_remove_entry
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
)
from custom_components.abcemergency.coordinator import (
    STORAGE_KEY_PREFIX,
    ABCEmergencyCoordinator,
    _HistoryStore,
)

ENTRY_ID = "history_entry"
KEY = f"{STORAGE_KEY_PREFIX}_{ENTRY_ID}"
CLIENT = "custom_components.abcemergency.ABCEmergencyClient"


@pytest.fixture
def hass_storage() -> dict[str, object]:
    """Replace the plugin's storage mock so that ``hass`` uses the real Store."""
    return {}


@pytest.fixture
def history_path(hass: HomeAssistant, tmp_path: Path) -> Path:
    """Point Home Assistant at an empty config dir and return the history file."""
    hass.config.config_dir = str(tmp_path)
    return tmp_path / ".storage" / KEY


class _Replace:
    """Wrap the history file rename only: count, fail or block."""

    def __init__(self) -> None:
        self.real = os.rename
        self.attempts = 0
        self.failures = 0
        self.block: threading.Event | None = None
        self.blocked = threading.Event()
        self.renamed = threading.Event()

    def __call__(self, src: str, dst: str) -> None:
        if Path(dst).name == KEY:
            self.attempts += 1
            if self.failures:
                self.failures -= 1
                raise OSError(28, "No space left on device")
            if self.block is not None:
                self.blocked.set()
                assert self.block.wait(5)
        self.real(src, dst)
        if Path(dst).name == KEY:
            self.renamed.set()


@pytest.fixture
def replace() -> object:
    """Observe and control the real atomic rename of the history file."""
    wrapper = _Replace()
    with patch("atomicwrites.os.rename", wrapper):
        yield wrapper


def _entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id=ENTRY_ID,
        version=3,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
    )
    entry.add_to_hass(hass)
    return entry


def _response(*incident_ids: str) -> dict[str, object]:
    return {
        "emergencies": [
            {
                "id": incident_id,
                "headline": f"Fire {incident_id}",
                "alertLevelInfoPrepared": {
                    "text": "Advice",
                    "level": "moderate",
                    "style": "yellow",
                },
                "emergencyTimestampPrepared": {
                    "date": "2026-07-20T01:00:00+00:00",
                    "formattedTime": "11:00 am AEST",
                    "prefix": "Effective from",
                    "updatedTime": "2026-07-20T01:00:00+00:00",
                },
                "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                "cardBody": {"type": "Bush Fire", "status": "Being controlled"},
                "geometry": {"type": "Point", "coordinates": [151.2, -33.8, 0]},
            }
            for incident_id in incident_ids
        ],
        "features": [],
    }


def _client(*incident_ids: str) -> MagicMock:
    client = MagicMock()
    client.async_get_emergencies_by_state = AsyncMock(return_value=_response(*incident_ids))
    return client


def _coordinator(hass: HomeAssistant, client: MagicMock) -> ABCEmergencyCoordinator:
    return ABCEmergencyCoordinator(
        hass,
        client,
        _entry(hass),
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )


def _stored_ids(path: Path) -> set[str]:
    return set(json.loads(path.read_text())["data"]["seen_incidents"])


def _record_new_incidents(hass: HomeAssistant) -> list[str]:
    fired: list[str] = []

    @callback
    def _record(event: Event) -> None:
        fired.append(event.data["incident_id"])

    hass.bus.async_listen("abc_emergency_new_incident", _record)
    return fired


async def test_empty_history_is_written_once(
    hass: HomeAssistant, history_path: Path, replace: _Replace
) -> None:
    """The first empty snapshot is stored once; unchanged polls add no writes."""
    coordinator = _coordinator(hass, _client())
    await coordinator.async_load_seen_incidents()

    for _ in range(4):
        await coordinator._async_update_data()

    assert _stored_ids(history_path) == set()
    assert replace.attempts == 1


@pytest.mark.parametrize("incident_ids", [(), ("A",)])
async def test_swallowed_write_error_is_retried_on_unchanged_poll(
    hass: HomeAssistant,
    history_path: Path,
    replace: _Replace,
    freezer: FrozenDateTimeFactory,
    incident_ids: tuple[str, ...],
) -> None:
    """A write the real Store swallows stays dirty until a poll lands it."""
    coordinator = _coordinator(hass, _client(*incident_ids))
    await coordinator.async_load_seen_incidents()
    replace.failures = 1

    await coordinator.async_refresh()
    assert not history_path.exists()
    assert coordinator._has_persisted_seen_incidents is False

    await coordinator._async_update_data()
    await coordinator._async_update_data()

    assert replace.attempts == 2
    assert history_path.exists()
    assert coordinator._has_persisted_seen_incidents is True


async def test_failed_update_of_existing_history_is_retried_by_polls(
    hass: HomeAssistant, history_path: Path, replace: _Replace
) -> None:
    """A failed rewrite keeps the old file, does not fail the poll and retries."""
    client = _client("A")
    coordinator = _coordinator(hass, client)
    await coordinator.async_load_seen_incidents()
    await coordinator._async_update_data()
    client.async_get_emergencies_by_state.return_value = _response("A", "B")
    replace.failures = 1

    data = await coordinator._async_update_data()

    assert {incident.id for incident in data.incidents} == {"A", "B"}
    assert _stored_ids(history_path) == {"A"}

    await coordinator._async_update_data()

    assert _stored_ids(history_path) == {"A", "B"}


async def test_unreadable_history_path_stays_dirty_until_repaired(
    hass: HomeAssistant, history_path: Path
) -> None:
    """A target that can be neither written nor read back is not marked saved."""
    coordinator = _coordinator(hass, _client("A"))
    await coordinator.async_load_seen_incidents()
    history_path.mkdir(parents=True)

    await coordinator._async_update_data()
    assert coordinator._has_persisted_seen_incidents is False

    history_path.rmdir()
    await coordinator._async_update_data()

    assert _stored_ids(history_path) == {"A"}


async def test_save_while_stopping_lands_on_final_write(
    hass: HomeAssistant, history_path: Path, replace: _Replace
) -> None:
    """The deferred shutdown write is accepted and happens exactly once."""
    coordinator = _coordinator(hass, _client("A"))
    await coordinator.async_load_seen_incidents()
    hass.set_state(CoreState.stopping)

    await coordinator._async_update_data()
    assert not history_path.exists()
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()

    assert _stored_ids(history_path) == {"A"}
    assert replace.attempts == 1
    hass.set_state(CoreState.running)


@pytest.mark.parametrize("phase", ["pending", "queued", "writing"])
async def test_permanent_removal_drains_shutdown_history(
    hass: HomeAssistant, history_path: Path, replace: _Replace, phase: str
) -> None:
    """Even a deferred write from an unloaded coordinator cannot restore history."""
    entry = _entry(hass)
    with patch(CLIENT, return_value=_client()) as client_class:
        assert await hass.config_entries.async_setup(entry.entry_id)
        coordinator = hass.data[DOMAIN][ENTRY_ID]
        client_class.return_value.async_get_emergencies_by_state.return_value = _response("late")
        hass.set_state(CoreState.stopping)
        try:
            await coordinator._async_update_data()
            assert _stored_ids(history_path) == set()
            assert await hass.config_entries.async_unload(ENTRY_ID)
            assert ENTRY_ID not in hass.data[DOMAIN]
            if phase == "queued":
                # Queue removal first and the already dispatched final callback
                # second on the same real FIFO lock. No timing assumptions.
                lock = coordinator._store._write_lock
                acquire = lock.acquire
                waiting: asyncio.Queue[None] = asyncio.Queue()

                async def observe_acquire() -> bool:
                    waiting.put_nowait(None)
                    return await acquire()

                attempts = replace.attempts
                with patch.object(lock, "acquire", observe_acquire):
                    await acquire()
                    try:
                        removal = hass.async_create_task(hass.config_entries.async_remove(ENTRY_ID))
                        await asyncio.wait_for(waiting.get(), 5)
                        hass.set_state(CoreState.final_write)
                        hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
                        await asyncio.wait_for(waiting.get(), 5)
                    finally:
                        lock.release()
                    await removal
                    await hass.async_block_till_done()
                assert replace.attempts == attempts
            elif phase == "writing":
                replace.block = threading.Event()
                hass.set_state(CoreState.final_write)
                hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
                assert await hass.async_add_executor_job(replace.blocked.wait, 5)
                removal = hass.async_create_task(hass.config_entries.async_remove(ENTRY_ID))
                await asyncio.wait([removal], timeout=0.2)
                replace.block.set()
                await removal
            else:
                await hass.config_entries.async_remove(ENTRY_ID)
                assert not history_path.exists()
                hass.set_state(CoreState.final_write)
                hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
            await hass.async_block_till_done()
            assert not history_path.exists()
        finally:
            hass.set_state(CoreState.running)


async def test_empty_first_refresh_survives_restart(
    hass: HomeAssistant, history_path: Path
) -> None:
    """After an empty first refresh, a reload announces the first new incident."""
    entry = _entry(hass)
    fired = _record_new_incidents(hass)
    with patch(CLIENT) as client_class:
        client_class.return_value = _client()
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert history_path.exists()
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert entry.entry_id not in hass.data[DOMAIN]

        client_class.return_value = _client("A")
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert fired == ["A"]
    assert _stored_ids(history_path) == {"A"}
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("retire", ["unload", "remove"])
async def test_late_refresh_after_retirement_writes_and_announces_nothing(
    hass: HomeAssistant, history_path: Path, retire: str
) -> None:
    """A response that arrives after unload or removal is discarded."""
    entry = _entry(hass)
    fired = _record_new_incidents(hass)
    started = asyncio.Event()
    release = asyncio.Event()

    async def _pending(_: str) -> dict[str, object]:
        started.set()
        await release.wait()
        return _response("late")

    with patch(CLIENT) as client_class:
        client = client_class.return_value = _client()
        assert await hass.config_entries.async_setup(entry.entry_id)
        coordinator = hass.data[DOMAIN][ENTRY_ID]
        client.async_get_emergencies_by_state = AsyncMock(side_effect=_pending)
        update = hass.async_create_task(coordinator._async_update_data())
        await started.wait()
        action: Callable = getattr(hass.config_entries, f"async_{retire}")
        await action(entry.entry_id)
        release.set()
        await update
        await hass.async_block_till_done()

    assert fired == []
    if retire == "remove":
        assert not history_path.exists()
    else:
        assert _stored_ids(history_path) == set()


@pytest.mark.parametrize("operation", ["remove", "reload"])
@pytest.mark.parametrize("person", [False, True])
async def test_history_outlives_core_unload_deadline(
    hass: HomeAssistant, history_path: Path, replace: _Replace, operation: str, person: bool
) -> None:
    """Core may return from unload while an executor rename is still pending."""
    if person:
        hass.states.async_set("person.john", "home", {"latitude": -33.87, "longitude": 151.21})
        MockConfigEntry(
            domain=DOMAIN,
            entry_id=ENTRY_ID,
            version=3,
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON, CONF_PERSON_ENTITY_ID: "person.john"},
            unique_id="abc_emergency_person_john",
        ).add_to_hass(hass)
    else:
        _entry(hass)
    fired = _record_new_incidents(hass)
    with patch(CLIENT, return_value=_client()) as client_class:
        assert await hass.config_entries.async_setup(ENTRY_ID)
        coordinator = hass.data[DOMAIN][ENTRY_ID]
        client_class.return_value.async_get_emergencies_by_state.return_value = _response("A")
        release = replace.block = threading.Event()
        update = hass.async_create_task(coordinator.async_refresh())
        try:
            assert await hass.async_add_executor_job(replace.blocked.wait, 5)
            # Only the old rename is paused. Compress Core's ten-second wait.
            replace.block = None
            wait = asyncio.wait
            deadline = asyncio.Event()

            async def short_wait(tasks, *, timeout=None, return_when=asyncio.ALL_COMPLETED):
                if timeout == 10:
                    deadline.set()
                    timeout = 0.05
                return await wait(tasks, timeout=timeout, return_when=return_when)

            with patch.object(asyncio, "wait", short_wait):
                assert await hass.config_entries.async_unload(ENTRY_ID)
            assert deadline.is_set() and not update.done()
            client_class.return_value.async_get_emergencies_by_state.return_value = _response(
                "A", "B"
            )
            action = hass.async_create_task(
                hass.config_entries.async_remove(ENTRY_ID)
                if operation == "remove"
                else hass.config_entries.async_setup(ENTRY_ID)
            )
            await wait([action], timeout=0.3)
            early = action.done()
        finally:
            release.set()
        await update
        assert await action
        await hass.async_block_till_done()
        if operation == "remove":
            assert not history_path.exists()
        else:
            assert _stored_ids(history_path) == {"A", "B"}
            assert fired == ["A", "B"]
            assert await hass.config_entries.async_unload(ENTRY_ID)
        assert not early


async def test_removal_waits_for_write_in_progress(
    hass: HomeAssistant, history_path: Path, replace: _Replace
) -> None:
    """A write already in the executor cannot recreate removed history."""
    entry = _entry(hass)
    with patch(CLIENT) as client_class:
        client = client_class.return_value = _client()
        assert await hass.config_entries.async_setup(entry.entry_id)
        coordinator = hass.data[DOMAIN][ENTRY_ID]
        client.async_get_emergencies_by_state.return_value = _response("A")
        replace.block = threading.Event()
        update = hass.async_create_task(coordinator._async_update_data())
        assert await hass.async_add_executor_job(replace.blocked.wait, 5)

        removal = hass.async_create_task(hass.config_entries.async_remove(entry.entry_id))
        await asyncio.wait([removal], timeout=0.2)
        replace.block.set()
        await removal
        await update
        await hass.async_block_till_done()

    assert not history_path.exists()


@pytest.mark.parametrize("operation", ["refresh", "migration"])
async def test_cancelled_write_cannot_restore_removed_history(
    hass: HomeAssistant, history_path: Path, replace: _Replace, operation: str
) -> None:
    """Cancelling a refresh or migration cannot stop a rename already off-loop."""
    entry = _entry(hass)
    with patch(CLIENT) as client_class:
        client = client_class.return_value = _client()
        if operation == "refresh":
            assert await hass.config_entries.async_setup(entry.entry_id)
            coordinator = hass.data[DOMAIN][ENTRY_ID]
            client.async_get_emergencies_by_state.return_value = _response("private")
            work = coordinator.async_refresh()
        else:
            history_path.parent.mkdir(parents=True)
            history_path.write_text(
                json.dumps({"version": 1, "key": KEY, "data": {"seen_ids": ["private"]}})
            )
            work = _person_coordinator(hass, entry, client).async_load_seen_incidents()
        replace.renamed.clear()
        replace.block = threading.Event()
        update = hass.async_create_task(work)
        try:
            assert await hass.async_add_executor_job(replace.blocked.wait, 5)
            update.cancel()
            await asyncio.sleep(0)
            update.cancel()
            await asyncio.sleep(0)
            drained_early = update.done()
        finally:
            replace.block.set()
        with pytest.raises(asyncio.CancelledError):
            await update
        await hass.config_entries.async_remove(entry.entry_id)
        assert await hass.async_add_executor_job(replace.renamed.wait, 5)
        await hass.async_block_till_done()
    assert not drained_early
    assert not history_path.exists()


async def test_removal_after_failed_unload_retires_the_coordinator(
    hass: HomeAssistant, history_path: Path
) -> None:
    """A coordinator left registered by a failed unload cannot write again."""
    entry = _entry(hass)
    with patch(CLIENT) as client_class:
        client_class.return_value = _client("A")
        assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = hass.data[DOMAIN][ENTRY_ID]
    with patch.object(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=False)):
        assert not await hass.config_entries.async_unload(entry.entry_id)
    assert hass.data[DOMAIN][ENTRY_ID] is coordinator

    await async_remove_entry(hass, entry)
    await coordinator._async_update_data()

    assert not history_path.exists()
    await coordinator.async_shutdown()


def _person_coordinator(
    hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock
) -> ABCEmergencyCoordinator:
    return ABCEmergencyCoordinator(
        hass,
        client,
        entry,
        instance_type=INSTANCE_TYPE_PERSON,
        person_entity_id="person.john",
    )


def _set_gps(hass: HomeAssistant, available: bool) -> None:
    if available:
        hass.states.async_set("person.john", "home", {"latitude": -33.87, "longitude": 151.21})
    else:
        hass.states.async_set("person.john", "unknown", {})


async def test_first_run_without_gps_does_not_initialize_history(
    hass: HomeAssistant, history_path: Path
) -> None:
    """Nothing was observed, so a restart must still suppress the first sighting."""
    fired = _record_new_incidents(hass)
    entry = _entry(hass)
    _set_gps(hass, False)
    coordinator = _person_coordinator(hass, entry, _client("A"))
    await coordinator.async_load_seen_incidents()
    await coordinator._async_update_data()
    assert not history_path.exists()

    _set_gps(hass, True)
    restarted = _person_coordinator(hass, entry, _client("A"))
    await restarted.async_load_seen_incidents()
    await restarted.async_refresh()
    await hass.async_block_till_done()

    assert fired == []
    assert _stored_ids(history_path) == {"A"}


async def test_person_private_refresh_does_not_write_unpublished_history(
    hass: HomeAssistant, history_path: Path
) -> None:
    """Only a full Home Assistant refresh checkpoints its newly accepted observation."""
    _set_gps(hass, True)
    coordinator = _person_coordinator(hass, _entry(hass), _client("A"))
    snapshot = await coordinator._async_update_data()
    assert {incident.id for incident in snapshot.incidents} == {"A"}
    assert coordinator.data is None
    assert not history_path.exists()

    await coordinator.async_refresh()
    assert coordinator.data is not None
    assert _stored_ids(history_path) == {"A"}
    assert S_IMODE(history_path.stat().st_mode) == 0o600


async def test_partial_person_history_write_leaves_no_orphan(
    hass: HomeAssistant, history_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An error inside write(), before close or rename, must clean up the prefix."""
    _set_gps(hass, True)
    entry = _entry(hass)
    marker = "SYNTHETIC_PRIVATE_SIGHTING"
    client = _client("A")
    coordinator = _person_coordinator(hass, entry, client)
    await coordinator.async_refresh()
    original = history_path.read_bytes()
    client.async_get_emergencies_by_state.return_value = _response("A", marker)
    real_open = io.open
    partial: list[Path] = []

    def open_file(file: str, mode: str = "r", *args: object, **kwargs: object) -> object:
        stream = real_open(file, mode, *args, **kwargs)
        if (
            not isinstance(file, str)
            or history_path.parent not in (Path(file), Path(file).parent)
            or "w" not in mode
        ):
            return stream
        write = stream.write

        def short_write(payload: bytes | str) -> None:
            prefix = payload[:-8]
            assert marker in str(prefix)
            write(prefix)
            stream.flush()
            partial.append(Path(stream.name))
            raise OSError(28, "No space left on device")

        stream.write = short_write
        return stream

    # Core debug logging separately prints live event payloads. Inspect the
    # storage failure at normal warning/error levels, not the event stream.
    with caplog.at_level(logging.WARNING), patch("io.open", open_file):
        await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert len(partial) == 1
    assert history_path.read_bytes() == original
    assert marker not in caplog.text
    assert not partial[0].exists()
    await coordinator.async_refresh()
    assert _stored_ids(history_path) == {"A", marker}
    await coordinator.async_remove_storage()
    assert not history_path.exists()


async def test_person_history_private_on_next_successful_replace(
    hass: HomeAssistant, history_path: Path, replace: _Replace
) -> None:
    """A legacy mode survives reads and failed saves but not a successful write."""
    fired = _record_new_incidents(hass)
    _set_gps(hass, True)
    entry = _entry(hass)
    first = _person_coordinator(hass, entry, _client("A"))
    await first.async_refresh()
    history_path.chmod(0o644)
    original = history_path.read_bytes()
    restarted = _person_coordinator(hass, entry, _client("A", "B"))
    await restarted.async_load_seen_incidents()
    assert history_path.read_bytes() == original
    replace.failures = 1
    await restarted.async_refresh()
    assert history_path.read_bytes() == original
    assert S_IMODE(history_path.stat().st_mode) == 0o644
    await restarted.async_refresh()
    await hass.async_block_till_done()
    assert fired == ["B"]
    assert _stored_ids(history_path) == {"A", "B"}
    assert S_IMODE(history_path.stat().st_mode) == 0o600


async def test_invalid_history_time_does_not_log_private_values(
    hass: HomeAssistant, history_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    coordinator = _person_coordinator(hass, _entry(hass), _client())
    await coordinator._store.async_save({"seen_incidents": {"private-sighting": "private-time"}})
    with caplog.at_level(logging.DEBUG, logger="custom_components.abcemergency.coordinator"):
        await coordinator.async_load_seen_incidents()
    assert _stored_ids(history_path) == set()
    assert "private-sighting" not in caplog.text
    assert "private-time" not in caplog.text


@pytest.mark.parametrize(("days", "announced"), [(20, []), (31, ["A"])])
async def test_return_from_gps_loss_before_and_after_expiry(
    hass: HomeAssistant,
    history_path: Path,
    replace: _Replace,
    freezer: FrozenDateTimeFactory,
    days: int,
    announced: list[str],
) -> None:
    """Loss never renews a sighting; expiry is stored once, then re-announced."""
    fired = _record_new_incidents(hass)
    _set_gps(hass, True)
    coordinator = _person_coordinator(hass, _entry(hass), _client("A"))
    await coordinator.async_load_seen_incidents()
    await coordinator.async_refresh()
    original = history_path.read_text()
    replace.attempts = 0
    freezer.tick(delta=timedelta(days=days))
    _set_gps(hass, False)

    for _ in range(3):
        await coordinator.async_refresh()

    expired = days > 30
    assert replace.attempts == int(expired)
    assert _stored_ids(history_path) == (set() if expired else {"A"})
    assert expired or history_path.read_text() == original
    assert fired == []

    _set_gps(hass, True)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert fired == announced


async def test_load_that_migrates_the_file_does_not_deadlock(
    hass: HomeAssistant, history_path: Path
) -> None:
    """``Store`` saves from inside a migrating load, e.g. after a downgrade."""
    history_path.parent.mkdir(parents=True)
    history_path.write_text(
        json.dumps(
            {
                "version": 2,
                "minor_version": 2,
                "key": KEY,
                "data": {"seen_incidents": {"A": "2999-01-01T00:00:00+00:00"}},
            }
        )
    )
    coordinator = _coordinator(hass, _client("A"))

    async with asyncio.timeout(5):
        await coordinator.async_load_seen_incidents()

    assert coordinator._seen_incident_ids == {"A"}
    assert json.loads(history_path.read_text())["minor_version"] == 1


async def test_real_store_migrates_v1_incident_list_through_setup_and_restart(
    hass: HomeAssistant, history_path: Path
) -> None:
    """Real Store loads v1 ids, preserves all ids, and setup announces only new incidents."""
    history_path.parent.mkdir(parents=True)
    history_path.write_text(
        json.dumps(
            {
                "version": 1,
                "minor_version": 1,
                "key": KEY,
                "data": {"seen_ids": ["A", "B"]},
            }
        )
    )
    fired = _record_new_incidents(hass)
    entry = _entry(hass)

    with patch(CLIENT) as client_class:
        client_class.return_value = _client("A", "B", "C")
        async with asyncio.timeout(5):
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()

    assert fired == ["C"]
    stored = json.loads(history_path.read_text())
    assert stored["version"] == 2
    assert set(stored["data"]["seen_incidents"]) == {"A", "B", "C"}
    assert S_IMODE(history_path.stat().st_mode) == 0o600

    assert await hass.config_entries.async_unload(entry.entry_id)
    with patch(CLIENT) as client_class:
        client_class.return_value = _client("A", "B", "C", "D")
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert fired == ["C", "D"]
    assert _stored_ids(history_path) == {"A", "B", "C", "D"}
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_v1_migration_write_failures_preserve_history_and_retry(
    hass: HomeAssistant, history_path: Path, replace: _Replace
) -> None:
    """Failed v1 writes keep setup available and retry until history lands."""
    history_path.parent.mkdir(parents=True)
    original = {
        "version": 1,
        "minor_version": 1,
        "key": KEY,
        "data": {"seen_ids": ["A", "B"]},
    }
    history_path.write_text(json.dumps(original))
    replace.failures = 2
    fired = _record_new_incidents(hass)
    entry = _entry(hass)

    with patch(CLIENT) as client_class:
        client_class.return_value = _client("A", "B", "C")
        async with asyncio.timeout(5):
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()

    assert fired == ["C"]
    assert json.loads(history_path.read_text()) == original
    coordinator = hass.data[DOMAIN][ENTRY_ID]
    assert coordinator._seen_incident_ids == {"A", "B", "C"}
    assert coordinator._has_persisted_seen_incidents is False
    assert replace.attempts == 2

    await coordinator._async_update_data()

    assert replace.attempts == 3
    assert coordinator._has_persisted_seen_incidents is True
    assert _stored_ids(history_path) == {"A", "B", "C"}
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_history_store_does_not_swallow_non_migration_write_error(
    hass: HomeAssistant,
) -> None:
    """A Store write error outside a failed v1 migration remains visible."""
    store = _HistoryStore(hass, 2, KEY)

    with (
        patch("homeassistant.helpers.storage.Store.async_load", side_effect=WriteError("write")),
        pytest.raises(WriteError),
    ):
        await store.async_load()


@pytest.mark.parametrize(
    "stored",
    [
        ["invalid"],
        {"version": 2, "data": None},
        {"data": {"bad": 2}},
        {"data": {"bad": ["ok", 2]}},
        {"data": {"bad": {"nested": {"unexpected": "value"}}}},
    ],
)
async def test_history_store_rejects_non_object_readback(
    hass: HomeAssistant, stored: object
) -> None:
    """Invalid top-level or payload JSON cannot become incident history."""
    store = _HistoryStore(hass, 2, KEY)
    with (
        patch.object(hass, "async_add_executor_job", AsyncMock(return_value=stored)),
        pytest.raises(HomeAssistantError, match="Invalid incident history storage"),
    ):
        await store._async_read_saved_data()


@pytest.mark.parametrize(
    ("version", "data"),
    [(0, {"seen_ids": ["A"]}), (1, {"unrecognized": []}), (3, {})],
)
async def test_history_store_rejects_unsupported_data_without_rewrite(
    hass: HomeAssistant,
    history_path: Path,
    version: int,
    data: dict[str, object],
) -> None:
    """Unsupported storage shapes fail explicitly instead of replacing history."""
    history_path.parent.mkdir(parents=True)
    original = {
        "version": version,
        "minor_version": 1,
        "key": KEY,
        "data": data,
    }
    history_path.write_text(json.dumps(original))
    store = _HistoryStore(hass, 2, KEY)

    with pytest.raises(HomeAssistantError):
        await store.async_load()

    assert json.loads(history_path.read_text()) == original
