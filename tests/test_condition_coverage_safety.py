"""Unknown coverage must never read as "not covered" (#154).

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
from homeassistant.exceptions import ConditionError
from homeassistant.helpers import condition
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import condition as condition_module
from custom_components.abcemergency import trigger as trigger_module
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

if not (trigger_module.HAS_CLASS_TRIGGER_API and condition_module.HAS_CLASS_CONDITION_API):
    pytest.skip(
        "class-based trigger/condition API unavailable on this Core", allow_module_level=True
    )

SYDNEY = (-33.8688, 151.2093)
BORDER = (-36.0737, 146.9135)  # Albury: the radius needs the NSW and VIC feeds.
OVERSEAS = (51.5072, -0.1276)
PERSON = "person.test_user"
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


async def _passes(hass: HomeAssistant, hazard: str | None = None) -> tuple[bool, bool]:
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
                    "triggers": [{"trigger": "event", "event_type": RUN}],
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
        assert state is not None and state.state == "on"
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()
    return "covered" in ran, "negated" in ran


async def _passes_while_busy(hass: HomeAssistant) -> tuple[bool, bool]:
    """Like ``_passes``, but without waiting for the blocked refresh task."""
    ran: list[str] = []

    @callback
    def _record(event: Event) -> None:
        ran.append(event.data["name"])

    covered = {
        "condition": "abcemergency.currently_covered",
        "options": {"config_entry_id": "watched"},
    }
    hass.bus.async_listen(RAN, _record)
    for name, item in (
        ("covered", covered),
        ("negated", {"condition": "not", "conditions": [covered]}),
    ):
        check = await condition.async_from_config(
            hass, await condition.async_validate_condition_config(hass, item)
        )
        try:
            passed = check.async_check() if hasattr(check, "async_check") else check(hass, {})
        except ConditionError:
            passed = False
        if passed:
            ran.append(name)
    return "covered" in ran, "negated" in ran


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()


async def test_complete_feed_without_warning_is_not_covered(
    hass: HomeAssistant, feed: Feed
) -> None:
    await _add_zone(hass, BORDER)

    assert await _passes(hass) == (False, True)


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


async def test_person_outside_supported_area_is_unknown(hass: HomeAssistant, feed: Feed) -> None:
    hass.states.async_set(PERSON, "away", {"latitude": OVERSEAS[0], "longitude": OVERSEAS[1]})
    await _add_entry(
        hass,
        {
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: PERSON,
            CONF_PERSON_NAME: "Test User",
        },
    )

    assert await _passes(hass) == (False, False)


async def test_person_gps_lost_after_the_snapshot_is_unknown(
    hass: HomeAssistant, feed: Feed
) -> None:
    """The person loses GPS before the next poll: the old "not covered" is stale."""
    hass.states.async_set(PERSON, "home", {"latitude": SYDNEY[0], "longitude": SYDNEY[1]})
    await _add_entry(
        hass,
        {
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: PERSON,
            CONF_PERSON_NAME: "Test User",
        },
    )
    hass.states.async_set(PERSON, "unknown", {})

    assert await _passes(hass) == (False, False)


async def test_removed_person_entity_is_unknown(hass: HomeAssistant, feed: Feed) -> None:
    hass.states.async_set(PERSON, "home", {"latitude": SYDNEY[0], "longitude": SYDNEY[1]})
    await _add_entry(
        hass,
        {
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: PERSON,
            CONF_PERSON_NAME: "Test User",
        },
    )
    hass.states.async_remove(PERSON)

    assert await _passes(hass) == (False, False)


@pytest.mark.parametrize(
    ("warnings", "moved_to", "expected"),
    [
        # Moved since a clear snapshot: nothing is known about the new position.
        ([], BORDER, (False, False)),
        # Moved since a covering snapshot: keep the warning until the next poll.
        ([_warning(SYDNEY)], BORDER, (True, False)),
        # GPS jitter under 100 m is the same location.
        ([], (SYDNEY[0] + 0.0005, SYDNEY[1]), (False, True)),
    ],
)
async def test_person_moved_after_the_snapshot(
    hass: HomeAssistant,
    feed: Feed,
    warnings: list[Card],
    moved_to: tuple[float, float],
    expected: tuple[bool, bool],
) -> None:
    feed.warnings = warnings
    hass.states.async_set(PERSON, "home", {"latitude": SYDNEY[0], "longitude": SYDNEY[1]})
    await _add_entry(
        hass,
        {
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: PERSON,
            CONF_PERSON_NAME: "Test User",
        },
    )
    hass.states.async_set(PERSON, "away", {"latitude": moved_to[0], "longitude": moved_to[1]})

    assert await _passes(hass) == expected


async def test_state_entry_has_no_monitored_location(hass: HomeAssistant, feed: Feed) -> None:
    feed.warnings = [_warning(SYDNEY)]
    await _add_entry(hass, {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"})

    assert await _passes(hass) == (False, False)


async def test_empty_hazard_means_any_hazard(hass: HomeAssistant, feed: Feed) -> None:
    feed.warnings = [_warning(SYDNEY)]
    await _add_zone(hass, SYDNEY)

    assert await _passes(hass, "") == (True, False)


async def test_trigger_with_empty_hazard_runs_for_any_hazard(
    hass: HomeAssistant, feed: Feed
) -> None:
    entry = await _add_zone(hass, SYDNEY)
    ran: list[Event] = []

    @callback
    def _record(event: Event) -> None:
        ran.append(event)

    hass.bus.async_listen(RAN, _record)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": "entered",
                "triggers": [
                    {
                        "trigger": "abcemergency.warning_entered",
                        "options": {"config_entry_id": "watched", "event_type": ""},
                    }
                ],
                "actions": [{"event": RAN}],
            }
        },
    )
    await hass.async_block_till_done()

    feed.warnings = [_warning(SYDNEY)]
    await _poll(hass, entry)

    assert len(ran) == 1


async def _run_on(
    hass: HomeAssistant, trigger: dict[str, object], *, negated: bool = False
) -> list[Event]:
    """Load one automation that gates ``trigger`` on the condition for the same entry."""
    covered: dict[str, object] = {
        "condition": "abcemergency.currently_covered",
        "options": {"config_entry_id": "watched"},
    }
    ran: list[Event] = []

    @callback
    def _record(event: Event) -> None:
        ran.append(event)

    hass.bus.async_listen(RAN, _record)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": "gated",
                "triggers": [trigger],
                "conditions": [
                    {"condition": "not", "conditions": [covered]} if negated else covered
                ],
                "actions": [{"event": RAN}],
            }
        },
    )
    await hass.async_block_till_done()
    return ran


ENTERED = {"trigger": "abcemergency.warning_entered", "options": {"config_entry_id": "watched"}}


@pytest.mark.parametrize(
    "trigger",
    [ENTERED, {"trigger": "event", "event_type": "abc_emergency_new_incident"}],
    ids=["warning_entered", "new_incident"],
)
async def test_condition_reads_the_snapshot_that_fired_the_event(
    hass: HomeAssistant, feed: Feed, trigger: dict[str, object]
) -> None:
    """The alert must not be dropped because the old snapshot had no warning."""
    entry = await _add_zone(hass, SYDNEY)
    ran = await _run_on(hass, trigger)

    feed.warnings = [_warning(SYDNEY)]
    await _poll(hass, entry)

    assert len(ran) == 1


async def test_condition_is_known_in_the_event_that_ends_a_failed_feed(
    hass: HomeAssistant, feed: Feed
) -> None:
    entry = await _add_zone(hass, SYDNEY)
    ran = await _run_on(hass, ENTERED)
    feed.failed = {"nsw"}
    await _poll(hass, entry)

    feed.failed = set()
    feed.warnings = [_warning(SYDNEY)]
    await _poll(hass, entry)

    assert len(ran) == 1


async def test_negated_condition_passes_on_the_exit_event(hass: HomeAssistant, feed: Feed) -> None:
    feed.warnings = [_warning(SYDNEY)]
    entry = await _add_zone(hass, SYDNEY)
    ran = await _run_on(
        hass, {"trigger": "event", "event_type": "abc_emergency_exited_polygon"}, negated=True
    )

    feed.warnings = []
    await _poll(hass, entry)

    assert len(ran) == 1


AWAY = (SYDNEY[0] + 0.5, SYDNEY[1])


async def _add_person(hass: HomeAssistant) -> MockConfigEntry:
    hass.states.async_set(PERSON, "home", {"latitude": SYDNEY[0], "longitude": SYDNEY[1]})
    return await _add_entry(
        hass,
        {
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: PERSON,
            CONF_PERSON_NAME: "Test User",
        },
    )


@pytest.mark.parametrize(
    ("cancel", "expected"),
    [
        # Still refreshing: the published warning covers.
        (False, (True, False)),
        # Cancelled: the feed is marked failed, so neither form may pass.
        (True, (False, False)),
    ],
)
async def test_unrelated_automation_never_reads_an_unpublished_snapshot(
    hass: HomeAssistant, feed: Feed, cancel: bool, expected: tuple[bool, bool]
) -> None:
    """The published warning still covers while the next refresh waits on storage."""
    feed.warnings = [_warning(SYDNEY)]
    entry = await _add_zone(hass, SYDNEY)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    waiting, release = asyncio.Event(), asyncio.Event()

    async def _slow_save() -> None:
        waiting.set()
        await release.wait()

    feed.warnings = []
    with patch.object(coordinator, "_save_seen_incidents", _slow_save):
        refresh = hass.async_create_task(coordinator.async_refresh())
        await waiting.wait()
        if cancel:
            refresh.cancel()
            with pytest.raises(asyncio.CancelledError):
                await refresh
        during = await _passes_while_busy(hass)
        release.set()
        if not cancel:
            await refresh

    assert during == expected


async def test_entry_is_delivered_when_gps_drops_during_the_refresh(
    hass: HomeAssistant, feed: Feed
) -> None:
    """The event is recorded as sent, so the condition must not drop it."""
    entry = await _add_person(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    ran = await _run_on(hass, ENTERED)

    async def _lose_gps() -> None:
        hass.states.async_set(PERSON, "unknown", {})

    feed.warnings = [_warning(SYDNEY)]
    with patch.object(coordinator, "_save_seen_incidents", _lose_gps):
        await _poll(hass, entry)

    assert len(ran) == 1


async def test_condition_after_a_delay_reads_the_published_data(
    hass: HomeAssistant, feed: Feed
) -> None:
    """The event's snapshot stops applying once the refresh is published."""
    entry = await _add_zone(hass, SYDNEY)
    ran: list[Event] = []

    @callback
    def _record(event: Event) -> None:
        ran.append(event)

    hass.bus.async_listen(RAN, _record)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": "later",
                "triggers": [ENTERED],
                "actions": [
                    {"wait_for_trigger": {"trigger": "event", "event_type": RUN}},
                    {
                        "condition": "abcemergency.currently_covered",
                        "options": {"config_entry_id": "watched"},
                    },
                    {"event": RAN},
                ],
            }
        },
    )
    feed.warnings = [_warning(SYDNEY)]
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    for _ in range(5):
        await asyncio.sleep(0)
    feed.warnings = []
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    hass.bus.async_fire(RUN)
    await hass.async_block_till_done()

    assert ran == []


def _count_containment_events(hass: HomeAssistant) -> list[str]:
    seen: list[str] = []

    @callback
    def _record(event: Event) -> None:
        seen.append(event.event_type.removeprefix("abc_emergency_"))

    for kind in ("entered_polygon", "exited_polygon"):
        hass.bus.async_listen(f"abc_emergency_{kind}", _record)
    return seen


@pytest.mark.xfail(
    strict=True,
    reason="#282: source revision order is not trustworthy yet; a guard here hid later warnings",
)
@pytest.mark.parametrize("person", [False, True])
async def test_older_revision_cannot_clear_a_newer_warning(
    hass: HomeAssistant, feed: Feed, person: bool
) -> None:
    feed.warnings = [_warning(SYDNEY, updated="02:00:00")]
    entry = await (_add_person(hass) if person else _add_zone(hass, SYDNEY))
    events = _count_containment_events(hass)

    feed.warnings = [_warning(AWAY, updated="01:00:00")]
    await _poll(hass, entry)
    stale = await _passes(hass)
    feed.warnings = [_warning(SYDNEY, updated="02:00:00")]
    await _poll(hass, entry)

    assert (stale, events) == ((True, False), [])


@pytest.mark.xfail(
    strict=True,
    reason="#282: source revision order is not trustworthy yet; a guard here hid later warnings",
)
async def test_older_revision_cannot_cover_again_after_a_contraction(
    hass: HomeAssistant, feed: Feed
) -> None:
    feed.warnings = [_warning(AWAY, updated="02:00:00")]
    entry = await _add_zone(hass, SYDNEY)
    events = _count_containment_events(hass)

    feed.warnings = [_warning(SYDNEY, updated="01:00:00")]
    await _poll(hass, entry)

    assert (await _passes(hass), events) == ((False, False), [])


async def test_replayed_revision_is_placed_from_the_current_position(
    hass: HomeAssistant, feed: Feed
) -> None:
    feed.warnings = [_warning(SYDNEY, updated="02:00:00")]
    entry = await _add_person(hass)
    hass.states.async_set(PERSON, "away", {"latitude": SYDNEY[0] + 0.3, "longitude": SYDNEY[1]})
    feed.warnings = [_warning(SYDNEY, updated="01:00:00")]
    await _poll(hass, entry)

    incident = hass.data[DOMAIN][entry.entry_id].data.incidents[0]
    assert incident.distance_km == pytest.approx(34.5, abs=1.0)


@pytest.mark.parametrize("unreadable", ["", "not-a-time"])
async def test_card_without_a_time_does_not_block_later_revisions(
    hass: HomeAssistant, feed: Feed, unreadable: str
) -> None:
    card = _warning(SYDNEY)
    card["emergencyTimestampPrepared"] = {"updatedTime": unreadable}
    feed.warnings = [card]
    entry = await _add_zone(hass, SYDNEY)

    feed.warnings = [_warning(AWAY, updated="01:00:00")]
    await _poll(hass, entry)

    assert await _passes(hass) == (False, True)


async def test_warning_gone_from_a_complete_feed_is_forgotten(
    hass: HomeAssistant, feed: Feed
) -> None:
    feed.warnings = [_warning(AWAY, updated="02:00:00")]
    entry = await _add_zone(hass, SYDNEY)
    feed.warnings = []
    await _poll(hass, entry)
    feed.warnings = [_warning(SYDNEY, updated="01:00:00")]
    await _poll(hass, entry)

    assert await _passes(hass) == (True, False)


@pytest.mark.parametrize("position_state", ["unknown", "unavailable"])
async def test_person_state_without_a_position_is_unknown_despite_coordinates(
    hass: HomeAssistant, feed: Feed, position_state: str
) -> None:
    await _add_person(hass)
    hass.states.async_set(PERSON, position_state, {"latitude": SYDNEY[0], "longitude": SYDNEY[1]})

    assert await _passes(hass) == (False, False)


async def test_reported_coverage_survives_a_lost_position(hass: HomeAssistant, feed: Feed) -> None:
    """A known warning is never turned into "unknown" or "not covered"."""
    feed.warnings = [_warning(SYDNEY)]
    await _add_person(hass)
    hass.states.async_set(PERSON, "unknown", {})

    assert await _passes(hass) == (True, False)


@pytest.mark.parametrize(
    ("event", "before", "after"),
    [
        ("abc_emergency_new_incident", [], [_warning(SYDNEY)]),
        ("abc_emergency_entered_polygon", [], [_warning(SYDNEY)]),
        ("abc_emergency_exited_polygon", [_warning(SYDNEY)], []),
    ],
)
async def test_no_event_describes_unpublished_data(
    hass: HomeAssistant, feed: Feed, event: str, before: list[Card], after: list[Card]
) -> None:
    """Every reader of an event, relayed or not, sees the data behind it."""
    feed.warnings = before
    entry = await _add_zone(hass, SYDNEY)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    seen: list[tuple[int, bool]] = []

    @callback
    def _record(_: Event) -> None:
        seen.append((len(coordinator.data.containing_incidents), coordinator.last_update_success))

    hass.bus.async_listen(event, _record)
    feed.warnings = after
    await _poll(hass, entry)

    assert seen == [(len(after), True)]


async def test_cancel_after_a_new_incident_event_keeps_the_entry_alert(
    hass: HomeAssistant, feed: Feed
) -> None:
    entry = await _add_zone(hass, SYDNEY)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    events = _count_containment_events(hass)
    announced: list[Event] = []

    @callback
    def _record(event: Event) -> None:
        announced.append(event)

    hass.bus.async_listen("abc_emergency_new_incident", _record)
    waiting = asyncio.Event()

    async def _stuck_save() -> None:
        waiting.set()
        await asyncio.Event().wait()

    feed.warnings = [_warning(SYDNEY)]
    with patch.object(coordinator, "_save_seen_incidents", _stuck_save):
        refresh = hass.async_create_task(coordinator.async_refresh())
        await waiting.wait()
        refresh.cancel()
        with pytest.raises(asyncio.CancelledError):
            await refresh
    interrupted = await _passes_while_busy(hass)
    await _poll(hass, entry)

    assert (interrupted, events, len(announced)) == ((False, False), ["entered_polygon"], 1)


async def test_person_without_coordinates_is_unknown(hass: HomeAssistant, feed: Feed) -> None:
    await _add_person(hass)
    hass.states.async_set(PERSON, "home", {})

    assert await _passes(hass) == (False, False)
