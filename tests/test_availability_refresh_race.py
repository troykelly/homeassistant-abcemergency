"""Overlapping refreshes on every supported Home Assistant Core (#260).

Current Core holds a lock around each refresh. The declared minimum Core does
not, so these tests drive the real coordinator with overlapping refreshes.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.models import CoordinatorData

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from homeassistant.core import HomeAssistant

EMPTY_RESPONSE = {
    "emergencies": [],
    "features": [],
    "mapBound": [[140.0, -38.0], [154.0, -28.0]],
    "stateName": "nsw",
    "incidentsNumber": 0,
    "stateCount": 0,
}


async def _settle() -> None:
    """Let every task that can run do so."""
    for _ in range(20):
        await asyncio.sleep(0)


async def _wait_for_reads(outcomes: list[asyncio.Future[dict[str, object]]], count: int) -> None:
    """Wait until the client has been asked for data this many times."""
    async with asyncio.timeout(5):
        while len(outcomes) < count:
            await asyncio.sleep(0.001)


class _Poll:
    """One controllable data read."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.result: asyncio.Future[CoordinatorData] = asyncio.get_running_loop().create_future()

    async def __call__(self) -> CoordinatorData:
        self.started.set()
        return await self.result


def _data(total: int) -> CoordinatorData:
    return CoordinatorData(total_count=total, instance_type=INSTANCE_TYPE_STATE)


@pytest.fixture
async def polled(
    hass: HomeAssistant,
) -> AsyncIterator[tuple[ABCEmergencyCoordinator, list[_Poll], list[bool]]]:
    """Give a real coordinator, its scripted reads and what listeners saw."""
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id="refresh-race")
    coordinator = ABCEmergencyCoordinator(
        hass, MagicMock(), entry, instance_type=INSTANCE_TYPE_STATE, state="nsw"
    )
    polls = [_Poll() for _ in range(3)]
    queue = iter(polls)

    async def update() -> CoordinatorData:
        return await next(queue)()

    coordinator._async_update_data = update  # type: ignore[method-assign]
    notifications: list[bool] = []
    remove = coordinator.async_add_listener(
        lambda: notifications.append(coordinator.last_update_success)
    )
    yield coordinator, polls, notifications
    remove()
    await coordinator.async_shutdown()


async def test_failure_after_overlapping_success_is_notified(
    hass: HomeAssistant,
    polled: tuple[ABCEmergencyCoordinator, list[_Poll], list[bool]],
) -> None:
    """A failure that ends after a recovery reaches the listeners once."""
    coordinator, (outage, success, failure), seen = polled
    outage.result.set_exception(UpdateFailed("outage"))
    await coordinator.async_refresh()
    assert seen == [False]

    first = hass.async_create_task(coordinator.async_refresh())
    await success.started.wait()
    second = hass.async_create_task(coordinator.async_refresh())
    await _settle()
    success.result.set_result(_data(1))
    await first
    assert seen == [False, True]

    failure.result.set_exception(UpdateFailed("outage again"))
    await second

    assert not coordinator.last_update_success
    assert seen == [False, True, False]


async def test_older_response_cannot_replace_newer_warning(
    hass: HomeAssistant,
    polled: tuple[ABCEmergencyCoordinator, list[_Poll], list[bool]],
) -> None:
    """A slow earlier all-clear does not overwrite a later warning."""
    coordinator, (older, newer, _), _seen = polled
    first = hass.async_create_task(coordinator.async_refresh())
    await older.started.wait()
    second = hass.async_create_task(coordinator.async_refresh())
    await _settle()

    newer.result.set_result(_data(1))
    await _settle()
    older.result.set_result(_data(0))
    await asyncio.gather(first, second)

    assert coordinator.data.total_count == 1


@pytest.mark.parametrize("cancel_running", [True, False])
async def test_cancelled_refresh_does_not_block_later_polls(
    hass: HomeAssistant,
    polled: tuple[ABCEmergencyCoordinator, list[_Poll], list[bool]],
    cancel_running: bool,
) -> None:
    """A cancelled running or waiting refresh leaves the coordinator usable."""
    coordinator, (running, later, last), seen = polled
    first = hass.async_create_task(coordinator.async_refresh())
    await running.started.wait()
    second = hass.async_create_task(coordinator.async_refresh())
    await _settle()

    cancelled = first if cancel_running else second
    cancelled.cancel()
    await _settle()
    assert cancelled.cancelled()
    # Core can mark a cancelled read as failed: listeners must hear of it.
    assert coordinator.last_update_success == (seen[-1] if seen else True)

    later.result.set_result(_data(1))
    last.result.set_result(_data(1))
    if cancel_running:
        await second
    else:
        running.result.set_result(_data(0))
        await first
    await coordinator.async_refresh()

    assert coordinator.last_update_success
    assert coordinator.data.total_count == 1


async def test_waiting_refresh_does_not_read_after_shutdown(
    hass: HomeAssistant,
    polled: tuple[ABCEmergencyCoordinator, list[_Poll], list[bool]],
) -> None:
    """A refresh that waits during unload does not contact the API."""
    coordinator, (running, waiting, _), _seen = polled
    first = hass.async_create_task(coordinator.async_refresh())
    await running.started.wait()
    second = hass.async_create_task(coordinator.async_refresh())
    await _settle()
    assert not waiting.started.is_set()

    await coordinator.async_shutdown()
    running.result.set_result(_data(0))
    await asyncio.gather(first, second)

    assert not waiting.started.is_set()


async def test_entities_become_unavailable_after_overlapping_refreshes(
    hass: HomeAssistant,
) -> None:
    """Real entities do not stay available, or clear, after the last read fails."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        unique_id="abc_emergency_nsw",
    )
    entry.add_to_hass(hass)
    outcomes: list[asyncio.Future[dict[str, object]]] = []

    async def fetch(_state: str) -> dict[str, object]:
        outcome: asyncio.Future[dict[str, object]] = hass.loop.create_future()
        outcomes.append(outcome)
        return await outcome

    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state.side_effect = fetch
        client.return_value.request_scope = ("session", "test")
        setup = hass.async_create_task(hass.config_entries.async_setup(entry.entry_id))
        await _wait_for_reads(outcomes, 1)
        outcomes[0].set_result(EMPTY_RESPONSE)
        assert await setup
        await hass.async_block_till_done()
        coordinator: ABCEmergencyCoordinator = hass.data[DOMAIN][entry.entry_id]
        registry = er.async_get(hass)
        entity_ids = [
            item.entity_id
            for item in er.async_entries_for_config_entry(registry, entry.entry_id)
            if item.domain in ("binary_sensor", "sensor") and hass.states.get(item.entity_id)
        ]
        assert entity_ids

        outage = hass.async_create_task(coordinator.async_refresh())
        await _wait_for_reads(outcomes, 2)
        outcomes[1].set_exception(ABCEmergencyConnectionError("outage"))
        await outage

        # Hold the recovering refresh after its read, so the next one overlaps it
        # with a request of its own.
        saving = asyncio.Event()
        finish_save = asyncio.Event()

        async def slow_detection(_data: CoordinatorData) -> None:
            saving.set()
            await finish_save.wait()

        with patch.object(coordinator, "_handle_new_incident_detection", slow_detection):
            recovery = hass.async_create_task(coordinator.async_refresh())
            await _wait_for_reads(outcomes, 3)
            outcomes[2].set_result(EMPTY_RESPONSE)
            await saving.wait()
            failing = hass.async_create_task(coordinator.async_refresh())
            await _settle()
            finish_save.set()
            await recovery
            await _wait_for_reads(outcomes, 4)
            outcomes[3].set_exception(ABCEmergencyConnectionError("outage again"))
            await failing
        await hass.async_block_till_done()

        states = {entity_id: hass.states.get(entity_id) for entity_id in entity_ids}
        stale = {
            entity_id: state.state
            for entity_id, state in states.items()
            if state is not None and state.state != STATE_UNAVAILABLE
        }

        # Unload while one refresh reads and another waits: no further read.
        reading = hass.async_create_task(coordinator.async_refresh())
        await _wait_for_reads(outcomes, 5)
        waiting = hass.async_create_task(coordinator.async_refresh())
        await _settle()
        assert await hass.config_entries.async_unload(entry.entry_id)
        outcomes[4].set_result(EMPTY_RESPONSE)
        await asyncio.gather(reading, waiting)
        await hass.async_block_till_done()

    # Data Check stays available on purpose, to say that the check failed (#253).
    assert stale == {"sensor.abc_emergency_new_south_wales_data_check": "failed"}
    assert len(outcomes) == 5
