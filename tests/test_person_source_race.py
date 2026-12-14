"""A person that changes while a check is in flight (issue #287).

Real loaded entries. The check is paused at the feed read or at the history
save, the synthetic person changes, and the check resumes.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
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

BARRIERS = ["fetch"]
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


async def _run_requested_refresh(person: _Person) -> None:
    """Run the refresh the coordinator asked for, past its debounce."""
    async_fire_time_changed(person.hass, dt_util.utcnow() + timedelta(seconds=11))
    await person.hass.async_block_till_done()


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


async def test_person_that_keeps_moving_is_not_published(load: Any) -> None:
    """Attempts are bounded; a result that is never current reads as no location."""
    person = await _known_warning(load)
    events = _listen(person)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    update = coordinator._update_person_mode
    moves: list[None] = []

    async def moving() -> Any:
        result = await update()
        moves.append(None)
        person.place(ALBURY if len(moves) % 2 else SYDNEY)
        return result

    coordinator._update_person_mode = moving
    person.feed.warnings = []
    await person.refresh()

    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)
    assert events == []
    assert len(moves) == 3

    coordinator._update_person_mode = update
    person.feed.warnings = [_inside_warning()]
    await person.move(SYDNEY)
    assert events == ["inside_polygon"]


async def test_state_listener_that_revokes_the_position_stops_events(load: Any) -> None:
    """Sensors are written first; no event follows for a position then lost."""
    person = await load(SYDNEY)
    events = _listen(person)
    entity_id = person.entity("warning_state").entity_id
    seen: list[str] = []

    @callback
    def revoke(event: Event) -> None:
        if event.data["entity_id"] == entity_id and not seen:
            seen.append(event.data["new_state"].state)
            person.place(SYDNEY, STATE_UNAVAILABLE)

    remove = person.hass.bus.async_listen("state_changed", revoke)
    person.feed.warnings = [_inside_warning()]
    await person.refresh()
    remove()
    assert seen == ["inside"]
    assert events == []

    await _run_requested_refresh(person)
    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)

    await person.move(SYDNEY)
    assert events.count("new_bushfire") == 1
    assert events.count("entered_polygon") == 1


@pytest.mark.parametrize("revoked", [STATE_UNAVAILABLE, "abroad"])
async def test_skipped_type_event_follows_and_generic_is_not_repeated(
    load: Any, revoked: str
) -> None:
    """A listener can stop a batch; the unsent event survives, also a reload."""
    person = await load(SYDNEY)
    events = _listen(person)
    person.hass.bus.async_listen(
        "abc_emergency_new_incident", callback(lambda _: events.append("new_incident"))
    )

    @callback
    def move(_: Event) -> None:
        if revoked == "abroad":
            person.place(AUCKLAND)
        else:
            person.place(SYDNEY, revoked)

    remove = person.hass.bus.async_listen("abc_emergency_new_incident", move)
    person.feed.warnings = [_inside_warning()]
    await person.refresh()
    remove()
    assert events == ["new_incident"]
    await _run_requested_refresh(person)

    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.move(SYDNEY)

    assert events.count("new_incident") == 1
    assert events.count("new_bushfire") == 1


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
    await _run_requested_refresh(person)
    assert person.counts() == dict.fromkeys(COUNT_KEYS, STATE_UNAVAILABLE)

    person.feed.warnings = [_inside_warning()]
    await person.move(SYDNEY)

    assert events == ["exited_polygon", "entered_polygon", "inside_polygon"]
    assert person.entity("warning_state").state == "inside"


async def test_entry_that_revokes_the_position_is_not_repeated(load: Any) -> None:
    """A sent entry is remembered even when the batch stops after it."""
    person = await load(SYDNEY)
    events = _listen(person)

    @callback
    def revoke(_: Event) -> None:
        person.place(SYDNEY, STATE_UNAVAILABLE)

    remove = person.hass.bus.async_listen("abc_emergency_entered_polygon", revoke)
    person.feed.warnings = [_inside_warning()]
    await person.refresh()
    remove()
    await person.move(SYDNEY)

    assert events.count("entered_polygon") == 1


async def test_recovery_while_saving_a_lost_position_is_rechecked(load: Any) -> None:
    """GPS that returns during the history write is checked without waiting."""
    person = await _known_warning(load)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    coordinator._seen_incidents["EXPIRED"] = "2000-01-01T00:00:00+00:00"
    await coordinator._save_seen_incidents()
    person.place(SYDNEY, STATE_UNKNOWN)

    await _paused_refresh(person, "history_save", lambda: person.place(SYDNEY))
    await _run_requested_refresh(person)

    assert person.entity("warning_state").state == "inside"


async def test_cancelled_refresh_does_not_abandon_its_history_write(load: Any) -> None:
    """The write finishes, so a sent alert is in history."""
    person = await load(SYDNEY)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    events = _listen(person)
    started, release = asyncio.Event(), asyncio.Event()
    save = coordinator._store.async_save

    async def slow(data: Any) -> None:
        started.set()
        await release.wait()
        await save(data)

    coordinator._store.async_save = slow
    person.feed.warnings = [_inside_warning()]
    task = asyncio.create_task(coordinator.async_refresh())
    async with asyncio.timeout(5):
        await started.wait()
    assert events.count("new_bushfire") == 1
    assert person.entity("warning_state").state == "inside"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    await person.hass.async_block_till_done()
    coordinator._store.async_save = save

    assert "SYN-1" in (await coordinator._store.async_load())["seen_incidents"]


async def test_listener_on_a_type_event_stops_the_next_announcement(load: Any) -> None:
    """The second incident of a batch is announced by the next current check."""
    person = await load(SYDNEY)
    events = _listen(person)

    @callback
    def revoke(_: Event) -> None:
        person.place(SYDNEY, STATE_UNAVAILABLE)

    remove = person.hass.bus.async_listen("abc_emergency_new_bushfire", revoke)
    second = deepcopy(_inside_warning())
    second["id"] = "SYN-2"
    person.feed.warnings = [_inside_warning(), second]
    await person.refresh()
    remove()
    assert events == ["new_bushfire"]

    await person.move(SYDNEY)

    assert events.count("new_bushfire") == 2


async def test_retirement_during_events_stops_the_rest(load: Any) -> None:
    """Nothing more is sent once the entry's history is being retired."""
    person = await load(SYDNEY)
    coordinator = person.hass.data[DOMAIN][person.entry.entry_id]
    events = _listen(person)

    @callback
    def retire(_: Event) -> None:
        coordinator._history_removed = True

    person.hass.bus.async_listen("abc_emergency_new_incident", retire)
    person.feed.warnings = [_inside_warning()]
    await person.refresh()

    assert events == []
