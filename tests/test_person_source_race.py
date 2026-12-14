"""A person that changes while a check is in flight (issue #287).

Real loaded entries. The check is paused at the feed read or at the history
save, the synthetic person changes, and the check resumes.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.abcemergency.const import DOMAIN

from .test_person_coverage_counts import (
    ALBURY,
    AUCKLAND,
    COUNT_KEYS,
    POSITIVE_KEYS,
    SYDNEY,
    _below_one,
    _Person,
    _warning,
    load,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from homeassistant.core import Event

__all__ = ["load"]

BARRIERS = ["fetch", "history_save"]
POLYGON = [
    [
        [151.16, -33.92],
        [151.26, -33.92],
        [151.26, -33.82],
        [151.16, -33.82],
        [151.16, -33.92],
    ]
]


def _inside_warning(incident_id: str = "SYN-1") -> dict[str, Any]:
    warning = _warning(SYDNEY)
    warning["id"] = incident_id
    warning["geometry"] = {"type": "Polygon", "coordinates": POLYGON}
    return warning


def _listen(person: _Person) -> list[str]:
    seen: list[str] = []
    for name in ("entered_polygon", "exited_polygon", "inside_polygon", "new_bushfire"):
        person.hass.bus.async_listen(
            f"abc_emergency_{name}",
            lambda event, name=name: seen.append(name),
        )
    return seen


async def _paused_refresh(person: _Person, barrier: str, change: Callable[[], None]) -> None:
    """Refresh, pause once at the barrier, change the person, then resume."""
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    started, release = asyncio.Event(), asyncio.Event()

    def pause_once(
        original: Callable[..., Awaitable[Any]],
    ) -> Callable[..., Awaitable[Any]]:
        async def paused(*args: Any) -> Any:
            if not started.is_set():
                started.set()
                await release.wait()
            return await original(*args)

        return paused

    if barrier == "fetch":
        mock = coordinator._client.async_get_emergencies_by_state
        original = mock.side_effect
        mock.side_effect = pause_once(original)
    else:
        original = coordinator._save_seen_incidents
        coordinator._save_seen_incidents = pause_once(original)
    task = asyncio.create_task(coordinator.async_refresh())
    async with asyncio.timeout(5):
        await started.wait()
    change()
    release.set()
    await task
    await person.hass.async_block_till_done()
    if barrier == "fetch":
        mock.side_effect = original
    else:
        coordinator._save_seen_incidents = original


async def _known_warning(load: Any) -> _Person:
    person = await load(SYDNEY)
    person.feed.warnings = [_inside_warning()]
    await person.refresh()
    assert person.entity("warning_state").state == "inside"
    return person


@pytest.mark.parametrize("state", [STATE_UNAVAILABLE, STATE_UNKNOWN])
@pytest.mark.parametrize("barrier", BARRIERS)
async def test_gps_lost_in_flight_publishes_no_clear(load: Any, barrier: str, state: str) -> None:
    """A result for a position that is no longer current clears nothing."""
    person = await _known_warning(load)
    fired = await _below_one(person)
    events = _listen(person)
    checked = person.entity("last_successful_feed_check").state
    person.feed.warnings = []

    await _paused_refresh(person, barrier, lambda: person.place(SYDNEY, state))

    # A discarded result is not a successful check of where the person is.
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    assert coordinator.data.last_successful_feed_check.isoformat(timespec="seconds") == checked
    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)
    assert person.entity("emergency_warning", "binary_sensor").state == STATE_UNAVAILABLE
    assert person.entity("warning_state").state == STATE_UNKNOWN
    assert fired == []
    assert events == []

    # Recovery keeps the warning; it was never exited, so it is not re-entered.
    person.feed.warnings = [_inside_warning()]
    await person.move(SYDNEY)

    assert person.counts(POSITIVE_KEYS) == dict.fromkeys(POSITIVE_KEYS, "1")
    assert person.entity("warning_state").state == "inside"
    assert person.entity("last_successful_feed_check").state >= checked
    assert events == ["inside_polygon"]


@pytest.mark.parametrize("barrier", BARRIERS)
async def test_gps_recovery_after_in_flight_loss_fires_the_real_exit(
    load: Any, barrier: str
) -> None:
    """The exit that was held back fires at the next current check."""
    person = await _known_warning(load)
    events = _listen(person)
    person.feed.warnings = []
    await _paused_refresh(person, barrier, lambda: person.place(SYDNEY, STATE_UNKNOWN))
    assert events == []

    await person.move(SYDNEY)

    assert events == ["exited_polygon"]
    assert person.counts() == dict.fromkeys(COUNT_KEYS, "0")


@pytest.mark.parametrize("barrier", BARRIERS)
async def test_new_incident_in_flight_is_announced_exactly_once(load: Any, barrier: str) -> None:
    """A held result neither loses nor repeats the events of a new warning."""
    person = await load(SYDNEY)
    events = _listen(person)
    person.feed.warnings = [_inside_warning()]

    await _paused_refresh(person, barrier, lambda: person.place(SYDNEY, STATE_UNAVAILABLE))
    await person.move(SYDNEY)

    assert events.count("new_bushfire") == 1
    assert events.count("entered_polygon") == 1
    assert "exited_polygon" not in events
    # A discarded result uses no notice number (issue #286).
    record = person.entity("nearest_incident").attributes["notification_incident"]
    assert record["notice_id"] == 1


@pytest.mark.parametrize("barrier", BARRIERS)
async def test_move_in_flight_reads_the_new_position(load: Any, barrier: str) -> None:
    """A move during a check gives the result for where the person is now."""
    person = await _known_warning(load)
    fired = await _below_one(person)
    events = _listen(person)

    await _paused_refresh(person, barrier, lambda: person.place(AUCKLAND))

    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNKNOWN)
    assert events == []
    assert fired == []


async def test_person_that_keeps_moving_is_not_published(load: Any) -> None:
    """Attempts are bounded; a result that is never current reads as no location."""
    person = await _known_warning(load)
    events = _listen(person)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    save = coordinator._save_seen_incidents
    saves: list[None] = []

    async def moving() -> None:
        saves.append(None)
        person.place(ALBURY if len(saves) % 2 else SYDNEY)
        await save()

    coordinator._save_seen_incidents = moving
    person.feed.warnings = []
    requests = person.feed.requests
    await person.refresh()

    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)
    assert events == []
    assert len(saves) == 3
    assert person.feed.requests == requests + 3  # Sydney once, Albury's two once.

    coordinator._save_seen_incidents = save
    person.feed.warnings = [_inside_warning()]
    await person.move(SYDNEY)

    assert person.entity("warning_state").state == "inside"
    assert "exited_polygon" not in events


async def test_move_within_the_same_states_reuses_the_feed(load: Any) -> None:
    """A move is answered for the new position without another request."""
    person = await _known_warning(load)
    events = _listen(person)
    requests = person.feed.requests

    await _paused_refresh(person, "fetch", lambda: person.place((-33.55, 151.2093)))

    assert person.feed.requests == requests + 1
    assert person.entity("warning_state").state == "nearby"
    assert events == ["exited_polygon"]


async def test_small_gps_jitter_in_flight_is_current(load: Any) -> None:
    """Jitter under 100 m does not repeat or discard a check."""
    person = await _known_warning(load)
    requests = person.feed.requests

    await _paused_refresh(person, "fetch", lambda: person.place((SYDNEY[0] + 0.0003, SYDNEY[1])))

    assert person.feed.requests == requests + 1
    assert person.entity("warning_state").state == "inside"


async def test_cancelled_save_leaves_no_unannounced_history(load: Any) -> None:
    """A save that reached disk and was cancelled is written back."""
    person = await load(SYDNEY)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    before = await coordinator._store.async_load()
    save = coordinator._store.async_save
    written = asyncio.Event()

    async def save_then_wait(data: Any) -> None:
        await save(data)
        written.set()
        await asyncio.Event().wait()

    coordinator._store.async_save = save_then_wait
    person.feed.warnings = [_inside_warning()]
    events = _listen(person)
    task = asyncio.create_task(coordinator.async_refresh())
    async with asyncio.timeout(5):
        await written.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    coordinator._store.async_save = save
    async_fire_time_changed(person.hass, dt_util.utcnow() + timedelta(seconds=1))
    await person.hass.async_block_till_done()

    assert events == []
    assert await coordinator._store.async_load() == before

    await person.refresh()

    assert events.count("new_bushfire") == 1


@pytest.mark.parametrize("event", ["new_bushfire", "exited_polygon"])
async def test_event_that_revokes_the_position_is_not_repeated(load: Any, event: str) -> None:
    """An inline listener cannot make one change announce itself twice."""
    person = await (_known_warning(load) if event == "exited_polygon" else load(SYDNEY))
    events = _listen(person)

    @callback
    def revoke(_: Event) -> None:
        person.place(SYDNEY, STATE_UNAVAILABLE)

    remove = person.hass.bus.async_listen(f"abc_emergency_{event}", revoke)
    person.feed.warnings = [] if event == "exited_polygon" else [_inside_warning()]
    await person.refresh()
    remove()
    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)

    await person.move(SYDNEY)

    assert events.count(event) == 1


@pytest.mark.parametrize("had_history", [True, False])
async def test_save_of_a_discarded_result_is_undone(load: Any, had_history: bool) -> None:
    """Storage keeps the history from before a result that was discarded."""
    person = await load(SYDNEY)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    if not had_history:
        await coordinator._store.async_remove()
        coordinator._persisted_seen_incidents = {}
        coordinator._has_persisted_seen_incidents = False
    before = await coordinator._store.async_load()
    save = coordinator._store.async_save

    async def save_then_lose_gps(data: Any) -> None:
        await save(data)
        if "SYN-1" in data["seen_incidents"]:
            person.place(SYDNEY, STATE_UNAVAILABLE)

    coordinator._store.async_save = save_then_lose_gps
    person.feed.warnings = [_inside_warning()]
    events = _listen(person)
    await person.refresh()
    coordinator._store.async_save = save

    assert events == []
    stored = await coordinator._store.async_load()
    if had_history:
        assert stored == before
    else:
        assert not (stored or {}).get("seen_incidents")


async def test_failed_undo_is_rewritten_by_the_next_check(load: Any) -> None:
    """A write error while undoing a save is repaired by the next save."""
    person = await load(SYDNEY)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    save = coordinator._store.async_save
    writes: list[list[str]] = []

    async def fail_the_undo(data: Any) -> None:
        writes.append(list(data["seen_incidents"]))
        if len(writes) == 2:
            raise WriteError("synthetic")
        await save(data)
        if len(writes) == 1:
            person.place(SYDNEY, STATE_UNAVAILABLE)

    coordinator._store.async_save = fail_the_undo
    person.feed.warnings = [_inside_warning()]
    events = _listen(person)
    await person.refresh()
    coordinator._store.async_save = save

    assert events == []
    assert writes == [["SYN-1"], [], []]
    assert (await coordinator._store.async_load())["seen_incidents"] == {}


async def test_first_cancelled_save_leaves_no_history(load: Any) -> None:
    """A cancelled first write is removed, so a restart is still a first check."""
    person = await load(SYDNEY)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    await coordinator._store.async_remove()
    coordinator._persisted_seen_incidents = {}
    coordinator._has_persisted_seen_incidents = False
    written = asyncio.Event()
    save = coordinator._store.async_save

    async def save_then_wait(data: Any) -> None:
        await save(data)
        written.set()
        await asyncio.Event().wait()

    coordinator._store.async_save = save_then_wait
    person.feed.warnings = [_inside_warning()]
    task = asyncio.create_task(coordinator.async_refresh())
    async with asyncio.timeout(5):
        await written.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    coordinator._store.async_save = save
    await person.hass.async_block_till_done()

    assert await coordinator._store.async_load() is None


async def test_cancelled_save_after_removal_writes_nothing(load: Any) -> None:
    """A removed entry's history is not recreated by a cancelled check."""
    person = await load(SYDNEY)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    started = asyncio.Event()

    async def wait(data: Any) -> None:
        started.set()
        await asyncio.Event().wait()

    coordinator._store.async_save = wait
    person.feed.warnings = [_inside_warning()]
    task = asyncio.create_task(coordinator.async_refresh())
    async with asyncio.timeout(5):
        await started.wait()
    persisted = dict(coordinator._persisted_seen_incidents)
    coordinator._history_removed = True
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert coordinator._persisted_seen_incidents == persisted
