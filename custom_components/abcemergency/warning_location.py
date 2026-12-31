"""Resolve visual device selections and legacy warning entry IDs."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_INSTANCE_TYPE,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)

CONF_CONFIG_ENTRY_ID = "config_entry_id"
CONF_DEVICE = "monitored_location_device_id"
CONF_EVENT_TYPE = "event_type"

_OPTIONS = vol.Schema(
    {
        vol.Exclusive(CONF_CONFIG_ENTRY_ID, "location"): str,
        vol.Exclusive(CONF_DEVICE, "location"): str,
        vol.Optional(CONF_EVENT_TYPE): str,
    }
)
_ERROR = "Choose an ABC Emergency Zone or Person location (config_entry_id or monitored_location_device_id)."


def _is_monitored_point(entry: ConfigEntry) -> bool:
    return entry.domain == DOMAIN and entry.data.get(CONF_INSTANCE_TYPE) in (
        INSTANCE_TYPE_ZONE,
        INSTANCE_TYPE_PERSON,
    )


def is_monitored_point(hass: HomeAssistant, entry_id: str) -> bool:
    """Check current eligibility, even after a location was changed or removed."""
    entry = hass.config_entries.async_get_entry(entry_id)
    return entry is not None and _is_monitored_point(entry)


def location_entry_id(hass: HomeAssistant, options: ConfigType) -> str:
    """Resolve the saved entry or strictly validate a device selection."""
    if CONF_DEVICE in options:
        device = dr.async_get(hass).async_get(options[CONF_DEVICE])
        if device is None or len(device.identifiers) != 1:
            raise vol.Invalid(_ERROR)
        domain, entry_id = next(iter(device.identifiers))
        if (
            domain != DOMAIN
            or device.config_entries != {entry_id}
            or not is_monitored_point(hass, entry_id)
        ):
            raise vol.Invalid(_ERROR)
        return entry_id

    legacy_id = options.get(CONF_CONFIG_ENTRY_ID)
    if not isinstance(legacy_id, str) or not legacy_id:
        raise vol.Invalid(_ERROR)
    entry = hass.config_entries.async_get_entry(legacy_id)
    # A deleted or State entry used to load. Rejecting the ID now disables the
    # whole automation, including unrelated triggers. Check eligibility at use.
    if entry is None or _is_monitored_point(entry):
        return legacy_id
    if entry.domain == DOMAIN and entry.data.get(CONF_INSTANCE_TYPE) == INSTANCE_TYPE_STATE:
        return legacy_id
    raise vol.Invalid(_ERROR)


def validate_location(hass: HomeAssistant, config: ConfigType) -> ConfigType:
    """Keep the source options intact so the native editor can reopen them."""
    options = _OPTIONS(config.get("options", {}))
    location_entry_id(hass, options)
    return {**config, "options": options}
