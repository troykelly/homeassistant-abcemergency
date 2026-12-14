"""Replace an entry whose setup was interrupted while it was created (#272).

Home Assistant cancels a request when its client disconnects, and an entry that
a config flow creates is set up in that request. The entry then stays failed or
partly set up, and a new submit for the same target only says that it exists.

No cancel is stopped or changed here. The entry that each request adds is
recorded. If its setup never reaches an outcome, a later submit for the same
target removes that one entry and creates it again.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import UnknownFlow
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.setup import async_setup_component
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN

if TYPE_CHECKING:
    from collections.abc import Iterator

    from homeassistant.const import Platform
    from homeassistant.core import HomeAssistant


@dataclass
class _Creation:
    """One entry that a request creates."""

    task: asyncio.Task[object]
    flow_id: str
    entry_id: str | None = None
    setup_cancelled: bool = False

    def interrupted(self) -> bool:
        """Return True if a cancel reached the request and it no longer runs."""
        task = self.task
        cancelled = self.setup_cancelled or task.cancelled() or bool(task.cancelling())
        return cancelled and (task.done() or task is asyncio.current_task())


# Entries that a request added and that have no setup outcome yet.
_UNFINISHED: HassKey[dict[str, _Creation]] = HassKey(f"{DOMAIN}_unfinished")

# Only the request that creates an entry, and what it starts, can see this.
_CREATION: ContextVar[_Creation | None] = ContextVar("abcemergency_creation", default=None)


@callback
def async_track_creation(hass: HomeAssistant, flow_id: str) -> None:
    """Record the entry that the current request is about to add."""
    task = asyncio.current_task()
    assert task is not None
    _CREATION.set(_Creation(task, flow_id))
    if _UNFINISHED in hass.data:
        return
    unfinished = hass.data[_UNFINISHED] = {}

    @callback
    def entry_changed(change: ConfigEntryChange, entry: ConfigEntry) -> None:
        # Home Assistant sends this inside the request that adds the entry.
        creation = _CREATION.get()
        if (
            creation is not None
            and creation.entry_id is None
            and change is ConfigEntryChange.ADDED
            and entry.domain == DOMAIN
        ):
            creation.entry_id = entry.entry_id
            unfinished[entry.entry_id] = creation

    async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, entry_changed)


@contextmanager
def async_setup_outcome(hass: HomeAssistant, entry: ConfigEntry) -> Iterator[None]:
    """Keep an entry whose setup ran without a cancel, also if it failed.

    Core can catch a cancel inside a platform and report success, so a cancel
    that arrives during the setup counts even if the setup returns.
    """
    task = asyncio.current_task()
    assert task is not None
    cancels = task.cancelling()
    try:
        yield
    finally:
        unfinished = hass.data.get(_UNFINISHED, {})
        if creation := unfinished.get(entry.entry_id):
            if task.cancelling() == cancels:
                del unfinished[entry.entry_id]
            else:
                creation.setup_cancelled = True


async def async_load_platforms(hass: HomeAssistant, platforms: list[Platform]) -> None:
    """Load the platform components before an entry needs them.

    Home Assistant cannot load one again after a cancel stops its first load.
    A cancel here still ends the request; only the load itself carries on.
    """
    for platform in platforms:
        await asyncio.shield(hass.async_create_task(async_setup_component(hass, platform, {})))


async def async_remove_unfinished(
    hass: HomeAssistant, flow_id: str, unique_id: str, platforms: list[Platform]
) -> None:
    """Remove the entry for this target if its creation was interrupted."""
    entries = hass.config_entries
    entry = entries.async_entry_for_domain_unique_id(DOMAIN, unique_id)
    if entry is None:
        return
    unfinished = hass.data.get(_UNFINISHED, {})
    creation = unfinished.get(entry.entry_id)
    # A creating request that still runs can still set the entry up.
    if creation is None or not creation.interrupted():
        return
    # A cancelled entry can still report that it loaded, with platforms
    # missing. One complete setup, such as a reload, takes it off the list.
    if entry.disabled_by or entry.state is ConfigEntryState.SETUP_IN_PROGRESS:
        return
    del unfinished[entry.entry_id]
    # The dialog that lost its request still holds the target. Close its flow.
    if creation.flow_id != flow_id:
        with suppress(UnknownFlow):
            entries.flow.async_abort(creation.flow_id)
    # Unload one platform at a time: some were never set up, and Home Assistant
    # does not unload any after a failed setup.
    for platform in platforms:
        with suppress(ValueError):  # This platform was not set up.
            await entries.async_forward_entry_unload(entry, platform)
    # Without its coordinator the unload of the removal has nothing left to do.
    if coordinator := hass.data.get(DOMAIN, {}).pop(entry.entry_id, None):
        await coordinator.async_shutdown()
    await entries.async_remove(entry.entry_id)
