"""Missing results in a partial poll must never read as "not covered" (#154).

Each case runs a real config entry, coordinator and ``automation:`` setup, and
asserts on whether the action ran behind the condition and behind its negation.
The feed is synthetic.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import TypedDict
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import condition as condition_module
from custom_components.abcemergency import coordinator as coordinator_module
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
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

if not condition_module.HAS_CLASS_CONDITION_API:
    pytest.skip(
        "class-based trigger/condition API unavailable on this Core", allow_module_level=True
    )

BORDER = (-36.0737, 146.9135)  # Albury: the radius needs the NSW and VIC feeds.
PERSON = "person.example"
FIX = {"latitude": BORDER[0], "longitude": BORDER[1], "source": "device_tracker.first"}
RUN = "test_run"
RAN = "test_automation_ran"


Card = dict[str, object]


class FeedResponse(TypedDict):
    """The synthetic state response."""

    emergencies: list[Card]
    features: list[Card]


def _warning(
    point: tuple[float, float], hazard: str = "Bushfire", updated: str = "01:00:00"
) -> Card:
    lat, lon = point
    ring = [
        [lon - 0.05, lat - 0.05],
        [lon + 0.05, lat - 0.05],
        [lon + 0.05, lat + 0.05],
        [lon - 0.05, lat + 0.05],
        [lon - 0.05, lat - 0.05],
    ]
    return {
        "id": "one",
        "headline": "Headline one",
        "to": "/emergency/warning/one",
        "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {
            "date": f"2026-12-08T{updated}+00:00",
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": f"2026-12-08T{updated}+00:00",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": hazard},
        "cardBody": {"type": hazard, "size": None, "status": "Going", "source": "NSW RFS"},
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }


class Feed:
    """The synthetic feed: warnings and failed states, changed between polls."""

    def __init__(self) -> None:
        self.warnings: list[Card] = []
        self.failed: set[str] = set()

    async def fetch(self, state: str) -> FeedResponse:
        if state in self.failed:
            raise ABCEmergencyConnectionError("down")
        return {"emergencies": self.warnings if state == "nsw" else [], "features": []}


@pytest.fixture
def feed() -> Iterator[Feed]:
    source = Feed()
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = AsyncMock(side_effect=source.fetch)
        yield source


async def _add_entry(hass: HomeAssistant, data: dict[str, object]) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, entry_id="watched", data=data, version=3)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _add_zone(hass: HomeAssistant, point: tuple[float, float]) -> MockConfigEntry:
    return await _add_entry(
        hass,
        {
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Test Zone",
            CONF_LATITUDE: point[0],
            CONF_LONGITUDE: point[1],
        },
    )


async def _add_person(hass: HomeAssistant) -> MockConfigEntry:
    hass.states.async_set(PERSON, "home", FIX)
    return await _add_entry(
        hass,
        {
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: PERSON,
            CONF_PERSON_NAME: "Example",
        },
    )


async def _listen(
    hass: HomeAssistant,
    trigger: dict[str, object],
    hazard: str | None = None,
    *,
    enabled: bool = True,
) -> list[str]:
    """Run one automation behind the condition and one behind its negation."""
    options: dict[str, object] = {"config_entry_id": "watched"}
    if hazard is not None:
        options["event_type"] = hazard
    covered = {"condition": "abcemergency.currently_covered", "options": options}
    conditions = {"covered": covered, "negated": {"condition": "not", "conditions": [covered]}}
    ran: list[str] = []

    @callback
    def _record(event: Event) -> None:
        ran.append(event.data["name"])

    hass.bus.async_listen(RAN, _record)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": name,
                    "alias": name,
                    "triggers": [trigger],
                    "conditions": [item],
                    "actions": [{"event": RAN, "event_data": {"name": name}}],
                }
                for name, item in conditions.items()
            ]
        },
    )
    await hass.async_block_till_done()
    for name in conditions:
        state = hass.states.get(f"automation.{name}")
        assert state is not None and state.state == ("on" if enabled else "unavailable")
    return ran


async def _passes(hass: HomeAssistant, hazard: str | None = None) -> tuple[bool, bool]:
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN}, hazard)
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    return "covered" in ran, "negated" in ran


@pytest.mark.parametrize("person", [False, True], ids=["zone", "person"])
async def test_first_check_unknown_until_recovery(
    hass: HomeAssistant, feed: Feed, person: bool
) -> None:
    """Neither polarity can run during startup or retry; both work after recovery."""
    feed.failed = {"nsw", "vic"}
    started = asyncio.Event()
    release = asyncio.Event()
    fetch = feed.fetch

    async def delayed(state: str) -> FeedResponse:
        started.set()
        await release.wait()
        return await fetch(state)

    # Core restores the entry registry before it validates saved automations.
    # The coordinator, unlike the entry, must still be absent at this point.
    if person:
        hass.states.async_set(PERSON, "home", FIX)
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="watched",
        version=3,
        data=(
            {
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                CONF_PERSON_ENTITY_ID: PERSON,
                CONF_PERSON_NAME: "Example",
            }
            if person
            else {
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Test Zone",
                CONF_LATITUDE: BORDER[0],
                CONF_LONGITUDE: BORDER[1],
            }
        ),
    )
    entry.add_to_hass(hass)
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN}, "Bushfire")
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = AsyncMock(side_effect=delayed)
        setup = hass.async_create_background_task(
            hass.config_entries.async_setup(entry.entry_id), "first check"
        )
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            for name in ("covered", "negated"):
                await hass.services.async_call(
                    "automation",
                    "trigger",
                    {"entity_id": f"automation.{name}", "skip_condition": False},
                    blocking=True,
                )
            assert ran == []
        finally:
            release.set()
            await setup
    assert entry.entry_id not in hass.data[DOMAIN]
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == []

    feed.failed.clear()
    assert await hass.config_entries.async_reload(entry.entry_id)
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated"]
    feed.warnings = [_warning(BORDER)]
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated", "covered"]


@pytest.mark.parametrize(
    ("hazard", "partial", "prior", "expected"),
    [
        (None, False, False, []),
        ("Bushfire", False, False, []),
        ("Flood", True, False, []),
        ("Flood", False, False, ["negated"]),
        ("Flood", True, True, ["covered"]),
    ],
)
async def test_new_incident_cannot_confirm_superseded_zone_miss(
    hass: HomeAssistant,
    feed: Feed,
    hazard: str | None,
    partial: bool,
    prior: bool,
    expected: list[str],
) -> None:
    """The generic event precedes history I/O and publication of the new polygon."""
    if prior:
        feed.warnings = [{**_warning(BORDER, "Flood"), "id": "two", "to": "/emergency/warning/two"}]
    entry = await _add_zone(hass, BORDER)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    previous = coordinator.data
    ran = await _listen(
        hass, {"trigger": "event", "event_type": "abc_emergency_new_incident"}, hazard
    )
    events: list[str] = []

    @callback
    def record(event: Event) -> None:
        events.append(event.event_type)

    hass.bus.async_listen("abc_emergency_new_incident", record)
    hass.bus.async_listen("abc_emergency_entered_polygon", record)
    save = coordinator._save_seen_incidents

    async def persist() -> None:
        # Let even deferred Core automation tasks evaluate before publication.
        await hass.async_block_till_done()
        await save()
        assert coordinator.data is previous
        assert events == ["abc_emergency_new_incident"]

    if partial:
        feed.failed.add("vic")
    feed.warnings.append(_warning(BORDER))
    with patch.object(coordinator, "_save_seen_incidents", persist):
        await _poll(hass, entry)
    assert coordinator.last_update_success and coordinator.data.containing_incidents
    assert events == ["abc_emergency_new_incident", "abc_emergency_entered_polygon"]
    assert ran == expected


@pytest.mark.parametrize(
    ("hazard", "partial", "expected"),
    [
        (None, False, []),
        ("Bushfire", False, []),
        ("Flood", True, []),
        ("Flood", False, ["negated"]),
    ],
)
async def test_person_history_retry_cannot_confirm_superseded_miss(
    hass: HomeAssistant, feed: Feed, hazard: str | None, partial: bool, expected: list[str]
) -> None:
    """The retry of an earlier history write can delay a processed Person warning."""
    entry = await _add_person(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    previous = coordinator.data
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN}, hazard)
    coordinator._has_persisted_seen_incidents = False
    save = coordinator._store.async_save
    observations: list[tuple[list[str], str | None]] = []

    async def persist(data: object) -> None:
        if coordinator.data is previous:
            hass.bus.async_fire(RUN)
            await hass.async_block_till_done()
            observations.append((ran.copy(), coordinator.diagnostics_publication_gap))
            ran.clear()
        await save(data)

    feed.warnings = [_warning(BORDER)]
    if partial:
        feed.failed.add("vic")
    with patch.object(coordinator._store, "async_save", persist):
        await _poll(hass, entry)
    assert coordinator.last_update_success and coordinator.data.containing_incidents
    assert observations == [(expected, "publication_pending")]
    assert coordinator.diagnostics_publication_gap is None
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == (["covered"] if hazard != "Flood" else expected)


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("prior", [False, True])
async def test_unchecked_polygons_cannot_confirm_a_miss(
    hass: HomeAssistant, feed: Feed, person: bool, prior: bool
) -> None:
    """Check native conditions while each batch awaits delivery to the loop."""
    if prior:
        feed.warnings = [_warning(BORDER)]
    entry = await _add_person(hass) if person else await _add_zone(hass, BORDER)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    previous = coordinator.data
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN})
    executor = hass.async_add_executor_job
    checks: list[tuple[list[str], str | None, bool]] = []
    feed.warnings = [
        {**_warning(BORDER), "id": f"new-{i}", "to": f"/emergency/warning/new-{i}"}
        for i in range(9)
    ]

    async def intercept(target: object, *args: object) -> object:
        assert callable(target)
        result = await executor(target, *args)
        if target is coordinator_module._prepare_geometry_batch:
            assert coordinator.data is previous
            hass.bus.async_fire(RUN)
            await hass.async_block_till_done()
            checks.append(
                (
                    ran.copy(),
                    coordinator.diagnostics_publication_gap,
                    coordinator.fixed_publication is None,
                )
            )
            ran.clear()
        return result

    with patch.object(hass, "async_add_executor_job", side_effect=intercept):
        await _poll(hass, entry)
    assert coordinator.last_update_success and len(coordinator.data.containing_incidents) == 9
    assert checks == [(["covered"] if prior else [], "publication_pending", True)] * 2
    assert coordinator.diagnostics_publication_gap is None
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["covered"]
    ran.clear()
    feed.warnings = []
    await _poll(hass, entry)
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated"]


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("case", ["warning", "failed", "prior"])
async def test_completed_shared_read_precedes_waiter_resume(
    hass: HomeAssistant, feed: Feed, person: bool, case: str
) -> None:
    """The shared task can finish before asyncio.wait wakes its consumers."""
    if case == "prior":
        feed.warnings = [_warning(BORDER)]
    entry = await _add_person(hass) if person else await _add_zone(hass, BORDER)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN})
    feed.warnings = [_warning(BORDER)]
    if case == "failed":
        feed.failed.add("nsw")
    gaps: list[str | None] = []

    def inspect_result() -> None:
        gaps.append(coordinator.diagnostics_publication_gap)
        hass.bus.async_fire(RUN)

    async def immediate(state: str) -> FeedResponse:
        if state == "nsw":
            hass.loop.call_soon(inspect_result)
        return await feed.fetch(state)

    with patch.object(coordinator._client, "async_get_emergencies_by_state", immediate):
        await _poll(hass, entry)
    assert ran == (["covered"] if case == "prior" else [])
    assert gaps == ["publication_pending"]
    assert coordinator.diagnostics_publication_gap is None
    ran.clear()
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ([] if case == "failed" else ["covered"])


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("case", ["warning", "failed", "prior", "cancel", "unexpected"])
async def test_waiting_for_second_state_cannot_confirm_old_miss(
    hass: HomeAssistant, feed: Feed, person: bool, case: str
) -> None:
    """A delivered warning or error must count before the slow state returns."""
    if case == "prior":
        feed.warnings = [_warning(BORDER)]
    entry = await _add_person(hass) if person else await _add_zone(hass, BORDER)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN})
    feed.warnings = [_warning(BORDER)]
    if case == "failed":
        feed.failed.add("nsw")
    waiting = asyncio.Event()
    first = asyncio.Event()
    delivered = asyncio.Event()
    release = asyncio.Event()

    async def staggered(
        _hass: HomeAssistant, _client: object, state: str, _reads: object
    ) -> FeedResponse:
        if state == "nsw":
            await first.wait()
            delivered.set()
            if case == "unexpected":
                raise ValueError("unexpected client error")
        else:
            waiting.set()
            await release.wait()
        return await feed.fetch(state)

    with patch.object(coordinator_module, "_async_fetch_state", staggered):
        refresh = asyncio.create_task(coordinator.async_refresh())
        try:
            await asyncio.wait_for(waiting.wait(), 5)
            hass.bus.async_fire(RUN)
            await hass.async_block_till_done()
            assert ran == (["covered"] if case == "prior" else ["negated"])
            ran.clear()
            first.set()
            await asyncio.wait_for(delivered.wait(), 5)
            hass.bus.async_fire(RUN)
            await hass.async_block_till_done()
            observed = (
                ran.copy(),
                coordinator.diagnostics_publication_gap,
                coordinator.fixed_publication,
            )
        finally:
            if case == "cancel":
                refresh.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await refresh
            else:
                first.set()
                release.set()
                await refresh
    assert observed == (["covered"] if case == "prior" else [], "publication_pending", None)
    assert coordinator.diagnostics_publication_gap == (
        "publication_cancelled" if case == "cancel" else None
    )
    ran.clear()
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ([] if case in {"failed", "cancel", "unexpected"} else ["covered"])
    feed.warnings = []
    feed.failed.clear()
    await _poll(hass, entry)
    ran.clear()
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated"]


async def test_interrupted_zone_save_does_not_restore_obsolete_negative(
    hass: HomeAssistant, feed: Feed
) -> None:
    entry = await _add_zone(hass, BORDER)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN})
    feed.warnings = [_warning(BORDER)]
    with patch.object(coordinator, "_save_seen_incidents", side_effect=asyncio.CancelledError):
        await coordinator.async_refresh()
    assert not coordinator.last_update_success
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert not ran
    feed.warnings = []
    await _poll(hass, entry)
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated"]


@pytest.mark.parametrize("change_on", ["new_incident", "new_bushfire"])
async def test_zone_change_during_new_incident_dispatch(
    hass: HomeAssistant, feed: Feed, change_on: str
) -> None:
    """A listener moving the Zone invalidates unsent sightings before the save."""
    entry = await _add_zone(hass, BORDER)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    previous = coordinator.data
    feed.warnings = [
        _warning(BORDER),
        {**_warning(BORDER), "id": "two", "to": "/emergency/warning/two"},
    ]
    events: list[tuple[str, str]] = []

    @callback
    def record(event: Event) -> None:
        name = event.event_type.removeprefix("abc_emergency_")
        events.append((name, event.data["incident_id"]))
        if name == change_on and event.data["incident_id"] == "one":
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_LATITUDE: BORDER[0] + 1}
            )

    for name in ("new_incident", "new_bushfire", "entered_polygon"):
        hass.bus.async_listen(f"abc_emergency_{name}", record)
    with patch.object(hass.config_entries, "async_reload", return_value=True) as reload_entry:
        await _poll(hass, entry)
        reload_entry.assert_awaited()
        assert events == [("new_incident", "one")] + (
            [("new_bushfire", "one")] if change_on == "new_bushfire" else []
        )
        assert not coordinator.last_update_success and coordinator.data is previous
        assert coordinator._seen_incident_ids == {"one"}
        assert set(coordinator._persisted_seen_incidents) == {"one"}
    events.clear()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert not events
    feed.warnings = [
        {**_warning((BORDER[0] + 1, BORDER[1])), "id": "two", "to": "/emergency/warning/two"}
    ]
    await _poll(hass, entry)
    assert events == [("new_incident", "two"), ("new_bushfire", "two"), ("entered_polygon", "two")]


@pytest.mark.parametrize("phase", ["before", "fetch", "undo", "save"])
@pytest.mark.parametrize("exit_area", [False, True])
async def test_reconfigured_zone_must_not_publish_old_transitions(
    hass: HomeAssistant, feed: Feed, phase: str, exit_area: bool
) -> None:
    """Do not announce entry or exit for coordinates no longer selected."""
    other = (BORDER[0] + 0.1, BORDER[1])
    feed.warnings = [_warning(BORDER)] if exit_area else []
    entry = await _add_zone(hass, BORDER)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    previous = coordinator.data
    original = dict(entry.data)
    fetch = coordinator._client.async_get_emergencies_by_state
    fetch.reset_mock()
    save = coordinator._save_seen_incidents
    events: list[str] = []

    @callback
    def record(event: Event) -> None:
        events.append(event.event_type)

    for name in (
        "abc_emergency_entered_polygon",
        "abc_emergency_exited_polygon",
        "abc_emergency_new_incident",
    ):
        hass.bus.async_listen(name, record)

    def move() -> None:
        assert hass.config_entries.async_update_entry(
            entry, data={**original, CONF_LATITUDE: other[0]}
        )
        if phase == "undo":
            assert hass.config_entries.async_update_entry(entry, data=original)

    async def respond(state: str) -> FeedResponse:
        if phase in {"fetch", "undo"} and state == "nsw":
            move()
        return await feed.fetch(state)

    async def persist() -> None:
        if phase == "save":
            move()
        await save()

    feed.warnings = [] if exit_area else [_warning(BORDER)]
    fetch.side_effect = respond
    with (
        patch.object(hass.config_entries, "async_reload", return_value=True) as reload_entry,
        patch.object(coordinator, "_save_seen_incidents", persist),
    ):
        if phase == "before":
            move()
        await _poll(hass, entry)
        reload_entry.assert_awaited()
        # Generic dispatch precedes the save and cannot be recalled.
        assert events == (
            ["abc_emergency_new_incident"] if phase == "save" and not exit_area else []
        )
        assert not coordinator.last_update_success
        assert coordinator.data is previous
        if phase == "before":
            fetch.assert_not_awaited()
    fetch.side_effect = feed.fetch
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    fresh = hass.data[DOMAIN][entry.entry_id]
    assert fresh.last_update_success
    assert fresh.data.current_latitude == entry.data[CONF_LATITUDE]
    assert bool(fresh.data.containing_incidents) is (phase == "undo" and not exit_area)


@pytest.mark.parametrize("restore", [False, True])
async def test_condition_holds_after_options_change_until_reload(
    hass: HomeAssistant, feed: Feed, restore: bool
) -> None:
    entry = await _add_zone(hass, BORDER)
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN})
    with patch.object(hass.config_entries, "async_reload", return_value=True):
        assert hass.config_entries.async_update_entry(entry, options={CONF_RADIUS_BUSHFIRE: 150})
        if restore:
            assert hass.config_entries.async_update_entry(entry, options={})
        await hass.async_block_till_done()
        hass.bus.async_fire(RUN)
        await hass.async_block_till_done()
        assert not ran
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated"]


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("initially_inside", [False, True])
async def test_condition_holds_during_location_reconfiguration(
    hass: HomeAssistant, feed: Feed, person: bool, initially_inside: bool
) -> None:
    """Neither polarity may act on the previous target while Core reloads."""
    other = (BORDER[0] + 0.1, BORDER[1])
    feed.warnings = [_warning(BORDER if initially_inside else other)]
    entry = await _add_person(hass) if person else await _add_zone(hass, BORDER)
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN})
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["covered" if initially_inside else "negated"]
    ran.clear()
    data = dict(entry.data)
    if person:
        hass.states.async_set("person.second", "home", {**FIX, "latitude": other[0]})
        data[CONF_PERSON_ENTITY_ID] = "person.second"
    else:
        data[CONF_LATITUDE] = other[0]
    with patch.object(hass.config_entries, "async_reload", return_value=True) as reload_entry:
        assert hass.config_entries.async_update_entry(entry, data=data)
        await hass.async_block_till_done()
        reload_entry.assert_awaited()
        hass.bus.async_fire(RUN)
        await hass.async_block_till_done()
        assert not ran
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated" if initially_inside else "covered"]


@pytest.mark.parametrize("before", ["complete", "partial", "failed"])
@pytest.mark.parametrize("partial", [False, True])
async def test_zone_entry_condition_sees_the_published_warning(
    hass: HomeAssistant, feed: Feed, before: str, partial: bool
) -> None:
    entry = await _add_zone(hass, BORDER)
    ran = await _listen(
        hass, {"trigger": "abcemergency.warning_entered", "options": {"config_entry_id": "watched"}}
    )
    if before != "complete":
        feed.failed = {"vic"} if before == "partial" else {"nsw", "vic"}
        await _poll(hass, entry)
        assert hass.data[DOMAIN][entry.entry_id].last_update_success is (before == "partial")

    feed.failed = {"vic"} if partial else set()
    feed.warnings = [_warning(BORDER)]
    await _poll(hass, entry)
    assert ran == ["covered"]
    await _poll(hass, entry)
    assert ran == ["covered"]


async def test_zone_exit_callback_sees_the_current_snapshot(
    hass: HomeAssistant, feed: Feed
) -> None:
    feed.warnings = [_warning(BORDER)]
    entry = await _add_zone(hass, BORDER)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    seen: list[bool] = []

    @callback
    def on_exit(_: Event) -> None:
        seen.append(bool(coordinator.data.containing_incidents))

    hass.bus.async_listen("abc_emergency_exited_polygon", on_exit)
    feed.warnings = []
    await _poll(hass, entry)
    assert seen == [False]


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()


async def test_empty_hazard_does_not_invert_a_reported_warning(
    hass: HomeAssistant, feed: Feed
) -> None:
    feed.warnings = [_warning(BORDER)]
    await _add_zone(hass, BORDER)
    assert await _passes(hass, "") == (True, False)


@pytest.mark.parametrize("hazard", [None, "", "Flood", " "])
@pytest.mark.parametrize("kind", ["warning_entered", "warning_escalated"])
async def test_optional_hazard_keeps_matching_incident_details(
    hass: HomeAssistant, feed: Feed, kind: str, hazard: str | None
) -> None:
    """Run both triggers through HA with two warnings and an unrelated entry."""
    entry = await _add_zone(hass, BORDER)
    options = {"config_entry_id": entry.entry_id}
    if hazard is not None:
        options["event_type"] = hazard
    ran: list[tuple[str, str]] = []

    @callback
    def record(event: Event) -> None:
        ran.append((event.data["key"], event.data["title"]))

    hass.bus.async_listen(RAN, record)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": "hazards",
                "mode": "queued",
                "triggers": [{"trigger": f"abcemergency.{kind}", "options": options}],
                "actions": [
                    {
                        "event": RAN,
                        "event_data": {
                            "key": "{{ trigger.incident_id }}",
                            "title": "{{ trigger.headline }}",
                        },
                    }
                ],
            }
        },
    )
    await hass.async_block_till_done()
    assert hass.states.is_state("automation.hazards", "on")
    for suffix in ("entered_polygon", "containment_severity_changed"):
        hass.bus.async_fire(
            f"abc_emergency_{suffix}",
            {
                "config_entry_id": "other",
                "incident_id": "foreign",
                "headline": "Other",
                "event_type": "Flood",
                "escalated": True,
            },
        )
    flood = {
        **_warning(BORDER, "Flood"),
        "id": "two",
        "headline": "Second warning",
        "to": "/emergency/warning/two",
    }
    feed.warnings = [_warning(BORDER), flood]
    await _poll(hass, entry)
    if kind == "warning_escalated":
        assert not ran
        feed.warnings = [
            {
                **item,
                "alertLevelInfoPrepared": {
                    "level": "extreme",
                    "text": "Emergency",
                    "style": "extreme",
                },
            }
            for item in feed.warnings
        ]
        await _poll(hass, entry)
    expected = [("one", "Headline one"), ("two", "Second warning")]
    if hazard == "Flood":
        expected = expected[1:]
    elif hazard == " ":
        expected = []
    assert sorted(ran) == expected


async def test_complete_feed_without_warning_is_not_covered(
    hass: HomeAssistant, feed: Feed
) -> None:
    await _add_zone(hass, BORDER)

    assert await _passes(hass) == (False, True)


@pytest.mark.parametrize(
    "change", ["unknown", "unavailable", "no_fix", "removed", "moved", "tracker", "returned"]
)
async def test_old_person_miss_cannot_pass_not(
    hass: HomeAssistant, feed: Feed, change: str
) -> None:
    await _add_person(hass)
    if change == "removed":
        hass.states.async_remove(PERSON)
    elif change == "no_fix":
        hass.states.async_set(PERSON, "home")
    elif change == "tracker":
        hass.states.async_set(PERSON, "home", {**FIX, "source": "device_tracker.second"})
    elif change == "moved":
        # Even a small change can cross a polygon boundary.
        hass.states.async_set(PERSON, "home", {**FIX, "latitude": BORDER[0] + 0.0001})
    elif change == "returned":
        hass.states.async_set(PERSON, "unavailable")
        hass.states.async_set(PERSON, "home", FIX)
    else:
        hass.states.async_set(PERSON, change, FIX)
    assert await _passes(hass) == (False, False)


async def test_restored_fix_with_same_context_cannot_confirm_absence(
    hass: HomeAssistant, feed: Feed
) -> None:
    """A tracker outage and return need a new poll even within one clock tick."""
    timestamp = 1769490000.0
    hass.states.async_set(PERSON, "home", FIX, timestamp=timestamp)
    entry = await _add_person(hass)
    original = hass.states.get(PERSON)
    assert original is not None
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN})
    hass.states.async_set(PERSON, "unavailable", timestamp=timestamp)
    hass.states.async_set(PERSON, "home", FIX, timestamp=timestamp, context=original.context)
    restored = hass.states.get(PERSON)
    assert restored is not None and restored is not original
    assert restored.last_updated == original.last_updated
    assert restored.context.id == original.context.id
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert not ran
    await _poll(hass, entry)
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated"]


@pytest.mark.parametrize("hazard", [None, "Bushfire", "Flood"])
@pytest.mark.parametrize("replacement", [None, "Bushfire", "Flood"])
async def test_person_partial_condition_checks_the_polled_fix(
    hass: HomeAssistant, feed: Feed, hazard: str | None, replacement: str | None
) -> None:
    """A retained tier cannot move its polygon or hide a new covering area."""
    previous = {
        **_warning((BORDER[0] - 0.0497, BORDER[1])),
        "alertLevelInfoPrepared": {"level": "extreme", "text": "Emergency", "style": "extreme"},
    }
    feed.warnings = [previous]
    entry = await _add_person(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN}, hazard)
    feed.failed = {"vic"}
    feed.warnings = [_warning(BORDER, replacement)] if replacement else []
    for index, step in enumerate((1, 2, 1, 0)):
        hass.states.async_set(PERSON, "home", {**FIX, "latitude": BORDER[0] + step * 0.0007})
        await _poll(hass, entry)
        assert coordinator.data.feed_incomplete and coordinator.data.inside_emergency_warning
        ran.clear()
        hass.bus.async_fire(RUN)
        await hass.async_block_till_done()
        current = replacement if index == 0 else None
        match = (step == 0 and hazard in (None, "Bushfire")) or (
            current is not None and hazard in (None, current)
        )
        assert ran == (["covered"] if match else [])
        feed.warnings = []
    feed.failed.clear()
    await _poll(hass, entry)
    ran.clear()
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated"]


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("cold", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
async def test_conflicting_id_does_not_hide_covering_hazard(
    hass: HomeAssistant, feed: Feed, person: bool, cold: bool, reverse: bool
) -> None:
    """Match the polygon, without associating its hazard with the winning tier."""
    fire = {
        **_warning(BORDER),
        "alertLevelInfoPrepared": {"level": "extreme", "text": "Emergency", "style": "extreme"},
    }
    flood = _warning(BORDER, "Flood")
    pair = [flood, fire] if reverse else [fire, flood]
    feed.warnings = pair if cold else []
    entry = await _add_person(hass) if person else await _add_zone(hass, BORDER)
    if not cold:
        feed.warnings = pair
        await _poll(hass, entry)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    data = coordinator.data
    assert data.feed_incomplete and data.conflicting_source_ids == {"one"}
    (winner,) = data.containing_incidents
    assert winner.event_type == "Bushfire" and winner.official_warning_tier == "Emergency Warning"
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN}, "Flood")
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["covered"]

    # A same-ID flood with a nearby centre but no containment does not
    # inherit the bushfire polygon or the prior poll's positive match.
    ran.clear()
    feed.warnings = [fire, _warning((BORDER[0] + 0.08, BORDER[1]), "Flood")]
    await _poll(hass, entry)
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert not ran
    feed.warnings = [fire]
    await _poll(hass, entry)
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated"]


@pytest.mark.parametrize("hazard", ["Bushfire", "Flood"])
@pytest.mark.parametrize("duplicate", [False, True])
async def test_partial_zone_keeps_current_and_retained_hazards(
    hass: HomeAssistant, feed: Feed, hazard: str, duplicate: bool
) -> None:
    """A higher retained tier must neither mask a new match nor be forgotten."""
    feed.warnings = [
        {
            **_warning(BORDER),
            "alertLevelInfoPrepared": {"level": "extreme", "text": "Emergency", "style": "extreme"},
        }
    ]
    entry = await _add_zone(hass, BORDER)
    feed.failed = {"vic"}
    feed.warnings = [_warning(BORDER, "Flood")]
    if duplicate:
        feed.warnings.append(_warning(BORDER, "Storm"))
    await _poll(hass, entry)
    (winner,) = hass.data[DOMAIN][entry.entry_id].data.containing_incidents
    assert winner.event_type == "Bushfire"
    assert await _passes(hass, hazard) == (True, False)


async def test_person_negative_recovers_only_after_poll(hass: HomeAssistant, feed: Feed) -> None:
    entry = await _add_person(hass)
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN})
    hass.states.async_set(PERSON, "home", {**FIX, "latitude": BORDER[0] + 0.02})
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert not ran
    await _poll(hass, entry)
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert ran == ["negated"]


@pytest.mark.parametrize("hazard, expected", [(None, (True, False)), ("Flood", (False, False))])
async def test_location_loss_does_not_hide_reported_warning(
    hass: HomeAssistant, feed: Feed, hazard: str | None, expected: tuple[bool, bool]
) -> None:
    feed.warnings = [_warning(BORDER)]
    await _add_person(hass)
    hass.states.async_set(PERSON, "unavailable")
    assert await _passes(hass, hazard) == expected


async def test_state_entry_has_no_point_to_check(hass: HomeAssistant, feed: Feed) -> None:
    await _add_entry(hass, {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"})
    ran = await _listen(hass, {"trigger": "event", "event_type": RUN}, enabled=False)
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    assert not ran


async def test_person_move_exit_can_check_the_published_position(
    hass: HomeAssistant, feed: Feed
) -> None:
    feed.warnings = [_warning(BORDER)]
    entry = await _add_person(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data.containing_incidents
    ran = await _listen(hass, {"trigger": "event", "event_type": "abc_emergency_exited_polygon"})
    hass.states.async_set(PERSON, "away", {**FIX, "latitude": BORDER[0] + 0.08})
    await _poll(hass, entry)
    assert not coordinator.data.containing_incidents
    assert ran == ["negated"]


async def test_partial_feed_without_warning_is_unknown(hass: HomeAssistant, feed: Feed) -> None:
    feed.failed = {"vic"}
    await _add_zone(hass, BORDER)

    assert await _passes(hass) == (False, False)


async def test_partial_feed_with_covering_warning_is_covered(
    hass: HomeAssistant, feed: Feed
) -> None:
    feed.warnings = [_warning(BORDER)]
    feed.failed = {"vic"}
    await _add_zone(hass, BORDER)

    assert await _passes(hass) == (True, False)


async def test_partial_feed_with_only_another_hazard_is_unknown(
    hass: HomeAssistant, feed: Feed
) -> None:
    feed.warnings = [_warning(BORDER)]
    feed.failed = {"vic"}
    await _add_zone(hass, BORDER)

    assert await _passes(hass, "Flood") == (False, False)


async def test_recovered_feed_can_report_not_covered(hass: HomeAssistant, feed: Feed) -> None:
    feed.failed = {"vic"}
    entry = await _add_zone(hass, BORDER)
    feed.failed = set()
    await _poll(hass, entry)

    assert await _passes(hass) == (False, True)


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize(
    ("offset", "covered_first", "reload", "expected"),
    [
        (3.0, False, False, ["negated"]),
        (0.0, False, False, []),
        (3.0, True, False, ["covered"]),
        (3.0, False, True, ["negated"]),
        (3.0, True, True, []),
    ],
)
async def test_self_intersecting_boundary_and_not_currently_covered(
    hass: HomeAssistant,
    feed: Feed,
    person: bool,
    offset: float,
    covered_first: bool,
    reload: bool,
    expected: list[str],
) -> None:
    """Only a distant broken ring that never covered the location allows NOT (#253)."""
    if covered_first:
        feed.warnings = [_warning(BORDER)]
    entry = await (_add_person(hass) if person else _add_zone(hass, BORDER))
    lat, lon = BORDER[0], BORDER[1] + offset
    broken = _warning(BORDER, updated="01:05:00")
    broken["geometry"] = {
        "type": "Polygon",
        "coordinates": [
            [
                [lon - 0.05, lat - 0.05],
                [lon + 0.05, lat + 0.05],
                [lon + 0.05, lat - 0.05],
                [lon - 0.05, lat + 0.05],
                [lon - 0.05, lat - 0.05],
            ]
        ],
    }
    feed.warnings = [broken]
    if reload:
        assert await hass.config_entries.async_reload(entry.entry_id)
    else:
        await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()
    covered, negated = await _passes(hass)
    names = {"covered": covered, "negated": negated}
    assert [name for name, ran in names.items() if ran] == expected
