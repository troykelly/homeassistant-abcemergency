"""Resolve visual device selections and legacy warning entry IDs."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .const import CONF_INSTANCE_TYPE, DOMAIN, INSTANCE_TYPE_PERSON, INSTANCE_TYPE_ZONE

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


def location_entry_id(hass: HomeAssistant, options: ConfigType) -> str:
    """Check actual ownership and mode, never the selector's display metadata."""
    entry_id = options.get(CONF_CONFIG_ENTRY_ID)
    if CONF_DEVICE in options:
        device = dr.async_get(hass).async_get(options[CONF_DEVICE])
        if device is None or len(device.identifiers) != 1:
            raise vol.Invalid(_ERROR)
        domain, entry_id = next(iter(device.identifiers))
        if domain != DOMAIN or device.config_entries != {entry_id}:
            raise vol.Invalid(_ERROR)
    entry = hass.config_entries.async_get_entry(entry_id) if entry_id else None
    if (
        entry is None
        or entry.domain != DOMAIN
        or entry.data.get(CONF_INSTANCE_TYPE) not in (INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON)
    ):
        raise vol.Invalid(_ERROR)
    return entry.entry_id


def validate_location(hass: HomeAssistant, config: ConfigType) -> ConfigType:
    """Keep the source options intact so the native editor can reopen them."""
    options = _OPTIONS(config.get("options", {}))
    location_entry_id(hass, options)
    return {**config, "options": options}
