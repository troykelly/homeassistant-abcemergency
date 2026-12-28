"""One private grant owner per exact Zone load, withdrawn when unload starts (#304)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from unittest.mock import patch

import pytest
from homeassistant.auth.models import RefreshToken
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import _attempts as attempts
from custom_components.abcemergency import async_unload_entry
from custom_components.abcemergency._attempt_binding import FixedBinding
from custom_components.abcemergency._attempt_lifecycle import (
    _REGISTRATIONS,
    async_register_attempt_owner,
)
from custom_components.abcemergency._attempt_owner import AttemptOwner
from custom_components.abcemergency.const import DOMAIN

from .test_attempt_binding import CHANNEL, LEGACY, NORTH, qualified
from .test_attempt_binding import session as session
from .test_attempt_binding import zone as zone
from .test_attempt_owner import grant as grant
from .test_attempt_owner import owner as owner

modern = pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")


async def _live(
    owner: AttemptOwner, grant: FixedBinding, session: RefreshToken
) -> attempts.Attempts:
    assert await owner.async_replace(grant, lambda: None)
    journal = owner.resolve(session.user.id, session.id)
    assert journal is not None
    return journal


def _withdrawn(owner: AttemptOwner, grant: FixedBinding, session: RefreshToken) -> bool:
    return (
        owner._closed
        and owner.resolve(session.user.id, session.id) is None
        and not grant.channels(session.user.id)
    )


async def test_nothing_registers_an_owner(hass: HomeAssistant, zone: MockConfigEntry) -> None:
    """Setup and unload without an owner leave no registry behind, on every Core."""
    assert _REGISTRATIONS not in hass.data
    assert await hass.config_entries.async_reload(zone.entry_id)
    assert await hass.config_entries.async_unload(zone.entry_id)
    assert zone.state is ConfigEntryState.NOT_LOADED
    assert _REGISTRATIONS not in hass.data


@pytest.mark.skipif(not LEGACY, reason="Only Core before 2026.2.3")
async def test_legacy_core_refuses_registration(hass: HomeAssistant, zone: MockConfigEntry) -> None:
    assert not async_register_attempt_owner(hass, zone, AttemptOwner(hass, zone))
    assert _REGISTRATIONS not in hass.data
    assert await hass.config_entries.async_unload(zone.entry_id)


@modern
async def test_refuses_wrong_or_repeated_registration(
    hass: HomeAssistant, zone: MockConfigEntry, owner: AttemptOwner
) -> None:
    def loaded(data: dict[str, object], domain: str = DOMAIN) -> MockConfigEntry:
        entry = MockConfigEntry(domain=domain, version=3, data=data)
        entry.add_to_hass(hass)
        entry.mock_state(hass, ConfigEntryState.LOADED)
        hass.data[DOMAIN][entry.entry_id] = hass.data[DOMAIN][zone.entry_id]
        return entry

    person = loaded({"instance_type": "person", "person_entity_id": "person.synthetic"})
    state = loaded({"instance_type": "state", "state": "nsw"})
    foreign = loaded({"instance_type": "zone"}, domain="other")
    unregistered = MockConfigEntry(domain=DOMAIN, version=3, data=dict(zone.data))
    for entry in (person, state, foreign, unregistered):
        assert not async_register_attempt_owner(hass, entry, AttemptOwner(hass, entry))
    # An owner of one entry cannot be registered for another.
    assert not async_register_attempt_owner(hass, person, owner)
    closed = AttemptOwner(hass, zone)
    await closed.async_close()
    assert not async_register_attempt_owner(hass, zone, closed)
    assert _REGISTRATIONS not in hass.data

    assert async_register_attempt_owner(hass, zone, owner)
    assert not async_register_attempt_owner(hass, zone, owner)
    assert not async_register_attempt_owner(hass, zone, AttemptOwner(hass, zone))
    await owner.async_close()


@modern
async def test_refuses_unloaded_disabled_or_stopping(
    hass: HomeAssistant, zone: MockConfigEntry
) -> None:
    candidate = AttemptOwner(hass, zone)
    running = hass.state
    hass.set_state(CoreState.stopping)
    try:
        assert not async_register_attempt_owner(hass, zone, candidate)
    finally:
        hass.set_state(running)
    zone.mock_state(hass, ConfigEntryState.FAILED_UNLOAD)
    assert not async_register_attempt_owner(hass, zone, candidate)
    zone.mock_state(hass, ConfigEntryState.LOADED)
    with patch.object(zone, "disabled_by", ConfigEntryDisabler.USER):
        assert not async_register_attempt_owner(hass, zone, candidate)
    assert async_register_attempt_owner(hass, zone, candidate)
    await hass.config_entries.async_unload(zone.entry_id)
    assert not async_register_attempt_owner(hass, zone, AttemptOwner(hass, zone))
    assert _REGISTRATIONS not in hass.data or not hass.data[_REGISTRATIONS]


@modern
async def test_withdraws_before_any_await_and_drains_before_platforms(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
) -> None:
    live = grant()
    journal = await _live(owner, live, session)
    assert async_register_attempt_owner(hass, zone, owner)
    seen: list[str] = []
    close = AttemptOwner.async_close

    async def first_await(self: AttemptOwner) -> None:
        # The first thing unload awaits: the grant must already be gone.
        assert self._closed and self._grant is None and not live.channels(session.user.id)
        seen.append("drain")
        await close(self)

    unload_platforms = hass.config_entries.async_unload_platforms

    async def platforms(*args: object) -> bool:
        assert not journal.available and seen == ["drain"]
        assert hass.data[DOMAIN][zone.entry_id] is owner._coordinator
        seen.append("platforms")
        return await unload_platforms(*args)  # type: ignore[arg-type]

    with (
        patch.object(AttemptOwner, "async_close", first_await),
        patch.object(hass.config_entries, "async_unload_platforms", platforms),
    ):
        # Called directly, Core has not changed the state: only withdrawal fences it.
        assert zone.state is ConfigEntryState.LOADED
        assert await async_unload_entry(hass, zone)
    assert seen == ["drain", "platforms"]
    assert _withdrawn(owner, live, session) and not journal.available
    assert not hass.data[_REGISTRATIONS]


@modern
@pytest.mark.parametrize("during", ["drain", "markers", "platforms"])
async def test_cancelled_unload_still_drains(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
    during: str,
) -> None:
    live = grant()
    journal = await _live(owner, live, session)
    assert async_register_attempt_owner(hass, zone, owner)
    started, release = asyncio.Event(), asyncio.Event()

    async def block(*args: object) -> bool:
        started.set()
        await release.wait()
        return True

    target = {
        "markers": "custom_components.abcemergency.async_stop_marker_retirement",
        "platforms": "homeassistant.config_entries.ConfigEntries.async_unload_platforms",
    }
    if during == "drain":
        await journal._lock.acquire()
        patcher = None
    else:
        patcher = patch(target[during], block)
        patcher.start()
    try:
        unload = hass.async_create_task(hass.config_entries.async_unload(zone.entry_id))
        if during == "drain":
            await asyncio.sleep(0)
        else:
            await asyncio.wait_for(started.wait(), 5)
        assert _withdrawn(owner, live, session)
        unload.cancel()
        await asyncio.sleep(0)
        unload.cancel()
        if during == "drain":
            # The drain is not abandoned by repeated cancellation.
            assert not unload.done()
            journal._lock.release()
        else:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await unload
    finally:
        if patcher is not None:
            patcher.stop()
    assert not journal.available and journal._closed
    assert not hass.data[_REGISTRATIONS]
    # The interrupted load stays withdrawn: nothing can be registered for it.
    assert zone.state is not ConfigEntryState.LOADED
    assert not async_register_attempt_owner(hass, zone, AttemptOwner(hass, zone))


@modern
async def test_attempt_in_progress_is_drained_once(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current = qualified(hass, zone)
    assert await owner.async_replace(grant(), lambda: current)
    journal = owner.resolve(session.user.id, session.id)
    assert journal is not None and await journal.async_refresh()
    assert async_register_attempt_owner(hass, zone, owner)
    saved, release = asyncio.Event(), asyncio.Event()
    save = journal._save

    async def pause(state: attempts._State) -> bool:
        result = await save(state)
        saved.set()
        await release.wait()
        return result

    closes: list[attempts.Attempts] = []
    close = attempts.Attempts.async_close

    async def count(self: attempts.Attempts) -> None:
        closes.append(self)
        await close(self)

    monkeypatch.setattr(journal, "_save", pause)
    monkeypatch.setattr(attempts.Attempts, "async_close", count)
    calls: list[str] = []

    def send() -> attempts.Outcome:
        calls.append("sent")
        return attempts.Outcome.UNKNOWN

    attempt = hass.async_create_task(journal.async_attempt(NORTH, session.user.id, CHANNEL, send))
    await asyncio.wait_for(saved.wait(), 5)
    unload = hass.async_create_task(hass.config_entries.async_unload(zone.entry_id))
    await asyncio.sleep(0)
    assert owner.resolve(session.user.id, session.id) is None
    for _ in range(5):
        await asyncio.sleep(0)
    assert not unload.done() and zone.entry_id in hass.data[DOMAIN]
    release.set()
    assert await attempt is None
    assert await unload
    assert calls == []
    assert closes == [journal] and not journal.available
    assert zone.state is ConfigEntryState.NOT_LOADED


@modern
async def test_failed_drain_is_logged_and_the_unload_succeeds(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
    caplog: pytest.LogCaptureFixture,
) -> None:
    live = grant()
    journal = await _live(owner, live, session)
    assert async_register_attempt_owner(hass, zone, owner)

    async def broken(self: attempts.Attempts) -> None:
        self._retire()
        raise RuntimeError(session.id, CHANNEL)

    with patch.object(attempts.Attempts, "async_close", broken):
        assert await hass.config_entries.async_unload(zone.entry_id)
        await hass.async_block_till_done()
    assert zone.state is ConfigEntryState.NOT_LOADED
    assert _withdrawn(owner, live, session) and not journal.available
    assert not hass.data[_REGISTRATIONS]
    assert not async_register_attempt_owner(hass, zone, AttemptOwner(hass, zone))
    assert "Could not finish closing a private ABC Emergency grant" in caplog.text
    assert "Could not close the private ABC Emergency attempts journal" in caplog.text
    assert "never retrieved" not in caplog.text
    assert not journal._closed
    assert session.id not in caplog.text and CHANNEL not in caplog.text
    # Retry cleanup without reviving the old grant. Only a new load can take a new owner.
    await owner.async_close()
    assert journal._closed and _withdrawn(owner, live, session)
    assert await hass.config_entries.async_setup(zone.entry_id)
    assert not async_register_attempt_owner(hass, zone, owner)
    successor = AttemptOwner(hass, zone)
    assert async_register_attempt_owner(hass, zone, successor)
    assert await successor.async_replace(grant(), lambda: None)
    assert await hass.config_entries.async_unload(zone.entry_id)


@modern
async def test_cancelled_journal_waiter_still_reports_close_failure_privately(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
    caplog: pytest.LogCaptureFixture,
) -> None:
    journal = await _live(owner, grant(), session)
    started, release = asyncio.Event(), asyncio.Event()

    async def broken(self: attempts.Attempts) -> None:
        started.set()
        await release.wait()
        raise RuntimeError(session.id, CHANNEL)

    with patch.object(attempts.Attempts, "async_close", broken):
        waiter = hass.async_create_task(attempts.async_close_entry_journal(hass, zone))
        await asyncio.wait_for(started.wait(), 5)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        release.set()
        await hass.async_block_till_done()
    assert "Could not close the private ABC Emergency attempts journal" in caplog.text
    assert "never retrieved" not in caplog.text
    assert session.id not in caplog.text and CHANNEL not in caplog.text
    assert not journal.available and not journal._closed
    await owner.async_close()
    assert journal._closed


@modern
async def test_failed_platform_unload_leaves_entry_withdrawn(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
) -> None:
    live = grant()
    journal = await _live(owner, live, session)
    assert async_register_attempt_owner(hass, zone, owner)
    with patch(
        "homeassistant.config_entries.ConfigEntries.async_unload_platforms",
        side_effect=RuntimeError,
    ):
        assert not await hass.config_entries.async_unload(zone.entry_id)
    assert zone.state is ConfigEntryState.FAILED_UNLOAD
    assert zone.entry_id in hass.data[DOMAIN]
    assert _withdrawn(owner, live, session) and not journal.available
    assert not async_register_attempt_owner(hass, zone, AttemptOwner(hass, zone))


@modern
async def test_reload_never_moves_an_owner(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
) -> None:
    live = grant()
    journal = await _live(owner, live, session)
    assert async_register_attempt_owner(hass, zone, owner)
    async with journal._lock:
        first = hass.async_create_task(hass.config_entries.async_reload(zone.entry_id))
        second = hass.async_create_task(hass.config_entries.async_reload(zone.entry_id))
        await asyncio.sleep(0)
        assert _withdrawn(owner, live, session)
    assert await first and await second
    assert zone.state is ConfigEntryState.LOADED
    assert not journal.available and not hass.data[_REGISTRATIONS]
    # The old owner can neither be registered for nor serve the new load.
    assert not async_register_attempt_owner(hass, zone, owner)
    assert not await owner.async_replace(grant(), lambda: None)
    successor = AttemptOwner(hass, zone)
    assert async_register_attempt_owner(hass, zone, successor)
    assert await successor.async_replace(grant(), lambda: None)
    assert await hass.config_entries.async_unload(zone.entry_id)
    assert successor._closed and not hass.data[_REGISTRATIONS]


@modern
@pytest.mark.parametrize("change", ["remove", "disable", "options", "data"])
async def test_removal_disable_and_settings_change(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
    change: str,
) -> None:
    live = grant()
    journal = await _live(owner, live, session)
    assert async_register_attempt_owner(hass, zone, owner)
    if change == "remove":
        await hass.config_entries.async_remove(zone.entry_id)
    elif change == "disable":
        await hass.config_entries.async_set_disabled_by(zone.entry_id, ConfigEntryDisabler.USER)
    else:
        hass.config_entries.async_update_entry(zone, **{change: {**getattr(zone, change), "x": 1}})
        # The binding refuses changed settings before Core reloads the entry.
        assert owner.resolve(session.user.id, session.id) is None
        await hass.async_block_till_done()
    assert _withdrawn(owner, live, session) and not journal.available
    assert not hass.data[_REGISTRATIONS]


@modern
async def test_shutdown_withdraws_and_drains(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
    caplog: pytest.LogCaptureFixture,
) -> None:
    live = grant()
    journal = await _live(owner, live, session)
    assert async_register_attempt_owner(hass, zone, owner)
    async with journal._lock:
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        assert owner._closed and owner.resolve(session.user.id, session.id) is None
    await hass.async_block_till_done()
    assert not journal.available and journal._closed
    assert not hass.data[_REGISTRATIONS]
    assert await hass.config_entries.async_unload(zone.entry_id)
    assert "Unable to remove" not in caplog.text


@modern
async def test_unload_unsubscribes_shutdown(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    owner: AttemptOwner,
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert async_register_attempt_owner(hass, zone, owner)
    assert await hass.config_entries.async_unload(zone.entry_id)
    with patch.object(AttemptOwner, "async_close", side_effect=AssertionError):
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
    assert "Unable to remove" not in caplog.text and "AssertionError" not in caplog.text


@modern
async def test_registry_reveals_nothing(
    hass: HomeAssistant, zone: MockConfigEntry, owner: AttemptOwner
) -> None:
    assert async_register_attempt_owner(hass, zone, owner)
    registry = hass.data[_REGISTRATIONS]
    text = repr(registry) + repr(owner) + "".join(map(repr, registry.values()))
    for secret in (zone.entry_id, zone.title, str(zone.data["latitude"])):
        assert secret not in text
    await hass.config_entries.async_unload(zone.entry_id)


@modern
async def test_shutdown_drain_failure_is_logged_without_details(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
    caplog: pytest.LogCaptureFixture,
) -> None:
    live = grant()
    journal = await _live(owner, live, session)
    assert async_register_attempt_owner(hass, zone, owner)

    async def broken(self: attempts.Attempts) -> None:
        self._retire()
        raise RuntimeError(session.id)

    with patch.object(attempts.Attempts, "async_close", broken):
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
    assert _withdrawn(owner, live, session) and not journal.available
    assert "Could not finish closing a private ABC Emergency grant" in caplog.text
    assert session.id not in caplog.text and zone.entry_id not in caplog.text
    await journal.async_close()


@modern
async def test_cancellation_wins_over_failed_drain(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
    caplog: pytest.LogCaptureFixture,
) -> None:
    live = grant()
    journal = await _live(owner, live, session)
    assert async_register_attempt_owner(hass, zone, owner)
    started, release = asyncio.Event(), asyncio.Event()

    async def broken(self: attempts.Attempts) -> None:
        self._retire()
        started.set()
        await release.wait()
        raise RuntimeError(session.id, CHANNEL)

    with patch.object(attempts.Attempts, "async_close", broken):
        unload = hass.async_create_task(hass.config_entries.async_unload(zone.entry_id))
        await asyncio.wait_for(started.wait(), 5)
        unload.cancel()
        await asyncio.sleep(0)
        assert not unload.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await unload
        await hass.async_block_till_done()
    assert _withdrawn(owner, live, session) and not journal.available
    assert "Could not finish closing a private ABC Emergency grant" in caplog.text
    assert session.id not in caplog.text and CHANNEL not in caplog.text
    assert "never retrieved" not in caplog.text
    await journal.async_close()


@modern
async def test_refused_unload_keeps_the_load_withdrawn(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
) -> None:
    """Platforms refuse to unload; the load is withdrawn and cannot take another owner."""
    live = grant()
    journal = await _live(owner, live, session)
    assert async_register_attempt_owner(hass, zone, owner)
    with patch.object(hass.config_entries, "async_unload_platforms", return_value=False):
        assert not await async_unload_entry(hass, zone)
    assert zone.state is ConfigEntryState.LOADED and zone.entry_id in hass.data[DOMAIN]
    assert _withdrawn(owner, live, session) and not journal.available
    # Half alive is not allowed: this load can never take another owner.
    assert not async_register_attempt_owner(hass, zone, AttemptOwner(hass, zone))
    assert await hass.config_entries.async_reload(zone.entry_id)
    assert async_register_attempt_owner(hass, zone, AttemptOwner(hass, zone))
    assert await hass.config_entries.async_unload(zone.entry_id)
