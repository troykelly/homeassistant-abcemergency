"""Tests for finishing the setup of a new entry after a lost request (#272)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from custom_components.abcemergency.creation import async_run_setup, mark_creation

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


class _Setup:
    """A setup that waits until the test releases it."""

    def __init__(self) -> None:
        """Start unreleased."""
        self.release = asyncio.Event()
        self.done = False

    async def run(self) -> bool:
        """Wait, then report success."""
        await self.release.wait()
        self.done = True
        return True


async def _request(hass: HomeAssistant, setup: _Setup) -> bool:
    """Create an entry as a flow request does."""
    mark_creation()
    return await async_run_setup(hass, setup.run())


async def _tick() -> None:
    """Let the request task run."""
    await asyncio.sleep(0)


async def test_setup_of_a_new_entry_survives_repeated_cancels(hass: HomeAssistant) -> None:
    """The request finishes the setup, and is no longer marked as cancelled."""
    setup = _Setup()
    request = asyncio.create_task(_request(hass, setup))
    await _tick()
    for _ in range(3):
        request.cancel()
        await _tick()
    setup.release.set()

    assert await request
    assert setup.done
    assert not request.cancelling()


async def test_other_setups_take_the_cancel(hass: HomeAssistant) -> None:
    """A restart or reload keeps the normal Home Assistant behaviour."""
    setup = _Setup()
    request = asyncio.create_task(async_run_setup(hass, setup.run()))
    await _tick()
    request.cancel()

    with pytest.raises(asyncio.CancelledError):
        await request
    assert not setup.done


async def test_only_the_first_setup_of_the_request_is_protected(hass: HomeAssistant) -> None:
    """A later reload in the same context is not the setup of the new entry."""
    first, second = _Setup(), _Setup()
    first.release.set()

    async def create_then_reload() -> None:
        await _request(hass, first)
        await async_run_setup(hass, second.run())

    request = asyncio.create_task(create_then_reload())
    await _tick()
    request.cancel()

    with pytest.raises(asyncio.CancelledError):
        await request
    assert not second.done


async def test_shutdown_stops_the_setup(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stopping Home Assistant is not held up by the setup."""
    setup = _Setup()
    request = asyncio.create_task(_request(hass, setup))
    await _tick()
    monkeypatch.setattr(type(hass), "is_stopping", property(lambda self: True))
    request.cancel()

    with pytest.raises(asyncio.CancelledError):
        await request
    await hass.async_block_till_done()
    assert not setup.done


async def test_a_cancelled_setup_is_reported(hass: HomeAssistant) -> None:
    """A setup that ends cancelled is never reported as a success."""

    async def cancelled() -> bool:
        await asyncio.sleep(0)
        raise asyncio.CancelledError

    mark_creation()
    with pytest.raises(asyncio.CancelledError):
        await async_run_setup(hass, cancelled())
