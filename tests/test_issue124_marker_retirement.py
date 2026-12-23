"""Issue #124: unchanged markers absent from complete checks for 30 days are deleted.

All feeds are synthetic. Wall and monotonic clocks are injected into the
retirement module, so 30 days pass in milliseconds without touching the loop.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, STATE_UNAVAILABLE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntryDisabler, RegistryEntryHider
from homeassistant.util import slugify
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import marker_retirement
from custom_components.abcemergency.api import ABCEmergencyConnectionError
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_RADIUS_BUSHFIRE,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.coordinator import STORAGE_KEY_PREFIX
from custom_components.abcemergency.entity import scoped_marker_prefix

ENTRY_ID = "issue124_retire_nsw"
LIVE = "AUREMER-LIVE"
GONE = "AUREMER-GONE"
T0 = datetime(2026, 12, 1, tzinfo=UTC)
CLIENT = "custom_components.abcemergency.ABCEmergencyClient"
PERSON = "person.synthetic"


class Clock:
    """Controllable wall and monotonic time for the retirement module."""

    def __init__(self) -> None:
        self.wall = T0
        self.mono = 1000.0

    def advance(self, delta: timedelta, *, mono: timedelta | None = None) -> None:
        self.wall += delta
        self.mono += (delta if mono is None else mono).total_seconds()


@pytest.fixture
def clock() -> Generator[Clock]:
    """Inject the clock into the retirement module only."""
    value = Clock()
    with (
        patch.object(marker_retirement, "_utcnow", lambda: value.wall),
        patch.object(marker_retirement, "_monotonic", lambda: value.mono),
    ):
        yield value


def _emergency(incident_id: str, *, latitude: float = -33.9) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "id": incident_id,
        "headline": f"Bushfire {incident_id}",
        "to": f"/emergency/warning/{incident_id}",
        "alertLevelInfoPrepared": {"text": "Emergency", "level": "extreme", "style": "extreme"},
        "emergencyTimestampPrepared": {
            "date": now,
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": now,
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bush Fire", "size": "10 ha", "status": "Going", "source": "RFS"},
        "geometry": {"type": "Point", "coordinates": [151.2, latitude]},
    }


def _feed(*incident_ids: str, extra: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    emergencies = [_emergency(i) for i in incident_ids] + (extra or [])
    return {
        "emergencies": emergencies,
        "features": [],
        "mapBound": [[150.0, -34.5], [152.5, -33.0]],
        "stateName": "nsw",
        "incidentsNumber": len(emergencies),
        "stateCount": len(emergencies),
    }


def _state_entry(entry_id: str = ENTRY_ID) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        unique_id=f"abc_emergency_state_nsw_{entry_id}",
        entry_id=entry_id,
        version=3,
    )


def _zone_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="ABC Emergency (Home)",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Home",
            CONF_LATITUDE: -33.8688,
            CONF_LONGITUDE: 151.2093,
            CONF_RADIUS_BUSHFIRE: 50,
        },
        unique_id="zone_home_124",
        entry_id="issue124_zone",
        version=3,
    )


def _person_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="ABC Emergency (Synthetic)",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: PERSON,
            CONF_PERSON_NAME: "Synthetic",
        },
        unique_id="person_124",
        entry_id="issue124_person",
        version=3,
    )


class Harness:
    """One config entry against a mutable synthetic feed."""

    def __init__(self, hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock) -> None:
        self.hass = hass
        self.entry = entry
        self.client = client
        self.fetch = AsyncMock(return_value=_feed(LIVE, GONE))
        client.async_get_emergencies_by_state = self.fetch

    @property
    def source(self) -> str:
        return str(self.entry.data["entity_source"])

    def uid(self, incident_id: str) -> str:
        return f"{self.source}_{incident_id}"

    def entity_id(self, incident_id: str) -> str | None:
        registry = er.async_get(self.hass)
        found = registry.async_get_entity_id("geo_location", DOMAIN, self.uid(incident_id))
        if found is None:
            scoped = scoped_marker_prefix(self.entry.entry_id) + incident_id.encode().hex()
            found = registry.async_get_entity_id("geo_location", DOMAIN, scoped)
        return found

    async def setup(self) -> None:
        if self.entry.entry_id not in self.hass.config_entries.async_entry_ids():
            self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done()

    async def unload(self) -> None:
        assert await self.hass.config_entries.async_unload(self.entry.entry_id)
        await self.hass.async_block_till_done()

    async def poll(
        self, feed: dict[str, Any] | None = None, error: Exception | None = None
    ) -> None:
        if error is not None:
            self.fetch.side_effect = error
        else:
            self.fetch.side_effect = None
            if feed is not None:
                self.fetch.return_value = feed
        await self.hass.data[DOMAIN][self.entry.entry_id].async_refresh()
        await self.hass.async_block_till_done()

    async def polls(
        self,
        clock: Clock,
        days: float,
        feed: dict[str, Any] | None = None,
        every: timedelta = timedelta(hours=6),
    ) -> None:
        """Poll every ``every`` for ``days`` days of injected time."""
        steps = int(timedelta(days=days) / every)
        for _ in range(steps):
            clock.advance(every)
            await self.poll(feed)


@pytest.fixture
def client() -> Generator[MagicMock]:
    with patch(CLIENT) as client_cls:
        yield client_cls.return_value


async def _state_harness(
    hass: HomeAssistant, client: MagicMock, clock: Clock, entry: MockConfigEntry | None = None
) -> Harness:
    harness = Harness(hass, entry or _state_entry(), client)
    await harness.setup()
    assert harness.entity_id(GONE) is not None
    await harness.poll(_feed(LIVE))
    return harness


async def test_absent_marker_is_deleted_after_thirty_days(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """The default marker of an omitted incident goes after 30 days of checks."""
    harness = await _state_harness(hass, client, clock)
    gone = harness.entity_id(GONE)
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) == gone
    await harness.polls(clock, 1)
    assert harness.entity_id(GONE) is None
    assert hass.states.get(str(gone)) is None
    assert harness.entity_id(LIVE) is not None


async def test_returning_incident_gets_a_fresh_marker(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A deleted marker is recreated with the same ID when the incident returns."""
    harness = await _state_harness(hass, client, clock)
    gone = harness.entity_id(GONE)
    await harness.polls(clock, 31)
    assert harness.entity_id(GONE) is None

    await harness.poll(_feed(LIVE, GONE))
    assert harness.entity_id(GONE) == gone
    state = hass.states.get(str(gone))
    assert state is not None
    assert state.state != STATE_UNAVAILABLE
    total = next(
        s
        for s in hass.states.async_all("sensor")
        if s.entity_id.endswith("incidents_total") or "total" in s.entity_id
    )
    assert gone in total.attributes.get("entity_ids", [])


async def test_references_drop_the_deleted_marker(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """No sensor keeps naming a marker after it is deleted."""
    harness = await _state_harness(hass, client, clock)
    gone = harness.entity_id(GONE)
    await harness.polls(clock, 31)
    for state in hass.states.async_all():
        for key in ("entity_ids", "containing_entity_ids"):
            assert gone not in (state.attributes.get(key) or [])
    assert hass.data[DOMAIN][harness.entry.entry_id].marker_ids.resolve(GONE) is None


async def test_incomplete_checks_do_not_advance_absence(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Malformed and failed checks for 40 days delete nothing."""
    harness = await _state_harness(hass, client, clock)
    malformed = _feed(LIVE, extra=[_emergency("")])
    for day in range(80):
        clock.advance(timedelta(hours=12))
        if day % 2:
            await harness.poll(malformed)
        else:
            await harness.poll(error=ABCEmergencyConnectionError("offline"))
    assert harness.entity_id(GONE) is not None
    # One complete check now only restarts the clock: the gap was too long.
    clock.advance(timedelta(hours=6))
    await harness.poll(_feed(LIVE))
    assert harness.entity_id(GONE) is not None


async def test_partial_checks_interleaved_do_not_count(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A partial check is not a complete check, even between complete ones."""
    harness = await _state_harness(hass, client, clock)
    malformed = _feed(LIVE, extra=[_emergency("")])
    # 29 days of complete checks, then partial checks only for two days.
    await harness.polls(clock, 29)
    await harness.polls(clock, 2, malformed)
    assert harness.entity_id(GONE) is not None


async def test_outage_after_absence_requires_new_evidence(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Two weeks of absence, a three-day outage, then two weeks: not 30 days."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 14)
    clock.advance(timedelta(days=3))
    await harness.polls(clock, 15)
    assert harness.entity_id(GONE) is not None
    # The clock restarted at the first check after the outage (day 17.25).
    await harness.polls(clock, 15)
    assert harness.entity_id(GONE) is not None
    await harness.polls(clock, 0.25)
    assert harness.entity_id(GONE) is None


async def test_backwards_clock_does_not_delete(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Moving the clock back restarts absence; a later jump forward cannot finish it."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 20)
    clock.advance(timedelta(days=-10), mono=timedelta(minutes=5))
    await harness.poll()
    clock.advance(timedelta(days=15), mono=timedelta(minutes=5))
    await harness.poll()
    await harness.polls(clock, 25)
    assert harness.entity_id(GONE) is not None


async def test_forward_jump_does_not_delete(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A wall jump of 40 days in five minutes is not absence."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 1)
    clock.advance(timedelta(days=40), mono=timedelta(minutes=5))
    await harness.poll()
    assert harness.entity_id(GONE) is not None


async def test_clock_survives_reload(hass: HomeAssistant, client: MagicMock, clock: Clock) -> None:
    """Absence before a reload counts after it."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 20)
    await harness.unload()
    clock.advance(timedelta(hours=1))
    await harness.setup()
    await harness.polls(clock, 9)
    assert harness.entity_id(GONE) is not None
    await harness.polls(clock, 1.5)
    assert harness.entity_id(GONE) is None


async def test_clock_survives_restart(
    hass: HomeAssistant,
    client: MagicMock,
    clock: Clock,
    hass_storage: dict[str, Any],
) -> None:
    """The ledger is in the entry's private history store with the incident history."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 20)
    stored = hass_storage[f"{STORAGE_KEY_PREFIX}_{ENTRY_ID}"]["data"]
    assert set(stored) >= {"seen_incidents", "marker_absent_since", "marker_checked"}
    assert list(stored["marker_absent_since"]) == [harness.uid(GONE)]
    serialized = str(stored["marker_absent_since"]) + str(stored["marker_checked"])
    assert "Bushfire" not in serialized


async def test_upgrade_starts_the_clock_and_never_deletes_on_first_run(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """An old row with no time is kept and its clock starts at the first complete check."""
    entry = _state_entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    source = "Mock Title"
    old = registry.async_get_or_create(
        "geo_location",
        DOMAIN,
        f"{source}_AUREMER-OLD",
        config_entry=entry,
        suggested_object_id=slugify(f"{source}_AUREMER-OLD"),
    )
    harness = Harness(hass, entry, client)
    harness.fetch.return_value = _feed(LIVE)
    await harness.setup()
    assert registry.async_get(old.entity_id) is not None
    await harness.polls(clock, 29.5)
    assert registry.async_get(old.entity_id) is not None
    await harness.polls(clock, 1)
    assert registry.async_get(old.entity_id) is None


async def test_failed_first_check_after_upgrade_does_not_start_the_clock(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """The clock starts at the first complete check, not at setup."""
    harness = await _state_harness(hass, client, clock)
    coordinator = hass.data[DOMAIN][harness.entry.entry_id]
    assert coordinator.marker_absence.since(harness.uid(GONE)) == clock.wall
    harness2 = Harness(hass, _state_entry("issue124_second"), client)
    harness2.fetch.return_value = _feed(LIVE, extra=[_emergency("")])
    await harness2.setup()
    second = hass.data[DOMAIN]["issue124_second"]
    assert len(second.marker_absence) == 0


@pytest.mark.parametrize(
    "customise",
    [
        "name",
        "icon",
        "entity_id",
        "area",
        "labels",
        "aliases",
        "categories",
        "disabled",
        "hidden",
        "options",
        "assistant",
        "device_class",
        "customize_yaml",
    ],
)
async def test_customised_marker_is_never_deleted(
    hass: HomeAssistant, client: MagicMock, clock: Clock, customise: str
) -> None:
    """Any user change keeps the marker for good."""
    harness = await _state_harness(hass, client, clock)
    registry = er.async_get(hass)
    entity_id = str(harness.entity_id(GONE))
    uid = harness.uid(GONE)
    if customise == "name":
        registry.async_update_entity(entity_id, name="My fire")
    elif customise == "icon":
        registry.async_update_entity(entity_id, icon="mdi:fire")
    elif customise == "entity_id":
        registry.async_update_entity(entity_id, new_entity_id="geo_location.my_fire")
    elif customise == "area":
        from homeassistant.helpers import area_registry as ar

        area = ar.async_get(hass).async_create("Synthetic area")
        registry.async_update_entity(entity_id, area_id=area.id)
    elif customise == "labels":
        registry.async_update_entity(entity_id, labels={"watch"})
    elif customise == "aliases":
        row = registry.async_get(entity_id)
        assert row is not None
        aliases = row.aliases
        if isinstance(aliases, set):
            registry.async_update_entity(entity_id, aliases={"fire"})
        else:
            registry.async_update_entity(entity_id, aliases=[*aliases, "fire"])
    elif customise == "categories":
        registry.async_update_entity(entity_id, categories={"automation": "x"})
    elif customise == "disabled":
        registry.async_update_entity(entity_id, disabled_by=RegistryEntryDisabler.USER)
    elif customise == "hidden":
        registry.async_update_entity(entity_id, hidden_by=RegistryEntryHider.USER)
    elif customise == "options":
        registry.async_update_entity_options(entity_id, "map", {"pinned": True})
    elif customise == "assistant":
        registry.async_update_entity_options(entity_id, "conversation", {"should_expose": True})
    elif customise == "device_class":
        registry.async_update_entity(entity_id, device_class="custom")
    else:
        from homeassistant.core_config import DATA_CUSTOMIZE
        from homeassistant.helpers.entity_values import EntityValues

        hass.data[DATA_CUSTOMIZE] = EntityValues({entity_id: {"friendly_name": "Mine"}})
    await hass.async_block_till_done()
    await harness.polls(clock, 40)
    rows = {row.unique_id for row in registry.entities.values() if row.platform == DOMAIN}
    assert uid in rows


async def test_assistant_default_exposure_is_not_a_customisation(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Core writes should_expose=False for every marker; that alone is not a change."""
    harness = await _state_harness(hass, client, clock)
    registry = er.async_get(hass)
    entity_id = str(harness.entity_id(GONE))
    registry.async_update_entity_options(entity_id, "conversation", {"should_expose": False})
    await harness.polls(clock, 31)
    assert harness.entity_id(GONE) is None


async def test_other_entries_and_platforms_are_never_deleted(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Rows of other entries, other integrations or no entry are kept."""
    other = MockConfigEntry(domain=DOMAIN, entry_id="issue124_other", unique_id="other")
    other.add_to_hass(hass)
    entry = _state_entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    foreign_entry = registry.async_get_or_create(
        "geo_location", DOMAIN, "Mock Title_AUREMER-OTHER", config_entry=other
    )
    foreign_platform = registry.async_get_or_create(
        "geo_location", "other_integration", "Mock Title_AUREMER-X", config_entry=entry
    )
    no_entry = registry.async_get_or_create("geo_location", DOMAIN, "Mock Title_AUREMER-NONE")
    unrecognised = registry.async_get_or_create(
        "geo_location", DOMAIN, "something-else", config_entry=entry
    )
    harness = Harness(hass, entry, client)
    harness.fetch.return_value = _feed(LIVE)
    await harness.setup()
    await harness.polls(clock, 40)
    for row in (foreign_entry, foreign_platform, no_entry, unrecognised):
        assert registry.async_get(row.entity_id) is not None


async def test_listed_marker_is_never_deleted(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A marker listed in every check stays, however long."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 60)
    assert harness.entity_id(LIVE) is not None


async def test_zone_marker_outside_radius_is_retired(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A fixed Zone's complete check proves the incident is not listed there."""
    harness = Harness(hass, _zone_entry(), client)
    harness.fetch.return_value = _feed(LIVE, GONE)
    await harness.setup()
    assert harness.entity_id(GONE) is not None
    far = _feed(LIVE, extra=[_emergency(GONE, latitude=-20.0)])
    await harness.poll(far)
    await harness.polls(clock, 31, far)
    assert harness.entity_id(GONE) is None


async def _person_harness(hass: HomeAssistant, client: MagicMock) -> Harness:
    hass.states.async_set(PERSON, "home", {"latitude": -33.8688, "longitude": 151.2093})
    harness = Harness(hass, _person_entry(), client)
    harness.fetch.return_value = _feed(LIVE, GONE)
    await harness.setup()
    assert harness.entity_id(GONE) is not None
    await harness.poll(_feed(LIVE))
    return harness


async def test_person_marker_retired_after_complete_checks_at_a_known_fix(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A Person's complete checks at a verified fix count like a Zone's."""
    harness = await _person_harness(hass, client)
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) is not None
    await harness.polls(clock, 1)
    assert harness.entity_id(GONE) is None


async def test_person_outside_australia_never_counts(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Checks abroad are not complete; returning after a day restarts the clock."""
    harness = await _person_harness(hass, client)
    await harness.polls(clock, 20)
    hass.states.async_set(PERSON, "not_home", {"latitude": 51.5, "longitude": -0.12})
    await harness.polls(clock, 40)
    assert harness.entity_id(GONE) is not None
    hass.states.async_set(PERSON, "home", {"latitude": -33.8688, "longitude": 151.2093})
    await harness.polls(clock, 29.5)
    assert harness.entity_id(GONE) is not None


async def test_person_without_location_never_counts(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """GPS loss is not a check of any location."""
    harness = await _person_harness(hass, client)
    await harness.polls(clock, 20)
    hass.states.async_set(PERSON, "unknown", {})
    await harness.polls(clock, 40)
    assert harness.entity_id(GONE) is not None
    coordinator = hass.data[DOMAIN][harness.entry.entry_id]
    assert coordinator.marker_absence.since(harness.uid(GONE)) is not None


async def test_person_fix_change_after_check_does_not_count(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A fix that differs from the checked one stops deletion at deletion time."""
    harness = await _person_harness(hass, client)
    await harness.polls(clock, 29.75)
    coordinator = hass.data[DOMAIN][harness.entry.entry_id]
    with patch.object(type(coordinator), "person_diagnostics_location", return_value=(True, False)):
        await harness.polls(clock, 2)
    assert harness.entity_id(GONE) is not None


async def test_no_log_or_event_names_an_incident(
    hass: HomeAssistant,
    client: MagicMock,
    clock: Clock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Deletion is not news about an incident: no IDs, headlines or ended wording."""
    events: list[Event] = []

    @callback
    def record(event: Event) -> None:
        if event.event_type.startswith(DOMAIN):
            events.append(event)

    hass.bus.async_listen("*", record)
    harness = await _state_harness(hass, client, clock)
    events.clear()
    caplog.set_level(logging.DEBUG, logger="custom_components.abcemergency")
    caplog.clear()
    await harness.polls(clock, 31)
    assert harness.entity_id(GONE) is None
    assert events == []
    ours = [
        record.getMessage().lower()
        for record in caplog.records
        if record.name.startswith("custom_components.abcemergency")
    ]
    assert not [text for text in ours if "gone" in text or "bushfire" in text]
    notice = [text for text in ours if "unchanged map marker" in text]
    assert notice == [
        "removed 1 unchanged map marker(s) absent from complete checks for 30 days; "
        "incidents can still be active"
    ]
    for word in ("ended", " over", "cleared", "resolved", "finished", "safe"):
        assert word not in notice[0]


async def test_volume_three_thousand_markers_in_bounded_batches(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """3,000 qualifying rows are deleted in batches without a long loop block."""
    entry = _state_entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    ids = [f"Mock Title_AUREMER-V{index:04d}" for index in range(3000)]
    for uid in ids:
        registry.async_get_or_create(
            "geo_location", DOMAIN, uid, config_entry=entry, suggested_object_id=slugify(uid)
        )
    harness = Harness(hass, entry, client)
    harness.fetch.return_value = _feed(LIVE)
    await harness.setup()
    await harness.polls(clock, 29.75)
    assert sum(1 for row in registry.entities.values() if row.platform == DOMAIN) > 3000

    batches: list[float] = []
    real = marker_retirement._remove_batch

    def timed(registry_: er.EntityRegistry, entity_ids: list[str]) -> None:
        start = time.perf_counter()
        real(registry_, entity_ids)
        batches.append(time.perf_counter() - start)

    scans: list[float] = []
    real_scan = marker_retirement.MarkerRetirement._candidates

    def timed_scan(self: marker_retirement.MarkerRetirement, data: Any) -> dict[str, str]:
        start = time.perf_counter()
        result = real_scan(self, data)
        scans.append(time.perf_counter() - start)
        return result

    started = time.perf_counter()
    with (
        patch.object(marker_retirement, "_remove_batch", timed),
        patch.object(marker_retirement.MarkerRetirement, "_candidates", timed_scan),
    ):
        clock.advance(timedelta(hours=6))
        await harness.poll()
        await hass.async_block_till_done()
    total = time.perf_counter() - started
    remaining = [uid for uid in ids if registry.async_get_entity_id("geo_location", DOMAIN, uid)]
    assert remaining == []
    assert len(batches) >= 3000 // marker_retirement.BATCH_SIZE
    assert max(batches) < 0.5
    # The one synchronous pass over every row before the batches start.
    assert scans and max(scans) < 0.5
    print(
        f"VOLUME 3000 rows: scan {max(scans):.4f}s, {len(batches)} batches, "
        f"max {max(batches):.4f}s, total {total:.2f}s"
    )


async def test_unload_during_cleanup_stops_safely(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Unloading mid-sweep stops deleting and leaves no task behind."""
    entry = _state_entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for index in range(500):
        uid = f"Mock Title_AUREMER-U{index:04d}"
        registry.async_get_or_create(
            "geo_location", DOMAIN, uid, config_entry=entry, suggested_object_id=slugify(uid)
        )
    harness = Harness(hass, entry, client)
    harness.fetch.return_value = _feed(LIVE)
    await harness.setup()
    await harness.polls(clock, 29.75)

    calls = 0
    real = marker_retirement._remove_batch
    unloading: list[asyncio.Task[bool]] = []

    def interrupt(registry_: er.EntityRegistry, entity_ids: list[str]) -> None:
        nonlocal calls
        calls += 1
        real(registry_, entity_ids)
        if calls == 1:
            unloading.append(
                hass.async_create_task(hass.config_entries.async_unload(entry.entry_id))
            )

    with patch.object(marker_retirement, "_remove_batch", interrupt):
        clock.advance(timedelta(hours=6))
        await harness.poll()
        await hass.async_block_till_done()
    assert unloading and unloading[0].result() is True
    left = sum(1 for row in registry.entities.values() if row.platform == DOMAIN)
    assert 0 < left < 500
    assert calls < 500 // marker_retirement.BATCH_SIZE


async def test_entry_removal_during_cleanup_is_safe(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Removing the entry mid-sweep leaves no rows and no stray writes."""
    entry = _state_entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for index in range(300):
        uid = f"Mock Title_AUREMER-R{index:04d}"
        registry.async_get_or_create(
            "geo_location", DOMAIN, uid, config_entry=entry, suggested_object_id=slugify(uid)
        )
    harness = Harness(hass, entry, client)
    harness.fetch.return_value = _feed(LIVE)
    await harness.setup()
    await harness.polls(clock, 29.75)
    removing: list[asyncio.Task[object]] = []
    real = marker_retirement._remove_batch

    def interrupt(registry_: er.EntityRegistry, entity_ids: list[str]) -> None:
        real(registry_, entity_ids)
        if not removing:
            removing.append(
                hass.async_create_task(hass.config_entries.async_remove(entry.entry_id))
            )

    with patch.object(marker_retirement, "_remove_batch", interrupt):
        clock.advance(timedelta(hours=6))
        await harness.poll()
        await hass.async_block_till_done()
    assert removing and removing[0].done()
    assert not [row for row in registry.entities.values() if row.platform == DOMAIN]


async def test_shutdown_during_cleanup_stops(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A stopping Home Assistant ends the sweep at the next batch."""
    entry = _state_entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for index in range(300):
        uid = f"Mock Title_AUREMER-S{index:04d}"
        registry.async_get_or_create(
            "geo_location", DOMAIN, uid, config_entry=entry, suggested_object_id=slugify(uid)
        )
    harness = Harness(hass, entry, client)
    harness.fetch.return_value = _feed(LIVE)
    await harness.setup()
    await harness.polls(clock, 29.75)
    calls = 0
    real = marker_retirement._remove_batch
    from homeassistant.core import CoreState

    def interrupt(registry_: er.EntityRegistry, entity_ids: list[str]) -> None:
        nonlocal calls
        calls += 1
        real(registry_, entity_ids)
        hass.set_state(CoreState.stopping)

    try:
        with patch.object(marker_retirement, "_remove_batch", interrupt):
            clock.advance(timedelta(hours=6))
            await harness.poll()
            await hass.async_block_till_done()
    finally:
        hass.set_state(CoreState.running)
    assert calls == 1


def test_identity_rejects_unreadable_scoped_ids() -> None:
    """A scoped ID that does not decode exactly is not ours."""
    identity = marker_retirement.MarkerIdentity(ENTRY_ID, "Mock Title")
    prefix = scoped_marker_prefix(ENTRY_ID)
    for bad in ("zz", "ff", "", "41" + "4"):
        assert identity.incident_id(prefix + bad) is None
    assert identity.incident_id(prefix + b"J".hex().upper()) is None
    assert identity.incident_id(prefix + b"X1".hex()) == "X1"
    assert identity.incident_id("Mock Title_") is None
    assert identity.incident_id("abc_emergency_OLD") == "OLD"


def test_unknown_registry_layout_deletes_nothing() -> None:
    """A Core with an unreviewed registry field disables deletion."""
    assert marker_retirement.registry_layout_understood()

    class Field:
        def __init__(self, name: str) -> None:
            self.name = name

    with patch.object(marker_retirement.attr, "fields", return_value=[Field("new_user_field")]):
        assert not marker_retirement.registry_layout_understood()
    with patch.object(marker_retirement.attr, "has", return_value=False):
        assert not marker_retirement.registry_layout_understood()


async def test_unknown_registry_layout_keeps_markers(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """With an unreviewed registry layout no check is even recorded."""
    with patch.object(marker_retirement, "registry_layout_understood", return_value=False):
        harness = await _state_harness(hass, client, clock)
        await harness.polls(clock, 31)
    assert harness.entity_id(GONE) is not None
    assert len(hass.data[DOMAIN][harness.entry.entry_id].marker_absence) == 0


async def test_scoped_marker_is_retired_and_returns(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A collision-scoped marker follows the same rule and returns with its ID."""
    other = MockConfigEntry(domain=DOMAIN, entry_id="issue124_owner", unique_id="owner")
    other.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create("geo_location", DOMAIN, f"Mock Title_{GONE}", config_entry=other)
    harness = await _state_harness(hass, client, clock)
    scoped = scoped_marker_prefix(ENTRY_ID) + GONE.encode().hex()
    entity_id = registry.async_get_entity_id("geo_location", DOMAIN, scoped)
    assert entity_id is not None
    await harness.polls(clock, 31)
    assert registry.async_get_entity_id("geo_location", DOMAIN, scoped) is None
    assert registry.async_get_entity_id("geo_location", DOMAIN, f"Mock Title_{GONE}")
    await harness.poll(_feed(LIVE, GONE))
    assert registry.async_get_entity_id("geo_location", DOMAIN, scoped) == entity_id


async def test_refresh_during_a_sweep_waits_for_it(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A publication while a sweep runs does not start a second sweep."""
    harness = await _state_harness(hass, client, clock)
    coordinator = hass.data[DOMAIN][harness.entry.entry_id]
    release = asyncio.Event()
    real = coordinator.async_save_marker_absence
    saves = 0

    async def slow_save() -> None:
        nonlocal saves
        saves += 1
        await release.wait()
        await real()

    with patch.object(coordinator, "async_save_marker_absence", slow_save):
        clock.advance(timedelta(hours=1))
        await coordinator.async_refresh()
        await asyncio.sleep(0)
        clock.advance(timedelta(hours=1))
        await coordinator.async_refresh()
        await asyncio.sleep(0)
        assert saves == 1
        release.set()
        await hass.async_block_till_done()
    assert saves == 1


async def test_marker_with_live_state_is_kept(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A row whose entity shows a live state at deletion time is in use and is kept."""
    harness = await _state_harness(hass, client, clock)
    entity_id = str(harness.entity_id(GONE))
    await harness.polls(clock, 29.75)
    coordinator = hass.data[DOMAIN][harness.entry.entry_id]
    original = coordinator.marker_absence.observe

    def observe_then_show(*args: Any) -> set[str]:
        due = original(*args)
        assert due == {harness.uid(GONE)}
        hass.states.async_set(entity_id, "12.0")
        return due

    with patch.object(coordinator.marker_absence, "observe", observe_then_show):
        clock.advance(timedelta(hours=6))
        await harness.poll()
    assert harness.entity_id(GONE) == entity_id


async def test_stop_without_a_running_sweep(hass: HomeAssistant) -> None:
    """Stopping an entry with nothing registered or running is harmless."""
    await marker_retirement.async_stop_marker_retirement(hass, "missing")


def test_real_clocks_are_used_outside_tests() -> None:
    """The default clocks are wall UTC and a monotonic counter."""
    with patch.object(marker_retirement, "_utcnow", wraps=marker_retirement._utcnow):
        pass
    now = marker_retirement._utcnow()
    assert now.tzinfo is not None
    assert abs((datetime.now(UTC) - now).total_seconds()) < 5
    first = marker_retirement._monotonic()
    assert marker_retirement._monotonic() >= first


async def test_zone_without_covering_history_does_not_count(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """Unknown covering history means a hull miss proves nothing."""
    harness = Harness(hass, _zone_entry(), client)
    await harness.setup()
    far = _feed(LIVE, extra=[_emergency(GONE, latitude=-20.0)])
    coordinator = hass.data[DOMAIN][harness.entry.entry_id]
    with patch.object(type(coordinator), "covering_ids", None):
        await harness.polls(clock, 31, far)
    assert harness.entity_id(GONE) is not None
    assert len(coordinator.marker_absence) == 0


async def test_release_keeps_the_id_while_another_own_row_exists(
    hass: HomeAssistant, client: MagicMock, clock: Clock
) -> None:
    """A second row of this entry for the incident keeps the manager's ID."""
    harness = await _state_harness(hass, client, clock)
    registry = er.async_get(hass)
    retirement = hass.data[marker_retirement._RETIREMENTS][harness.entry.entry_id]
    forgotten: list[str] = []
    retirement._forget_marker = forgotten.append
    retirement._release(registry, GONE)
    assert forgotten == []
    retirement._release(registry, "AUREMER-NONE")
    assert forgotten == ["AUREMER-NONE"]


@pytest.mark.parametrize("change", ["rename", "remove"])
async def test_row_changed_between_check_and_deletion_is_kept(
    hass: HomeAssistant, client: MagicMock, clock: Clock, change: str
) -> None:
    """A rename or removal after the check but before its batch is respected."""
    harness = await _state_harness(hass, client, clock)
    await harness.polls(clock, 29.75)
    registry = er.async_get(hass)
    entity_id = str(harness.entity_id(GONE))
    coordinator = hass.data[DOMAIN][harness.entry.entry_id]
    original = coordinator.marker_absence.observe
    removed: list[str] = []

    def observe_then_change(*args: Any) -> set[str]:
        due = original(*args)
        assert due == {harness.uid(GONE)}
        if change == "rename":
            registry.async_update_entity(entity_id, name="Mine")
        else:
            registry.async_remove(entity_id)
        return due

    real = marker_retirement._remove_batch

    def record(registry_: er.EntityRegistry, entity_ids: list[str]) -> None:
        removed.extend(entity_ids)
        real(registry_, entity_ids)

    with (
        patch.object(coordinator.marker_absence, "observe", observe_then_change),
        patch.object(marker_retirement, "_remove_batch", record),
    ):
        clock.advance(timedelta(hours=6))
        await harness.poll()
    assert removed == []
    assert (registry.async_get(entity_id) is not None) == (change == "rename")


@pytest.mark.parametrize("scoped", [False, True], ids=["legacy", "scoped"])
@pytest.mark.parametrize("suffix", ["_2", "_7"])
async def test_entity_id_with_an_added_number_is_kept(
    hass: HomeAssistant, client: MagicMock, clock: Clock, scoped: bool, suffix: str
) -> None:
    """A rename to <generated>_N looks like a Core collision suffix; keep it either way."""
    if scoped:
        owner = MockConfigEntry(domain=DOMAIN, entry_id="issue124_owner", unique_id="owner")
        owner.add_to_hass(hass)
        er.async_get(hass).async_get_or_create(
            "geo_location", DOMAIN, f"Mock Title_{GONE}", config_entry=owner
        )
    harness = await _state_harness(hass, client, clock)
    registry = er.async_get(hass)
    uid = (scoped_marker_prefix(ENTRY_ID) + GONE.encode().hex()) if scoped else harness.uid(GONE)
    entity_id = str(registry.async_get_entity_id("geo_location", DOMAIN, uid))
    row = registry.async_get(entity_id)
    assert row is not None
    assert row.config_entry_id == ENTRY_ID
    registry.async_update_entity(entity_id, new_entity_id=entity_id + suffix)
    await hass.async_block_till_done()
    await harness.polls(clock, 31)
    assert registry.async_get(entity_id + suffix) is not None
