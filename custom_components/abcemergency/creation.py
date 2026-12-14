"""Finish the setup of a new entry when its creating request is cancelled.

Home Assistant cancels a request when its client disconnects, and an entry that
a config flow creates is set up in that request. A cancelled setup leaves a
failed or partial entry that may not be saved, and nothing can repair all of
that afterwards. So the setup of that one entry does not take the cancel (#272).
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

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


async def async_run_setup(hass: HomeAssistant, setup: Coroutine[None, None, bool]) -> bool:
    """Run an entry setup, to its end if it is the one this request creates."""
    creation = _CREATION.get()
    # A later reload can inherit the context. It is not the new entry's setup.
    if creation is None or creation.setup_started:
        return await setup
    creation.setup_started = True
    request = asyncio.current_task()
    assert request is not None
    task = hass.async_create_task(setup)
    while True:
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled() or hass.is_stopping:
                task.cancel()
                raise
            while request.cancelling():
                request.uncancel()
