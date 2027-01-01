"""Inert private Zone grant ownership with synthetic HA storage (#304)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from unittest.mock import patch

import pytest
from homeassistant.auth.models import RefreshToken
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency._attempt_binding import FixedBinding
from custom_components.abcemergency._attempt_owner import AttemptOwner
from custom_components.abcemergency._attempts import (
    Attempts,
    AttemptsUnavailable,
    Outcome,
    Snapshot,
)

from .test_attempt_binding import CHANNEL, LEGACY, NORTH, qualified
from .test_attempt_binding import session as session
from .test_attempt_binding import zone as zone
from .test_attempts import loop_errors as loop_errors

pytestmark = pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")


@pytest.fixture
def grant(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken
) -> Callable[[], FixedBinding]:
    def create() -> FixedBinding:
        result = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
        assert result is not None
        return result

    return create


@pytest.fixture
async def owner(
    hass: HomeAssistant, zone: MockConfigEntry, grant: Callable[[], FixedBinding]
) -> AttemptOwner:
    # Provisioning is deliberately separate. The owner may never initialise storage.
    seed = grant()
    journal = await seed.async_open(lambda: None, initialize=True)
    assert journal is not None
    seed.revoke()
    await journal.async_close()
    return AttemptOwner(hass, zone)


async def test_reconsent_keeps_duplicate_fence(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    owner: AttemptOwner,
    grant: Callable[[], FixedBinding],
) -> None:
    user = session.user.id
    current = qualified(hass, zone)
    assert owner.resolve(user, session.id) is None
    first = grant()
    assert await owner.async_replace(first, lambda: current)
    journal = owner.resolve(user, session.id)
    assert journal is not None and await journal.async_refresh()
    assert owner.resolve(user, "wrong") is None
    assert (
        await journal.async_attempt(NORTH, user, CHANNEL, lambda: Outcome.UNKNOWN)
        is Outcome.UNKNOWN
    )
    (row,) = await journal.async_list(user)
    assert await owner.async_replace(grant(), lambda: current)
    assert not first.channels(user) and not journal.available
    fresh = owner.resolve(user, session.id)
    assert fresh is not None and await fresh.async_refresh()
    assert not await fresh.async_list(user)
    assert not await fresh.async_seen(user, row.handle)
    assert await fresh.async_attempt(NORTH, user, CHANNEL, lambda: pytest.fail("duplicate")) is None
    owner.revoke()
    assert owner.resolve(user, session.id) is None
    await owner.async_close()
    assert not fresh.available
    assert not await owner.async_replace(grant(), lambda: current)


async def test_missing_store_is_not_recreated(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    grant: Callable[[], FixedBinding],
) -> None:
    owner = AttemptOwner(hass, zone)
    failed = grant()
    with pytest.raises(AttemptsUnavailable):
        await owner.async_replace(failed, lambda: None)
    assert not failed.channels(session.user.id)
    assert owner.resolve(session.user.id, session.id) is None
    withdrawn = grant()
    withdrawn.revoke()
    assert not await owner.async_replace(withdrawn, lambda: None)
    await owner.async_close()


async def test_cancelled_close_still_drains(
    owner: AttemptOwner, session: RefreshToken, grant: Callable[[], FixedBinding]
) -> None:
    assert await owner.async_replace(grant(), lambda: None)
    journal = owner.resolve(session.user.id, session.id)
    assert journal is not None
    async with journal._lock:
        closing = asyncio.create_task(owner.async_close())
        await asyncio.sleep(0)
        assert owner.resolve(session.user.id, session.id) is None
        closing.cancel()
        await asyncio.sleep(0)
        closing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await closing
    assert not journal.available


async def test_cancelled_close_keeps_late_error_private(
    owner: AttemptOwner,
    session: RefreshToken,
    grant: Callable[[], FixedBinding],
    loop_errors: list[dict[str, object]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unexpected failure reaches the closer, not the loop, after the drain."""
    assert await owner.async_replace(grant(), lambda: None)
    journal = owner.resolve(session.user.id, session.id)
    assert journal is not None
    started, release = asyncio.Event(), asyncio.Event()
    failure = RuntimeError("synthetic-private-close")

    async def fail() -> None:
        started.set()
        await release.wait()
        raise failure

    with patch.object(journal, "async_close", fail):
        closing = asyncio.create_task(owner.async_close())
        await asyncio.wait_for(started.wait(), 5)
        try:
            for _ in range(2):
                closing.cancel()
                await asyncio.sleep(0)
                assert not closing.done() and owner._lock.locked()
                assert owner.resolve(session.user.id, session.id) is None
        finally:
            release.set()
        with pytest.raises(RuntimeError) as raised:
            await closing
        assert raised.value is failure
    assert not owner._lock.locked()
    assert not loop_errors
    assert "synthetic-private-close" not in caplog.text
    await owner.async_close()
    assert not journal.available


async def test_cancel_wins_over_failed_open(
    owner: AttemptOwner,
    session: RefreshToken,
    grant: Callable[[], FixedBinding],
    loop_errors: list[dict[str, object]],
) -> None:
    pending = grant()
    started, release = asyncio.Event(), asyncio.Event()

    async def fail(current: Callable[[], Snapshot | None]) -> Attempts | None:
        started.set()
        await release.wait()
        raise AttemptsUnavailable("synthetic-private-grant")

    with patch.object(pending, "async_open", fail):
        task = asyncio.create_task(owner.async_replace(pending, lambda: None))
        await asyncio.wait_for(started.wait(), 5)
        task.cancel()
        await asyncio.sleep(0)
        assert not pending.channels(session.user.id)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not loop_errors
    assert await owner.async_replace(grant(), lambda: None)
    await owner.async_close()


@pytest.mark.parametrize("fails", [False, True])
async def test_cancellation_during_stale_drain_surfaces_after_cleanup(
    owner: AttemptOwner,
    session: RefreshToken,
    grant: Callable[[], FixedBinding],
    loop_errors: list[dict[str, object]],
    fails: bool,
) -> None:
    pending = grant()
    original = pending.async_open
    draining, release = asyncio.Event(), asyncio.Event()

    async def stale(current: Callable[[], Snapshot | None]) -> Attempts | None:
        journal = await original(current)
        assert journal is not None
        owner.revoke()
        return journal

    original_close = Attempts.async_close

    async def close(journal: Attempts) -> None:
        draining.set()
        await release.wait()
        if fails:
            raise RuntimeError("synthetic-private-drain")
        await original_close(journal)

    with patch.object(pending, "async_open", stale), patch.object(Attempts, "async_close", close):
        task = asyncio.create_task(owner.async_replace(pending, lambda: None))
        await asyncio.wait_for(draining.wait(), 5)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done() and owner.resolve(session.user.id, session.id) is None
        release.set()
        with pytest.raises(RuntimeError if fails else asyncio.CancelledError):
            await task
    assert not loop_errors
    assert await owner.async_replace(grant(), lambda: None)
    await owner.async_close()


@pytest.mark.parametrize("action", ["cancel", "replace", "close", "revoke", "unload"])
async def test_pending_open_cannot_publish_late(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    grant: Callable[[], FixedBinding],
    owner: AttemptOwner,
    action: str,
) -> None:
    user = session.user.id
    pending = grant()
    opened = asyncio.Event()
    release = asyncio.Event()
    original = pending.async_open
    captured: list[Attempts] = []

    async def pause(current: Callable[[], Snapshot | None]) -> Attempts | None:
        result = await original(current)
        assert result is not None
        captured.append(result)
        opened.set()
        await release.wait()
        return result

    with patch.object(pending, "async_open", pause):
        task = asyncio.create_task(owner.async_replace(pending, lambda: None))
        await asyncio.wait_for(opened.wait(), 5)
        assert owner.resolve(user, session.id) is None
        successor = grant()
        if action == "cancel":
            task.cancel()
        elif action == "close":
            closing = asyncio.create_task(owner.async_close())
        elif action == "replace":
            replacing = asyncio.create_task(owner.async_replace(successor, lambda: None))
        elif action == "unload":
            assert await hass.config_entries.async_unload(zone.entry_id)
        else:
            owner.revoke()
        await asyncio.sleep(0)
        assert not pending.channels(user)
        assert owner.resolve(user, session.id) is None
        release.set()
        if action == "cancel":
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            assert not await task
        if action == "close":
            await closing
        elif action == "replace":
            assert await replacing
        elif action != "unload":
            assert await owner.async_replace(successor, lambda: None)
        assert not captured[0].available
        if action not in ("close", "unload"):
            assert owner.resolve(user, session.id) is not None
        await owner.async_close()


async def test_cancel_queued_replacement_cannot_close_successor(
    owner: AttemptOwner, session: RefreshToken, grant: Callable[[], FixedBinding]
) -> None:
    first = grant()
    assert await owner.async_replace(first, lambda: None)
    old = owner.resolve(session.user.id, session.id)
    assert old is not None
    async with old._lock:
        draining = asyncio.create_task(owner.async_replace(grant(), lambda: None))
        await asyncio.sleep(0)
        assert not first.channels(session.user.id)
        queued = grant()
        waiting = asyncio.create_task(owner.async_replace(queued, lambda: None))
        await asyncio.sleep(0)
        latest = asyncio.create_task(owner.async_replace(grant(), lambda: None))
        await asyncio.sleep(0)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert not queued.channels(session.user.id)
        assert not latest.done()
    assert not await draining and await latest
    assert owner.resolve(session.user.id, session.id) is not None
    await owner.async_close()


async def test_wrong_entry_or_reload_cannot_move_owner(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    grant: Callable[[], FixedBinding],
    owner: AttemptOwner,
) -> None:
    other = AttemptOwner(hass, MockConfigEntry(domain=zone.domain))
    assert not await other.async_replace(grant(), lambda: None)
    assert await hass.config_entries.async_reload(zone.entry_id)
    assert not await owner.async_replace(grant(), lambda: None)
    assert owner.resolve(session.user.id, session.id) is None
