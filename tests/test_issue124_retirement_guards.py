"""Issue #124: every safety condition of marker deletion, one at a time.

Each test sets up a check that would delete a row, breaks exactly one
condition, and asserts that the row still exists. A stub coordinator keeps
every other guard satisfied, so no other condition can hide a missing one.
All data is synthetic.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import attr
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import EntityCategory
from homeassistant.util import slugify
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import marker_retirement
from custom_components.abcemergency.const import (
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.entity import scoped_marker_entity_id, scoped_marker_prefix
from custom_components.abcemergency.marker_absence import MarkerAbsenceLedger
from custom_components.abcemergency.marker_retirement import MarkerIdentity, MarkerRetirement
from custom_components.abcemergency.models import Coordinate, CoordinatorData, EmergencyIncident

if TYPE_CHECKING:
    from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator

ENTRY_ID = "issue124_guard"
SOURCE_NAME = "ABC Emergency (Guard)"
GONE = "AUREMER-G0"
T0 = datetime(2026, 12, 1, tzinfo=UTC)
DAY = timedelta(days=1)


class StubCoordinator:
    """Only what the retirement reads; every value starts usable."""

    def __init__(self, instance_type: str = INSTANCE_TYPE_STATE) -> None:
        self.data: CoordinatorData | None = None
        self.last_update_success = True
        self.coverage_config_current = True
        self.history_retired = False
        self.diagnostics_publication_gap: str | None = None
        self.instance_type = instance_type
        self.covering_ids: frozenset[str] | None = frozenset()
        self.previously_containing_ids: frozenset[str] = frozenset()
        self.person_location = (True, True)
        self.marker_absence = MarkerAbsenceLedger()

    def person_diagnostics_location(self) -> tuple[bool, bool]:
        return self.person_location

    async def async_save_marker_absence(self) -> None:
        """The real coordinator writes the private store; nothing to do here."""


def _incident(incident_id: str) -> EmergencyIncident:
    return EmergencyIncident(
        id=incident_id,
        headline="Synthetic",
        alert_level="",
        alert_text="",
        event_type="Bushfire",
        event_icon="fire",
        status=None,
        size=None,
        source="Synthetic",
        location=Coordinate(-33.9, 151.2),
        updated=None,
    )


def _data(
    *,
    incidents: list[EmergencyIncident] | None = None,
    containing: list[EmergencyIncident] | None = None,
    **flags: bool | frozenset[str] | None,
) -> CoordinatorData:
    """A complete check, optionally with one flaw set by keyword."""
    data = CoordinatorData(
        incidents=incidents or [],
        containing_incidents=containing or [],
        last_successful_feed_check=T0,
    )
    for name, value in flags.items():
        assert hasattr(data, name), name
        object.__setattr__(data, name, value)
    return data


class Rig:
    """A loaded entry, a stub coordinator and an injected clock."""

    def __init__(self, hass: HomeAssistant, coordinator: StubCoordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.entry = MockConfigEntry(domain=DOMAIN, entry_id=ENTRY_ID, title=SOURCE_NAME)
        self.entry.add_to_hass(hass)
        self.entry.mock_state(hass, ConfigEntryState.LOADED)
        self.forgotten: list[str] = []
        self.retirement = MarkerRetirement(
            hass,
            self.entry,
            cast("ABCEmergencyCoordinator", coordinator),
            MarkerIdentity(ENTRY_ID, SOURCE_NAME),
            self.forgotten.append,
        )
        self.retirement.async_register()
        self.registry = er.async_get(hass)
        self.wall = T0
        self.mono = 0.0

    def row(
        self, incident_id: str = GONE, *, domain: str = "geo_location", platform: str = DOMAIN
    ) -> er.RegistryEntry:
        """Create the row this integration would create for an incident."""
        uid = f"{SOURCE_NAME}_{incident_id}"
        return self.registry.async_get_or_create(
            domain, platform, uid, config_entry=self.entry, suggested_object_id=slugify(uid)
        )

    def exists(self, row: er.RegistryEntry) -> bool:
        return (
            self.registry.async_get_entity_id(row.domain, row.platform, row.unique_id) is not None
        )

    async def check(self, data: CoordinatorData | None = None, *, step: timedelta = DAY) -> None:
        """Publish one check after ``step`` of wall and monotonic time."""
        self.wall += step
        self.mono += step.total_seconds()
        self.coordinator.data = data if data is not None else _data()
        with (
            patch.object(marker_retirement, "_utcnow", lambda: self.wall),
            patch.object(marker_retirement, "_monotonic", lambda: self.mono),
        ):
            self.retirement.async_schedule()
            await self.hass.async_block_till_done()

    async def age(self, checks: int = 31) -> None:
        """Daily complete checks. The clock starts at the first, so 31 reach 30 days."""
        for _ in range(checks):
            await self.check()

    def after_observe(self, action: Callable[[], None]) -> AbstractContextManager[object]:
        """Run ``action`` between recording a check and deleting its due rows."""
        ledger = self.coordinator.marker_absence
        real = ledger.observe

        def observe(now: datetime, mono: float, absent: Iterable[str]) -> set[str]:
            due = real(now, mono, absent)
            action()
            return due

        return patch.object(ledger, "observe", observe)


_HAS_SUBENTRIES = "config_subentry_id" in {f.name for f in attr.fields(er.RegistryEntry)}


@pytest.fixture
def rig(hass: HomeAssistant) -> Rig:
    return Rig(hass, StubCoordinator())


async def test_baseline_untouched_row_is_deleted(rig: Rig) -> None:
    """With no condition broken the row goes; each test below breaks exactly one."""
    row = rig.row()
    await rig.age(30)
    assert rig.exists(row)
    await rig.check()
    assert not rig.exists(row)
    assert rig.forgotten == [GONE]


# --- the check itself ------------------------------------------------------------

DATA_FLAWS: dict[str, dict[str, bool | frozenset[str] | None]] = {
    "feed_incomplete": {"feed_incomplete": True},
    "location_unavailable": {"location_available": False},
    "malformed": {"malformed_feed": True},
    "ambiguous": {"ambiguous_ids": True},
    "conflicting_ids": {"conflicting_source_ids": frozenset({"x"})},
    "source_conflict": {"source_conflict": True},
    "unmatched": {"unmatched_containment_marker_ids": frozenset({"x"})},
    "polygon_rejected": {"polygon_rejected": True},
    "no_successful_check": {"last_successful_feed_check": None},
}


@pytest.mark.parametrize("flaw", sorted(DATA_FLAWS))
async def test_flawed_check_never_deletes(rig: Rig, flaw: str) -> None:
    """The check that would complete 30 days is flawed: the row stays."""
    row = rig.row()
    await rig.age(30)
    await rig.check(_data(**DATA_FLAWS[flaw]))
    assert rig.exists(row)


COORDINATOR_FLAWS: dict[str, Callable[[StubCoordinator], None]] = {
    "update_failed": lambda c: setattr(c, "last_update_success", False),
    "settings_changed": lambda c: setattr(c, "coverage_config_current", False),
    "history_retired": lambda c: setattr(c, "history_retired", True),
    "publication_gap": lambda c: setattr(c, "diagnostics_publication_gap", "publication_pending"),
}


@pytest.mark.parametrize("flaw", sorted(COORDINATOR_FLAWS))
async def test_coordinator_that_cannot_vouch_never_deletes(rig: Rig, flaw: str) -> None:
    """The coordinator cannot vouch for the check that would complete 30 days."""
    row = rig.row()
    await rig.age(30)
    COORDINATOR_FLAWS[flaw](rig.coordinator)
    await rig.check()
    assert rig.exists(row)


async def test_superseded_publication_never_deletes(rig: Rig) -> None:
    """A check replaced before its run starts is not the current check."""
    row = rig.row()
    await rig.age(30)
    rig.wall += DAY
    rig.mono += DAY.total_seconds()
    rig.coordinator.data = _data()
    with (
        patch.object(marker_retirement, "_utcnow", lambda: rig.wall),
        patch.object(marker_retirement, "_monotonic", lambda: rig.mono),
    ):
        rig.retirement.async_schedule()
        rig.coordinator.data = _data()
        await rig.hass.async_block_till_done()
    assert rig.exists(row)


async def test_zone_needs_covering_history(hass: HomeAssistant) -> None:
    """A Zone check with unknown covering history does not count."""
    rig = Rig(hass, StubCoordinator(INSTANCE_TYPE_ZONE))
    row = rig.row()
    await rig.age(30)
    rig.coordinator.covering_ids = None
    await rig.check()
    assert rig.exists(row)


@pytest.mark.parametrize("location", [(False, False), (True, False)], ids=["no_fix", "moved"])
async def test_person_needs_the_checked_fix(
    hass: HomeAssistant, location: tuple[bool, bool]
) -> None:
    """A Person check counts only while the live fix is the one it checked."""
    rig = Rig(hass, StubCoordinator(INSTANCE_TYPE_PERSON))
    row = rig.row()
    await rig.age(30)
    rig.coordinator.person_location = location
    await rig.check()
    assert rig.exists(row)


# --- protected incidents ------------------------------------------------------------


def _protect(rig: Rig, protection: str) -> CoordinatorData:
    if protection == "listed":
        return _data(incidents=[_incident(GONE)])
    if protection == "containing":
        return _data(containing=[_incident(GONE)])
    if protection == "covering":
        rig.coordinator.covering_ids = frozenset({GONE})
    else:
        rig.coordinator.previously_containing_ids = frozenset({GONE})
    return _data()


@pytest.mark.parametrize("protection", ["listed", "containing", "covering", "previously"])
@pytest.mark.parametrize("instance_type", [INSTANCE_TYPE_STATE, INSTANCE_TYPE_ZONE])
async def test_protected_incident_is_never_deleted(
    hass: HomeAssistant, protection: str, instance_type: str
) -> None:
    """Listed, containing, covering or previously containing: never deleted."""
    rig = Rig(hass, StubCoordinator(instance_type))
    row = rig.row()
    for _ in range(40):
        await rig.check(_protect(rig, protection))
    assert rig.exists(row)


@pytest.mark.parametrize("protection", ["covering", "previously"])
async def test_protection_learned_before_deletion_keeps_the_row(rig: Rig, protection: str) -> None:
    """Covering history learned after the check, before its batch, still protects."""
    row = rig.row()
    await rig.age(30)
    with rig.after_observe(lambda: _protect(rig, protection)):
        await rig.check()
    assert rig.exists(row)


# --- ownership --------------------------------------------------------------------


async def test_row_moved_to_another_entry_before_deletion_is_kept(rig: Rig) -> None:
    """A row that changes owner between check and batch is not this entry's."""
    other = MockConfigEntry(domain=DOMAIN, entry_id="issue124_guard_other")
    other.add_to_hass(rig.hass)
    row = rig.row()
    await rig.age(30)

    def move() -> None:
        rig.registry.async_update_entity(row.entity_id, config_entry_id=other.entry_id)

    with rig.after_observe(move):
        await rig.check()
    assert rig.exists(row)


@pytest.mark.parametrize(
    ("domain", "platform"),
    [("sensor", DOMAIN), ("geo_location", "other_integration")],
    ids=["other_domain", "other_platform"],
)
async def test_foreign_row_does_not_lend_its_clock(rig: Rig, domain: str, platform: str) -> None:
    """A same-ID row of another domain or integration never starts our marker's clock.

    The foreign row holds the generated entity ID for 29 days, then is renamed
    and our marker takes that ID. Our marker has been absent for one day only.
    """
    foreign = rig.row(domain=domain, platform=platform)
    await rig.age(29)
    rig.registry.async_update_entity(
        foreign.entity_id, new_entity_id=f"{foreign.domain}.synthetic_other"
    )
    ours = rig.row()
    assert ours.entity_id == f"geo_location.{slugify(f'{SOURCE_NAME}_{GONE}')}"
    await rig.age(3)
    assert rig.exists(ours)
    assert rig.exists(foreign)


@pytest.mark.skipif(not _HAS_SUBENTRIES, reason="Core 2024.12 has no config sub-entries")
async def test_subentry_row_is_kept(hass: HomeAssistant) -> None:
    """A row that belongs to a config sub-entry has unclear ownership."""
    coordinator = StubCoordinator()
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id=ENTRY_ID,
        title=SOURCE_NAME,
        subentries_data=[
            {"data": {}, "subentry_type": "synthetic", "title": "Sub", "unique_id": "sub"}
        ],
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    subentry_id = next(iter(entry.subentries))
    retirement = MarkerRetirement(
        hass,
        entry,
        cast("ABCEmergencyCoordinator", coordinator),
        MarkerIdentity(ENTRY_ID, SOURCE_NAME),
        lambda _: None,
    )
    registry = er.async_get(hass)
    uid = f"{SOURCE_NAME}_{GONE}"
    row = registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        uid,
        config_entry=entry,
        config_subentry_id=subentry_id,
        suggested_object_id=slugify(uid),
    )
    wall, mono = T0, 0.0
    for _ in range(40):
        wall += DAY
        mono += DAY.total_seconds()
        coordinator.data = _data()
        with (
            patch.object(marker_retirement, "_utcnow", return_value=wall),
            patch.object(marker_retirement, "_monotonic", return_value=mono),
        ):
            retirement.async_schedule()
            await hass.async_block_till_done()
    assert registry.async_get(row.entity_id) is not None


# --- untouched ----------------------------------------------------------------------


async def test_entity_category_is_a_change(rig: Rig) -> None:
    """A row with an entity category is not what this integration creates."""
    row = rig.row()
    rig.registry.async_update_entity(row.entity_id, entity_category=EntityCategory.DIAGNOSTIC)
    await rig.age()
    assert rig.exists(row)


@pytest.mark.skipif(
    "compat_aliases" not in {f.name for f in attr.fields(er.RegistryEntry)},
    reason="only Core 2026.10 keeps compat_aliases",
)
async def test_legacy_aliases_are_a_change(rig: Rig) -> None:
    """Core 2026.10 keeps aliases stored before its migration in compat_aliases."""
    row = rig.row()
    # As loaded from storage written by an older Core with one user alias.
    rig.registry.entities[row.entity_id] = attr.evolve(row, compat_aliases=["fire"])
    await rig.age()
    assert rig.exists(row)


@pytest.mark.parametrize(
    ("domain", "options"),
    [
        ("map", {"should_expose": False}),
        ("conversation", {"should_expose": True}),
        ("conversation", {"should_expose": False, "extra": 1}),
    ],
    ids=["other_domain", "exposed", "extra_key"],
)
async def test_options_other_than_default_exposure_are_a_change(
    rig: Rig, domain: str, options: dict[str, object]
) -> None:
    """Only {"should_expose": False} under an assistant is Core's own default."""
    row = rig.row()
    rig.registry.async_update_entity_options(row.entity_id, domain, options)
    await rig.age()
    assert rig.exists(row)


@pytest.mark.parametrize("scoped", [False, True], ids=["legacy", "scoped"])
async def test_only_the_exact_generated_entity_id_is_untouched(rig: Rig, scoped: bool) -> None:
    """The generated entity ID is deleted; the same ID with an added number is kept."""
    rows = {}
    for incident_id, suffix in (("AUREMER-G1", ""), ("AUREMER-G2", "_2")):
        requested = f"geo_location.{slugify(f'{SOURCE_NAME}_{incident_id}')}"
        if scoped:
            uid = scoped_marker_prefix(ENTRY_ID) + incident_id.encode().hex()
            entity_id = scoped_marker_entity_id(requested, uid)
        else:
            uid = f"{SOURCE_NAME}_{incident_id}"
            entity_id = requested
        rows[suffix] = rig.registry.async_get_or_create(
            "geo_location",
            DOMAIN,
            uid,
            config_entry=rig.entry,
            suggested_object_id=entity_id.partition(".")[2] + suffix,
        )
        assert rows[suffix].entity_id == entity_id + suffix
    await rig.age()
    assert not rig.exists(rows[""])
    assert rig.exists(rows["_2"])


# --- deletion-time rechecks ------------------------------------------------------------


async def test_due_is_rechecked_at_deletion_time(rig: Rig) -> None:
    """A clock that steps back between check and batch stops the batch."""
    row = rig.row()
    await rig.age(30)

    def step_back() -> None:
        rig.wall -= timedelta(hours=1)

    with rig.after_observe(step_back):
        await rig.check()
    assert rig.exists(row)


@pytest.mark.parametrize("interruption", ["unloading", "stopped"])
async def test_deletion_stops_when_the_entry_stops(rig: Rig, interruption: str) -> None:
    """An entry that is unloading, or a stopped retirement, deletes nothing more."""
    row = rig.row()
    await rig.age(30)

    def interrupt() -> None:
        if interruption == "unloading":
            rig.entry.mock_state(rig.hass, ConfigEntryState.NOT_LOADED)
        else:
            rig.retirement._stopped = True

    with rig.after_observe(interrupt):
        await rig.check()
    assert rig.exists(row)


async def test_stopped_retirement_does_not_schedule(rig: Rig) -> None:
    """After stop, a new publication starts nothing."""
    row = rig.row()
    await rig.age(30)
    await rig.retirement.async_stop()
    await rig.age(2)
    assert rig.exists(row)


def test_data_flags_are_real_fields() -> None:
    """Every flaw names a real CoordinatorData field."""
    names = {field.name for field in dataclasses.fields(CoordinatorData)}
    for flags in DATA_FLAWS.values():
        assert set(flags) <= names
