"""Tests for ABC Emergency integration setup."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, call, patch

from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import (
    PLATFORMS,
    async_migrate_entry,
    async_setup_entry,
    async_unload_entry,
    async_update_options,
)
from custom_components.abcemergency.const import (
    CONF_ENABLE_ZONE_GEO,
    CONF_ENABLE_ZONE_SENSORS,
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_RADIUS_BUSHFIRE,
    CONF_RADIUS_EARTHQUAKE,
    CONF_RADIUS_FIRE,
    CONF_RADIUS_FLOOD,
    CONF_RADIUS_HEAT,
    CONF_RADIUS_OTHER,
    CONF_RADIUS_STORM,
    CONF_STATE,
    CONF_STATES,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)

if TYPE_CHECKING:
    pass


class TestPlatforms:
    """Test platform constants."""

    def test_platforms_defined(self) -> None:
        """Test that platforms are defined."""
        assert len(PLATFORMS) == 3

    def test_sensor_platform_included(self) -> None:
        """Test that sensor platform is included."""
        from homeassistant.const import Platform

        assert Platform.SENSOR in PLATFORMS

    def test_binary_sensor_platform_included(self) -> None:
        """Test that binary_sensor platform is included."""
        from homeassistant.const import Platform

        assert Platform.BINARY_SENSOR in PLATFORMS

    def test_geo_location_platform_included(self) -> None:
        """Test that geo_location platform is included."""
        from homeassistant.const import Platform

        assert Platform.GEO_LOCATION in PLATFORMS


class TestAsyncSetupEntry:
    """Test async_setup_entry function."""

    async def test_setup_creates_coordinator_state_mode(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test that setup creates coordinator for state mode."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        with (
            patch("custom_components.abcemergency.ABCEmergencyClient"),
            patch(
                "custom_components.abcemergency.ABCEmergencyCoordinator"
            ) as mock_coordinator_class,
            patch.object(
                hass.config_entries, "async_forward_entry_setups", new_callable=AsyncMock
            ) as mock_forward,
        ):
            mock_coordinator = mock_coordinator_class.return_value
            mock_coordinator.async_load_seen_incidents = AsyncMock()
            mock_coordinator.async_config_entry_first_refresh = AsyncMock()
            mock_coordinator.async_release_announcements = AsyncMock()

            result = await async_setup_entry(hass, entry)

            assert result is True
            assert DOMAIN in hass.data
            assert entry.entry_id in hass.data[DOMAIN]
            mock_coordinator_class.assert_called_once()
            # Verify state mode parameters
            call_kwargs = mock_coordinator_class.call_args.kwargs
            assert call_kwargs["instance_type"] == INSTANCE_TYPE_STATE
            assert call_kwargs["state"] == "nsw"
            # Markers first, so referencing entities can name them (#255)
            assert mock_forward.call_args_list == [
                call(entry, [Platform.GEO_LOCATION]),
                call(entry, [Platform.SENSOR, Platform.BINARY_SENSOR]),
            ]

    async def test_setup_creates_coordinator_zone_mode(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test that setup creates coordinator for zone mode."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
        )
        entry.add_to_hass(hass)

        with (
            patch("custom_components.abcemergency.ABCEmergencyClient"),
            patch(
                "custom_components.abcemergency.ABCEmergencyCoordinator"
            ) as mock_coordinator_class,
            patch.object(hass.config_entries, "async_forward_entry_setups", new_callable=AsyncMock),
        ):
            mock_coordinator = mock_coordinator_class.return_value
            mock_coordinator.async_load_seen_incidents = AsyncMock()
            mock_coordinator.async_config_entry_first_refresh = AsyncMock()
            mock_coordinator.async_release_announcements = AsyncMock()

            result = await async_setup_entry(hass, entry)

            assert result is True
            call_kwargs = mock_coordinator_class.call_args.kwargs
            assert call_kwargs["instance_type"] == INSTANCE_TYPE_ZONE
            assert call_kwargs["latitude"] == -33.8688
            assert call_kwargs["longitude"] == 151.2093

    async def test_setup_creates_coordinator_person_mode(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test that setup creates coordinator for person mode."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                CONF_PERSON_ENTITY_ID: "person.john",
                CONF_PERSON_NAME: "John",
            },
            unique_id="abc_emergency_person_john",
        )
        entry.add_to_hass(hass)

        with (
            patch("custom_components.abcemergency.ABCEmergencyClient"),
            patch(
                "custom_components.abcemergency.ABCEmergencyCoordinator"
            ) as mock_coordinator_class,
            patch.object(hass.config_entries, "async_forward_entry_setups", new_callable=AsyncMock),
        ):
            mock_coordinator = mock_coordinator_class.return_value
            mock_coordinator.async_load_seen_incidents = AsyncMock()
            mock_coordinator.async_config_entry_first_refresh = AsyncMock()
            mock_coordinator.async_release_announcements = AsyncMock()

            result = await async_setup_entry(hass, entry)

            assert result is True
            call_kwargs = mock_coordinator_class.call_args.kwargs
            assert call_kwargs["instance_type"] == INSTANCE_TYPE_PERSON
            assert call_kwargs["person_entity_id"] == "person.john"

    async def test_setup_registers_update_listener(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test that setup registers options update listener."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        with (
            patch("custom_components.abcemergency.ABCEmergencyClient"),
            patch(
                "custom_components.abcemergency.ABCEmergencyCoordinator"
            ) as mock_coordinator_class,
            patch.object(hass.config_entries, "async_forward_entry_setups", new_callable=AsyncMock),
        ):
            mock_coordinator = mock_coordinator_class.return_value
            mock_coordinator.async_load_seen_incidents = AsyncMock()
            mock_coordinator.async_config_entry_first_refresh = AsyncMock()
            mock_coordinator.async_release_announcements = AsyncMock()

            # Spy on entry.add_update_listener
            original_add = entry.add_update_listener
            entry.add_update_listener = MagicMock(wraps=original_add)

            await async_setup_entry(hass, entry)

            entry.add_update_listener.assert_called_once_with(async_update_options)


class TestAsyncUnloadEntry:
    """Test async_unload_entry function."""

    async def test_unload_success(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test successful unload."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        # Set up the data structure
        coordinator = MagicMock()
        hass.data[DOMAIN] = {entry.entry_id: coordinator}

        with patch.object(
            hass.config_entries,
            "async_unload_platforms",
            new_callable=AsyncMock,
            return_value=True,
        ) as mock_unload:
            result = await async_unload_entry(hass, entry)

            assert result is True
            coordinator.async_invalidate_geometry_cache.assert_called_once_with()
            mock_unload.assert_called_once_with(entry, PLATFORMS)
            assert entry.entry_id not in hass.data[DOMAIN]

    async def test_unload_failure(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test unload failure keeps data."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        # Set up the data structure
        coordinator = MagicMock()
        hass.data[DOMAIN] = {entry.entry_id: coordinator}

        with patch.object(
            hass.config_entries,
            "async_unload_platforms",
            new_callable=AsyncMock,
            return_value=False,
        ):
            result = await async_unload_entry(hass, entry)

            assert result is False
            # Data should still be present since unload failed
            assert entry.entry_id in hass.data[DOMAIN]


class TestAsyncUpdateOptions:
    """Test async_update_options function."""

    async def test_update_options_reloads_entry(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test that updating options reloads the config entry."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        with patch.object(
            hass.config_entries,
            "async_reload",
            new_callable=AsyncMock,
        ) as mock_reload:
            await async_update_options(hass, entry)

            mock_reload.assert_called_once_with(entry.entry_id)


class TestAsyncMigrateEntry:
    """Test config entry migration."""

    async def test_migrate_v1_to_v3(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test migration from v1 to v3."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_nsw",
            version=1,
        )
        entry.add_to_hass(hass)

        result = await async_migrate_entry(hass, entry)

        assert result is True
        assert entry.version == 3
        assert entry.data[CONF_INSTANCE_TYPE] == INSTANCE_TYPE_STATE
        assert entry.data[CONF_STATE] == "nsw"

    async def test_migrate_v2_to_v3(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test migration from v2 to v3."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                "states": ["nsw", "vic"],
            },
            unique_id="abc_emergency_multi",
            version=2,
        )
        entry.add_to_hass(hass)

        result = await async_migrate_entry(hass, entry)

        assert result is True
        assert entry.version == 3
        assert entry.data[CONF_INSTANCE_TYPE] == INSTANCE_TYPE_STATE
        assert entry.data[CONF_STATE] == "nsw"  # First state only

    async def test_migrate_v2_no_states_fails(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test migration from v2 with no states fails."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                "states": [],
            },
            unique_id="abc_emergency_empty",
            version=2,
        )
        entry.add_to_hass(hass)

        result = await async_migrate_entry(hass, entry)

        assert result is False


class TestLegacyV2Migration:
    """Test v2 migration keeps coverage or records what must be restored (issue #134)."""

    async def test_zone_only_v2_migrates_to_zone_instance(
        self,
        hass: HomeAssistant,
    ) -> None:
        """A v2 entry with no states but an enabled zone keeps the zone."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_STATES: [],
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
                CONF_ENABLE_ZONE_SENSORS: True,
                CONF_ENABLE_ZONE_GEO: True,
            },
            unique_id="abc_emergency_zone_home_legacy",
            version=2,
        )
        entry.add_to_hass(hass)
        entry_id = entry.entry_id

        result = await async_migrate_entry(hass, entry)

        assert result is True
        assert entry.entry_id == entry_id
        assert entry.version == 3
        assert entry.data[CONF_INSTANCE_TYPE] == INSTANCE_TYPE_ZONE
        assert entry.data[CONF_LATITUDE] == -33.8688
        assert entry.data[CONF_LONGITUDE] == 151.2093
        assert entry.data[CONF_ZONE_NAME] == "Home"
        assert entry.unique_id == "abc_emergency_zone_home"
        assert ir.async_get(hass).async_get_issue(DOMAIN, f"legacy_v2_restore_{entry_id}") is None

    async def test_multi_state_with_zone_records_restore_issue(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Dropped states and zone are named in a durable repair, not coordinates."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_STATES: ["nsw", "vic"],
                CONF_ZONE_NAME: "Farm",
                CONF_LATITUDE: -37.123456,
                CONF_LONGITUDE: 144.987654,
                CONF_ENABLE_ZONE_SENSORS: True,
                CONF_ENABLE_ZONE_GEO: False,
            },
            unique_id="abc_emergency_nsw_vic",
            version=2,
        )
        entry.add_to_hass(hass)
        entry_id = entry.entry_id

        result = await async_migrate_entry(hass, entry)

        assert result is True
        assert entry.data[CONF_INSTANCE_TYPE] == INSTANCE_TYPE_STATE
        assert entry.data[CONF_STATE] == "nsw"
        assert entry.unique_id == "abc_emergency_state_nsw"
        issue = ir.async_get(hass).async_get_issue(DOMAIN, f"legacy_v2_restore_{entry_id}")
        assert issue is not None
        restore = str(issue.translation_placeholders["restore"])
        assert "vic" in restore
        assert "Farm" in restore
        assert "-37.12" not in restore
        assert "144.98" not in restore

    async def test_state_only_v2_keeps_coverage_without_issue(
        self,
        hass: HomeAssistant,
    ) -> None:
        """A single-state v2 entry migrates with no repair issue."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_STATES: ["nsw"],
                CONF_ENABLE_ZONE_SENSORS: False,
                CONF_ENABLE_ZONE_GEO: False,
            },
            unique_id="abc_emergency_nsw",
            version=2,
        )
        entry.add_to_hass(hass)
        entry_id = entry.entry_id

        result = await async_migrate_entry(hass, entry)

        assert result is True
        assert entry.data[CONF_STATE] == "nsw"
        assert entry.unique_id == "abc_emergency_state_nsw"
        assert ir.async_get(hass).async_get_issue(DOMAIN, f"legacy_v2_restore_{entry_id}") is None

    async def test_migration_is_idempotent_after_restart(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Running migration again on a migrated entry changes nothing."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_STATES: ["nsw", "vic"],
                CONF_ZONE_NAME: "Farm",
                CONF_LATITUDE: -37.1,
                CONF_LONGITUDE: 144.9,
            },
            unique_id="abc_emergency_nsw_vic",
            version=2,
        )
        entry.add_to_hass(hass)

        assert await async_migrate_entry(hass, entry) is True
        migrated = dict(entry.data)

        assert await async_migrate_entry(hass, entry) is True
        assert dict(entry.data) == migrated
        assert entry.version == 3

    async def test_empty_states_without_zone_still_fails(
        self,
        hass: HomeAssistant,
    ) -> None:
        """A v2 entry with neither states nor an enabled zone cannot migrate."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_STATES: [], CONF_ENABLE_ZONE_SENSORS: False, CONF_ENABLE_ZONE_GEO: False},
            unique_id="abc_emergency_none",
            version=2,
        )
        entry.add_to_hass(hass)

        assert await async_migrate_entry(hass, entry) is False

    async def test_zone_only_v2_keeps_custom_radii(
        self,
        hass: HomeAssistant,
    ) -> None:
        """A zone-only v2 entry keeps every non-default CONF_RADIUS_* value (#134).

        Before the fix, the zone branch of the v2 migration only copied
        zone_name/latitude/longitude/enable_zone_* and silently dropped every
        per-type radius the user had configured, so the migrated entry fell
        back to the library defaults and monitored a different area.
        """
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_STATES: [],
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
                CONF_ENABLE_ZONE_SENSORS: True,
                CONF_ENABLE_ZONE_GEO: True,
                CONF_RADIUS_BUSHFIRE: 5,
                CONF_RADIUS_EARTHQUAKE: 6,
                CONF_RADIUS_STORM: 7,
                CONF_RADIUS_FLOOD: 8,
                CONF_RADIUS_FIRE: 9,
                CONF_RADIUS_HEAT: 11,
                CONF_RADIUS_OTHER: 12,
            },
            unique_id="abc_emergency_zone_home_legacy",
            version=2,
        )
        entry.add_to_hass(hass)

        result = await async_migrate_entry(hass, entry)

        assert result is True
        assert entry.data[CONF_RADIUS_BUSHFIRE] == 5
        assert entry.data[CONF_RADIUS_EARTHQUAKE] == 6
        assert entry.data[CONF_RADIUS_STORM] == 7
        assert entry.data[CONF_RADIUS_FLOOD] == 8
        assert entry.data[CONF_RADIUS_FIRE] == 9
        assert entry.data[CONF_RADIUS_HEAT] == 11
        assert entry.data[CONF_RADIUS_OTHER] == 12

    async def test_overlapping_v2_entries_do_not_collide_on_unique_id(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Two v2 entries sharing a first state must not collide after migration (#134).

        V2 allowed different, overlapping state lists (e.g. ["nsw", "vic"] and
        ["nsw", "qld"]) to coexist as separate entries. The migration keeps
        only the first state, so recomputing the unique id as
        f"abc_emergency_state_{states[0]}" for both produces the same target
        id. Before the fix this silently reindexed the second entry onto the
        first entry's unique id without creating a duplicate entry and
        without any coverage-loss detection, so the collision was invisible
        and the shared coverage (vic / qld) was lost with no repair record.
        """
        entry_a = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_STATES: ["nsw", "vic"]},
            unique_id="abc_emergency_nsw_vic",
            version=2,
        )
        entry_b = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_STATES: ["nsw", "qld"]},
            unique_id="abc_emergency_nsw_qld",
            version=2,
        )
        entry_a.add_to_hass(hass)
        entry_b.add_to_hass(hass)

        result_a = await async_migrate_entry(hass, entry_a)
        result_b = await async_migrate_entry(hass, entry_b)

        assert result_a is True
        assert result_b is True

        # Both entries must still exist in the registry; the collision must
        # not have silently merged or dropped either config entry.
        all_entries = hass.config_entries.async_entries(DOMAIN)
        assert entry_a.entry_id in {e.entry_id for e in all_entries}
        assert entry_b.entry_id in {e.entry_id for e in all_entries}

        # No duplicate unique_id: the two entries must end up with distinct
        # unique ids even though both originally led with "nsw".
        assert entry_a.unique_id != entry_b.unique_id

        # Coverage must not be lost: every dropped state's coverage must be
        # named in a restore repair issue for the entry it was dropped from.
        registry = ir.async_get(hass)
        issue_a = registry.async_get_issue(DOMAIN, f"legacy_v2_restore_{entry_a.entry_id}")
        issue_b = registry.async_get_issue(DOMAIN, f"legacy_v2_restore_{entry_b.entry_id}")
        restore_text = ""
        if issue_a is not None:
            restore_text += str(issue_a.translation_placeholders["restore"])
        if issue_b is not None:
            restore_text += str(issue_b.translation_placeholders["restore"])
        assert "vic" in restore_text
        assert "qld" in restore_text

    async def test_three_v2_entries_sharing_id_prefix_get_unique_ids(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Three v2 entries with the same first 8 entry-id characters stay unique (#134).

        All three share the first state "nsw" and their HA entry ids share
        the first 8 characters. Before the fix the suffix was only
        entry_id[:8], so the third entry proposed the same suffixed unique id
        as the second and the duplicate went unnoticed.
        """
        entries = [
            MockConfigEntry(
                domain=DOMAIN,
                entry_id="01JAAAAAAAA0000000000000A1",
                data={CONF_STATES: ["nsw", "vic"]},
                unique_id="abc_emergency_nsw_vic",
                version=2,
            ),
            MockConfigEntry(
                domain=DOMAIN,
                entry_id="01JAAAAAAAB0000000000000B2",
                data={CONF_STATES: ["nsw", "qld"]},
                unique_id="abc_emergency_nsw_qld",
                version=2,
            ),
            MockConfigEntry(
                domain=DOMAIN,
                entry_id="01JAAAAAAAC0000000000000C3",
                data={CONF_STATES: ["nsw", "sa"]},
                unique_id="abc_emergency_nsw_sa",
                version=2,
            ),
        ]
        for entry in entries:
            entry.add_to_hass(hass)

        for entry in entries:
            assert await async_migrate_entry(hass, entry) is True

        # Every migrated entry has a distinct unique id.
        unique_ids = [entry.unique_id for entry in entries]
        assert len(set(unique_ids)) == len(entries)

        # Dropped states are named in the restore issue of their own entry.
        registry = ir.async_get(hass)
        restore_text = ""
        for entry in entries:
            issue = registry.async_get_issue(DOMAIN, f"legacy_v2_restore_{entry.entry_id}")
            if issue is not None:
                restore_text += str(issue.translation_placeholders["restore"])
        assert "vic" in restore_text
        assert "qld" in restore_text
        assert "sa" in restore_text

        # Re-running migration after a reload changes nothing and creates no
        # duplicate entries.
        before = {e.entry_id: e.unique_id for e in hass.config_entries.async_entries(DOMAIN)}
        for entry in entries:
            assert await async_migrate_entry(hass, entry) is True
        after = {e.entry_id: e.unique_id for e in hass.config_entries.async_entries(DOMAIN)}
        assert after == before
        assert len(after) == len(entries)


class TestAsyncSetupEntryErrors:
    """Test error handling in async_setup_entry."""

    async def test_unknown_instance_type_returns_false(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test that unknown instance type returns False."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: "unknown_type",
            },
            unique_id="abc_emergency_unknown",
        )
        entry.add_to_hass(hass)

        with patch("custom_components.abcemergency.ABCEmergencyClient"):
            result = await async_setup_entry(hass, entry)

        assert result is False


class TestIntegrationSetup:
    """Integration tests for full setup/unload cycle."""

    async def test_full_setup_and_unload(
        self,
        hass: HomeAssistant,
    ) -> None:
        """Test full setup and unload cycle."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        mock_coordinator = MagicMock()
        mock_coordinator.async_load_seen_incidents = AsyncMock()
        mock_coordinator.async_config_entry_first_refresh = AsyncMock()
        mock_coordinator.async_release_announcements = AsyncMock()
        mock_coordinator.data = None

        with (
            patch("custom_components.abcemergency.ABCEmergencyClient"),
            patch(
                "custom_components.abcemergency.ABCEmergencyCoordinator",
                return_value=mock_coordinator,
            ),
            patch.object(hass.config_entries, "async_forward_entry_setups", new_callable=AsyncMock),
            patch.object(
                hass.config_entries,
                "async_unload_platforms",
                new_callable=AsyncMock,
                return_value=True,
            ),
        ):
            # Setup
            result = await async_setup_entry(hass, entry)
            assert result is True
            assert DOMAIN in hass.data
            assert entry.entry_id in hass.data[DOMAIN]

            # Unload
            result = await async_unload_entry(hass, entry)
            assert result is True
            assert entry.entry_id not in hass.data[DOMAIN]
