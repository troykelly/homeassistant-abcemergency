"""Tests for finishing the setup of a new entry after a disconnect (#272)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from homeassistant.core import CoreState

from custom_components.abcemergency.creation import async_run_setup, mark_creation

if TYPE_CHECKING:
    from collections.abc import Generator

    from homeassistant.core import HomeAssistant


class _Setup:
    """A setup that waits until the test releases it."""

    def __init__(self) -> None:
        """Start unreleased."""
        self.release = asyncio.Event()
        self.done = False
        self.exited = False

    async def run(self) -> bool:
        """Wait, then report success."""
        try:
            await self.release.wait()
            self.done = True
            return True
        finally:
            self.exited = True


@pytest.fixture
def request_() -> Generator[SimpleNamespace]:
    """Stand in for the HTTP request; no transport means disconnected."""
    fake = SimpleNamespace(transport=None)
    with patch("custom_components.abcemergency.creation.current_request") as variable:
        variable.get.return_value = fake
        yield fake


async def _create(hass: HomeAssistant, setup: _Setup) -> bool:
    """Create an entry as a flow request does."""
    mark_creation()
    return await async_run_setup(hass, setup.run())


async def _start(hass: HomeAssistant, setup: _Setup) -> asyncio.Task[bool]:
    """Start a creating request and let it reach the setup."""
    task = asyncio.create_task(_create(hass, setup))
    await asyncio.sleep(0)
    return task


async def _cancel(task: asyncio.Task[bool]) -> None:
    """Cancel once and let the task see it."""
    task.cancel()
    await asyncio.sleep(0)


async def test_a_disconnect_does_not_stop_the_setup(
    hass: HomeAssistant, request_: SimpleNamespace
) -> None:
    """The request finishes the setup and is no longer marked as cancelled."""
    setup = _Setup()
    task = await _start(hass, setup)
    await _cancel(task)
    setup.release.set()

    assert await task
    assert not task.cancelling()


@pytest.mark.parametrize("why", ["connected", "no_request"])
async def test_other_cancels_stop_the_setup(
    hass: HomeAssistant, request_: SimpleNamespace, why: str
) -> None:
    """Without a lost connection a cancel behaves as usual."""
    setup = _Setup()
    with patch("custom_components.abcemergency.creation.current_request") as variable:
        request_.transport = object()
        variable.get.return_value = request_ if why == "connected" else None
        task = await _start(hass, setup)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert setup.exited
    assert not setup.done


async def test_a_deadline_after_a_disconnect_still_expires(
    hass: HomeAssistant, request_: SimpleNamespace
) -> None:
    """Only the disconnect is taken back; the deadline raises TimeoutError."""
    setup = _Setup()
    deadline = asyncio.timeout(None)

    async def limited() -> bool:
        async with deadline:
            return await _create(hass, setup)

    task = asyncio.create_task(limited())
    await asyncio.sleep(0)
    await _cancel(task)
    deadline.reschedule(asyncio.get_running_loop().time())

    with pytest.raises(TimeoutError):
        await task
    assert setup.exited


async def test_a_deadline_with_a_disconnect_is_not_hidden(
    hass: HomeAssistant, request_: SimpleNamespace
) -> None:
    """Two pending cancels cannot both be the disconnect."""
    setup = _Setup()
    task = await _start(hass, setup)
    task.cancel()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert setup.exited


@pytest.mark.parametrize(
    "state", [CoreState.stopping, CoreState.final_write, CoreState.not_running]
)
async def test_a_stopping_home_assistant_stops_the_setup(
    hass: HomeAssistant, request_: SimpleNamespace, state: CoreState
) -> None:
    """Connections that close during shutdown do not hold it up."""
    setup = _Setup()
    task = await _start(hass, setup)
    hass.set_state(state)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert setup.exited
    hass.set_state(CoreState.running)


@pytest.mark.parametrize("disconnected_first", [False, True])
async def test_shutdown_releases_a_hung_setup(
    hass: HomeAssistant, request_: SimpleNamespace, disconnected_first: bool
) -> None:
    """A real stop ends the request and its setup."""
    setup = _Setup()
    task = await _start(hass, setup)
    if disconnected_first:
        await _cancel(task)

    async with asyncio.timeout(5):
        await hass.async_stop()
        await asyncio.wait({task})
    assert task.cancelled()
    assert setup.exited


async def test_only_the_first_setup_of_the_request_is_protected(
    hass: HomeAssistant, request_: SimpleNamespace
) -> None:
    """A later reload in the same context is not the setup of the new entry."""
    first, second = _Setup(), _Setup()
    first.release.set()

    async def create_then_reload() -> None:
        await _create(hass, first)
        await async_run_setup(hass, second.run())

    task = asyncio.create_task(create_then_reload())
    await asyncio.sleep(0.01)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert not second.done
