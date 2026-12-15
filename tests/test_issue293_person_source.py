"""A person that changes while a check runs or publishes (issue #293).

Real loaded config entries, the real event bus, state machine and Store.
The person and the feed are synthetic; no request leaves the test.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.models import CoordinatorData

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

    from homeassistant.core import Event, HomeAssistant, State

PERSON = "person.synthetic"
SYDNEY = (-33.8688, 151.2093)
ALBURY = (-36.0737, 146.9135)  # Radius reaches both NSW and Victoria.
# The north edge of the polygon is -33.82; these are 44 m apart.
EDGE_IN = (-33.82020, 151.2093)
EDGE_OUT = (-33.81980, 151.2093)
# The same 44 m at the north edge of the Albury box, where two feeds are read.
ALBURY_EDGE_IN = (-36.06390, 146.9135)
ALBURY_EDGE_OUT = (-36.06350, 146.9135)
POLYGON = [
    [
        [151.16, -33.92],
        [151.26, -33.92],
        [151.26, -33.82],
        [151.16, -33.82],
        [151.16, -33.92],
    ]
]
EVENTS = ("new_incident", "new_bushfire", "entered_polygon", "exited_polygon", "inside_polygon")
CLEAR_STATES = ("0", "off", "none")


def _warning(incident_id: str = "SYN-1") -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "id": incident_id,
        "headline": "Synthetic Bushfire",
        "to": f"/emergency/warning/{incident_id}",
        "alertLevelInfoPrepared": {"text": "Emergency", "level": "extreme", "style": "extreme"},
        "emergencyTimestampPrepared": {
            "date": now,
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": now,
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bush Fire", "size": None, "status": "Going", "source": "Synthetic"},
        "geometry": {"type": "Polygon", "coordinates": POLYGON},
    }


class _Feed:
    """Synthetic state feeds."""

    def __init__(self) -> None:
        self.warnings: list[dict[str, Any]] = []
        self.failing: set[str] = set()
        self.during: Callable[[], None] | None = None

    async def fetch(self, state: str) -> dict[str, Any]:
        if self.during is not None:
            change, self.during = self.during, None
            await asyncio.sleep(0)
            change()
        if state in self.failing:
            raise ABCEmergencyConnectionError("synthetic outage")
        emergencies = list(self.warnings) if state == "nsw" else []
        return {
            "emergencies": emergencies,
            "features": [],
            "mapBound": None,
            "stateName": state,
            "incidentsNumber": len(emergencies),
            "stateCount": len(emergencies),
        }


class _Loaded:
    """A loaded person entry with its synthetic person and feed."""

    def __init__(self, hass: HomeAssistant, feed: _Feed, entry: MockConfigEntry) -> None:
        self.hass = hass
        self.feed = feed
        self.entry = entry
        self.events: list[str] = []
        self.states: list[tuple[str, str]] = []
        for name in EVENTS:
            self.listen(f"abc_emergency_{name}", self._record(name))

    def _record(self, name: str) -> Callable[[Event], None]:
        @callback
        def record(event: Event) -> None:
            if event.data["config_entry_id"] == self.entry.entry_id:
                self.events.append(name)

        return record

    def listen(self, event: str, listener: Callable[[Event], None]) -> Callable[[], None]:
        return self.hass.bus.async_listen(event, listener)

    @property
    def coordinator(self) -> Any:
        return self.hass.data[DOMAIN][self.entry.entry_id]

    async def settle(self) -> None:
        """Wait for the checks that a location change started."""
        await self.hass.async_block_till_done(wait_background_tasks=True)

    def place(self, point: tuple[float, float] | None, state: str = "not_home") -> None:
        attributes = {} if point is None else {"latitude": point[0], "longitude": point[1]}
        self.hass.states.async_set(PERSON, state, attributes)

    def on_first_write(self, action: Any) -> None:
        """Run an action between the first entity write and the events."""
        watched = self.entity_id("incidents_total")

        @callback
        def act(event: Event) -> None:
            if event.data["entity_id"] == watched:
                unsubscribe()
                action()

        unsubscribe = self.listen("state_changed", act)

    def lose(self) -> None:
        """Lose the fix but keep the old coordinates, as a stale tracker does."""
        self.place(SYDNEY, STATE_UNAVAILABLE)

    async def refresh(self) -> None:
        await self.coordinator.async_refresh()
        await self.settle()

    async def move(self, point: tuple[float, float] | None, state: str = "not_home") -> None:
        self.place(point, state)
        await self.refresh()

    async def later(self, seconds: int = 120) -> None:
        """Let a requested check run."""
        async_fire_time_changed(self.hass, dt_util.utcnow() + timedelta(seconds=seconds))
        await self.settle()

    def entity_id(self, key: str, platform: str = "sensor") -> str:
        entity_id = er.async_get(self.hass).async_get_entity_id(
            platform, DOMAIN, f"{self.entry.entry_id}_{key}"
        )
        assert entity_id is not None
        return entity_id

    def state(self, key: str, platform: str = "sensor") -> State:
        state = self.hass.states.get(self.entity_id(key, platform))
        assert state is not None
        return state

    def value(self, key: str, platform: str = "sensor") -> str:
        return self.state(key, platform).state

    def binary(self, key: str = "emergency_warning") -> str:
        return self.value(key, "binary_sensor")

    def record_states(self) -> None:
        """Record every state this entry publishes from now on."""
        watched = {
            item.entity_id
            for item in er.async_entries_for_config_entry(
                er.async_get(self.hass), self.entry.entry_id
            )
        }

        @callback
        def record(event: Event) -> None:
            if event.data["entity_id"] in watched and (new := event.data["new_state"]):
                self.states.append((new.entity_id, new.state))

        self.listen("state_changed", record)

    def clears(self) -> list[tuple[str, str]]:
        return [item for item in self.states if item[1] in CLEAR_STATES]


@pytest.fixture
async def load(hass: HomeAssistant) -> AsyncIterator[Callable[..., Any]]:
    """Return a loader for a synthetic person entry; unload it afterwards."""
    feed = _Feed()
    loaded: list[MockConfigEntry] = []

    async def _load(
        point: tuple[float, float] | None = SYDNEY, warnings: list[Any] | None = None
    ) -> _Loaded:
        attributes = {} if point is None else {"latitude": point[0], "longitude": point[1]}
        hass.states.async_set(PERSON, "not_home", attributes)
        feed.warnings = warnings or []
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="Synthetic person",
            version=3,
            unique_id=f"synthetic{len(loaded)}",
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                CONF_PERSON_ENTITY_ID: PERSON,
                CONF_PERSON_NAME: "Synthetic",
            },
        )
        entry.add_to_hass(hass)
        loaded.append(entry)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return _Loaded(hass, feed, entry)

    with patch(
        "custom_components.abcemergency.ABCEmergencyClient.async_get_emergencies_by_state",
        side_effect=feed.fetch,
    ):
        yield _load
        for entry in loaded:
            await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def _known(load: Callable[..., Any], point: tuple[float, float] = SYDNEY) -> _Loaded:
    """Load, then receive one warning that covers the point."""
    person: _Loaded = await load(point)
    person.feed.warnings = [_warning()]
    await person.refresh()
    assert person.value("warning_state") == "inside"
    person.events.clear()
    person.record_states()
    return person


@pytest.mark.parametrize("first", ["incidents_total", "bushfires", "nearest_incident"])
async def test_listener_that_revokes_the_fix_stops_later_clears(load: Any, first: str) -> None:
    """Core writes entities one by one; a later one must not clear the warning."""
    person = await _known(load)
    watched = person.entity_id(first)

    @callback
    def revoke(event: Event) -> None:
        if event.data["entity_id"] == watched:
            person.states.clear()
            unsubscribe()
            person.lose()

    unsubscribe = person.listen("state_changed", revoke)
    person.feed.warnings = []
    await person.refresh()

    assert person.clears() == []
    assert person.binary() == STATE_UNAVAILABLE
    assert person.binary("inside_polygon") == STATE_UNAVAILABLE
    assert person.value("incidents_total") == STATE_UNAVAILABLE
    assert person.value("warning_state") == STATE_UNKNOWN


@pytest.mark.parametrize("state", [STATE_UNAVAILABLE, STATE_UNKNOWN])
async def test_fix_lost_during_fetch_publishes_no_clear_and_no_exit(load: Any, state: str) -> None:
    """A result for a position that is gone clears nothing."""
    person = await _known(load)
    person.feed.warnings = []
    person.feed.during = lambda: person.place(SYDNEY, state)

    await person.refresh()

    assert person.clears() == []
    assert person.events == []
    assert person.binary() == STATE_UNAVAILABLE

    await person.move(SYDNEY)

    assert person.events == ["exited_polygon"]
    assert person.binary() == "off"


async def test_fix_lost_between_checks_withdraws_values_at_once(load: Any) -> None:
    """An old off or zero must not stay published after the fix is gone."""
    person: _Loaded = await load(SYDNEY)
    assert person.binary() == "off"

    person.lose()
    await person.settle()

    assert person.binary() == STATE_UNAVAILABLE
    assert person.value("incidents_total") == STATE_UNAVAILABLE


async def test_fix_lost_during_history_save_publishes_no_clear(load: Any) -> None:
    """The save is the last pause before publication."""
    person = await _known(load)
    coordinator = person.coordinator
    save = coordinator._store.async_save

    async def lose_then_save(data: Any) -> None:
        person.states.clear()
        person.lose()
        await save(data)

    person.feed.warnings = [_warning("SYN-2")]
    with patch.object(coordinator._store, "async_save", lose_then_save):
        await person.refresh()

    assert person.clears() == []
    assert person.binary() == STATE_UNAVAILABLE


@pytest.mark.parametrize(
    ("start", "end", "wrong_event", "expected"),
    [
        (EDGE_IN, EDGE_OUT, "entered_polygon", "nearby"),
        (EDGE_OUT, EDGE_IN, "exited_polygon", "inside"),
    ],
)
async def test_short_move_across_an_edge_during_fetch_uses_the_new_side(
    load: Any,
    start: tuple[float, float],
    end: tuple[float, float],
    wrong_event: str,
    expected: str,
) -> None:
    """A 44 m move changes containment."""
    person: _Loaded = await load(start)
    person.feed.warnings = [_warning()]
    if start == EDGE_OUT:
        await person.move(EDGE_IN)
        person.place(EDGE_OUT)
        person.events.clear()
    person.feed.during = lambda: person.place(end)

    await person.refresh()

    assert wrong_event not in person.events
    assert person.value("warning_state") == expected


async def test_short_move_out_with_a_partial_feed_keeps_no_old_containment(load: Any) -> None:
    """Retained data is judged at the current position, not a nearby one."""
    person: _Loaded = await load(ALBURY_EDGE_IN)
    person.feed.warnings = [_albury_warning()]
    await person.refresh()
    assert person.binary("inside_polygon") == "on"
    person.events.clear()
    person.record_states()
    person.feed.failing = {"nsw"}

    await person.move(ALBURY_EDGE_OUT)

    assert person.events == []
    assert person.binary("inside_polygon") != "on"
    # The warning is still known and near.
    assert person.binary() == "on"
    assert person.value("emergency_warnings") == "1"
    assert person.value("warning_state") != "none"


async def test_partial_feed_retained_warning_raises_no_new_event(load: Any) -> None:
    """Only a warning the check actually read is announced."""
    person: _Loaded = await load(ALBURY)
    person.feed.warnings = [_albury_warning()]

    @callback
    def revoke(event: Event) -> None:
        unsubscribe()
        person.place(ALBURY, STATE_UNAVAILABLE)

    unsubscribe = person.listen("abc_emergency_new_incident", revoke)
    await person.refresh()
    person.events.clear()
    person.feed.failing = {"nsw"}

    await person.move(ALBURY)

    assert person.events == []
    assert person.binary("inside_polygon") == "on"

    person.feed.failing = set()
    await person.refresh()

    # The first event was sent; the rest follow once, from a check that read them.
    assert person.events == ["new_bushfire", "entered_polygon", "inside_polygon"]


@pytest.mark.parametrize(
    ("trigger", "before"),
    [
        ("abc_emergency_new_incident", ["new_incident"]),
        ("abc_emergency_new_bushfire", ["new_incident", "new_bushfire"]),
    ],
)
async def test_listener_that_revokes_the_fix_holds_later_events(
    load: Any, trigger: str, before: list[str]
) -> None:
    """Each event is checked; a held one is sent by the next good check."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]

    @callback
    def revoke(event: Event) -> None:
        unsubscribe()
        person.lose()

    unsubscribe = person.listen(trigger, revoke)
    await person.refresh()

    assert person.events == before

    person.events.clear()
    await person.move(SYDNEY)

    assert "entered_polygon" in person.events
    assert person.events.count("new_bushfire") == (0 if "new_bushfire" in before else 1)


async def test_held_entry_survives_a_restart(load: Any) -> None:
    """A reload does not turn an unsent entry into a silent one."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]

    @callback
    def revoke(event: Event) -> None:
        unsubscribe()
        person.lose()

    unsubscribe = person.listen("abc_emergency_new_bushfire", revoke)
    await person.refresh()
    assert "entered_polygon" not in person.events
    person.events.clear()

    person.place(SYDNEY)
    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    assert person.events == ["entered_polygon"]

    person.events.clear()
    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    assert person.events == []


@pytest.mark.parametrize("action", ["reload", "unload"])
async def test_no_event_while_the_entry_unloads(load: Any, action: str) -> None:
    """A check that finishes during platform teardown sends nothing."""
    person: _Loaded = await load(SYDNEY)
    fetching, release, unloading, finish = (asyncio.Event() for _ in range(4))
    unload = person.hass.config_entries.async_unload_platforms

    async def slow_fetch(state: str) -> dict[str, Any]:
        fetching.set()
        await release.wait()
        return await person.feed.fetch(state)

    async def slow_unload(entry: Any, platforms: Any) -> bool:
        unloading.set()
        await finish.wait()
        return await unload(entry, platforms)

    person.feed.warnings = [_warning()]
    coordinator = person.coordinator
    with (
        patch.object(coordinator._client, "async_get_emergencies_by_state", slow_fetch),
        patch.object(person.hass.config_entries, "async_unload_platforms", slow_unload),
    ):
        check = asyncio.create_task(coordinator.async_refresh())
        async with asyncio.timeout(5):
            await fetching.wait()
        call = (
            person.hass.config_entries.async_reload
            if action == "reload"
            else person.hass.config_entries.async_unload
        )
        teardown = asyncio.create_task(call(person.entry.entry_id))
        async with asyncio.timeout(5):
            await unloading.wait()
        release.set()
        await check
        assert person.events == []
        finish.set()
        assert await teardown
    await person.settle()


async def test_failed_unload_leaves_the_entry_working(load: Any) -> None:
    """A refused unload does not silence later warnings."""
    person: _Loaded = await load(SYDNEY)

    async def refuse(entry: Any, platforms: Any) -> bool:
        return False

    with patch.object(person.hass.config_entries, "async_unload_platforms", refuse):
        from custom_components.abcemergency import async_unload_entry

        assert not await async_unload_entry(person.hass, person.entry)
    person.feed.warnings = [_warning()]
    await person.refresh()

    assert "entered_polygon" in person.events


async def test_move_between_checks_is_checked_at_once(load: Any) -> None:
    """A move across an edge is checked without a poll wait."""
    person: _Loaded = await load(EDGE_OUT)
    person.feed.warnings = [_warning()]
    await person.refresh()
    person.events.clear()

    person.place(EDGE_IN)
    await person.settle()

    assert person.binary("inside_polygon") == "on"
    assert person.events == ["entered_polygon", "inside_polygon"]


async def test_next_move_holds_clears_until_the_rate_limit_ends(load: Any) -> None:
    """Extra checks stay within the poll interval; nothing reads clear meanwhile."""
    person: _Loaded = await load(EDGE_OUT)
    person.feed.warnings = [_warning()]
    await person.refresh()
    person.place(EDGE_IN)
    await person.settle()
    person.events.clear()
    person.record_states()

    person.place(EDGE_OUT)
    await person.settle()

    assert person.binary("inside_polygon") == STATE_UNAVAILABLE
    assert person.binary() == "on"  # A known warning stays.
    assert person.value("floods") == STATE_UNKNOWN
    assert person.value("warning_state") == STATE_UNKNOWN
    assert person.state("warning_state").attributes["inside_count"] is None
    assert person.clears() == []
    assert person.events == []

    await person.later(301)

    assert person.events == ["exited_polygon"]
    assert person.value("warning_state") == "nearby"


async def test_small_move_on_the_same_side_changes_nothing(load: Any) -> None:
    """GPS jitter neither withdraws a value nor asks for a check."""
    person = await _known(load)

    person.place((SYDNEY[0] + 0.00001, SYDNEY[1]))
    await person.settle()
    await person.later()

    assert person.states == []
    assert person.events == []


async def test_fix_recovery_is_checked_without_a_poll_wait(load: Any) -> None:
    """A returned fix is checked soon."""
    person: _Loaded = await load(None)
    person.feed.warnings = [_warning()]

    person.place(SYDNEY)
    await person.settle()
    await person.later()

    assert person.value("warning_state") == "inside"


async def test_unsent_notice_number_is_not_used_up(load: Any) -> None:
    """A number the sensor never published is still new after recovery."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]
    total = person.entity_id("incidents_total")

    @callback
    def revoke(event: Event) -> None:
        if event.data["entity_id"] == total:
            unsubscribe()
            person.lose()

    unsubscribe = person.listen("state_changed", revoke)
    await person.refresh()
    await person.move(SYDNEY)

    record = person.state("nearest_incident").attributes["notification_incident"]
    assert record["notice_id"] is not None


async def test_state_entry_is_not_touched_by_a_lost_person(load: Any) -> None:
    """Only the entry that follows the person changes."""
    person = await _known(load)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Synthetic state",
        version=3,
        unique_id="state",
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, "state": "nsw"},
    )
    entry.add_to_hass(person.hass)
    assert await person.hass.config_entries.async_setup(entry.entry_id)
    await person.settle()
    total = er.async_get(person.hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_incidents_total"
    )

    person.lose()
    await person.settle()

    assert person.hass.states.get(total).state == "1"
    assert await person.hass.config_entries.async_unload(entry.entry_id)


def _albury_warning() -> dict[str, Any]:
    lat, lon = ALBURY
    warning = _warning()
    warning["geometry"] = {
        "type": "Polygon",
        "coordinates": [
            [
                [lon - 0.01, lat - 0.01],
                [lon + 0.01, lat - 0.01],
                [lon + 0.01, lat + 0.01],
                [lon - 0.01, lat + 0.01],
                [lon - 0.01, lat - 0.01],
            ]
        ],
    }
    return warning


async def test_move_abroad_during_fetch_publishes_no_clear(load: Any) -> None:
    """Feeds read for one country say nothing about another."""
    person = await _known(load)
    person.feed.during = lambda: person.place((-36.8485, 174.7633))

    await person.refresh()

    assert person.clears() == []
    assert "exited_polygon" not in person.events


async def test_number_given_to_a_lost_position_is_given_again(load: Any) -> None:
    """A check that ran while the fix was lost keeps the first number usable."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]
    coordinator = person.coordinator
    process = coordinator._async_process_location_emergencies

    async def lose_after(*args: Any, **kwargs: Any) -> Any:
        result = await process(*args, **kwargs)
        person.lose()
        return result

    with patch.object(coordinator, "_async_process_location_emergencies", lose_after):
        await person.refresh()
    await person.refresh()

    await person.move(SYDNEY)

    record = person.state("nearest_incident").attributes["notification_incident"]
    assert record["notice_id"] is not None


async def test_move_back_during_save_is_checked_again(load: Any) -> None:
    """A result computed for a position that is left again is not kept."""
    person: _Loaded = await load(EDGE_OUT)
    person.feed.warnings = [_warning()]
    await person.refresh()
    person.place(EDGE_IN)
    person.feed.warnings = [_warning(), _warning("SYN-2")]
    person.on_first_write(lambda: person.place(EDGE_OUT))
    await person.refresh()
    assert person.binary("inside_polygon") != "on"

    await person.later()

    assert person.value("warning_state") == "nearby"
    assert "entered_polygon" not in person.events


@pytest.mark.parametrize("severity", ["moderate", "extreme"])
async def test_condition_is_unknown_after_an_unchecked_move_out(load: Any, severity: str) -> None:
    """Currently covered never answers no for a position that was not checked."""
    person = await _known(load, EDGE_IN)
    condition = pytest.importorskip("custom_components.abcemergency.condition")
    if not condition.HAS_CLASS_CONDITION_API:
        pytest.skip("This Core has no class condition API")
    from homeassistant.exceptions import ConditionError
    from homeassistant.helpers.condition import ConditionConfig

    check = await condition.CurrentlyCoveredCondition(
        person.hass,
        ConditionConfig(options={"config_entry_id": person.entry.entry_id}),
    ).async_get_checker()
    assert check() is True

    person.place(EDGE_OUT)

    with pytest.raises(ConditionError):
        check()


async def test_unrelated_radius_change_does_not_hold_a_covering_warning(load: Any) -> None:
    """Each event is judged for its own warning."""
    person: _Loaded = await load(SYDNEY)
    far = _warning("SYN-FAR")
    # About 49.99 km south: inside the 50 km radius until a short move north.
    far["geometry"] = {"type": "Point", "coordinates": [151.2093, -34.31844]}
    person.feed.warnings = [_warning(), far]
    seen: list[str] = []

    @callback
    def step_north(event: Event) -> None:
        unsubscribe()
        person.place((SYDNEY[0] + 0.0005, SYDNEY[1]))

    @callback
    def entered(event: Event) -> None:
        seen.append(event.data["incident_id"])

    unsubscribe = person.listen("abc_emergency_new_incident", step_north)
    person.listen("abc_emergency_entered_polygon", entered)

    await person.refresh()

    assert seen == ["SYN-1"]
    await person.later(301)


async def test_move_into_a_retained_warning_during_a_partial_feed(load: Any) -> None:
    """A retained warning that now covers the person reads as inside."""
    person: _Loaded = await load(ALBURY_EDGE_OUT)
    person.feed.warnings = [_albury_warning()]
    await person.refresh()
    assert person.binary("inside_polygon") == "off"
    person.events.clear()
    person.feed.failing = {"nsw"}

    await person.move(ALBURY_EDGE_IN)

    assert person.binary("inside_polygon") == "on"
    # It was not read by this check, so it is not announced.
    assert person.events == []


async def test_held_entry_and_severity_wait_for_the_position(load: Any) -> None:
    """A level change is held, then sent once."""
    person = await _known(load)
    person.coordinator.async_stop_checks()
    seen: list[str] = []
    person.listen(
        "abc_emergency_containment_severity_changed",
        callback(lambda event: seen.append(event.data["new_alert_level"])),
    )
    lower = _warning()
    lower["alertLevelInfoPrepared"] = {"text": "Advice", "level": "moderate", "style": "m"}
    person.feed.warnings = [lower]
    person.feed.warnings = [lower, _warning("SYN-2")]
    person.on_first_write(person.lose)
    await person.refresh()
    assert seen == []

    await person.move(SYDNEY)

    assert seen == ["moderate"]


async def test_a_move_during_an_extra_check_is_not_dropped(load: Any) -> None:
    """A request that arrives while a check runs waits for its turn."""
    person: _Loaded = await load(EDGE_OUT)
    person.feed.warnings = [_warning()]
    await person.refresh()
    person.events.clear()
    person.feed.during = lambda: person.place(EDGE_OUT)

    person.place(EDGE_IN)
    await person.settle()
    person.place(EDGE_IN)
    await person.settle()
    await person.later(301)

    assert person.value("warning_state") == "inside"
    assert person.events.count("entered_polygon") == 1


async def test_a_waiting_check_is_cancelled_on_unload(load: Any) -> None:
    """An unloaded entry asks for no more feeds."""
    person: _Loaded = await load(EDGE_OUT)
    person.feed.warnings = [_warning()]
    await person.refresh()
    person.place(EDGE_IN)
    await person.settle()
    person.place(EDGE_OUT)
    await person.settle()
    assert await person.hass.config_entries.async_unload(person.entry.entry_id)
    person.feed.during = lambda: pytest.fail("a feed was read after unload")

    await person.later(301)


async def test_a_published_notice_number_does_not_return_after_a_gap(load: Any) -> None:
    """The same number twice would repeat a notification."""
    person = await _known(load)
    person.coordinator.async_stop_checks()
    person.coordinator.async_watch_person()

    def number() -> Any:
        record = person.state("nearest_incident").attributes.get("notification_incident")
        return None if record is None else record["notice_id"]

    assert number() == 1

    person.lose()
    await person.settle()
    person.place(SYDNEY)
    await person.settle()

    assert number() is None
    await person.later(301)
    assert number() is None


async def test_replaced_person_reads_as_lost_until_the_reload(load: Any) -> None:
    """A retired coordinator must not judge for the new person."""
    person = await _known(load)

    with (
        patch.object(person.hass.config_entries, "async_schedule_reload"),
        patch.object(person.hass.config_entries, "async_reload"),
    ):
        person.hass.config_entries.async_update_entry(
            person.entry, data={**person.entry.data, CONF_PERSON_ENTITY_ID: "person.other"}
        )
        person.coordinator.async_update_listeners()
        await person.settle()

        assert person.binary() == STATE_UNAVAILABLE
        assert person.clears() == []


async def test_location_change_before_the_first_data_asks_for_nothing(load: Any) -> None:
    """Without a snapshot there is nothing to correct."""
    person: _Loaded = await load(SYDNEY)
    coordinator = person.coordinator
    coordinator.data = None

    person.place(ALBURY)
    await person.settle()

    assert coordinator._check_timer is None


async def test_entry_held_before_a_restart_waits_for_the_position(load: Any) -> None:
    """A restart does not send a held entry for a position that is gone."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]

    @callback
    def revoke(event: Event) -> None:
        unsubscribe()
        person.lose()

    unsubscribe = person.listen("abc_emergency_new_bushfire", revoke)
    await person.refresh()
    person.events.clear()
    person.place(EDGE_OUT)

    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    assert "entered_polygon" not in person.events


@pytest.mark.parametrize(
    ("new_position", "expected"),
    [((-33.80, 151.2093), ["exited_polygon"]), (EDGE_IN, [])],
)
async def test_exit_is_judged_where_the_person_is_at_that_moment(
    load: Any, new_position: tuple[float, float], expected: list[str]
) -> None:
    """A move during the save keeps a true exit and holds a false one."""
    person = await _known(load, EDGE_IN)
    person.coordinator.async_stop_checks()
    person.feed.warnings = [_warning("SYN-1"), _warning("SYN-2")]
    await person.move(EDGE_OUT)
    person.events.clear()
    person.place(EDGE_IN)
    await person.refresh()
    person.events.clear()
    person.place(EDGE_OUT)
    person.feed.warnings = [_warning("SYN-1"), _warning("SYN-2"), _warning("SYN-3")]
    person.on_first_write(lambda: person.place(new_position))
    await person.refresh()

    assert [name for name in person.events if name == "exited_polygon"] == expected * 2


async def test_cancelled_check_sends_the_entry_once_later(load: Any) -> None:
    """A cancel during the history save loses no entry and repeats none."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]
    save = person.coordinator._store.async_save
    saving, release = asyncio.Event(), asyncio.Event()

    async def slow(data: Any) -> None:
        saving.set()
        await release.wait()
        await save(data)

    with patch.object(person.coordinator._store, "async_save", slow):
        check = asyncio.create_task(person.coordinator.async_refresh())
        async with asyncio.timeout(5):
            await saving.wait()
        check.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await check

    await person.refresh()
    await person.refresh()

    assert person.events.count("entered_polygon") == 1


async def test_duplicate_records_keep_the_covering_area(load: Any) -> None:
    """A second record with the same ID does not hide the first area."""
    person: _Loaded = await load(SYDNEY)
    elsewhere = _warning()
    elsewhere["geometry"] = _albury_warning()["geometry"]
    person.feed.warnings = [_warning(), elsewhere]
    await person.refresh()
    assert person.binary("inside_polygon") == "on"
    person.coordinator.async_stop_checks()

    person.place((SYDNEY[0] + 0.0005, SYDNEY[1]))
    await person.settle()

    assert person.binary("inside_polygon") == "on"
    assert person.value("warning_state") == "inside"


async def test_zone_entry_events_do_not_depend_on_the_person(load: Any) -> None:
    """A lost person holds nothing for a fixed location."""
    person: _Loaded = await load(SYDNEY)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Synthetic zone",
        version=3,
        unique_id="zone",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            "zone_name": "Synthetic",
            "latitude": SYDNEY[0],
            "longitude": SYDNEY[1],
        },
    )
    entry.add_to_hass(person.hass)
    assert await person.hass.config_entries.async_setup(entry.entry_id)
    await person.settle()
    seen: list[str] = []
    person.listen(
        "abc_emergency_entered_polygon",
        callback(lambda event: seen.append(event.data["config_entry_id"])),
    )
    person.lose()
    person.feed.warnings = [_warning()]

    await person.hass.data[DOMAIN][entry.entry_id].async_refresh()
    await person.settle()

    assert seen == [entry.entry_id]
    assert await person.hass.config_entries.async_unload(entry.entry_id)


async def test_owed_entry_held_again_after_a_restart_is_still_sent(load: Any) -> None:
    """A second hold on the first check after a restart does not drop the entry."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]

    @callback
    def revoke(event: Event) -> None:
        unsubscribe()
        person.lose()

    unsubscribe = person.listen("abc_emergency_new_bushfire", revoke)
    await person.refresh()
    assert "entered_polygon" not in person.events
    person.events.clear()
    person.place(SYDNEY)
    original = ABCEmergencyCoordinator._handle_new_incident_detection

    async def lose_then_detect(coordinator: ABCEmergencyCoordinator, data: CoordinatorData) -> None:
        if coordinator._first_containment_check:
            person.lose()
        await original(coordinator, data)

    with (
        patch.object(ABCEmergencyCoordinator, "_handle_new_incident_detection", lose_then_detect),
        patch.object(ABCEmergencyCoordinator, "_async_request_check"),
    ):
        assert await person.hass.config_entries.async_reload(person.entry.entry_id)
        await person.settle()
    assert "entered_polygon" not in person.events

    await person.move(SYDNEY)

    assert person.events.count("entered_polygon") == 1


@pytest.mark.parametrize("action", ["reload", "disable"])
async def test_entry_lost_to_an_unload_during_the_save_is_sent_after_it(
    load: Any, action: str
) -> None:
    """The intent is stored before the event, so a teardown cannot drop it."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]
    coordinator = person.coordinator
    save = coordinator._store.async_save
    saving, release = asyncio.Event(), asyncio.Event()

    async def slow(data: Any) -> None:
        saving.set()
        await release.wait()
        await save(data)

    with patch.object(coordinator._store, "async_save", slow):
        check = asyncio.create_task(coordinator.async_refresh())
        async with asyncio.timeout(5):
            await saving.wait()
        entry_id = person.entry.entry_id
        teardown = asyncio.create_task(
            person.hass.config_entries.async_reload(entry_id)
            if action == "reload"
            else person.hass.config_entries.async_set_disabled_by(
                entry_id, ConfigEntryDisabler.USER
            )
        )
        for _ in range(20):
            await asyncio.sleep(0)
        release.set()
        await check
        assert await teardown
    if action == "disable":
        assert "entered_polygon" not in person.events
        assert await person.hass.config_entries.async_set_disabled_by(entry_id, None)
    await person.settle()

    assert person.events.count("new_bushfire") == 1
    assert person.events.count("entered_polygon") == 1


async def test_one_recovery_publishes_one_notice_number(load: Any) -> None:
    """A withdrawn number must not show before its replacement does."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]
    total = person.entity_id("incidents_total")
    nearest = person.entity_id("nearest_incident")
    numbers: list[int] = []
    lost: list[bool] = []

    @callback
    def watch(event: Event) -> None:
        new = event.data["new_state"]
        if event.data["entity_id"] == total and new.state == "1" and not lost:
            lost.append(True)
            person.lose()
        record = new.attributes.get("notification_incident")
        if event.data["entity_id"] == nearest and record and record["notice_id"] is not None:
            numbers.append(record["notice_id"])

    person.listen("state_changed", watch)
    await person.refresh()
    assert numbers == []

    await person.move(SYDNEY)

    assert len(set(numbers)) == 1


async def test_no_history_write_between_an_event_and_its_entities(load: Any) -> None:
    """An automation that runs on an event must not read old states for a disk write."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]
    coordinator = person.coordinator
    save = coordinator._store.async_save
    seen: list[tuple[str, str]] = []

    async def note(data: Any) -> None:
        if "entered_polygon" in person.events:
            seen.append((person.value("warning_state"), person.binary("inside_polygon")))
        await save(data)

    with patch.object(coordinator._store, "async_save", note):
        await person.refresh()

    assert seen == [("inside", "on")]
    assert "pending_entries" not in await coordinator._store.async_load()


async def test_person_replaced_during_an_event_stops_the_old_events(load: Any) -> None:
    """Events for the replaced person end at once."""
    person: _Loaded = await load(SYDNEY)
    person.feed.warnings = [_warning()]
    person.hass.states.async_set(
        "person.other", "not_home", {"latitude": -36.8485, "longitude": 174.7633}
    )

    @callback
    def replace_person(event: Event) -> None:
        unsubscribe()
        person.hass.config_entries.async_update_entry(
            person.entry, data={**person.entry.data, CONF_PERSON_ENTITY_ID: "person.other"}
        )

    unsubscribe = person.listen("abc_emergency_new_incident", replace_person)
    await person.refresh()

    assert person.events == ["new_incident"]
