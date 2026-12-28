"""What Recorder keeps about the Data Check entity (#253), from a real database."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Generator

import pytest
from homeassistant.components.recorder import Recorder, get_instance
from homeassistant.components.recorder.db_schema import StateAttributes, States, StatesMeta
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import select

from custom_components.abcemergency.const import INSTANCE_TYPE_PERSON, INSTANCE_TYPE_ZONE

from .test_issue253_data_check import (
    AUCKLAND,
    SYDNEY,
    Feed,
    _entry,
    _find,
    _place,
    _refresh,
    _response,
    _setup,
)
from .test_issue253_data_check import feed as feed


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: object, enable_custom_integrations: None
) -> Generator[None]:
    """Start the recorder before ``hass``, which the shared fixture would not."""
    yield


def _rows(hass: HomeAssistant, entity_id: str) -> list[tuple[str | None, dict[str, object]]]:
    with get_instance(hass).get_session() as session:
        rows = session.execute(
            select(States.state, StateAttributes.shared_attrs)
            .select_from(States)
            .join(StatesMeta, States.metadata_id == StatesMeta.metadata_id)
            .outerjoin(StateAttributes, States.attributes_id == StateAttributes.attributes_id)
            .where(StatesMeta.entity_id == entity_id)
            .order_by(States.state_id)
        ).all()
    return [(state, json.loads(attributes or "{}")) for state, attributes in rows]


async def test_person_history_does_not_say_why_the_location_was_not_checked(
    hass: HomeAssistant, recorder_mock: Recorder, feed: Feed
) -> None:
    """History keeps one shared state. The reason and the name stay live only."""
    _place(hass, SYDNEY)
    entry = _entry(INSTANCE_TYPE_PERSON)
    await _setup(hass, entry)
    for position in (None, SYDNEY, AUCKLAND, SYDNEY):
        _place(hass, position)
        await _refresh(hass, entry)
        await async_wait_recording_done(hass)
    entity_id = _find(hass, entry, "data_check").entity_id
    warning_id = _find(hass, entry, "warning_state").entity_id
    rows = await hass.async_add_executor_job(_rows, hass, entity_id)
    kept = [
        state for index, (state, _) in enumerate(rows) if not index or rows[index - 1][0] != state
    ]
    assert kept == [
        "starting",
        "complete",
        "location_not_checked",
        "complete",
        "location_not_checked",
        "complete",
    ]
    text = json.dumps(rows)
    for private in ("outside", "no_location", "reason", "friendly_name", "Alex", "options"):
        assert private not in text
    lost, away = [attributes for state, attributes in rows if state == "location_not_checked"]
    assert lost == away

    # The shipped warning_state history already separates the two cases.
    shipped = await hass.async_add_executor_job(_rows, hass, warning_id)
    unknown = [
        (attributes["location_available"], attributes["feed_complete"])
        for state, attributes in shipped
        if state == "unknown"
    ]
    assert unknown == [(False, False), (True, False)]


async def test_startup_history_has_no_gap_and_no_options(
    hass: HomeAssistant, recorder_mock: Recorder, feed: Feed
) -> None:
    """The step from the early state to the real entity is not a removal."""
    entry = _entry(INSTANCE_TYPE_ZONE)
    feed.gate = asyncio.Event()
    feed.answers["nsw"] = _response()
    entry.add_to_hass(hass)
    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    while not feed.calls:
        await asyncio.sleep(0)
    feed.gate.set()
    assert await setup
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    entity_id = _find(hass, entry, "data_check").entity_id
    rows = await hass.async_add_executor_job(_rows, hass, entity_id)
    assert {state for state, _ in rows} == {"starting", "complete"}
    assert len(rows) <= 3
    assert "options" not in json.dumps(rows)
