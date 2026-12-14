"""Tiered notifications when the selected warning changes (issue #286).

The shipped blueprint runs as a real automation against the real integration and
synthetic feeds. No live ABC traffic.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import CONF_RADIUS_OTHER, DOMAIN
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.helpers import get_states_for_radius

from .test_blueprint_notifications import (
    BLUEPRINTS,
    FIRE_LAT,
    FLOOD_LAT,
    _automation_from_blueprint,
    _entity,
    _Feed,
    _messages,
    _setup_tiered,
    _start,
    person_entry,
    zone_entry,
)
from .test_notification_incident import HOME_LAT, HOME_LON, _emergency, _response

__all__ = ["person_entry", "zone_entry"]

A = _emergency("RED-A", "Fire A", "Bushfire", "extreme", "Emergency", FLOOD_LAT)
# B is nearer than A, so it replaces A as the selected record.
B = _emergency("RED-B", "Fire B", "Bushfire", "extreme", "Emergency", FIRE_LAT)
A_CONTAINING = _emergency(
    "RED-A",
    "Fire A",
    "Bushfire",
    "extreme",
    "Emergency",
    FLOOD_LAT,
    polygon_half_size=0.01,
)
A_WATCH = _emergency("RED-A", "Fire A", "Bushfire", "severe", "Watch and Act", FLOOD_LAT)
ADVICE_C = _emergency("ADV-C", "Flood C", "Flood", "moderate", "Advice", FIRE_LAT)
# A radius wide enough to query two states, so one of them can fail alone.
WIDE_RADIUS_KM = 200
STATES = get_states_for_radius(HOME_LAT, HOME_LON, WIDE_RADIUS_KM)


@pytest.fixture
def wide_entry(zone_entry: MockConfigEntry) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={**zone_entry.data, CONF_RADIUS_OTHER: WIDE_RADIUS_KM},
        unique_id="blueprint_zone_wide",
        entry_id="blueprint_wide",
        version=3,
    )


@pytest.fixture
def client() -> Iterator[MagicMock]:
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        yield client_class.return_value


def _sent(calls: list[ServiceCall]) -> list[str]:
    """Return the headline of each notification, in send order."""
    return [
        next(name for name in ("Fire A", "Fire B", "Flood C") if name in message)
        for _, message in _messages(calls)
    ]


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry, fetch: AsyncMock) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator._client.async_get_emergencies_by_state = fetch
    await coordinator.async_refresh()
    await hass.async_block_till_done()


async def _outage(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await _refresh(hass, entry, AsyncMock(side_effect=ABCEmergencyConnectionError("down")))


async def _partial(hass: HomeAssistant, entry: MockConfigEntry, *records: dict[str, Any]) -> None:
    """One state fails; the others return the given records."""
    assert len(STATES) > 1

    async def fetch(state: str) -> dict[str, Any]:
        if state == STATES[-1]:
            raise ABCEmergencyConnectionError("down")
        return _response(*records)

    await _refresh(hass, entry, AsyncMock(side_effect=fetch))


async def _tiered(
    hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock
) -> tuple[_Feed, list[ServiceCall]]:
    feed = await _start(hass, entry, client, _response())
    return feed, await _setup_tiered(hass, entry, None)


async def _setup_two_entries(
    hass: HomeAssistant, entries: tuple[MockConfigEntry, MockConfigEntry]
) -> None:
    """Run one shipped tiered automation for each entry."""
    configs = []
    for index, entry in enumerate(entries):
        config = _automation_from_blueprint(
            "abc_emergency_tiered_notifications.yaml",
            {
                "advice_sensor": _entity(hass, entry, "binary_sensor", "advice"),
                "watch_and_act_sensor": _entity(hass, entry, "binary_sensor", "watch_and_act"),
                "emergency_warning_sensor": _entity(
                    hass, entry, "binary_sensor", "emergency_warning"
                ),
                "nearest_incident_sensor": _entity(hass, entry, "sensor", "nearest_incident"),
                "notify_device": "test-device",
            },
            None,
        )
        config["id"] = config["alias"] = f"tiered_{index}"
        configs.append(config)
    assert await async_setup_component(hass, "automation", {"automation": configs})
    await hass.async_block_till_done()


async def test_second_red_replacing_first_notifies_once(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    feed, calls = await _tiered(hass, zone_entry, client)
    await feed.poll(_response(A))
    await feed.poll(_response(B))
    await feed.poll(_response(B))

    assert _sent(calls) == ["Fire A", "Fire B"]
    assert [title for title, _ in _messages(calls)] == ["EMERGENCY WARNING"] * 2
    assert calls[1].data["actions"][0]["uri"].endswith("/RED-B")


async def test_return_to_an_announced_warning_sends_nothing(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    """Removing B selects A again. A was already sent, and no all-clear exists."""
    feed, calls = await _tiered(hass, zone_entry, client)
    await feed.poll(_response(A))
    await feed.poll(_response(A, B))
    await feed.poll(_response(A))
    await feed.poll(_response(A, B))  # B is new again after a complete removal
    await feed.poll(_response(A))
    await feed.poll(_response())

    assert _sent(calls) == ["Fire A", "Fire B", "Fire B"]


async def test_unannounced_second_warning_is_sent_when_it_becomes_selected(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    feed, calls = await _tiered(hass, zone_entry, client)
    await feed.poll(_response(A, B))
    await feed.poll(_response(A))

    assert _sent(calls) == ["Fire B", "Fire A"]


async def test_cleared_then_issued_again_sends_again(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    feed, calls = await _tiered(hass, zone_entry, client)
    await feed.poll(_response(A))
    await feed.poll(_response())
    await feed.poll(_response(A))

    assert _sent(calls) == ["Fire A", "Fire A"]


async def test_containment_start_sends_once_and_end_sends_nothing(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    feed, calls = await _tiered(hass, zone_entry, client)
    await feed.poll(_response(A))
    await feed.poll(_response(A_CONTAINING))
    await feed.poll(_response(A_CONTAINING))
    await feed.poll(_response(A))

    assert _sent(calls) == ["Fire A", "Fire A"]
    assert "includes your location" not in calls[0].data["message"]
    assert "includes your location" in calls[1].data["message"]
    await feed.poll(_response(A_CONTAINING))
    assert len(calls) == 3


async def test_tier_change_of_one_warning_sends_each_level(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    feed, calls = await _tiered(hass, zone_entry, client)
    await feed.poll(_response(A))
    await feed.poll(_response(A_WATCH))
    await feed.poll(_response(A))

    assert [title for title, _ in _messages(calls)] == [
        "EMERGENCY WARNING",
        "WATCH AND ACT",
        "EMERGENCY WARNING",
    ]


async def test_outage_and_recovery_send_no_duplicate(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    feed, calls = await _tiered(hass, zone_entry, client)
    await feed.poll(_response(A))
    await _outage(hass, zone_entry)
    nearest = hass.states.get(_entity(hass, zone_entry, "sensor", "nearest_incident"))
    assert nearest is not None and nearest.state == "unavailable"
    await feed.poll(_response(A))
    assert _sent(calls) == ["Fire A"]

    await _outage(hass, zone_entry)
    await feed.poll(_response(B))
    assert _sent(calls) == ["Fire A", "Fire B"]


async def test_partial_refresh_sends_no_duplicate_and_no_reduction(
    hass: HomeAssistant, wide_entry: MockConfigEntry, client: MagicMock
) -> None:
    feed, calls = await _tiered(hass, wide_entry, client)
    await feed.poll(_response(B))

    await _partial(hass, wide_entry)  # B not observed, nothing selected
    await feed.poll(_response(B))
    assert _sent(calls) == ["Fire B"]

    await _partial(
        hass,
        wide_entry,
        _emergency("RED-B", "Fire B", "Bushfire", "moderate", "Advice", FIRE_LAT),
    )
    await feed.poll(_response(B))
    assert _sent(calls) == ["Fire B"]


async def test_partial_refresh_still_sends_a_new_warning(
    hass: HomeAssistant, wide_entry: MockConfigEntry, client: MagicMock
) -> None:
    feed, calls = await _tiered(hass, wide_entry, client)
    await feed.poll(_response(A))
    await _partial(hass, wide_entry, B)
    await feed.poll(_response(A, B))

    assert _sent(calls) == ["Fire A", "Fire B"]


async def test_lower_tier_partial_record_then_recovery_sends_no_duplicate(
    hass: HomeAssistant, wide_entry: MockConfigEntry, client: MagicMock
) -> None:
    feed, calls = await _tiered(hass, wide_entry, client)
    await feed.poll(_response(B))
    await _partial(hass, wide_entry, ADVICE_C)
    await feed.poll(_response(B, ADVICE_C))

    assert _sent(calls) == ["Fire B", "Flood C"]


async def test_partial_refresh_still_sends_a_level_rise(
    hass: HomeAssistant, wide_entry: MockConfigEntry, client: MagicMock
) -> None:
    feed, calls = await _tiered(hass, wide_entry, client)
    await feed.poll(_response(A_WATCH))
    await _partial(hass, wide_entry, A)
    await feed.poll(_response(A))

    assert [title for title, _ in _messages(calls)] == ["WATCH AND ACT", "EMERGENCY WARNING"]


B_CONTAINING = _emergency(
    "RED-B", "Fire B", "Bushfire", "extreme", "Emergency", FIRE_LAT, polygon_half_size=0.01
)
C_CONTAINING = _emergency(
    "RED-C", "Flood C", "Flood", "extreme", "Emergency", HOME_LAT, polygon_half_size=0.01
)
COVERS = "Warning area includes your location."


def _hold_sends(hass: HomeAssistant) -> tuple[list[ServiceCall], asyncio.Event]:
    """Replace the notify service with one that does not return until released."""
    calls: list[ServiceCall] = []
    release = asyncio.Event()

    async def notify(call: ServiceCall) -> None:
        calls.append(call)
        await release.wait()

    hass.services.async_register("test", "notify", notify)
    return calls, release


async def _poll_while_held(hass: HomeAssistant, entry: MockConfigEntry, fetch: AsyncMock) -> None:
    """Refresh without waiting for the held automation runs."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator._client.async_get_emergencies_by_state = fetch
    await coordinator.async_refresh()
    for _ in range(20):
        await asyncio.sleep(0)


def _ok(*records: dict[str, Any]) -> AsyncMock:
    return AsyncMock(return_value=_response(*records))


@pytest.mark.parametrize("later", ["no_longer_covers", "removed", "removed_then_outage"])
async def test_held_send_never_delays_a_warning_until_its_claim_is_stale(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock, later: str
) -> None:
    """B is rendered while it covers the location, not after that stopped."""
    await _start(hass, zone_entry, client, _response())
    await _setup_tiered(hass, zone_entry, None)
    calls, release = _hold_sends(hass)

    await _poll_while_held(hass, zone_entry, _ok(A))
    await _poll_while_held(hass, zone_entry, _ok(A, B_CONTAINING))
    assert _sent(calls) == ["Fire A", "Fire B"]
    assert COVERS in calls[1].data["message"]

    after = (A, B) if later == "no_longer_covers" else (A,)
    await _poll_while_held(hass, zone_entry, _ok(*after))
    if later == "removed_then_outage":
        down = AsyncMock(side_effect=ABCEmergencyConnectionError("down"))
        await _poll_while_held(hass, zone_entry, down)
    release.set()
    await hass.async_block_till_done()

    # Nothing is rendered late, and no change or outage sends an all-clear.
    assert _sent(calls) == ["Fire A", "Fire B"]


async def test_held_sends_drop_no_warning_on_either_entry(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    other = MockConfigEntry(
        domain=DOMAIN,
        data={**zone_entry.data, "zone_name": "Work"},
        unique_id="blueprint_zone_work",
        entry_id="blueprint_work",
        version=3,
    )
    entries = (zone_entry, other)
    for entry in entries:
        await _start(hass, entry, client, _response())
    await _setup_two_entries(hass, entries)
    calls, release = _hold_sends(hass)

    for records in ((A,), (A, B_CONTAINING), (A, B_CONTAINING, C_CONTAINING)):
        for entry in entries:
            await _poll_while_held(hass, entry, _ok(*records))

    assert _sent(calls) == ["Fire A", "Fire A", "Fire B", "Fire B", "Flood C", "Flood C"]
    release.set()
    await hass.async_block_till_done()
    assert len(calls) == 6


async def test_many_slow_sends_drop_no_later_warning(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    """Twelve sends that never return exceed the default limit of ten runs."""
    await _start(hass, zone_entry, client, _response())
    await _setup_tiered(hass, zone_entry, None)
    calls, release = _hold_sends(hass)

    for index in range(12):
        # Each new warning is nearer, so it becomes the selected one.
        record = _emergency(
            f"RED-{index}",
            f"Fire {index}.",
            "Bushfire",
            "extreme",
            "Emergency",
            FLOOD_LAT - 0.005 * index,
        )
        await _poll_while_held(hass, zone_entry, _ok(record))

    assert len(calls) == 12
    release.set()
    await hass.async_block_till_done()


async def test_automation_started_after_a_warning_is_active(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    """As after a restart: no send for the present warning, one for the next."""
    feed = await _start(hass, zone_entry, client, _response(A))
    calls = await _setup_tiered(hass, zone_entry, None)
    await feed.poll(_response(A))
    assert calls == []
    await feed.poll(_response(B))

    assert _sent(calls) == ["Fire B"]


async def test_reload_forgets_what_was_sent_and_sends_again(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    """A restart or reload has no memory: a repeat is safer than silence."""
    feed, calls = await _tiered(hass, zone_entry, client)
    await feed.poll(_response(A))
    client.async_get_emergencies_by_state = AsyncMock(return_value=_response(A))
    assert await hass.config_entries.async_reload(zone_entry.entry_id)
    await hass.async_block_till_done()
    await feed.poll(_response(A))

    assert _sent(calls) == ["Fire A", "Fire A"]


async def test_person_move_and_gps_loss_send_no_duplicate(
    hass: HomeAssistant, person_entry: MockConfigEntry, client: MagicMock
) -> None:
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    feed, calls = await _tiered(hass, person_entry, client)
    await feed.poll(_response(A))
    hass.states.async_set(
        "person.dad", "not_home", {"latitude": HOME_LAT + 0.02, "longitude": HOME_LON}
    )
    await feed.poll(_response(A))
    hass.states.async_set("person.dad", "unknown", {})
    await feed.poll(_response(A))
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    await feed.poll(_response(A))

    assert _sent(calls) == ["Fire A"]


async def test_new_blueprint_with_a_record_without_notice_id_still_sends(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    """A re-imported blueprint on an older integration must not go silent."""
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    nearest = _entity(hass, zone_entry, "sensor", "nearest_incident")
    record = {"official_warning_tier": "Emergency Warning", "contains_point": False}
    for incident_id in ("RED-A", "RED-B", "RED-B"):
        hass.states.async_set(
            nearest,
            "1",
            {"notification_incident": {**record, "id": incident_id}, "poll": len(calls)},
        )
        await hass.async_block_till_done()

    # The older integration keeps its old behaviour: one send per tier rise.
    assert len(calls) == 1


async def test_two_entries_keep_separate_memory(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    other = MockConfigEntry(
        domain=DOMAIN,
        data={**zone_entry.data, "zone_name": "Work"},
        unique_id="blueprint_zone_work",
        entry_id="blueprint_work",
        version=3,
    )
    await _start(hass, zone_entry, client, _response())
    await _start(hass, other, client, _response())
    calls = []

    async def notify(call: ServiceCall) -> None:
        calls.append(call)

    hass.services.async_register("test", "notify", notify)
    await _setup_two_entries(hass, (zone_entry, other))

    for entry in (zone_entry, other):
        await _refresh(hass, entry, AsyncMock(return_value=_response(A)))

    assert _sent(calls) == ["Fire A", "Fire A"]


def test_blueprint_keeps_the_shipped_metadata() -> None:
    """Behaviour-only change: the imported form shows the same text."""
    text = (BLUEPRINTS / "abc_emergency_tiered_notifications.yaml").read_text()
    for shown in (
        "name: ABC Emergency - Tiered Notifications",
        'title: "EMERGENCY WARNING"',
        'message: "ACT IMMEDIATELY! {{ summary }}"',
        'title: "WATCH AND ACT"',
        'message: "Take action now! {{ summary }}"',
        'title: "Emergency Advice"',
    ):
        assert shown in text
