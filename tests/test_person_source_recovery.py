"""A person whose location returns is checked at once (issue #287).

Every test drives a loaded config entry with a synthetic person and feed.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.abcemergency.const import DOMAIN

from .test_person_coverage_counts import SYDNEY, _warning, load

if TYPE_CHECKING:
    from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator

__all__ = ["load"]

LOST = [STATE_UNKNOWN, STATE_UNAVAILABLE]


def _coordinator(person: Any) -> ABCEmergencyCoordinator:
    return person.hass.data[DOMAIN][person.entry.entry_id]


def _new_bushfires(person: Any) -> list[object]:
    seen: list[object] = []
    person.hass.bus.async_listen(
        "abc_emergency_new_bushfire", callback(lambda event: seen.append(event))
    )
    return seen


def _warning_state(person: Any) -> str:
    return str(person.entity("emergency_warning", "binary_sensor").state)


async def _during_history_save(person: Any, change: Any) -> None:
    """Refresh without a location, and make the change while history is saved."""
    coordinator = _coordinator(person)
    expired = {"EXPIRED": "2000-01-01T00:00:00+00:00"}
    coordinator._seen_incidents.update(expired)
    coordinator._persisted_seen_incidents.update(expired)
    save = coordinator._store.async_save
    started, release = asyncio.Event(), asyncio.Event()

    async def blocked(data: Any) -> None:
        if not started.is_set():
            started.set()
            await release.wait()
        await save(data)

    coordinator._store.async_save = blocked
    task = asyncio.create_task(coordinator.async_refresh())
    async with asyncio.timeout(5):
        await started.wait()
    change()
    release.set()
    await task
    await person.hass.async_block_till_done()
    coordinator._store.async_save = save


@pytest.mark.parametrize("state", LOST)
async def test_recovery_during_a_check_is_confirmed_without_a_poll(load: Any, state: str) -> None:
    """The warning is raised and announced once, before it can be withdrawn."""
    person = await load(SYDNEY)
    events = _new_bushfires(person)
    person.feed.warnings = [_warning(SYDNEY)]
    person.place(SYDNEY, state)

    await _during_history_save(person, lambda: person.place(SYDNEY))

    assert _warning_state(person) == "on"
    assert len(events) == 1


@pytest.mark.parametrize("state", LOST)
async def test_recovery_between_polls_is_checked_at_once(load: Any, state: str) -> None:
    """No poll is needed after the location returns."""
    person = await load(SYDNEY)
    await person.move(SYDNEY, state)
    person.feed.warnings = [_warning(SYDNEY)]

    person.place(SYDNEY)
    await person.hass.async_block_till_done()

    assert _warning_state(person) == "on"


async def test_loss_and_movement_ask_for_no_extra_check(load: Any) -> None:
    """Only a returning location costs an extra feed request."""
    person = await load(SYDNEY)
    requests = person.feed.requests

    person.place((-33.87, 151.21))
    person.place(SYDNEY, STATE_UNAVAILABLE)
    person.place(None, STATE_UNKNOWN)
    await person.hass.async_block_till_done()

    assert person.feed.requests == requests
    assert _warning_state(person) == "off"


async def test_repeated_recoveries_during_a_check_queue_one_more(load: Any) -> None:
    """A flapping location costs one extra check, not one per change."""
    person = await load(SYDNEY)
    reads = 0
    read = _coordinator(person)._update_person_mode

    async def counted() -> Any:
        nonlocal reads
        reads += 1
        return await read()

    _coordinator(person)._update_person_mode = counted
    person.place(SYDNEY, STATE_UNAVAILABLE)

    def flap() -> None:
        for _ in range(3):
            person.place(SYDNEY)
            person.place(SYDNEY, STATE_UNAVAILABLE)
        person.place(SYDNEY)

    await _during_history_save(person, flap)

    assert reads == 2


async def test_recovery_during_setup_is_not_missed(load: Any) -> None:
    """A location that returns before the entry listens is still checked."""
    person = await load(SYDNEY, STATE_UNAVAILABLE)
    hass = person.hass
    person.place(SYDNEY, STATE_UNAVAILABLE)
    assert await hass.config_entries.async_unload(person.entry.entry_id)
    forward = hass.config_entries.async_forward_entry_setups

    async def recover_first(entry: Any, platforms: Any) -> None:
        person.place(SYDNEY)
        await forward(entry, platforms)

    person.feed.warnings = [_warning(SYDNEY)]
    hass.config_entries.async_forward_entry_setups = recover_first
    assert await hass.config_entries.async_setup(person.entry.entry_id)
    await hass.async_block_till_done()
    hass.config_entries.async_forward_entry_setups = forward

    assert _warning_state(person) == "on"


async def test_unloaded_entry_no_longer_listens(load: Any) -> None:
    """A later recovery asks an unloaded entry for nothing."""
    person = await load(SYDNEY)
    assert await person.hass.config_entries.async_unload(person.entry.entry_id)
    requests = person.feed.requests

    person.place(SYDNEY, STATE_UNAVAILABLE)
    person.place(SYDNEY)
    await person.hass.async_block_till_done()

    assert person.feed.requests == requests


async def test_a_second_recovery_soon_after_is_delayed_not_dropped(load: Any) -> None:
    """A flapping location costs one request now and one after the cooldown."""
    person = await load(SYDNEY)
    await person.move(SYDNEY, STATE_UNAVAILABLE)
    person.place(SYDNEY)
    await person.hass.async_block_till_done()
    requests = person.feed.requests
    person.feed.warnings = [_warning(SYDNEY)]

    for _ in range(3):
        person.place(SYDNEY, STATE_UNAVAILABLE)
        person.place(SYDNEY)
    await person.hass.async_block_till_done()
    assert person.feed.requests == requests

    async_fire_time_changed(person.hass, dt_util.utcnow() + timedelta(seconds=11))
    await person.hass.async_block_till_done()

    assert person.feed.requests == requests + 1
    assert _warning_state(person) == "on"


async def test_unload_cancels_a_delayed_recovery_check(load: Any) -> None:
    """Nothing is read for an entry unloaded during the cooldown."""
    person = await load(SYDNEY)
    for _ in range(2):
        person.place(SYDNEY, STATE_UNAVAILABLE)
        person.place(SYDNEY)
        await person.hass.async_block_till_done()
    requests = person.feed.requests
    assert await person.hass.config_entries.async_unload(person.entry.entry_id)

    async_fire_time_changed(person.hass, dt_util.utcnow() + timedelta(seconds=11))
    await person.hass.async_block_till_done()

    assert person.feed.requests == requests
