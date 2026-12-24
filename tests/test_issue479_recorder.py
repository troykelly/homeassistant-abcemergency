"""Keep the #479 notice times of a Person entry out of Recorder (real database).

An exact source time can identify a public warning, and so show where the
person was. ``updated`` is kept out of Person marker history and Person event
payloads for this reason; ``notice_effective`` and ``notice_sent`` follow it.
"""

from __future__ import annotations

import json
from collections.abc import Generator
from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder, get_instance
from homeassistant.components.recorder.db_schema import (
    EventData,
    Events,
    EventTypes,
    StateAttributes,
    States,
    StatesMeta,
)
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import select

from custom_components.abcemergency.const import CONF_PERSON_ENTITY_ID, DOMAIN

from .test_issue479_notice_times import (
    FUTURE,
    NOW,
    SENT,
    TIME_KEYS,
    Feed,
    _card,
    _entry,
    _feature,
    _poll,
)
from .test_issue479_notice_times import feed as feed


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: object, enable_custom_integrations: None
) -> Generator[None]:
    """Start the recorder before ``hass``, which the shared fixture would not."""
    yield


def _stored_rows(hass: HomeAssistant) -> tuple[dict[str, list[dict[str, object]]], list[object]]:
    """Read state attributes and integration events from Recorder's database."""
    with get_instance(hass).get_session() as session:
        states = session.execute(
            select(StatesMeta.entity_id, StateAttributes.shared_attrs)
            .select_from(States)
            .join(StatesMeta, States.metadata_id == StatesMeta.metadata_id)
            .outerjoin(StateAttributes, States.attributes_id == StateAttributes.attributes_id)
        ).all()
        events = session.execute(
            select(EventTypes.event_type, EventData.shared_data)
            .select_from(Events)
            .join(EventTypes, Events.event_type_id == EventTypes.event_type_id)
            .join(EventData, Events.data_id == EventData.data_id)
            .where(EventTypes.event_type.like("abc_emergency_%"))
        ).all()
    rows: dict[str, list[dict[str, object]]] = {}
    for entity_id, attributes in states:
        rows.setdefault(entity_id, []).append(json.loads(attributes or "{}"))
    return rows, [(name, json.loads(data)) for name, data in events]


async def test_person_times_stay_out_of_recorder(
    hass: HomeAssistant,
    recorder_mock: Recorder,
    feed: Feed,
    freezer: FrozenDateTimeFactory,
    mock_config_entry_data_person: dict[str, object],
    mock_config_entry_data_zone: dict[str, object],
) -> None:
    """Person markers and events never store the times; Zone history keeps them."""
    freezer.move_to(NOW)
    feed.by_state["nsw"] = ([_card("PRIV")], [_feature("PRIV", FUTURE, SENT)])
    person = MockConfigEntry(
        domain=DOMAIN,
        data={**mock_config_entry_data_person, CONF_PERSON_ENTITY_ID: "person.alex"},
        title="ABC Emergency (Alex)",
        unique_id="privacy-479-person",
        version=3,
    )
    zone = _entry(hass, mock_config_entry_data_zone)
    hass.states.async_set("person.alex", "not_home", {"latitude": -33.86, "longitude": 151.2})
    person.add_to_hass(hass)
    assert await hass.config_entries.async_setup(zone.entry_id)
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=5))
    for entry in (zone, person):
        await _poll(hass, entry)
    await async_wait_recording_done(hass)
    markers = {
        state.entity_id: state.attributes
        for state in hass.states.async_all("geo_location")
        if state.entity_id.endswith("_priv")
    }
    person_marker = next(key for key in markers if "_alex_" in key or "_john_" in key)
    zone_marker = next(key for key in markers if "_home_" in key)
    for live in markers.values():
        assert (live["notice_effective"], live["notice_sent"]) == (FUTURE, SENT)
    nearest = hass.states.get("sensor.abc_emergency_john_nearest_incident")
    assert nearest is not None
    assert nearest.attributes["notification_incident"]["notice_effective"] == FUTURE
    rows, events = await hass.async_add_executor_job(_stored_rows, hass)

    text = json.dumps(rows) + json.dumps(events)
    assert rows[zone_marker] and rows[person_marker]
    assert any(row.get("notice_effective") == FUTURE for row in rows[zone_marker])
    assert all(TIME_KEYS.isdisjoint(row) for row in rows[person_marker])
    # No Person row of any entity, nor any nested incident list, keeps them.
    for entity_id, entity_rows in rows.items():
        if "_john_" in entity_id:
            assert FUTURE not in json.dumps(entity_rows), entity_id
            assert SENT not in json.dumps(entity_rows), entity_id
    person_events = [data for _, data in events if data.get("instance_type") == "person"]
    zone_events = [data for _, data in events if data.get("instance_type") == "zone"]
    assert person_events and zone_events
    assert all(
        (data["notice_effective"], data["notice_sent"]) == (None, None) for data in person_events
    )
    assert all(
        (data["notice_effective"], data["notice_sent"]) == (FUTURE, SENT) for data in zone_events
    )
    assert text.count(FUTURE) >= 1
