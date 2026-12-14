"""A person that changes while a check is in flight (issue #287).

Real loaded entries. The check is paused at the feed read or at the history
save, the synthetic person changes, and the check resumes.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN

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
