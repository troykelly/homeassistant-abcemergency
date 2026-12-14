"""A person that changes while a check is in flight (issue #287).

Real loaded entries. The check is paused at the feed read or at the history
save, the synthetic person changes, and the check resumes.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback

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
            # Inline, so the order against other work is the real order.
            callback(lambda event, name=name: seen.append(name)),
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


async def test_exit_that_revokes_the_position_is_followed_by_a_re_entry(load: Any) -> None:
    """An exit already sent stands, so the recovered warning is entered again."""
    person = await _known_warning(load)
    events = _listen(person)

    @callback
    def revoke(_: Event) -> None:
        person.place(SYDNEY, STATE_UNAVAILABLE)

    remove = person.hass.bus.async_listen("abc_emergency_exited_polygon", revoke)
    person.feed.warnings = []
    await person.refresh()
    remove()
    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)

    person.feed.warnings = [_inside_warning()]
    await person.move(SYDNEY)

    assert events == ["exited_polygon", "entered_polygon", "inside_polygon"]
    assert person.entity("warning_state").state == "inside"


async def test_move_between_new_incident_events_keeps_the_batch(load: Any) -> None:
    """Both events of one detection are sent, once, with the first notice number."""
    person = await load(SYDNEY)
    events = _listen(person)

    @callback
    def leave(_: Event) -> None:
        person.place(AUCKLAND)

    remove = person.hass.bus.async_listen("abc_emergency_new_incident", leave)
    person.feed.warnings = [_inside_warning()]
    await person.refresh()
    remove()
    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNKNOWN)

    await person.move(SYDNEY)

    assert events.count("new_bushfire") == 1
    record = person.entity("nearest_incident").attributes["notification_incident"]
    assert record["notice_id"] == 1


async def test_history_never_holds_an_unannounced_incident(load: Any) -> None:
    """Each incident in storage was announced before the write started."""
    person = await load(SYDNEY)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    events = _listen(person)
    save = coordinator._store.async_save
    announced_at_write: list[int] = []

    async def record(data: Any) -> None:
        if "SYN-1" in data["seen_incidents"]:
            announced_at_write.append(events.count("new_bushfire"))
        await save(data)

    coordinator._store.async_save = record
    person.feed.warnings = [_inside_warning()]
    await person.refresh()

    assert announced_at_write == [1]


async def test_reload_after_revoked_position_does_not_announce_again(load: Any) -> None:
    """An announced incident is in history even when its result was not shown."""
    person = await load(SYDNEY)
    events = _listen(person)

    @callback
    def revoke(_: Event) -> None:
        person.place(SYDNEY, STATE_UNAVAILABLE)

    remove = person.hass.bus.async_listen("abc_emergency_new_incident", revoke)
    person.feed.warnings = [_inside_warning()]
    await person.refresh()
    remove()
    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.move(SYDNEY)

    assert events.count("new_bushfire") == 1


async def test_cancelled_save_keeps_the_feed_check_time(load: Any) -> None:
    """A check that never publishes does not count as a successful check."""
    person = await load(SYDNEY)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    checked = coordinator._last_successful_feed_check
    started = asyncio.Event()
    save = coordinator._store.async_save

    async def wait(data: Any) -> None:
        started.set()
        await asyncio.Event().wait()

    coordinator._store.async_save = wait
    person.feed.warnings = [_inside_warning()]
    task = asyncio.create_task(coordinator.async_refresh())
    async with asyncio.timeout(5):
        await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    coordinator._store.async_save = save

    assert coordinator._last_successful_feed_check == checked


async def test_recovery_while_saving_a_lost_position_is_rechecked(load: Any) -> None:
    """GPS that returns during the save is checked, not reported as still lost."""
    person = await _known_warning(load)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    coordinator._seen_incidents["EXPIRED"] = "2000-01-01T00:00:00+00:00"
    await coordinator._save_seen_incidents()
    person.place(SYDNEY, STATE_UNKNOWN)

    await _paused_refresh(person, "history_save", lambda: person.place(SYDNEY))

    assert person.entity("warning_state").state == "inside"
