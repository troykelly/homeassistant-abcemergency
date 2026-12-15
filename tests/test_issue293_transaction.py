"""Order of checking, publishing, events and history for a person (issue #293).

Real loaded config entries, event bus, automations and Store; synthetic data.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.core import Event, callback
from homeassistant.setup import async_setup_component

from .test_issue293_person_source import (
    ALBURY,
    ALBURY_EDGE_IN,
    EDGE_IN,
    EDGE_OUT,
    SYDNEY,
    _albury_warning,
    _known,
    _Loaded,
    _warning,
    load,  # noqa: F401 - the fixture
)

SEVERITY = "abc_emergency_containment_severity_changed"


def _lower() -> dict[str, Any]:
    warning = _warning()
    warning["alertLevelInfoPrepared"] = {"text": "Advice", "level": "moderate", "style": "m"}
    return warning


def _revoke_on_state(person: _Loaded, key: str, value: str) -> None:
    """Lose the fix when one entity publishes a value, once."""
    watched = person.entity_id(key)

    @callback
    def revoke(event: Event) -> None:
        new = event.data["new_state"]
        if event.data["entity_id"] == watched and new.state == value:
            unsubscribe()
            person.lose()

    unsubscribe = person.listen("state_changed", revoke)


@pytest.mark.parametrize("event", ["entered_polygon", "new_incident", "new_bushfire"])
async def test_event_listener_reads_the_new_states(load: Any, event: str) -> None:  # noqa: F811
    """States are published before the event that announces them."""
    person: _Loaded = await load()
    observed: list[tuple[str, str]] = []

    @callback
    def capture(_: Event) -> None:
        observed.append((person.binary(), person.value("warning_state")))

    person.listen(f"abc_emergency_{event}", capture)
    person.feed.warnings = [_warning()]
    await person.refresh()

    assert observed == [("on", "inside")]


async def test_automation_condition_on_an_event_does_not_miss_it(load: Any) -> None:  # noqa: F811
    """A state condition on an event trigger holds when the event arrives."""
    person: _Loaded = await load()
    received: list[Event] = []
    person.listen("synthetic_sent", callback(lambda event: received.append(event)))
    assert await async_setup_component(
        person.hass,
        "automation",
        {
            "automation": [
                {
                    "id": "synthetic",
                    "trigger": [{"platform": "event", "event_type": "abc_emergency_new_incident"}],
                    "condition": [
                        {
                            "condition": "state",
                            "entity_id": person.entity_id("emergency_warning", "binary_sensor"),
                            "state": "on",
                        }
                    ],
                    "action": [{"event": "synthetic_sent"}],
                }
            ]
        },
    )
    await person.settle()
    person.feed.warnings = [_warning()]
    await person.refresh()

    assert len(received) == 1


async def test_held_level_change_survives_a_reload(load: Any) -> None:  # noqa: F811
    """A held change is compared again after a restart."""
    person = await _known(load)
    person.coordinator.async_stop_checks()
    seen: list[str] = []
    person.listen(SEVERITY, callback(lambda e: seen.append(e.data["new_alert_level"])))
    person.feed.warnings = [_lower()]
    _revoke_on_state(person, "incidents_total", "1")
    person.feed.warnings = [_lower(), _warning("SYN-2")]
    _revoke_on_state(person, "incidents_total", "2")
    await person.refresh()
    assert seen == []

    person.place(SYDNEY)
    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    assert seen == ["moderate"]
    await person.refresh()
    assert seen == ["moderate"]


async def test_held_exit_survives_a_reload(load: Any) -> None:  # noqa: F811
    """An exit that could not be sent is sent once after a restart."""
    person = await _known(load)
    person.coordinator.async_stop_checks()
    person.feed.warnings = []
    _revoke_on_state(person, "incidents_total", "0")
    await person.refresh()
    assert "exited_polygon" not in person.events

    person.place(EDGE_OUT)
    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()
    await person.refresh()

    assert person.events.count("exited_polygon") == 1
    assert "entered_polygon" not in person.events


async def test_entry_of_a_discarded_result_survives_a_reload(load: Any) -> None:  # noqa: F811
    """A fix lost just after the evaluation keeps the entry owed."""
    person: _Loaded = await load()
    person.coordinator.async_stop_checks()
    person.feed.warnings = [_warning()]
    process = person.coordinator._async_process_location_emergencies

    async def lose_after(*args: Any, **kwargs: Any) -> Any:
        result = await process(*args, **kwargs)
        person.lose()
        return result

    with patch.object(person.coordinator, "_async_process_location_emergencies", lose_after):
        await person.refresh()
    assert person.events == []

    person.place(SYDNEY)
    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    assert person.events.count("new_incident") == 1
    assert person.events.count("entered_polygon") == 1


async def test_long_move_inside_a_known_warning_keeps_it_with_a_failed_feed(load: Any) -> None:  # noqa: F811
    """A warning that still covers the person is not dropped for distance moved."""
    person: _Loaded = await load(ALBURY_EDGE_IN, [_albury_warning()])
    person.feed.failing = {"nsw"}

    await person.move((ALBURY_EDGE_IN[0] - 0.002, ALBURY_EDGE_IN[1]))

    assert person.binary("inside_polygon") == "on"
    assert person.value("incidents_total") == "1"
    assert "exited_polygon" not in person.events


async def test_retained_warning_sends_no_reminder_without_a_read(load: Any) -> None:  # noqa: F811
    """A reminder needs a warning this check read."""
    person: _Loaded = await load(ALBURY, [_albury_warning()])
    person.events.clear()
    person.feed.failing = {"nsw"}

    await person.refresh()

    assert person.binary("inside_polygon") == "on"
    assert person.events == []


async def test_outside_coverage_reads_no_zero(load: Any) -> None:  # noqa: F811
    """No feed was read, so no count is zero."""
    person: _Loaded = await load()
    person.record_states()

    await person.move((-36.8485, 174.7633))

    assert person.value("incidents_total") == "unknown"
    assert person.clears() == []


async def test_empty_result_without_a_fix_keeps_the_notice_memory(load: Any) -> None:  # noqa: F811
    """An unpublished empty check does not renumber the same warning."""
    person = await _known(load)
    person.coordinator.async_stop_checks()
    person.feed.warnings = []
    person.feed.during = person.lose
    await person.refresh()
    process = person.coordinator._async_process_location_emergencies

    async def lose_after(*args: Any, **kwargs: Any) -> Any:
        result = await process(*args, **kwargs)
        person.lose()
        return result

    person.place(SYDNEY)
    with patch.object(person.coordinator, "_async_process_location_emergencies", lose_after):
        await person.refresh()
    person.feed.warnings = [_warning()]

    await person.move(SYDNEY)

    record = person.state("nearest_incident").attributes["notification_incident"]
    assert record["notice_id"] in (None, 1)


async def test_cancelled_history_write_is_drained(load: Any) -> None:  # noqa: F811
    """A cancelled check keeps the history lock until its write ends."""
    person: _Loaded = await load()
    person.feed.warnings = [_warning()]
    coordinator = person.coordinator
    started, release = asyncio.Event(), asyncio.Event()
    write = coordinator._store._async_write_data

    async def slow(*args: Any) -> None:
        started.set()
        await release.wait()
        await write(*args)

    with patch.object(coordinator._store, "_async_write_data", slow):
        check = asyncio.create_task(coordinator.async_refresh())
        async with asyncio.timeout(5):
            await started.wait()
        check.cancel()
        for _ in range(20):
            await asyncio.sleep(0)
        assert coordinator._history_lock.locked()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await check
    assert not coordinator._history_lock.locked()


async def test_short_move_during_publication_never_reads_off(load: Any) -> None:  # noqa: F811
    """Each entity write is judged at the position of that moment."""
    person = await _known(load, EDGE_IN)
    total = person.entity_id("incidents_total")

    @callback
    def step_back(event: Event) -> None:
        if event.data["entity_id"] == total:
            person.place(EDGE_IN)

    person.listen("state_changed", step_back)
    person.feed.during = lambda: person.place(EDGE_IN)

    await person.move(EDGE_OUT)

    assert person.binary("inside_polygon") == "on"
    assert "exited_polygon" not in person.events


async def test_unload_before_the_commit_keeps_the_entry_owed(load: Any) -> None:  # noqa: F811
    """An entry held by an unload is sent after the next load."""
    person: _Loaded = await load()
    person.coordinator.async_stop_checks()
    person.feed.warnings = [_warning()]
    person.on_first_write(lambda: person.coordinator.async_set_unloading(True))
    await person.refresh()
    assert person.events == []

    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    assert person.events.count("new_incident") == 1
    assert person.events.count("entered_polygon") == 1


async def test_new_warning_read_as_the_fix_is_lost_stays_known(load: Any) -> None:  # noqa: F811
    """A result nobody saw adds warnings and removes none, also after a move."""
    person = await _known(load)
    person.coordinator.async_stop_checks()
    person.feed.warnings = [_warning("SYN-2")]
    person.place((SYDNEY[0] + 0.01, SYDNEY[1]))
    person.on_first_write(person.lose)
    await person.refresh()

    assert person.binary("inside_polygon") != "off"
    assert {i.id for i in person.coordinator.data.containing_incidents} == {"SYN-1", "SYN-2"}


async def test_unreadable_owed_record_is_ignored(load: Any) -> None:  # noqa: F811
    """A damaged record must not stop the entry from loading."""
    person = await _known(load)
    await person.coordinator._store.async_save(
        {"seen_incidents": {}, "owed_events": {"SYN-9": "not json"}}
    )

    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    assert person.binary("inside_polygon") == "on"


async def test_held_type_event_survives_a_reload(load: Any) -> None:  # noqa: F811
    """A type event held after its generic event is sent after the next load."""
    person: _Loaded = await load()
    person.feed.warnings = [_warning()]
    unsubscribe = person.listen(
        "abc_emergency_new_incident", callback(lambda _: (unsubscribe(), person.lose()))
    )
    await person.refresh()
    assert "new_bushfire" not in person.events

    person.place(SYDNEY)
    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    assert person.events.count("new_bushfire") == 1
    assert person.events.count("new_incident") == 1


async def test_checks_without_any_fix_stay_unavailable(load: Any) -> None:  # noqa: F811
    """A person that never had a fix has nothing to retain."""
    person: _Loaded = await load()
    person.lose()
    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    await person.refresh()

    assert person.value("incidents_total") == "unavailable"
    assert person.events == []


@pytest.mark.parametrize(
    ("warnings", "expected"),
    [([], "exited_polygon"), ([_lower()], "containment_severity_changed")],
)
async def test_change_of_a_superseded_result_survives_a_reload(
    load: Any,  # noqa: F811
    warnings: list[dict[str, Any]],
    expected: str,
) -> None:
    """An exit or level change that was never announced is sent after a load."""
    person = await _known(load)
    person.coordinator.async_stop_checks()
    person.listen(
        SEVERITY, callback(lambda _: person.events.append("containment_severity_changed"))
    )
    person.feed.warnings = warnings
    person.on_first_write(person.coordinator.async_invalidate_geometry_cache)
    await person.refresh()
    assert expected not in person.events

    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    assert person.events.count(expected) == 1
    assert "entered_polygon" not in person.events


async def test_unshown_notice_is_given_even_if_the_next_read_fails(load: Any) -> None:  # noqa: F811
    """A new warning that no entity showed is numbered from the retained record."""
    person: _Loaded = await load(ALBURY)
    person.coordinator.async_stop_checks()
    person.feed.warnings = [_albury_warning()]
    person.on_first_write(lambda: person.place(ALBURY, "unavailable"))
    await person.refresh()

    person.feed.failing = {"nsw"}
    person.place(ALBURY)
    await person.refresh()

    record = person.state("nearest_incident").attributes["notification_incident"]
    assert record["notice_id"] == 1
    await person.refresh()
    person.feed.failing = set()
    await person.refresh()
    record = person.state("nearest_incident").attributes["notification_incident"]
    assert record["notice_id"] == 1


async def test_superseded_partial_result_keeps_the_entry_owed(load: Any) -> None:  # noqa: F811
    """A positive from the state that answered is not lost to a newer poll."""
    person: _Loaded = await load(ALBURY)
    person.coordinator.async_stop_checks()
    person.feed.warnings = [_albury_warning()]
    person.feed.failing = {"vic"}
    person.on_first_write(person.coordinator.async_invalidate_geometry_cache)
    await person.refresh()
    assert "entered_polygon" not in person.events

    assert await person.hass.config_entries.async_reload(person.entry.entry_id)
    await person.settle()

    assert person.events.count("entered_polygon") == 1


async def test_partial_feed_reads_unknown_not_zero(load: Any) -> None:  # noqa: F811
    """A state that did not answer gives no zero."""
    person: _Loaded = await load(ALBURY)
    person.feed.failing = {"nsw"}
    person.record_states()

    await person.refresh()

    assert person.value("incidents_total") == "unknown"
    assert person.clears() == []
