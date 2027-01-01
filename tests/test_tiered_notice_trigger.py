"""Tiered Notifications follows the selected record's ``notice_id`` (#286).

Synthetic Home Assistant only: no ABC traffic, no device. A captured service
call is not a delivered notification.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.trace.util import async_get_trace, async_list_traces
from homeassistant.core import Context, CoreState, Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.json import ExtendedJSONEncoder
from homeassistant.setup import async_setup_component
from homeassistant.util import yaml as yaml_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.abcemergency.const import DOMAIN
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

from .test_blueprint_notifications import (
    BLUEPRINTS,
    FIRE_LAT,
    MODES,
    _automation_from_blueprint,
    _capture_device_notify,
    _entity,
    _messages,
    _setup_tiered,
    _start,
    person_entry,
    zone_entry,
)
from .test_issue286_notice_id import (
    A_COVERING,
    A_WATCH,
    B_COVERING,
    STATES,
    A,
    B,
    _partial,
    _poll,
    _refresh,
    client,
    wide_entry,
)
from .test_notification_incident import HOME_LAT, HOME_LON, _emergency, _response

__all__ = ["client", "person_entry", "wide_entry", "zone_entry"]

TIERED = "abc_emergency_tiered_notifications.yaml"
B_WATCH = _emergency("RED-B", "Fire B", "Bushfire", "severe", "Watch and Act", FIRE_LAT)
A_ADVICE = _emergency(
    "RED-A", "Fire A", "Bushfire", "moderate", "Advice", A["geometry"]["coordinates"][1]
)


def _titles(calls: list[ServiceCall]) -> list[str]:
    return [title for title, _ in _messages(calls)]


def _record(record_id: str, tier: str | None, *, notice: int | None = None) -> dict[str, object]:
    """A published notification_incident with ``notice_id``, as v0.4.56 and later."""
    return {**_old_record(record_id, tier), "notice_id": notice}


def _old_record(record_id: str, tier: str | None) -> dict[str, object]:
    """A notification_incident without ``notice_id``, as v0.4.12 to v0.4.55 publish."""
    return {
        "id": record_id,
        "headline": f"Fire {record_id}",
        "official_warning_tier": tier,
        "contains_point": False,
        "distance_km": 8.0,
        "event_type": "Bushfire",
        "hazard_severity": "extreme",
        "warning_url": None,
    }


async def _setup_on_sensor(hass: HomeAssistant, mode: str | None) -> list[ServiceCall]:
    """Run the shipped blueprint against a hand-set sensor (any integration version)."""
    calls: list[ServiceCall] = async_mock_service(hass, "test", "notify")
    config = _automation_from_blueprint(
        TIERED,
        {
            "advice_sensor": "binary_sensor.old_advice",
            "watch_and_act_sensor": "binary_sensor.old_watch",
            "emergency_warning_sensor": "binary_sensor.old_emergency",
            "nearest_incident_sensor": "sensor.old_nearest",
            "notify_device": "test-device",
        },
        mode,
    )
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    return calls


def _publish(hass: HomeAssistant, state: str, record: dict[str, object] | None) -> None:
    attributes = {} if record is None else {"notification_incident": record}
    hass.states.async_set("sensor.old_nearest", state, attributes)


# ------------------------- integration with notice_id -------------------------


@pytest.mark.parametrize("mode", MODES)
async def test_one_message_per_new_number_through_rise_fall_and_return(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock, mode: str | None
) -> None:
    """Advice, Watch and Act, Emergency, lower, gone and back: each new number once."""
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, mode)
    sequence = [
        ((A_ADVICE,), ("RED-A", 1)),
        ((A_ADVICE,), ("RED-A", 1)),
        ((A_WATCH,), ("RED-A", 2)),
        ((A,), ("RED-A", 3)),
        ((A,), ("RED-A", 3)),
        ((A_WATCH,), ("RED-A", 4)),
        ((), None),
        ((A,), ("RED-A", 5)),
    ]
    for records, notice in sequence:
        assert await _poll(hass, zone_entry, *records) == notice
    assert _titles(calls) == [
        "Emergency Advice",
        "WATCH AND ACT",
        "EMERGENCY WARNING",
        "WATCH AND ACT",
        "EMERGENCY WARNING",
    ], _messages(calls)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("secondary", [B, B_WATCH])
async def test_second_warning_is_announced_while_a_stays_selected(
    hass: HomeAssistant,
    zone_entry: MockConfigEntry,
    client: MagicMock,
    mode: str | None,
    secondary: dict[str, object],
) -> None:
    """Send B with its own tier, without repeating A or B on later polls."""
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, mode)
    assert await _poll(hass, zone_entry, A_COVERING) == ("RED-A", 1)
    assert await _poll(hass, zone_entry, A_COVERING, secondary) == ("RED-A", 1)
    messages = _messages(calls)
    assert len(messages) == 2
    assert messages[0][0] == "EMERGENCY WARNING" and "Fire A" in messages[0][1]
    assert messages[1][0] == ("WATCH AND ACT" if secondary is B_WATCH else "EMERGENCY WARNING")
    assert "Fire B" in messages[1][1]
    assert "includes your location" not in messages[1][1]
    assert await _poll(hass, zone_entry, secondary, A_COVERING) == ("RED-A", 1)
    # The original selected-only blueprint must still see a fresh number.
    assert await _poll(hass, zone_entry, secondary) == ("RED-B", 2)
    assert _messages(calls) == messages


async def test_secondary_coverage_transition_while_a_stays_selected(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    assert await _poll(hass, zone_entry, A_COVERING, B_WATCH) == ("RED-A", 1)
    covering = {**B_COVERING, "alertLevelInfoPrepared": B_WATCH["alertLevelInfoPrepared"]}
    assert await _poll(hass, zone_entry, A_COVERING, covering) == ("RED-A", 1)
    assert await _poll(hass, zone_entry, A_COVERING, covering) == ("RED-A", 1)
    messages = _messages(calls)
    assert len(messages) == 3, messages
    assert "Fire B" in messages[2][1] and "includes your location" in messages[2][1]


async def test_second_automation_catches_up_without_repeating_first(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    inputs = {
        "advice_sensor": _entity(hass, zone_entry, "binary_sensor", "advice"),
        "watch_and_act_sensor": _entity(hass, zone_entry, "binary_sensor", "watch_and_act"),
        "emergency_warning_sensor": _entity(hass, zone_entry, "binary_sensor", "emergency_warning"),
        "nearest_incident_sensor": _entity(hass, zone_entry, "sensor", "nearest_incident"),
        "notify_device": "test-device",
    }
    first = _automation_from_blueprint(TIERED, inputs, None)
    first.update(id="first", alias="First")
    second = {**first, "id": "second", "alias": "Second", "initial_state": False}
    calls = async_mock_service(hass, "test", "notify")
    assert await async_setup_component(hass, "automation", {"automation": [first, second]})
    await hass.async_block_till_done()
    await _poll(hass, zone_entry, A_COVERING, B)
    await _poll(hass, zone_entry, A_COVERING, B)
    assert sum("Fire B" in text for _, text in _messages(calls)) == 1
    await hass.services.async_call(
        "automation", "turn_on", {"entity_id": "automation.second"}, blocking=True
    )
    await hass.async_block_till_done()
    await _poll(hass, zone_entry, B)
    await _poll(hass, zone_entry, B)
    assert sum("Fire B" in text for _, text in _messages(calls)) == 2
    assert not any("Fire A" in text for _, text in _messages(calls)[2:])


async def test_handoff_retention_is_bounded_and_unknown_sensor_fails_open(
    hass: HomeAssistant,
    zone_entry: MockConfigEntry,
    client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("custom_components.abcemergency.handoff.LIMIT", 2)
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    sensor = _entity(hass, zone_entry, "sensor", "nearest_incident")
    for records in ((A,), (A_COVERING,), (A_WATCH,)):
        await _poll(hass, zone_entry, *records)
    assert len(calls) == 3
    owner = hass.data[DOMAIN][zone_entry.entry_id]
    assert len(owner.handoffs.sent) == 2
    assert all(number != 1 for _, number in owner.handoffs.sent)
    state = hass.states.get(sensor)
    assert state is not None
    epoch = owner.handoffs.epoch
    for number in (f"{epoch}:bad", f"{epoch}:1", f"{epoch}:9999", f"{epoch}:03"):
        result = await hass.services.async_call(
            DOMAIN,
            "tiered_handoff",
            {"sensor": sensor, "number": number, "acknowledge": False},
            context=calls[-1].context,
            blocking=True,
            return_response=True,
        )
        assert result == {"identified": False, "sent": False, "stale": True}
    for target, number in (
        ("sensor.absent", state.attributes["handoff_id"]),
        (sensor, "future"),
        (sensor, state.attributes["handoff_id"]),
    ):
        result = await hass.services.async_call(
            DOMAIN,
            "tiered_handoff",
            {"sensor": target, "number": number, "acknowledge": True, "claim": "never-issued"},
            context=calls[-1].context,
            blocking=True,
            return_response=True,
        )
        assert result == {"identified": False, "sent": False}

    result = await hass.services.async_call(
        DOMAIN,
        "tiered_handoff",
        {"sensor": sensor, "number": state.attributes["handoff_id"], "acknowledge": "false"},
        context=calls[-1].context,
        blocking=True,
        return_response=True,
    )
    assert result == {"identified": False, "sent": False}


async def test_private_offers_stay_off_sensor_and_bounded_on_errors(
    hass: HomeAssistant,
    zone_entry: MockConfigEntry,
    client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    freezer: FrozenDateTimeFactory,
) -> None:
    monkeypatch.setattr("custom_components.abcemergency.handoff.LIMIT", 2)
    await _start(hass, zone_entry, client, _response())
    await _setup_tiered(hass, zone_entry, None)
    seen: list[ServiceCall] = []

    async def fail(call: ServiceCall) -> None:
        seen.append(call)
        raise HomeAssistantError("Synthetic unconfirmed handoff")

    hass.services.async_register("test", "notify", fail)
    sensor = _entity(hass, zone_entry, "sensor", "nearest_incident")
    await _poll(hass, zone_entry, A_COVERING)
    first = hass.states.get(sensor)
    assert first is not None
    await _poll(hass, zone_entry, A_COVERING)
    current = hass.states.get(sensor)
    assert current is not None and current.attributes == first.attributes
    assert len(seen) == 1
    siblings = [
        _emergency(
            f"H-{i}", f"Synthetic sibling {i}", "Bushfire", "severe", "Watch and Act", FIRE_LAT
        )
        for i in range(4)
    ]
    await _poll(hass, zone_entry, A_COVERING, *siblings)
    state = hass.states.get(sensor)
    assert state is not None and state.state_info is not None
    assert "handoff_id" in state.state_info["unrecorded_attributes"]
    assert "secondary_notices" not in state.attributes
    # The legacy nearest headline can legitimately describe a sibling.
    assert sum(f"Synthetic sibling {i}" in str(state.attributes) for i in range(4)) <= 1
    owner = hass.data[DOMAIN][zone_entry.entry_id]
    assert len(owner.handoffs.claims) == len(owner.handoffs.attempts) == 2
    assert not owner.handoffs.sent
    assert all(token not in str(state.attributes) for token in owner.handoffs.claims)
    await _poll(hass, zone_entry)
    result = await hass.services.async_call(
        DOMAIN,
        "tiered_handoff",
        {"sensor": sensor, "number": state.attributes["handoff_id"], "acknowledge": False},
        context=seen[-1].context,
        blocking=True,
        return_response=True,
    )
    assert result == {"identified": False, "sent": False, "stale": True}


async def test_direct_service_call_cannot_forge_receipt(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    sensor = _entity(hass, zone_entry, "sensor", "nearest_incident")
    result = await hass.services.async_call(
        DOMAIN,
        "tiered_handoff",
        {"sensor": sensor, "automation": "automation.first", "number": "1", "acknowledge": True},
        blocking=True,
        return_response=True,
    )
    assert result == {"identified": False, "sent": False}


@pytest.mark.parametrize(
    "fields, user_id",
    [
        ({"number": -1}, None),
        ({"sensor": "invalid"}, None),
        ({"acknowledge": "true"}, None),
        ({}, "direct-user"),
    ],
)
async def test_invalid_or_user_origin_cannot_acknowledge(
    hass: HomeAssistant,
    zone_entry: MockConfigEntry,
    client: MagicMock,
    fields: dict[str, object],
    user_id: str | None,
) -> None:
    await _start(hass, zone_entry, client, _response())
    sensor = _entity(hass, zone_entry, "sensor", "nearest_incident")
    context = Context(user_id=user_id)
    Event("automation_triggered", {"entity_id": "automation.first"}, context=context)
    result = await hass.services.async_call(
        DOMAIN,
        "tiered_handoff",
        {"sensor": sensor, "number": 1, "acknowledge": True, **fields},
        context=context,
        blocking=True,
        return_response=True,
    )
    assert result == {"identified": False, "sent": False}


def test_handoff_metadata_exposes_only_blueprint_inputs() -> None:
    service = yaml_util.load_yaml_dict(
        BLUEPRINTS.parents[1] / "custom_components" / DOMAIN / "services.yaml"
    )["tiered_handoff"]
    assert set(service["fields"]) == {"sensor", "number", "acknowledge", "secondary", "claim"}
    assert {key for key, field in service["fields"].items() if field.get("required")} == {
        "sensor",
        "number",
        "acknowledge",
    }


async def test_six_headlines_one_handoff(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    for index in range(6):
        await _poll(hass, zone_entry, {**A_COVERING, "headline": f"Update {index}"})
    assert len(calls) == 1


async def test_transient_emergency_preempts_backlog(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    records = [
        _emergency(f"B-{i}", f"Fire {i}", "Bushfire", "severe", "Watch and Act", FIRE_LAT)
        for i in range(21)
    ]
    await _poll(hass, zone_entry, A_COVERING, *records)
    assert len(calls) == 11
    urgent = _emergency("Z", "Transient fire", "Bushfire", "extreme", "Emergency", FIRE_LAT)
    await _poll(hass, zone_entry, A_COVERING, *reversed(records), urgent)
    assert any("Transient fire" in text for _, text in _messages(calls))


async def test_failed_secondary_emergency_retries_before_advice_backlog(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    await _setup_tiered(hass, zone_entry, None)
    seen: list[ServiceCall] = []

    async def notify(call: ServiceCall) -> None:
        seen.append(call)
        if "Fire B" in call.data["message"] and len(seen) == 2:
            raise HomeAssistantError("Synthetic failure")

    hass.services.async_register("test", "notify", notify)
    advice = [
        _emergency(f"LOW-{i}", f"Advice {i}", "Bushfire", "moderate", "Advice", FIRE_LAT)
        for i in range(60)
    ]
    await _poll(hass, zone_entry, A_COVERING, B, *advice)
    await _poll(hass, zone_entry, A_COVERING, B, *advice)
    assert sum("Fire B" in text for _, text in _messages(seen)) == 2


async def test_inflight_acknowledgement_prevents_repeat_after_update(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    await _setup_tiered(hass, zone_entry, None)
    seen: list[ServiceCall] = []
    owner = hass.data[DOMAIN][zone_entry.entry_id]

    async def notify(call: ServiceCall) -> None:
        seen.append(call)
        if len(seen) == 1:
            owner._client.async_get_emergencies_by_state = AsyncMock(
                side_effect=ABCEmergencyConnectionError("down")
            )
            await owner.async_refresh()

    hass.services.async_register("test", "notify", notify)
    await _poll(hass, zone_entry, A_COVERING, B)
    await _poll(hass, zone_entry, A_COVERING, B)
    assert sum("Fire A" in text for _, text in _messages(seen)) == 1
    assert sum("Fire B" in text for _, text in _messages(seen)) == 1


async def test_only_nearest_changes_for_an_identical_backlog(
    hass: HomeAssistant,
    zone_entry: MockConfigEntry,
    client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _start(hass, zone_entry, client, _response())
    await _poll(hass, zone_entry, A_COVERING, B)
    nearest = _entity(hass, zone_entry, "sensor", "nearest_incident")
    counts = [
        _entity(hass, zone_entry, "sensor", key)
        for key in ("incidents_total", "emergency_warnings")
    ]
    before = [hass.states.get(entity) for entity in counts]
    first = hass.states.get(nearest)
    assert first is not None
    await _poll(hass, zone_entry, A_COVERING, B)
    assert [
        s.entity_id for s in hass.states.async_all("sensor") if "handoff_id" in s.attributes
    ] == [nearest]
    second = hass.states.get(nearest)
    assert second is not None and first.attributes["handoff_id"] != second.attributes["handoff_id"]
    for entity, previous in zip(counts, before, strict=True):
        current = hass.states.get(entity)
        assert previous is not None and current is not None
        assert current.attributes == previous.attributes
        assert current.last_updated == previous.last_updated


async def test_queued_upgrade_claim_survives_outage_before_run(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    await _setup_tiered(hass, zone_entry, None)
    seen: list[ServiceCall] = []
    owner = hass.data[DOMAIN][zone_entry.entry_id]

    async def notify(call: ServiceCall) -> None:
        seen.append(call)
        if len(seen) == 1:
            owner._client.async_get_emergencies_by_state = AsyncMock(
                return_value=_response(A_COVERING, B_WATCH)
            )
            await owner.async_refresh()
            owner._client.async_get_emergencies_by_state = AsyncMock(
                side_effect=ABCEmergencyConnectionError("down")
            )
            await owner.async_refresh()

    hass.services.async_register("test", "notify", notify)
    await _poll(hass, zone_entry, A_ADVICE)
    assert not owner.last_update_success
    assert _titles(seen) == ["Emergency Advice", "EMERGENCY WARNING"]
    await _poll(hass, zone_entry, A_COVERING, B_WATCH)
    assert _titles(seen) == ["Emergency Advice", "EMERGENCY WARNING", "WATCH AND ACT"]


@pytest.mark.parametrize("partial", ["omitted", "older", "clear"])
async def test_queued_upgrade_after_degraded_or_authoritative_refresh(
    hass: HomeAssistant, wide_entry: MockConfigEntry, client: MagicMock, partial: str
) -> None:
    await _start(hass, wide_entry, client, _response())
    await _setup_tiered(hass, wide_entry, None)
    seen: list[ServiceCall] = []
    owner = hass.data[DOMAIN][wide_entry.entry_id]

    async def degraded(state: str) -> dict[str, object]:
        if state == STATES[-1]:
            raise ABCEmergencyConnectionError("down")
        return _response(A_ADVICE) if partial == "older" else _response()

    async def notify(call: ServiceCall) -> None:
        seen.append(call)
        if len(seen) == 1:
            owner._client.async_get_emergencies_by_state = AsyncMock(
                return_value=_response(A_COVERING)
            )
            await owner.async_refresh()
            owner._client.async_get_emergencies_by_state = (
                AsyncMock(return_value=_response())
                if partial == "clear"
                else AsyncMock(side_effect=degraded)
            )
            await owner.async_refresh()

    hass.services.async_register("test", "notify", notify)
    await _poll(hass, wide_entry, A_ADVICE)
    assert owner.last_update_success
    assert owner.data.feed_incomplete == (partial != "clear")
    if partial == "clear":
        assert _titles(seen) == ["Emergency Advice"]
    else:
        assert _titles(seen) == ["Emergency Advice", "EMERGENCY WARNING"]
        await _poll(hass, wide_entry, A_COVERING)
        assert _titles(seen) == ["Emergency Advice", "EMERGENCY WARNING"]


async def test_queued_identical_selected_publications_share_receipt(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    await _setup_tiered(hass, zone_entry, None)
    seen: list[ServiceCall] = []
    owner = hass.data[DOMAIN][zone_entry.entry_id]

    async def notify(call: ServiceCall) -> None:
        seen.append(call)
        if len(seen) == 1:
            for _ in range(2):
                owner._client.async_get_emergencies_by_state = AsyncMock(
                    return_value=_response(A_COVERING, B_WATCH)
                )
                await owner.async_refresh()

    hass.services.async_register("test", "notify", notify)
    await _poll(hass, zone_entry, A_ADVICE)
    assert _titles(seen) == ["Emergency Advice", "EMERGENCY WARNING", "WATCH AND ACT"]


async def test_notify_context_identifies_real_automation(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    await _poll(hass, zone_entry, A_COVERING)
    origin = calls[0].context.origin_event
    assert origin is not None and origin.event_type == "automation_triggered"
    assert origin.data["entity_id"].startswith("automation.")
    assert origin.context is calls[0].context


async def test_unchanged_backlog_drains_with_alternating_input(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    records = [
        _emergency(f"B-{i}", f"Fire {i}", "Bushfire", "severe", "Watch and Act", FIRE_LAT)
        for i in range(27)
    ]
    for index in range(6):
        await _poll(hass, zone_entry, A_COVERING, *records[:: 1 if index % 2 else -1])
    assert len(calls) == 28
    assert len(set(_messages(calls))) == 28


async def test_oldest_pending_has_a_slot_under_sustained_arrivals(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    low = _emergency("LOW", "Persistent advice", "Bushfire", "moderate", "Advice", FIRE_LAT)
    for index in range(4):
        front = [
            _emergency(
                f"B-{index}-{i}",
                f"Fire {index}-{i}",
                "Bushfire",
                "severe",
                "Watch and Act",
                FIRE_LAT,
            )
            for i in range(11)
        ]
        await _poll(hass, zone_entry, A_COVERING, *front, low)
    assert sum("Persistent advice" in text for _, text in _messages(calls)) == 1


async def test_new_lower_tier_progresses_past_sent_front_page(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    front = [
        _emergency(f"B-{i}", f"Fire {i}", "Bushfire", "severe", "Watch and Act", FIRE_LAT)
        for i in range(10)
    ]
    await _poll(hass, zone_entry, A_COVERING, *front)
    assert len(calls) == 11
    low = _emergency("Z", "Late fire", "Bushfire", "moderate", "Advice", FIRE_LAT)
    for _ in range(3):
        await _poll(hass, zone_entry, A_COVERING, *front, low)
    assert len(calls) == 12 and "Late fire" in _messages(calls)[-1][1]


async def test_person_listener_rejection_never_suppresses_next_emergency(
    hass: HomeAssistant, person_entry: MockConfigEntry, client: MagicMock
) -> None:
    """A queued trigger can outlive the Person snapshot that exposed it."""
    home = {"latitude": HOME_LAT, "longitude": HOME_LON}
    hass.states.async_set("person.dad", "home", home)
    await _start(hass, person_entry, client, _response())
    calls = await _setup_tiered(hass, person_entry, None)
    sensor = _entity(hass, person_entry, "sensor", "nearest_incident")
    owner = hass.data[DOMAIN][person_entry.entry_id]
    exposed: list[str] = []

    @callback
    def move(event: Event) -> None:
        if event.data["entity_id"] != sensor or exposed:
            return
        state = event.data["new_state"]
        if state and state.attributes.get("headline") == "Fire C":
            assert state.attributes["notification_incident"]["notice_id"] == 1
            exposed.append(state.attributes["handoff_id"])
            hass.states.async_set("person.dad", "unknown", {})

    remove = hass.bus.async_listen("state_changed", move)
    try:
        c = _emergency("RED-C", "Fire C", "Bushfire", "extreme", "Emergency", FIRE_LAT)
        await _poll(hass, person_entry, c)
    finally:
        remove()
    assert len(exposed) == 1 and not owner.data.location_available
    assert len(calls) == 1 and "Fire C" in _messages(calls)[0][1]
    assert len(owner.handoffs.sent) == 1
    unavailable = hass.states.get(sensor)
    assert unavailable is not None and "Fire C" not in str(unavailable.attributes)
    assert "handoff_id" not in unavailable.attributes
    hass.states.async_set("person.dad", "home", home)
    d = _emergency("RED-D", "Fire D", "Bushfire", "extreme", "Emergency", FIRE_LAT)
    for _ in range(6):
        assert await _poll(hass, person_entry, d) == ("RED-D", 2)
    assert sum("Fire D" in text for _, text in _messages(calls)) == 1
    live = hass.states.get(sensor)
    assert live is not None and live.attributes["handoff_id"] != exposed[0]
    assert "Fire C" not in str(live.attributes)
    assert {number for _, number in owner.handoffs.sent} == {1, 2}
    assert all(
        "person.dad" not in str(call.data) and str(HOME_LAT) not in str(call.data) for call in calls
    )


@pytest.mark.parametrize("first_fails", [False, True])
async def test_rejected_generation_never_rebinds_to_previous_sole_warning(
    hass: HomeAssistant, person_entry: MockConfigEntry, client: MagicMock, first_fails: bool
) -> None:
    home = {"latitude": HOME_LAT, "longitude": HOME_LON}
    hass.states.async_set("person.dad", "home", home)
    await _start(hass, person_entry, client, _response())
    await _setup_tiered(hass, person_entry, None)
    sensor = _entity(hass, person_entry, "sensor", "nearest_incident")
    owner = hass.data[DOMAIN][person_entry.entry_id]
    entered, release = asyncio.Event(), asyncio.Event()
    seen: list[ServiceCall] = []
    exposed: list[str] = []

    async def notify(call: ServiceCall) -> None:
        seen.append(call)
        if len(seen) == 1:
            entered.set()
            await release.wait()
            if first_fails:
                raise HomeAssistantError("Synthetic first failure")

    @callback
    def move(event: Event) -> None:
        if event.data["entity_id"] != sensor or exposed:
            return
        state = event.data["new_state"]
        if state and state.attributes.get("headline") == "Fire C":
            exposed.append(state.attributes["handoff_id"])
            hass.states.async_set("person.dad", "unknown", {})

    async def refresh(record: dict[str, object]) -> None:
        owner._client.async_get_emergencies_by_state = AsyncMock(return_value=_response(record))
        await owner.async_refresh()

    hass.services.async_register("test", "notify", notify)
    remove = hass.bus.async_listen("state_changed", move)
    try:
        await refresh(A_COVERING)
        await asyncio.wait_for(entered.wait(), timeout=2)
        await refresh(_emergency("RED-C", "Fire C", "Bushfire", "extreme", "Emergency", FIRE_LAT))
        assert len(exposed) == 1 and not owner.data.location_available
        hass.states.async_set("person.dad", "home", home)
        await refresh(A_COVERING)
        restored = hass.states.get(sensor)
        assert restored is not None
    finally:
        remove()
        release.set()
    await hass.async_block_till_done()
    texts = [text for _, text in _messages(seen)]
    assert len(texts) == (3 if first_fails else 2) and "Fire C" in texts[1]
    assert sum("Fire A" in text for text in texts) == (2 if first_fails else 1)
    assert restored.attributes["handoff_id"] != exposed[0]
    assert owner.handoffs.selected[exposed[0]] == 2
    assert {notice for _, notice in owner.handoffs.sent} == {1, 2}


async def test_giant_secondary_does_not_hide_sibling(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    huge = _emergency("B-0", "X" * 40000, "Bushfire", "severe", "Watch and Act", FIRE_LAT)
    await _poll(hass, zone_entry, A_COVERING, huge, B_WATCH)
    assert any("Fire B" in text for _, text in _messages(calls))


@pytest.mark.parametrize("failure", [0, 1])
async def test_notify_error_is_local_and_only_success_is_recorded(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock, failure: int
) -> None:
    await _start(hass, zone_entry, client, _response())
    await _setup_tiered(hass, zone_entry, None)
    seen: list[ServiceCall] = []

    async def notify(call: ServiceCall) -> None:
        seen.append(call)
        if len(seen) == failure + 1:
            raise HomeAssistantError("synthetic failure")

    hass.services.async_register("test", "notify", notify)
    third = _emergency("Z", "Late fire", "Bushfire", "moderate", "Advice", FIRE_LAT)
    await _poll(hass, zone_entry, A_COVERING, B_WATCH, third)
    assert len(seen) == 3
    await _poll(hass, zone_entry, {**A_COVERING, "headline": "Fire A update"}, B_WATCH, third)
    assert len(seen) == 4 and _messages(seen)[-1][0] == _messages(seen)[failure][0]


async def test_no_receipt_service_still_sends_primary(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    hass.services.async_remove(DOMAIN, "tiered_handoff")
    await _poll(hass, zone_entry, A_COVERING, B_WATCH)
    assert calls and "Fire A" in _messages(calls)[0][1]


async def test_large_secondary_batch_cannot_block_primary(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, None)
    many = [
        _emergency(f"B-{i}", f"Fire {i}", "Bushfire", "severe", "Watch and Act", FIRE_LAT)
        for i in range(1_000)
    ]
    assert await _poll(hass, zone_entry, A_COVERING, *many) == ("RED-A", 1)
    assert calls and "Fire A" in _messages(calls)[0][1]
    assert len(calls) <= 11


@pytest.mark.parametrize("mode", MODES)
async def test_queued_runs_describe_their_own_warning(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock, mode: str | None
) -> None:
    """Values come from the state that fired the run, not a later one."""
    await _start(hass, zone_entry, client, _response())
    release = asyncio.Event()
    seen: list[ServiceCall] = []

    async def slow_notify(call: ServiceCall) -> None:
        seen.append(call)
        await release.wait()

    calls = await _setup_tiered(hass, zone_entry, mode or "queued")
    hass.services.async_register("test", "notify", slow_notify)
    del calls
    coordinator = hass.data[DOMAIN][zone_entry.entry_id]
    for records in ((A,), (B_WATCH,), (A_COVERING,)):
        coordinator._client.async_get_emergencies_by_state = AsyncMock(
            return_value=_response(*records)
        )
        await coordinator.async_refresh()
    release.set()
    await hass.async_block_till_done()
    texts = [" ".join(call.data["message"].split()) for call in seen]
    titles = [call.data["title"] for call in seen]
    if mode == "single":
        # Single mode drops runs while one is running (unchanged behaviour).
        assert titles == ["EMERGENCY WARNING"] and "Fire A" in texts[0]
        return
    assert titles == ["EMERGENCY WARNING", "WATCH AND ACT", "EMERGENCY WARNING"], texts
    assert "Fire A" in texts[0] and "includes your location" not in texts[0]
    assert "Fire B" in texts[1]
    assert "Fire A" in texts[2] and "includes your location" in texts[2]


async def test_queue_pressure_recovers_current_publication(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    await _setup_tiered(hass, zone_entry, None)
    release = asyncio.Event()
    seen: list[ServiceCall] = []

    async def notify(call: ServiceCall) -> None:
        seen.append(call)
        await release.wait()

    hass.services.async_register("test", "notify", notify)
    owner = hass.data[DOMAIN][zone_entry.entry_id]
    try:
        for index in range(14):
            owner._client.async_get_emergencies_by_state = AsyncMock(
                return_value=_response({**A_COVERING, "headline": f"Queue {index}"})
            )
            await owner.async_refresh()
        assert len(seen) == 1
    finally:
        release.set()
    await hass.async_block_till_done()
    await _poll(hass, zone_entry, {**A_COVERING, "headline": "Queue 13"}, B_WATCH)
    assert len(seen) == 2
    assert "Fire B" in _messages(seen)[1][1]


async def test_wrong_run_and_prior_epoch_cannot_acknowledge_a_live_offer(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    await _start(hass, zone_entry, client, _response())
    await _setup_tiered(hass, zone_entry, None)
    sensor = _entity(hass, zone_entry, "sensor", "nearest_incident")
    seen: list[ServiceCall] = []
    token = generation = ""

    async def notify(call: ServiceCall) -> None:
        nonlocal token, generation
        seen.append(call)
        if len(seen) == 1:
            owner = hass.data[DOMAIN][zone_entry.entry_id]
            token, (_, _, generation, _) = next(iter(owner.handoffs.claims.items()))
            raise HomeAssistantError("Leave the real offer unconfirmed")

    async def acknowledge(context: Context) -> None:
        result = await hass.services.async_call(
            DOMAIN,
            "tiered_handoff",
            {"sensor": sensor, "number": generation, "acknowledge": True, "claim": token},
            context=context,
            blocking=True,
            return_response=True,
        )
        assert result == {"identified": False, "sent": False}

    hass.services.async_register("test", "notify", notify)
    await _poll(hass, zone_entry, A_COVERING)
    await _poll(hass, zone_entry, A_COVERING, B_WATCH)
    assert len(seen) == 3  # Retry the first warning and send the second one.
    await acknowledge(seen[-1].context)
    client.async_get_emergencies_by_state = AsyncMock(return_value=_response(A_COVERING))
    assert await hass.config_entries.async_reload(zone_entry.entry_id)
    await hass.async_block_till_done()
    await acknowledge(seen[0].context)
    assert len(seen) == 4 and "Fire A" in _messages(seen)[-1][1]


@pytest.mark.parametrize("mode", MODES)
async def test_reload_announces_the_present_warning_again(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock, mode: str | None
) -> None:
    """A reload forgets the memory, so a present warning is sent once more, not missed."""
    await _start(hass, zone_entry, client, _response())
    calls = await _setup_tiered(hass, zone_entry, mode)
    assert await _poll(hass, zone_entry, A) == ("RED-A", 1)
    client.async_get_emergencies_by_state = AsyncMock(return_value=_response(A))
    assert await hass.config_entries.async_reload(zone_entry.entry_id)
    await hass.async_block_till_done()
    assert await _poll(hass, zone_entry, A) == ("RED-A", 1)
    assert _titles(calls) == ["EMERGENCY WARNING", "EMERGENCY WARNING"]
    assert all("Fire A" in text for _, text in _messages(calls))


@pytest.mark.parametrize("mode", MODES)
async def test_warning_present_at_home_assistant_start_is_sent_once(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock, mode: str | None
) -> None:
    """A warning published before automations listen is not missed after a restart."""
    hass.set_state(CoreState.not_running)
    await _start(hass, zone_entry, client, _response(A))
    calls = await _setup_tiered(hass, zone_entry, mode)
    assert calls == []
    await hass.async_start()
    await hass.async_block_till_done()
    assert hass.state is CoreState.running
    assert _titles(calls) == ["EMERGENCY WARNING"]
    assert "Fire A" in _messages(calls)[0][1]
    assert await _poll(hass, zone_entry, A) == ("RED-A", 1)
    assert await _poll(hass, zone_entry, A, B_COVERING) == ("RED-B", 2)
    assert _titles(calls) == ["EMERGENCY WARNING", "EMERGENCY WARNING"]
    assert "Fire B" in _messages(calls)[1][1]


@pytest.mark.parametrize("mode", MODES)
async def test_outage_partial_and_conflict_send_no_all_clear_or_duplicate(
    hass: HomeAssistant, wide_entry: MockConfigEntry, client: MagicMock, mode: str | None
) -> None:
    await _start(hass, wide_entry, client, _response())
    calls = await _setup_tiered(hass, wide_entry, mode)
    assert await _poll(hass, wide_entry, A) == ("RED-A", 1)
    down = AsyncMock(side_effect=ABCEmergencyConnectionError("down"))
    await _refresh(hass, wide_entry, down)
    await _refresh(hass, wide_entry, down)
    assert await _partial(hass, wide_entry) is None
    assert await _partial(hass, wide_entry, A_WATCH) == ("RED-A", None)
    # Two reports of one ID that disagree on the level.
    assert await _poll(hass, wide_entry, A, A_WATCH) == ("RED-A", None)
    assert await _poll(hass, wide_entry, A) == ("RED-A", None)
    assert _titles(calls) == ["EMERGENCY WARNING"], _messages(calls)


@pytest.mark.parametrize("mode", MODES)
async def test_person_moving_in_and_out_and_losing_gps(
    hass: HomeAssistant, person_entry: MockConfigEntry, client: MagicMock, mode: str | None
) -> None:
    home = {"latitude": HOME_LAT, "longitude": HOME_LON}
    away = {"latitude": HOME_LAT - 0.2, "longitude": HOME_LON}
    hass.states.async_set("person.dad", "home", home)
    await _start(hass, person_entry, client, _response())
    calls = await _setup_tiered(hass, person_entry, mode)
    assert await _poll(hass, person_entry, A_COVERING) == ("RED-A", 1)
    hass.states.async_set("person.dad", "unknown", {})
    await _poll(hass, person_entry, A_COVERING)
    hass.states.async_set("person.dad", "home", home)
    assert await _poll(hass, person_entry, A_COVERING) == ("RED-A", None)
    hass.states.async_set("person.dad", "not_home", away)
    await _poll(hass, person_entry, A_COVERING)
    hass.states.async_set("person.dad", "home", home)
    # Back inside after a delivered exit is a new coverage notice (#293): sent
    # once. GPS loss and the return of the same fix send nothing.
    assert await _poll(hass, person_entry, A_COVERING) == ("RED-A", 2)
    assert await _poll(hass, person_entry, A_COVERING) == ("RED-A", 2)
    assert _titles(calls) == ["EMERGENCY WARNING"] * 2, _messages(calls)
    assert all("includes your location" in text for _, text in _messages(calls))


# -------------------- other integration versions (hand-set) --------------------


@pytest.mark.parametrize("mode", MODES)
async def test_older_integration_without_notice_id_keeps_tier_changes(
    hass: HomeAssistant, mode: str | None
) -> None:
    """v0.4.12 to v0.4.55 publish no notice_id: behave as the old blueprint did."""
    _publish(hass, "8.0", None)
    calls = await _setup_on_sensor(hass, mode)
    for record in (
        _old_record("A", "Advice"),
        _old_record("A", "Advice"),
        _old_record("A", "Emergency Warning"),
        _old_record("B", "Emergency Warning"),  # old integration cannot tell: unchanged gap
        _old_record("B", None),
        _old_record("B", "Emergency Warning"),
    ):
        _publish(hass, "8.0", record)
        await hass.async_block_till_done()
    _publish(hass, "unavailable", None)
    await hass.async_block_till_done()
    assert _titles(calls) == ["Emergency Advice", "EMERGENCY WARNING", "EMERGENCY WARNING"]


@pytest.mark.parametrize("mode", MODES)
async def test_attribute_only_change_with_equal_state_triggers(
    hass: HomeAssistant, mode: str | None
) -> None:
    """The attribute trigger fires even when the sensor's distance state is equal."""
    _publish(hass, "8.0", _record("A", "Emergency Warning", notice=1))
    calls = await _setup_on_sensor(hass, mode)
    _publish(hass, "8.0", _record("B", "Emergency Warning", notice=2))
    await hass.async_block_till_done()
    _publish(hass, "8.0", {**_record("B", "Emergency Warning", notice=2), "distance_km": 7.9})
    await hass.async_block_till_done()
    assert _titles(calls) == ["EMERGENCY WARNING"]
    assert "Fire B" in _messages(calls)[0][1]


@pytest.mark.parametrize("mode", MODES)
async def test_never_goes_silent_after_unusual_sequences(
    hass: HomeAssistant, mode: str | None
) -> None:
    """No armed state: after untiered, null, missing and unavailable, new numbers still send."""
    _publish(hass, "8.0", None)
    calls = await _setup_on_sensor(hass, mode)
    steps: list[tuple[str, dict[str, object] | None]] = [
        ("8.0", _record("A", "Emergency Warning", notice=1)),
        ("unavailable", None),
        ("8.0", _record("A", "Emergency Warning", notice=None)),
        ("8.0", _record("H", None, notice=None)),
        ("unknown", None),
        ("8.0", {**_record("A", "Emergency Warning", notice=1), "headline": "Fire A"}),
        ("8.0", _record("B", "Emergency Warning", notice=1)),
        ("8.0", _record("C", "Watch and Act", notice=7)),
        ("8.0", _record("C", "Watch and Act", notice=7)),
        ("8.0", _record("D", "Bogus", notice=8)),
        ("8.0", _record("E", "Advice", notice=9)),
    ]
    for state, record in steps:
        _publish(hass, state, record)
        await hass.async_block_till_done()
    # A reused number after an outage (1 for A again) stays silent only when
    # the ID also matches the previous state; B with number 1 is a new warning.
    assert _titles(calls) == [
        "EMERGENCY WARNING",
        "EMERGENCY WARNING",
        "EMERGENCY WARNING",
        "WATCH AND ACT",
        "Emergency Advice",
    ], _messages(calls)


def _install_tiered(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, object]:
    """Install the shipped file and return a saved automation's blueprint reference."""
    path = "synthetic/abc_emergency_tiered_notifications.yaml"
    destination = Path(hass.config.path("blueprints", "automation", path))
    destination.parent.mkdir(parents=True, exist_ok=True)
    blueprint = yaml_util.load_yaml_dict(BLUEPRINTS / TIERED)
    # Route the device action to the captured service; the logic is untouched.
    blueprint["action"] = _capture_device_notify(blueprint["action"])
    destination.write_text(yaml_util.dump(blueprint))
    return {
        "path": path,
        "input": {
            "advice_sensor": _entity(hass, entry, "binary_sensor", "advice"),
            "watch_and_act_sensor": _entity(hass, entry, "binary_sensor", "watch_and_act"),
            "emergency_warning_sensor": _entity(hass, entry, "binary_sensor", "emergency_warning"),
            "nearest_incident_sensor": _entity(hass, entry, "sensor", "nearest_incident"),
            "notify_device": "test-device",
        },
    }


async def test_tiered_trace_default_and_override(
    hass: HomeAssistant, person_entry: MockConfigEntry, client: MagicMock
) -> None:
    """Only the opted-in copy retains the unselected Person warning in its trace."""
    hass.states.async_set("person.dad", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    await _start(hass, person_entry, client, _response())
    calls = async_mock_service(hass, "test", "notify")
    reference = _install_tiered(hass, person_entry)
    private = {"id": "private", "alias": "Private", "use_blueprint": reference}
    debug = {
        "id": "debug",
        "alias": "Debug",
        "use_blueprint": reference,
        "trace": {"stored_traces": 1},
    }
    assert await async_setup_component(hass, "automation", {"automation": [private, debug]})
    await hass.async_block_till_done()
    assert await _poll(hass, person_entry, A_COVERING, B_WATCH) == ("RED-A", 1)
    deliveries: dict[str, list[ServiceCall]] = {"automation.private": [], "automation.debug": []}
    for call in calls:
        origin = call.context.origin_event
        assert origin is not None
        deliveries[origin.data["entity_id"]].append(call)
    primary, secondary = deliveries["automation.private"]
    assert _titles([primary, secondary]) == ["EMERGENCY WARNING", "WATCH AND ACT"]
    assert "Fire A" in primary.data["message"] and "Fire B" in secondary.data["message"]
    assert [call.data for call in deliveries["automation.debug"]] == [primary.data, secondary.data]
    owner = hass.data[DOMAIN][person_entry.entry_id]
    assert set(owner.handoffs.sent) == {(entity, n) for entity in deliveries for n in (1, 2)}
    assert not await async_list_traces(hass, "automation", "automation.private")
    (trace,) = await async_list_traces(hass, "automation", "automation.debug")
    record = await async_get_trace(hass, "automation.debug", trace["run_id"])
    steps = json.loads(json.dumps(record["trace"], cls=ExtendedJSONEncoder))
    assert any(
        incident["id"] == "RED-B" and incident["distance_km"] > 0
        for step in steps.values()
        for item in step
        for incident in item.get("changed_variables", {}).get("receipt", {}).get("records", [])
    )
    assert await _poll(hass, person_entry, A_COVERING, B_WATCH) == ("RED-A", 1)
    assert len(calls) == 4
    assert set(owner.handoffs.sent) == {(entity, n) for entity in deliveries for n in (1, 2)}


async def test_existing_use_blueprint_automation_keeps_its_inputs(
    hass: HomeAssistant, zone_entry: MockConfigEntry, client: MagicMock
) -> None:
    """An automation saved from the old blueprint loads the new file unchanged."""
    await _start(hass, zone_entry, client, _response())
    calls = async_mock_service(hass, "test", "notify")
    automation = {
        "id": "saved_tiered",
        "alias": "Saved tiered",
        "use_blueprint": _install_tiered(hass, zone_entry),
    }
    assert await async_setup_component(hass, "automation", {"automation": [automation]})
    await hass.async_block_till_done()
    saved = hass.states.get("automation.saved_tiered")
    assert saved is not None and saved.state == "on"
    assert await _poll(hass, zone_entry, A) == ("RED-A", 1)
    assert await _poll(hass, zone_entry, B) == ("RED-B", 2)
    assert await _poll(hass, zone_entry, B) == ("RED-B", 2)
    assert len(calls) == 2


async def test_blueprint_imports_with_this_core_schema(hass: HomeAssistant) -> None:
    """The blueprint and an automation made from it validate on every supported Core."""
    from homeassistant.components.automation.config import async_validate_config_item
    from homeassistant.components.blueprint import models
    from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA

    data = yaml_util.load_yaml_dict(BLUEPRINTS / TIERED)
    blueprint = models.Blueprint(
        data, expected_domain="automation", path=TIERED, schema=BLUEPRINT_SCHEMA
    )
    assert set(blueprint.inputs) == {
        "advice_sensor",
        "watch_and_act_sensor",
        "emergency_warning_sensor",
        "nearest_incident_sensor",
        "notify_device",
    }
    config = _automation_from_blueprint(
        TIERED,
        {
            "advice_sensor": "binary_sensor.a",
            "watch_and_act_sensor": "binary_sensor.b",
            "emergency_warning_sensor": "binary_sensor.c",
            "nearest_incident_sensor": "sensor.d",
            "notify_device": "test-device",
        },
        None,
    )
    assert await async_validate_config_item(hass, "tiered", config) is not None
