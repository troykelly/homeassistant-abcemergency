"""Expose the feed's ``effective`` and ``sent`` times on each incident (#479).

``effective`` is when the notice takes effect according to the source, not when
the hazard starts. A future ``effective`` time is normal (14 to 19 hours ahead in
the issue's evidence) and must never make anything quieter, later or hidden.
Synthetic data only.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant import loader
from homeassistant.core import Event, HomeAssistant, callback
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_test_home_assistant,
)

from custom_components.abcemergency.const import DOMAIN
from custom_components.abcemergency.diagnostics import async_get_config_entry_diagnostics
from custom_components.abcemergency.warning_levels import (
    MAX_FUTURE_SKEW,
    parse_source_time,
    parse_source_updated,
)

NOW = "2026-12-24 00:05:00+00:00"  # 11:05 AEDT, as in the issue's evidence
UPDATED = "2026-12-24T11:00:00+11:00"
SENT = "2026-12-24T10:59:56+11:00"
FUTURE = "2026-12-25T06:00:00+11:00"  # 19 hours ahead of NOW
PAST = "2026-12-24T10:59:52+11:00"  # 4 seconds before SENT
MISSING = object()
EVENT_NAMES = (
    "new_incident",
    "new_bushfire",
    "entered_polygon",
    "inside_polygon",
    "containment_severity_changed",
    "exited_polygon",
)
TIME_KEYS = frozenset({"notice_effective", "notice_sent"})
RING = [[151, -33.7], [151.5, -33.7], [151.5, -34], [151, -34], [151, -33.7]]


def _card(incident_id: str, tier: str = "Advice") -> dict[str, object]:
    return {
        "id": incident_id,
        "headline": "Synthetic " + incident_id,
        "to": "/emergency/warning/" + incident_id,
        "alertLevelInfoPrepared": {
            "text": tier,
            "level": {"Advice": "moderate", "Watch and Act": "severe"}[tier],
        },
        "emergencyTimestampPrepared": {"updatedTime": UPDATED},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bush Fire", "status": "Active", "source": "Synthetic"},
        "geometry": {"type": "Polygon", "coordinates": [RING]},
    }


def _feature(
    incident_id: str,
    effective: object = PAST,
    sent: object = SENT,
    geometry: dict[str, object] | None = None,
) -> dict[str, object]:
    properties: dict[str, object] = {"id": incident_id, "areaDesc": "Synthetic area"}
    if effective is not MISSING:
        properties["effective"] = effective
    if sent is not MISSING:
        properties["sent"] = sent
    return {
        "type": "Feature",
        "id": incident_id,
        "geometry": geometry or {"type": "Point", "coordinates": [151.25, -33.85]},
        "properties": properties,
    }


class Feed:
    """Synthetic ABC API; each state has its own cards and features."""

    request_scope = "synthetic-479"

    def __init__(self) -> None:
        self.by_state: dict[str, tuple[list[object], list[object]]] = {}

    async def async_get_emergencies_by_state(self, state: str) -> dict[str, object]:
        cards, features = self.by_state.get(state, ([], []))
        return {
            "stateName": state,
            "emergencies": cards,
            "features": features,
            "mapBound": [[149, -36], [153, -32]],
            "incidentsNumber": len(cards),
            "stateCount": len(cards),
        }


@pytest.fixture
def feed(monkeypatch: pytest.MonkeyPatch) -> Generator[Feed]:
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda *_: ["nsw", "qld"],
    )
    fake = Feed()
    with patch("custom_components.abcemergency.ABCEmergencyClient", return_value=fake):
        yield fake


def _capture(events: list[Event]) -> Callable[[Event], None]:
    """Keep publish order; a plain function would run in a thread."""

    @callback
    def capture(event: Event) -> None:
        events.append(event)

    return capture


def _entry(hass: HomeAssistant, data: dict[str, object]) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        version=3,
        title="ABC Emergency (Home)",
        unique_id="review-479",
        entry_id="entry_479",
    )
    entry.add_to_hass(hass)
    return entry


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.last_update_success


def _marker(hass: HomeAssistant, incident_id: str) -> dict[str, object]:
    return dict(
        next(
            state.attributes
            for state in hass.states.async_all("geo_location")
            if state.entity_id.endswith("_" + incident_id.lower())
        )
    )


def _without_times(value: object) -> object:
    """Drop only the new keys, recursively, so everything else is compared."""
    if isinstance(value, dict):
        return {k: _without_times(v) for k, v in value.items() if k not in TIME_KEYS}
    if isinstance(value, list | tuple):
        return [_without_times(v) for v in value]
    return value


def _snapshot(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, object]:
    data = hass.data[DOMAIN][entry.entry_id].data

    def stable_attributes(attributes: dict[str, object]) -> object:
        # Compare the publication sequence, not the distinct entry epoch.
        if isinstance(token := attributes.get("handoff_id"), str):
            epoch, sequence = token.split(":")
            assert len(epoch) == 32 and epoch.isalnum() and sequence.isdecimal()
            attributes["handoff_id"] = sequence
        return _without_times(attributes)

    states = {
        state.entity_id: (state.state, stable_attributes(dict(state.attributes)))
        for state in hass.states.async_all()
        if "abc_emergency_home" in state.entity_id
    }
    record = data.notification_incident
    return {
        "states": states,
        "data": (
            data.total_count,
            data.nearby_count,
            data.nearest_distance_km,
            data.nearest_incident.id if data.nearest_incident else None,
            data.highest_alert_level,
            data.highest_official_warning_tier,
            data.highest_hazard_severity,
            dict(data.incidents_by_type),
            [incident.id for incident in data.incidents],
            [incident.id for incident in data.containing_incidents],
            data.inside_polygon,
            data.inside_emergency_warning,
            data.inside_watch_and_act,
            data.inside_advice,
            data.highest_containing_official_warning_tier,
            (record.id, record.official_warning_tier, record.notice_id) if record else None,
            [(i.warning_freshness, i.warning_age_seconds) for i in data.incidents],
            data.feed_incomplete,
            data.malformed_feed,
            data.source_conflict,
            data.ambiguous_ids,
            data.alert_unclassified,
        ),
    }


def test_effective_parser_accepts_future_notice_and_keeps_strict_grammar() -> None:
    """The strict grammar applies, but not the future-skew limit for ``updated``."""
    now = datetime(2026, 12, 24, 0, 5, tzinfo=UTC)
    future = parse_source_time(FUTURE)
    assert future is not None and future.utcoffset() == timedelta(hours=11)
    assert future - now > MAX_FUTURE_SKEW
    assert future.isoformat() == FUTURE
    # The source update time keeps its existing future limit.
    assert parse_source_updated(FUTURE, now) is None
    for bad in (
        None,
        42,
        [],
        "",
        "not-a-time",
        "2026-12-25T06:00:00",  # no zone: ambiguous
        "2026-12-25",
        "2026-12-25T06:00:00+00:60",
        "2026-12-25\x0006:00:00+11:00",
        "0001-01-01T00:00:00+01:00",
        "10000-01-01T00:00:00Z",
    ):
        assert parse_source_time(bad) is None, bad


@pytest.mark.parametrize(
    ("effective", "sent", "expected_effective", "expected_sent"),
    [
        (FUTURE, SENT, FUTURE, SENT),
        (PAST, SENT, PAST, SENT),
        (MISSING, MISSING, None, None),
        (None, None, None, None),
        ("2026-12-25T06:00:00", "2026-12-24", None, None),
        (42, ["x"], None, None),
        # A sent time beyond the allowed clock skew is not trusted.
        (FUTURE, FUTURE, FUTURE, None),
    ],
    ids=["future", "past", "missing", "null", "naive", "wrong-type", "future-sent"],
)
async def test_times_appear_on_each_incident_view(
    hass: HomeAssistant,
    feed: Feed,
    freezer,
    mock_config_entry_data_zone: dict[str, object],
    effective: object,
    sent: object,
    expected_effective: str | None,
    expected_sent: str | None,
) -> None:
    """Marker, incident lists, the notification record and events carry the times."""
    freezer.move_to(NOW)
    events: list[Event] = []
    for name in EVENT_NAMES:
        hass.bus.async_listen(f"abc_emergency_{name}", _capture(events))
    entry = _entry(hass, mock_config_entry_data_zone)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    feed.by_state["nsw"] = ([_card("W479")], [_feature("W479", effective, sent)])
    await _poll(hass, entry)

    expected = {"notice_effective": expected_effective, "notice_sent": expected_sent}
    marker = _marker(hass, "W479")
    assert {key: marker[key] for key in TIME_KEYS} == expected
    total = hass.states.get("sensor.abc_emergency_home_total_incidents")
    assert total is not None
    assert {key: total.attributes["incidents"][0][key] for key in TIME_KEYS} == expected
    for binary in ("inside_emergency_zone", "inside_advice_zone"):
        state = hass.states.get(f"binary_sensor.abc_emergency_home_{binary}")
        assert state is not None and state.state == "on"
        assert {key: state.attributes["incidents"][0][key] for key in TIME_KEYS} == expected
    nearest = hass.states.get("sensor.abc_emergency_home_nearest_incident")
    assert nearest is not None
    record = nearest.attributes["notification_incident"]
    assert record["id"] == "W479"
    assert {key: record[key] for key in TIME_KEYS} == expected
    published = {event.event_type for event in events}
    assert {"abc_emergency_new_incident", "abc_emergency_entered_polygon"} <= published
    for event in events:
        assert {key: event.data[key] for key in TIME_KEYS} == expected, event.event_type

    # Diagnostics never carry the source times.
    dump = json.dumps(await async_get_config_entry_diagnostics(hass, entry), default=str)
    for value in (FUTURE, PAST, SENT, "2026-12-25T06:00:00", "2026-12-24T23:59:56"):
        assert value not in dump
        assert value.replace("+11:00", "") not in dump


async def _run_guard_scenario(
    hass: HomeAssistant,
    feed: Feed,
    freezer: FrozenDateTimeFactory,
    data: dict[str, object],
    effective: object,
) -> list[object]:
    """Enter, raise and leave one warning in a fresh Home Assistant instance."""
    freezer.move_to(NOW)
    events: list[Event] = []
    for name in EVENT_NAMES:
        hass.bus.async_listen(f"abc_emergency_{name}", _capture(events))
    entry = _entry(hass, data)
    feed.by_state.clear()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    run: list[object] = []
    published: list[object] = []
    stages = [
        [("W479", "Advice"), ("OTHER", "Advice")],
        [("W479", "Watch and Act"), ("OTHER", "Advice")],
        [("OTHER", "Advice")],
    ]
    for stage in stages:
        freezer.tick(timedelta(minutes=5))
        feed.by_state["nsw"] = (
            [_card(incident_id, tier) for incident_id, tier in stage],
            [
                _feature(incident_id, effective if incident_id == "W479" else PAST)
                for incident_id, _ in stage
            ],
        )
        await _poll(hass, entry)
        run.append(_snapshot(hass, entry))
        if any(incident_id == "W479" for incident_id, _ in stage):
            published.append(_marker(hass, "W479").get("notice_effective", MISSING))
    run.append([(event.event_type, _without_times(dict(event.data))) for event in events])
    run.append(published)
    # Removal also deletes the seen-incident file, so the next run starts clean.
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    return run


@pytest.mark.parametrize(
    "effective",
    [FUTURE, PAST, None, "2026-12-25T06:00:00", 42],
    ids=["future", "past", "null", "naive", "wrong-type"],
)
async def test_effective_time_changes_no_existing_result(
    feed: Feed,
    freezer: FrozenDateTimeFactory,
    mock_config_entry_data_zone: dict[str, object],
    effective: object,
) -> None:
    """Future, past, null and malformed ``effective`` match a missing one exactly.

    Every state, attribute (apart from the two new keys), count, tier, selection,
    notice number, freshness, completeness flag and event must be the same.
    """
    runs: list[list[object]] = []
    for value in (MISSING, effective):
        async with async_test_home_assistant() as hass:
            hass.data.pop(loader.DATA_CUSTOM_COMPONENTS)
            runs.append(
                await _run_guard_scenario(hass, feed, freezer, mock_config_entry_data_zone, value)
            )
            await hass.async_stop(force=True)
    *baseline, baseline_published = runs[0]
    *variant, variant_published = runs[1]
    expected = effective if effective in (FUTURE, PAST) else None
    assert baseline_published == [None, None]
    assert variant_published == [expected, expected]
    # The scenario really publishes entry, escalation and exit events.
    event_types = [event_type for event_type, _ in baseline[-1]]
    for name in ("new_incident", "entered_polygon", "containment_severity_changed"):
        assert f"abc_emergency_{name}" in event_types
    assert "abc_emergency_exited_polygon" in event_types
    assert variant == baseline


async def test_disagreeing_duplicate_reports_publish_no_time(
    hass: HomeAssistant,
    feed: Feed,
    freezer,
    mock_config_entry_data_zone: dict[str, object],
) -> None:
    """Two reports of one ID that disagree on a time never choose one."""
    freezer.move_to(NOW)
    entry = _entry(hass, mock_config_entry_data_zone)
    feed.by_state["nsw"] = ([_card("DUP")], [_feature("DUP", FUTURE, SENT)])
    feed.by_state["qld"] = ([_card("DUP")], [_feature("DUP", PAST, SENT)])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    marker = _marker(hass, "DUP")
    # Only the disagreeing time is withheld; the agreeing one is kept.
    assert marker["notice_effective"] is None
    assert marker["notice_sent"] == SENT
    assert marker["alert_text"] == "Advice"
    assert hass.states.get("binary_sensor.abc_emergency_home_inside_advice_zone").state == "on"

    # One report without a time is also a disagreement, in either order.
    for first, second in ((MISSING, FUTURE), (FUTURE, MISSING)):
        feed.by_state["nsw"] = ([_card("DUP")], [_feature("DUP", first, SENT)])
        feed.by_state["qld"] = ([_card("DUP")], [_feature("DUP", second, SENT)])
        await _poll(hass, entry)
        marker = _marker(hass, "DUP")
        assert marker["notice_effective"] is None
        assert marker["notice_sent"] == SENT

    # A disputed sent time, here the same instant in another offset, is withheld
    # on its own; the agreeing effective time is kept.
    feed.by_state["nsw"] = ([_card("DUP")], [_feature("DUP", FUTURE, SENT)])
    feed.by_state["qld"] = ([_card("DUP")], [_feature("DUP", FUTURE, "2026-12-23T23:59:56Z")])
    await _poll(hass, entry)
    marker = _marker(hass, "DUP")
    assert marker["notice_effective"] == FUTURE
    assert marker["notice_sent"] is None

    # Identical repeats are one report and keep their times.
    feed.by_state["qld"] = ([_card("DUP")], [_feature("DUP", FUTURE, SENT)])
    feed.by_state["nsw"] = ([_card("DUP")], [_feature("DUP", FUTURE, SENT)])
    await _poll(hass, entry)
    marker = _marker(hass, "DUP")
    assert marker["notice_effective"] == FUTURE
    assert marker["notice_sent"] == SENT


async def test_split_map_layers(
    hass: HomeAssistant,
    feed: Feed,
    freezer: FrozenDateTimeFactory,
    mock_config_entry_data_zone: dict[str, object],
) -> None:
    """Agreeing Point/area layers keep the times; disagreement is handled as before.

    Layers that differ in any shared property were already conflicting rows
    (#298): neither is used and the check is incomplete. A time is such a
    property, so the existing rule decides; no time is taken from either layer.
    """
    freezer.move_to(NOW)
    area = {"type": "Polygon", "coordinates": [RING]}
    entry = _entry(hass, mock_config_entry_data_zone)
    feed.by_state["nsw"] = (
        [_card("SPLIT")],
        [_feature("SPLIT", FUTURE), _feature("SPLIT", FUTURE, geometry=area)],
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert not coordinator.data.feed_incomplete
    marker = _marker(hass, "SPLIT")
    assert (marker["notice_effective"], marker["notice_sent"]) == (FUTURE, SENT)

    for disputed in ({"effective": PAST}, {"sent": PAST}, {"other": "x"}):
        layer = _feature("SPLIT", FUTURE, geometry=area)
        properties = layer["properties"]
        assert isinstance(properties, dict)
        properties.update(disputed)
        feed.by_state["nsw"] = ([_card("SPLIT")], [_feature("SPLIT", FUTURE), layer])
        await _poll(hass, entry)
        data = coordinator.data
        # The same outcome for a disputed time as for any other shared field.
        assert data.feed_incomplete and data.malformed_feed and data.source_conflict
        # The warning stays: an incomplete check retains the earlier, agreed
        # report whole, with its own times, exactly as it does for ``updated``.
        # Nothing from the disputed layer is published.
        published = {
            (incident.notice_effective, incident.notice_sent)
            for incident in (*data.incidents, *data.containing_incidents)
        }
        assert {(t.isoformat(), u.isoformat()) for t, u in published if t and u} == {(FUTURE, SENT)}
        marker = _marker(hass, "SPLIT")
        assert (marker["notice_effective"], marker["notice_sent"]) == (FUTURE, SENT)
        assert marker["alert_text"] == "Advice"
