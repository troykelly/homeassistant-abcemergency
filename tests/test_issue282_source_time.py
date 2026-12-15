from __future__ import annotations

import json
from collections.abc import Generator
from unittest.mock import patch

import pytest
from homeassistant.helpers.template import Template
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import DOMAIN
from custom_components.abcemergency.diagnostics import async_get_config_entry_diagnostics
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

MISSING = object()
NO_WRAPPER = object()
CURRENT = "2026-12-15T19:30:00+11:00"
OLD = "2026-12-15T15:00:00+11:00"
EVENTS = (
    "abc_emergency_new_incident",
    "abc_emergency_entered_polygon",
    "abc_emergency_exited_polygon",
    "abc_emergency_severity_changed",
)


def emergency(name: str, update: object, tier: str = "Emergency") -> dict[str, object]:
    warning: dict[str, object] = {
        "id": name,
        "headline": "Synthetic " + name,
        "to": "/emergency/warning/" + name,
        "alertLevelInfoPrepared": {
            "text": tier,
            "level": "extreme" if tier == "Emergency" else "severe",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bush Fire", "status": "Active", "source": "Synthetic"},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[151, -33.7], [151.5, -33.7], [151.5, -34], [151, -34], [151, -33.7]]],
        },
    }
    if update is NO_WRAPPER:
        return warning
    timestamp: dict[str, object] = {"date": CURRENT, "formattedTime": "7:30pm AEDT"}
    if update is not MISSING:
        timestamp["updatedTime"] = update
    warning["emergencyTimestampPrepared"] = timestamp
    return warning


class Feed:
    request_scope = "review-only-synthetic"

    def __init__(self) -> None:
        self.items: list[dict[str, object]] = []
        self.failed: set[str] = set()

    async def async_get_emergencies_by_state(self, state: str) -> dict[str, object]:
        if state in self.failed:
            raise ABCEmergencyConnectionError("Synthetic failure")
        emergencies = self.items if state == "nsw" else []
        return {
            "stateName": state,
            "emergencies": emergencies,
            "features": [],
            "mapBound": [[149, -36], [153, -32]],
            "incidentsNumber": len(emergencies),
            "stateCount": len(emergencies),
        }


@pytest.fixture
def feed(monkeypatch) -> Generator[Feed]:
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda *_: ["nsw", "qld"],
    )
    fake = Feed()
    with patch("custom_components.abcemergency.ABCEmergencyClient", return_value=fake):
        yield fake


async def setup(hass, mock_config_entry_data_zone):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=mock_config_entry_data_zone,
        version=3,
        title="ABC Emergency (Home)",
        unique_id="review-282",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def geo(hass, name):
    return next(
        state
        for state in hass.states.async_all("geo_location")
        if state.attributes.get("incident_id") == name or state.entity_id.endswith("_" + name)
    )


@pytest.mark.parametrize(
    ("update", "expected"),
    [
        (MISSING, "unknown"),
        (NO_WRAPPER, "unknown"),
        (None, "unknown"),
        ("not-a-time", "unknown"),
        (42, "unknown"),
        ([], "unknown"),
        ("10000-01-01T00:00:00Z", "unknown"),
        (CURRENT, "current"),
        (OLD, "stale"),
        ("2026-12-15T08:30:00", "unknown"),
        ("2026-12-15", "unknown"),
        ("2027-12-15T08:30:00+00:00", "unknown"),
        ("0001-01-01T00:00:00+01:00", "unknown"),
        ("9999-12-31T23:59:59-01:00", "unknown"),
        ("2026-12-15\x0008:30:00+00:00", "unknown"),
        ("2026-12-15\ud80008:30:00+00:00", "unknown"),
        ("2026-12-15T08:30:00+00:60", "unknown"),
        ("2026-12-15T08:30:00-00:60", "unknown"),
    ],
    ids=[
        "missing",
        "missing-wrapper",
        "null",
        "invalid",
        "number",
        "array",
        "invalid-year",
        "offset-current",
        "offset-old",
        "naive",
        "date-only",
        "future",
        "utc-underflow",
        "utc-overflow",
        "nul-separator",
        "surrogate-separator",
        "offset-plus-60",
        "offset-minus-60",
    ],
)
async def test_source_time(hass, feed, mock_config_entry_data_zone, freezer, update, expected):
    freezer.move_to("2026-12-15 08:30:00+00:00")
    feed.items = [emergency("subject", update), emergency("control", OLD, "Watch and Act")]
    entry = await setup(hass, mock_config_entry_data_zone)
    marker = geo(hass, "subject")
    assert len(hass.states.async_all("geo_location")) == 2
    assert hass.states.get("binary_sensor.abc_emergency_home_emergency_warning").state == "on"
    assert marker.attributes["warning_freshness"] == expected, repr(dict(marker.attributes))
    if expected == "unknown":
        assert marker.attributes["updated"] is None
        assert marker.attributes["warning_age_text"] is None
        assert marker.attributes["warning_status"] == "unknown"
    else:
        assert marker.attributes["updated"] == update
        assert marker.attributes["warning_age_seconds"] == (0 if expected == "current" else 16200)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert json.dumps(diagnostics)
    assert "Synthetic subject" not in json.dumps(diagnostics)


async def test_refresh_lifecycle(hass, feed, mock_config_entry_data_zone, freezer):
    freezer.move_to("2026-12-15 08:30:00+00:00")
    events = []
    for event in (*EVENTS, "abc_emergency_inside_polygon"):
        hass.bus.async_listen(event, events.append)
    feed.items = [emergency("first", CURRENT)]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert not events
    assert geo(hass, "first").attributes["updated"] == CURRENT
    coordinator = hass.data[DOMAIN][entry.entry_id]

    async def poll():
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert coordinator.last_update_success

    freezer.move_to("2026-12-15 08:35:00+00:00")
    feed.items = [emergency("first", None)]
    await poll()
    assert not {event.event_type for event in events}.intersection(EVENTS)
    assert geo(hass, "first").attributes["updated"] is None
    assert hass.states.get("binary_sensor.abc_emergency_home_emergency_warning").state == "on"

    freezer.move_to("2026-12-15 08:40:00+00:00")
    feed.items += [emergency("second", MISSING)]
    feed.failed.add("qld")
    await poll()
    assert coordinator.data.feed_incomplete
    matches = [
        event
        for event in events
        if event.event_type in EVENTS and event.data["incident_id"] == "second"
    ]
    assert {event.event_type for event in matches} == {
        "abc_emergency_new_incident",
        "abc_emergency_entered_polygon",
    }
    assert all(event.data["updated"] is None for event in matches)
    assert not any(event.event_type == "abc_emergency_exited_polygon" for event in events)
    marker = geo(hass, "second")
    result = Template(
        "{{ as_timestamp(state_attr(e, 'updated'), default='unavailable') }}", hass
    ).async_render({"e": marker.entity_id})
    assert result == "unavailable"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert geo(hass, "first").attributes["updated"] is None
    assert geo(hass, "second").attributes["updated"] is None
    assert [
        event
        for event in events
        if event.event_type in EVENTS and event.data["incident_id"] == "second"
    ] == matches


async def test_out_of_range_poll_does_not_hide_other_warning(
    hass, feed, mock_config_entry_data_zone, freezer
):
    freezer.move_to("2026-12-15 08:30:00+00:00")
    feed.items = [emergency("first", CURRENT)]
    entry = await setup(hass, mock_config_entry_data_zone)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    freezer.move_to("2026-12-15 08:35:00+00:00")
    feed.items = [emergency("first", "0001-01-01T00:00:00+01:00"), emergency("second", OLD)]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.last_update_success
    assert geo(hass, "second").attributes["alert_text"] == "Emergency Warning"
    assert geo(hass, "first").attributes["updated"] is None
