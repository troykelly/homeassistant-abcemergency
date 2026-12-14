"""Finish the setup of a new entry when the browser disconnects.

Home Assistant cancels a request when its client disconnects, and an entry that
a config flow creates is set up in that request. A cancelled setup leaves a
failed or partial entry that may not be saved, and nothing can repair all of
that afterwards. So that one cancel does not stop the setup (#272).

Every other cancel, such as a deadline or a shutdown, stops it as usual.
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.core import CoreState
from homeassistant.helpers.http import current_request

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from homeassistant.core import HomeAssistant


@dataclass
class _Creation:
    """One entry that the current request is about to create."""

    setup_started: bool = False


# Only the request that creates an entry, and what it starts, can see this.
_CREATION: ContextVar[_Creation | None] = ContextVar("abcemergency_creation", default=None)


def mark_creation() -> None:
    """Record that the current request is about to create an entry."""
    _CREATION.set(_Creation())


def _client_disconnected(hass: HomeAssistant, task: asyncio.Task[object]) -> bool:
    """Return True if a lost client connection is the only reason to cancel.

    The server clears the transport of a request only when the connection is
    lost, and cancels the request once when it does. A second pending cancel
    therefore comes from somewhere else. A stopping Home Assistant also closes
    connections.
    """
    request = current_request.get()
    return (
        hass.state in (CoreState.starting, CoreState.running)
        and request is not None
        and request.transport is None
        and task.cancelling() == 1
    )


async def async_run_setup(hass: HomeAssistant, setup: Coroutine[None, None, bool]) -> bool:
    """Run an entry setup, past a disconnect if this request creates the entry."""
    creation = _CREATION.get()
    # A later reload can inherit the context. It is not the new entry's setup.
    if creation is None or creation.setup_started:
        return await setup
    creation.setup_started = True
    request_task = asyncio.current_task()
    assert request_task is not None
    # Home Assistant cancels background tasks as soon as it starts to stop.
    task = hass.async_create_background_task(setup, "abcemergency new entry setup")
    try:
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if not _client_disconnected(hass, request_task):
                raise
            # Take back that one cancel, so Core also adds and saves the entry.
            request_task.uncancel()
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        task.cancel()
        await asyncio.wait({task})
        raise
