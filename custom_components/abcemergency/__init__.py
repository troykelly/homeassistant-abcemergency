"""ABC Emergency integration for Home Assistant.

This integration provides real-time Australian emergency incident data
from ABC Emergency (abc.net.au/emergency), enabling location-based alerting
for bushfires, floods, storms, cyclones, and other emergencies.

The integration supports three instance types:
- State: Monitor all incidents in a selected state
- Zone: Monitor incidents near a fixed location
- Person: Monitor incidents near a person's dynamic location
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED
from homeassistant.const import (
    CONF_LATITUDE,
    CONF_LONGITUDE,
    Platform,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import async_get_platforms
from homeassistant.util import slugify

from .activity_anchor import async_setup_warning_activity_anchor
from .api import ABCEmergencyClient
from .const import (
    CONF_ENTITY_SOURCE,
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_RADIUS_BUSHFIRE,
    CONF_RADIUS_EARTHQUAKE,
    CONF_RADIUS_FIRE,
    CONF_RADIUS_FLOOD,
    CONF_RADIUS_HEAT,
    CONF_RADIUS_OTHER,
    CONF_RADIUS_STORM,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
    MARKER_MANAGER_CONTEXT,
)
from .coordinator import ABCEmergencyCoordinator

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry, ConfigEntryChange

_LOGGER = logging.getLogger(__name__)

# Per-incident-type radius keys carried over verbatim from a v2 entry to the
# migrated v3 instance (issue #134 finding 1). These keys and their meaning
# have been stable since the per-type radius feature (#19); copying them
# unconditionally preserves whatever coverage the user configured instead of
# silently falling back to the library defaults.
_V2_RADIUS_KEYS: tuple[str, ...] = (
    CONF_RADIUS_BUSHFIRE,
    CONF_RADIUS_EARTHQUAKE,
    CONF_RADIUS_STORM,
    CONF_RADIUS_FLOOD,
    CONF_RADIUS_FIRE,
    CONF_RADIUS_HEAT,
    CONF_RADIUS_OTHER,
)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.GEO_LOCATION,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ABC Emergency from a config entry.

    Args:
        hass: Home Assistant instance.
        entry: Config entry being set up.

    Returns:
        True if setup was successful.
    """
    # A setup that was cancelled leaves its coordinator and entities behind,
    # because Home Assistant does not unload an entry in setup error (#272).
    stale: ABCEmergencyCoordinator | None = hass.data.setdefault(DOMAIN, {}).get(entry.entry_id)
    if stale is not None:
        if stale.setup_config == (dict(entry.data), dict(entry.options)) and not (
            stale.entities_removed
        ):
            return await _async_finish_setup(hass, entry, stale)
        # The target or the radii changed, so build anew. What the old setup
        # shows stays until the feed has been read, and only one coordinator
        # may write the incident history.
        await stale.async_retire_history()

    # Freeze the entity-identity source for an entry created before #143
    # added CONF_ENTITY_SOURCE, using its current title. This runs once per
    # entry (the field is then always present) and happens before any
    # Reconfigure can change the title, so existing entity unique_ids and
    # entity_ids (and automations that reference them) never shift under a
    # pre-existing entry that is later reconfigured.
    if CONF_ENTITY_SOURCE not in entry.data:
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_ENTITY_SOURCE: entry.title or "ABC Emergency"},
        )

    session = async_get_clientsession(hass)
    client = ABCEmergencyClient(session)

    # Determine instance type (default to state for v1/v2 entries)
    instance_type = entry.data.get(CONF_INSTANCE_TYPE, INSTANCE_TYPE_STATE)

    # Before the first refresh, so a delayed setup cannot leave the anchor
    # "unavailable" at startup and later add an Activity row for it
    if instance_type in (INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON):
        async_setup_warning_activity_anchor(hass, entry)

    # Create coordinator based on instance type
    if instance_type == INSTANCE_TYPE_STATE:
        coordinator = ABCEmergencyCoordinator(
            hass,
            client,
            entry,
            instance_type=INSTANCE_TYPE_STATE,
            state=entry.data[CONF_STATE],
        )
    elif instance_type == INSTANCE_TYPE_ZONE:
        coordinator = ABCEmergencyCoordinator(
            hass,
            client,
            entry,
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=entry.data[CONF_LATITUDE],
            longitude=entry.data[CONF_LONGITUDE],
        )
    elif instance_type == INSTANCE_TYPE_PERSON:
        coordinator = ABCEmergencyCoordinator(
            hass,
            client,
            entry,
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id=entry.data[CONF_PERSON_ENTITY_ID],
        )
    else:
        _LOGGER.error("Unknown ABC Emergency instance type")
        return False

    # Restore incident history before the first refresh so that incidents
    # already announced before a restart are not announced again.
    await coordinator.async_load_seen_incidents()
    await coordinator.async_config_entry_first_refresh()

    if stale is not None:
        await _async_discard_setup(hass, entry, stale)

    hass.data[DOMAIN][entry.entry_id] = coordinator

    await _async_set_up_platforms(hass, entry, coordinator)
    _listen_for_options(entry)
    return True


def _listen_for_options(entry: ConfigEntry) -> None:
    """Reload the entry when its options change.

    Args:
        entry: Config entry to watch.
    """
    entry.async_on_unload(entry.add_update_listener(async_update_options))


async def _async_finish_setup(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: ABCEmergencyCoordinator
) -> bool:
    """Finish a cancelled setup with the same coordinator and entities.

    Alert states, what was already announced, and the last confirmed warnings
    carry on. Entities that exist are not added again.

    Args:
        hass: Home Assistant instance.
        entry: Config entry being set up again.
        coordinator: Coordinator of the cancelled setup.

    Returns:
        True if setup was successful.
    """
    await coordinator.async_refresh()
    if not coordinator.last_update_success:
        raise ConfigEntryNotReady("The feed could not be read")

    # Home Assistant dropped these when it cancelled the setup.
    if coordinator.marker_listener is not None:
        entry.async_on_unload(
            coordinator.async_add_listener(coordinator.marker_listener, MARKER_MANAGER_CONTEXT)
        )
    entry.async_on_unload(coordinator.async_shutdown)
    await _async_unload_platforms_of(
        hass, entry, [p for p in PLATFORMS if p not in coordinator.ready_platforms]
    )
    await _async_set_up_platforms(hass, entry, coordinator)
    # Entities that exist were last written while the setup was interrupted.
    coordinator.async_update_listeners()
    _save_entry(hass, entry)
    _listen_for_options(entry)
    return True


def _save_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Make Home Assistant save an entry that it added but never saved.

    A cancelled request skips that save, so a restart would lose the entry.
    Only a change schedules one: flip a preference and flip it back.

    Args:
        hass: Home Assistant instance.
        entry: Config entry to save.
    """
    polling = entry.pref_disable_polling
    hass.config_entries.async_update_entry(entry, pref_disable_polling=not polling)
    hass.config_entries.async_update_entry(entry, pref_disable_polling=polling)


async def _async_set_up_platforms(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: ABCEmergencyCoordinator
) -> bool:
    """Set up the platforms that have not finished yet.

    Args:
        hass: Home Assistant instance.
        entry: Config entry being set up.
        coordinator: Coordinator of the entry.

    Returns:
        True if setup was successful.
    """

    def waiting(*platforms: Platform) -> list[Platform]:
        return [p for p in platforms if p not in coordinator.ready_platforms]

    coordinator.setup_interrupted = False
    _stop_watching(coordinator)
    try:
        # Markers first, so the first state of each referencing entity names them (#255)
        for group in ((Platform.GEO_LOCATION,), (Platform.SENSOR, Platform.BINARY_SENSOR)):
            if platforms := waiting(*group):
                await hass.config_entries.async_forward_entry_setups(entry, platforms)
    except BaseException:
        # A lost request cancels setup. Entities already added, or added later,
        # must not report that there is no alert (#272).
        coordinator.setup_interrupted = True
        coordinator.async_update_listeners()
        _watch_for_disable(hass, entry, coordinator)
        raise

    # A refresh still running after unload must not write history or fire events
    entry.async_on_unload(coordinator.async_retire_history)

    return True


def _stop_watching(coordinator: ABCEmergencyCoordinator) -> None:
    """Stop the watch for a disable, if there is one."""
    if coordinator.stop_watching is not None:
        coordinator.stop_watching()
        coordinator.stop_watching = None


def _watch_for_disable(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: ABCEmergencyCoordinator
) -> None:
    """Note a disable, which removes the entities of a cancelled setup.

    Args:
        hass: Home Assistant instance.
        entry: Config entry whose setup was cancelled.
        coordinator: Coordinator of the cancelled setup.
    """

    @callback
    def changed(_: ConfigEntryChange, changed_entry: ConfigEntry) -> None:
        if changed_entry is entry and entry.disabled_by is not None:
            coordinator.entities_removed = True

    if coordinator.stop_watching is None:
        coordinator.stop_watching = async_dispatcher_connect(
            hass, SIGNAL_CONFIG_ENTRY_CHANGED, changed
        )


async def _async_discard_setup(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: ABCEmergencyCoordinator
) -> None:
    """Remove what a cancelled setup left, keeping registry entries and history.

    Args:
        hass: Home Assistant instance.
        entry: Config entry being set up again.
        coordinator: Coordinator of the cancelled setup.
    """
    _stop_watching(coordinator)
    coordinator.setup_interrupted = False
    await coordinator.async_shutdown()
    coordinator.async_invalidate_geometry_cache()
    await _async_unload_platforms_of(hass, entry, PLATFORMS)


async def _async_unload_platforms_of(
    hass: HomeAssistant, entry: ConfigEntry, platforms: list[Platform]
) -> None:
    """Unload those of the platforms that Home Assistant holds for the entry.

    Args:
        hass: Home Assistant instance.
        entry: Config entry.
        platforms: Platforms to unload.
    """
    held = {
        platform.domain
        for platform in async_get_platforms(hass, DOMAIN)
        if platform.config_entry is not None and platform.config_entry.entry_id == entry.entry_id
    }
    await hass.config_entries.async_unload_platforms(entry, [p for p in platforms if p in held])


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry.

    Args:
        hass: Home Assistant instance.
        entry: Config entry being unloaded.

    Returns:
        True if unload was successful.
    """
    coordinator: ABCEmergencyCoordinator | None = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        if coordinator is not None:
            coordinator.async_invalidate_geometry_cache()
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Clear the entry's incident history when the entry is permanently removed.

    Args:
        hass: Home Assistant instance.
        entry: Config entry being removed.
    """
    if (coordinator := hass.data.get(DOMAIN, {}).get(entry.entry_id)) is not None:
        _stop_watching(coordinator)
    await ABCEmergencyCoordinator.async_remove_entry_storage(hass, entry.entry_id)


async def async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update.

    Args:
        hass: Home Assistant instance.
        entry: Config entry with updated options.
    """
    await hass.config_entries.async_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old entry.

    Args:
        hass: Home Assistant instance.
        entry: Config entry to migrate.

    Returns:
        True if migration was successful.
    """
    _LOGGER.debug("Migrating from version %s", entry.version)

    if entry.version == 1:
        # V1 had single state, needs conversion to state instance type
        new_data = dict(entry.data)
        new_data[CONF_INSTANCE_TYPE] = INSTANCE_TYPE_STATE

        # Rename 'state' field if present (CONF_STATE == "state" so this is no-op)
        if CONF_STATE not in new_data and "state" in new_data:  # pragma: no cover
            new_data[CONF_STATE] = new_data.pop("state")

        hass.config_entries.async_update_entry(entry, data=new_data, version=3)
        _LOGGER.info("Migration from v1 to v3 successful")

    if entry.version == 2:
        # V2 had multi-state support with an optional zone. Keep the first state
        # when states exist, otherwise keep an enabled zone. Anything dropped is
        # recorded as a repair issue so the user can restore it (issue #134).
        old_data = dict(entry.data)
        states = cast(list[str], old_data.get("states", []))
        zone_enabled = (
            CONF_LATITUDE in old_data
            and CONF_LONGITUDE in old_data
            and bool(
                old_data.get("enable_zone_sensors", True) or old_data.get("enable_zone_geo", True)
            )
        )
        v2_data: dict[str, object] = {}
        dropped_states: list[str] = []
        restore_zone = False

        if states:
            v2_data[CONF_INSTANCE_TYPE] = INSTANCE_TYPE_STATE
            v2_data[CONF_STATE] = states[0]
            dropped_states = states[1:]
            restore_zone = zone_enabled
            unique_id = f"abc_emergency_state_{states[0]}"
        elif zone_enabled:
            zone_name = str(old_data.get(CONF_ZONE_NAME, "Zone"))
            v2_data[CONF_INSTANCE_TYPE] = INSTANCE_TYPE_ZONE
            v2_data[CONF_ZONE_NAME] = zone_name
            v2_data[CONF_LATITUDE] = old_data[CONF_LATITUDE]
            v2_data[CONF_LONGITUDE] = old_data[CONF_LONGITUDE]
            v2_data["enable_zone_sensors"] = old_data.get("enable_zone_sensors", True)
            v2_data["enable_zone_geo"] = old_data.get("enable_zone_geo", True)
            unique_id = f"abc_emergency_zone_{slugify(zone_name)}"
        else:
            _LOGGER.error("Cannot migrate v2 entry: no states or enabled zone configured")
            return False

        # Carry over every per-type radius the user configured (issue #134
        # finding 1). Only copy keys actually present on the v2 entry so an
        # entry that never set a given radius keeps falling back to the
        # library default instead of having one baked in.
        for radius_key in _V2_RADIUS_KEYS:
            if radius_key in old_data:
                v2_data[radius_key] = old_data[radius_key]

        # V2 allowed overlapping entries (different full state lists sharing
        # the same first state, or two zones that slugify to the same name)
        # to coexist. Recomputing the v3 unique id purely from the kept
        # state/zone can therefore collide with another entry already
        # migrated to the same target id. Detect that and make this entry's
        # id distinct instead of silently reindexing onto the other entry's
        # id, which would merge the two entries' identity without creating a
        # duplicate and without any record of the collision (issue #134
        # finding 2).
        # The suffix uses the full entry id, and the candidate is checked until
        # it is unused, so entries whose ids share a prefix cannot collide.
        base_unique_id = unique_id
        colliding_entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id)
        if colliding_entry is not None and colliding_entry.entry_id != entry.entry_id:
            unique_id = f"{base_unique_id}_{entry.entry_id.lower()}"
            while (
                other := hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id)
            ) is not None and other.entry_id != entry.entry_id:  # pragma: no cover
                unique_id = f"{unique_id}_x"
            _LOGGER.warning(
                "Migrated v2 entry unique id collision; generated a distinct identifier",
            )

        hass.config_entries.async_update_entry(entry, data=v2_data, unique_id=unique_id, version=3)

        restore_parts: list[str] = []
        if dropped_states:
            restore_parts.append("states: " + ", ".join(dropped_states))
        if restore_zone:
            restore_parts.append(f"zone: {old_data.get(CONF_ZONE_NAME, 'Zone')}")
        if restore_parts:
            ir.async_create_issue(
                hass,
                DOMAIN,
                f"legacy_v2_restore_{entry.entry_id}",
                is_fixable=False,
                is_persistent=True,
                severity=ir.IssueSeverity.WARNING,
                translation_key="legacy_v2_restore",
                translation_placeholders={"restore": "; ".join(restore_parts)},
            )
            _LOGGER.warning("Migrated v2 entry; restore required for configured options")

        _LOGGER.info("Migration from v2 to v3 successful")

    return True
