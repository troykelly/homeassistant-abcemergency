"""Base entity for ABC Emergency integration.

This module provides the base entity class that all ABC Emergency entity
platforms inherit from. It handles common functionality like device info
and coordinator data access.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from weakref import WeakSet

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_platform
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util.hass_dict import HassKey

from .const import (
    CONF_ENTITY_SOURCE,
    DOMAIN,
)
from .coordinator import ABCEmergencyCoordinator
from .device import device_info_for_entry
from .models import CoordinatorData

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry


def entity_source_for_entry(config_entry: ConfigEntry) -> str:
    """Return the stable source prefix used for this entry's entity identity.

    The geo_location, sensor and binary_sensor platforms build their
    unique_id and entity_id from this value. It must stay fixed even when
    Reconfigure (#143) later replaces the entry's title, or existing
    entities (and automations that reference them) would be renamed.

    ``CONF_ENTITY_SOURCE`` is frozen once, either when the entry is first
    created or, for an entry that predates this field, the first time it is
    set up after upgrade (see ``async_setup_entry`` in ``__init__.py``). The
    live title is used only as a last-resort fallback so behaviour is
    unchanged for any entry that somehow still lacks the frozen value.

    Args:
        config_entry: The config entry for this integration instance.

    Returns:
        The frozen entity-identity source string (e.g. "ABC Emergency (Your Zone)").
    """
    return config_entry.data.get(CONF_ENTITY_SOURCE) or config_entry.title or "ABC Emergency"


class ABCEmergencyEntity(CoordinatorEntity[ABCEmergencyCoordinator]):
    """Base entity for ABC Emergency.

    This class provides common functionality for all ABC Emergency entities,
    including device registration and coordinator data access.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: ABCEmergencyCoordinator,
        config_entry: ConfigEntry,
    ) -> None:
        """Initialize the entity.

        Args:
            coordinator: The data update coordinator.
            config_entry: The config entry for this integration instance.
        """
        super().__init__(coordinator)

        self._attr_device_info = device_info_for_entry(config_entry)

    async def async_added_to_hass(self) -> None:
        """Republish marker references when live markers change (issue #255)."""
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.marker_ids.async_listen(self._async_markers_changed))

    @callback
    def _async_markers_changed(self) -> None:
        """Write state only if the published marker references are now stale."""
        state = self.hass.states.get(self.entity_id)
        # An unavailable state publishes no references; recovery writes them.
        if state is None or state.state == STATE_UNAVAILABLE:
            return
        attrs = self.extra_state_attributes or {}
        if any(
            attrs.get(key) != state.attributes.get(key)
            for key in ("entity_ids", "containing_entity_ids")
        ):
            self.async_write_ha_state()

    def _marker_entity_ids(self, incidents: list[dict[str, Any]]) -> list[str]:
        """Return the entity IDs of the live markers for the listed incidents.

        An incident without a live marker is omitted, so the result can be
        shorter than the incident list.

        Args:
            incidents: Incident attribute dicts, each with an ``id``.

        Returns:
            Marker entity IDs in incident order.
        """
        marker_ids = self.coordinator.marker_ids
        return [
            entity_id
            for incident in incidents
            if (entity_id := marker_ids.resolve(incident["id"])) is not None
        ]

    @property
    def available(self) -> bool:
        """Return whether this entity has current data for its monitored location."""
        return super().available and self.data.location_available

    @property
    def data(self) -> CoordinatorData:
        """Return coordinator data.

        This is a convenience property that returns the coordinator's data
        with proper typing for easy access in entity subclasses.

        Returns:
            The current coordinator data.
        """
        coordinator_data: CoordinatorData = self.coordinator.data
        return coordinator_data


# Core keeps an unloaded platform in its list, so they are remembered here.
_UNLOADED: HassKey[WeakSet[entity_platform.EntityPlatform]] = HassKey(f"{DOMAIN}_unloaded")


@callback
def async_retire_platforms(hass: HomeAssistant, entry_id: str) -> set[str]:
    """Mark the platforms of an entry as unloaded and return their domains.

    Domains of platforms already marked are not returned.
    """
    unloaded = hass.data.setdefault(_UNLOADED, WeakSet())
    domains: set[str] = set()
    for platform in entity_platform.async_get_platforms(hass, DOMAIN):
        if (
            platform.config_entry is not None
            and platform.config_entry.entry_id == entry_id
            and platform not in unloaded
        ):
            unloaded.add(platform)
            domains.add(platform.domain)
    return domains


@callback
def async_platform_was_unloaded(hass: HomeAssistant) -> bool:
    """Return True if this platform setup starts after its own unload.

    That happens when the entry is set up again after a lost request while a
    platform of that setup has not run yet. It must add nothing.
    """
    platform = entity_platform.current_platform.get()
    return platform is not None and platform in hass.data.get(_UNLOADED, ())
