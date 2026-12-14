"""Recognise the entry that a lost submit of one dialog left unfinished.

If the connection drops while Home Assistant sets up a new entry, the entry can
stay in setup error and the dialog stays open. Sending the same form again makes
Home Assistant replace that entry. Every other entry must still stop the flow.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import CONF_ENTITY_SOURCE, DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import Event, HomeAssistant


def _settings(entry: ConfigEntry) -> tuple[object, ...]:
    """Return what a user can change on an entry itself."""
    return (
        entry.title,
        entry.unique_id,
        # Setup adds this key on its own.
        {key: value for key, value in entry.data.items() if key != CONF_ENTITY_SOURCE},
        dict(entry.options),
        entry.pref_disable_new_entities,
        entry.pref_disable_polling,
    )


class CreatedEntry:
    """The entry that one flow added, as it was when added."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Watch for the entry added by the current request."""
        self._hass = hass
        self._task = asyncio.current_task()
        self._entry: ConfigEntry | None = None
        self._settings: tuple[object, ...] = ()
        self._renamed: set[str] = set()
        self._unsubscribe = [
            async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._changed),
            hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_updated),
        ]

    @callback
    def stop(self) -> None:
        """Stop watching."""
        while self._unsubscribe:
            self._unsubscribe.pop()()

    @callback
    def _registry_updated(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        """Remember renamed entities; the registry itself does not say."""
        if event.data["action"] == "update" and "old_entity_id" in event.data:
            self._renamed.add(event.data["entity_id"])

    @callback
    def _changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        """Remember the entry that this request adds."""
        if (
            change is ConfigEntryChange.ADDED
            and entry.domain == DOMAIN
            and asyncio.current_task() is self._task
        ):
            self._entry = entry
            self._settings = _settings(entry)

    @callback
    def is_unfinished(self, entry: ConfigEntry) -> bool:
        """Return True if this is that entry, unfinished and left alone."""
        if (
            entry is not self._entry
            or entry.state is not ConfigEntryState.SETUP_ERROR
            or entry.disabled_by is not None
            or _settings(entry) != self._settings
        ):
            return False
        entities = er.async_entries_for_config_entry(er.async_get(self._hass), entry.entry_id)
        devices = dr.async_entries_for_config_entry(dr.async_get(self._hass), entry.entry_id)
        return not any(
            item.entity_id in self._renamed
            or item.name
            or item.icon
            or item.area_id
            or item.labels
            or item.categories
            or item.disabled_by
            or item.hidden_by
            for item in entities
        ) and not any(
            device.name_by_user or device.area_id or device.labels or device.disabled_by
            for device in devices
        )
