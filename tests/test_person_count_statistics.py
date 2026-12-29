"""Recorder and long-term statistics for unknown Person counts (#287).

A real Recorder writes to the test database. Only the ABC client is synthetic.
Statistics skip non-numeric states. The 5-minute period in which a count
becomes unknown keeps the last numeric value; later unknown periods have no
row at all. No 0 is ever compiled for the unknown time, and no statistics
repair issue is raised.
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder, history
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
)

from custom_components.abcemergency.const import DOMAIN

from .test_diagnostics_coverage import (
    LATITUDE,
    LONGITUDE,
    _emergency,
    _load,
    _person_entry,
    _place_person,
    _refresh,
    _response,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: Recorder, enable_custom_integrations: None
) -> Generator[None]:
    """Start the recorder before ``hass``."""
    yield


def _means(
    hass: HomeAssistant, start: datetime, end: datetime, entity_id: str
) -> list[tuple[float, float | None]]:
    rows = statistics_during_period(hass, start, end, {entity_id}, "5minute", None, {"mean"}).get(
        entity_id, []
    )
    return [(row["start"], row.get("mean")) for row in rows]


def _states(hass: HomeAssistant, start: datetime, entity_id: str) -> list[str]:
    found: dict[str, list[State]] = history.state_changes_during_period(
        hass, start, None, entity_id
    )
    return [state.state for state in found.get(entity_id, [])]


async def test_unknown_counts_leave_a_statistics_gap(
    hass: HomeAssistant, recorder_mock: Recorder, freezer: FrozenDateTimeFactory
) -> None:
    """Checked 1, unknown abroad, then a real 0 on return: no fake 0 in between."""
    start = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    freezer.move_to(start)
    entry = _person_entry()
    fetch = AsyncMock(return_value=_response(_emergency()))
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = fetch
        _place_person(hass, LATITUDE, LONGITUDE)
        await _load(hass, entry)
        entity_id = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_bushfires"
        )
        assert entity_id is not None
        assert hass.states.get(entity_id).state == "1"

        freezer.move_to(start + timedelta(minutes=5))
        _place_person(hass, 51.5, -0.12)
        await _refresh(hass, entry)
        assert hass.states.get(entity_id).state == "unknown"

        freezer.move_to(start + timedelta(minutes=15))
        fetch.return_value = _response()
        _place_person(hass, LATITUDE, LONGITUDE)
        await _refresh(hass, entry)
        assert hass.states.get(entity_id).state == "0"

        freezer.move_to(start + timedelta(minutes=21))
        for minutes in (0, 5, 10, 15):
            do_adhoc_statistics(hass, start=start + timedelta(minutes=minutes))
        await async_wait_recording_done(hass)

    means = await recorder_mock.async_add_executor_job(
        _means, hass, start, start + timedelta(minutes=20), entity_id
    )
    recorded = await recorder_mock.async_add_executor_job(
        _states, hass, start - timedelta(seconds=1), entity_id
    )

    # Period 5-10 carries the last numeric value (Core ignores "unknown");
    # period 10-15 is entirely unknown and has no row. Neither is a 0.
    assert means == [
        (start.timestamp(), 1.0),
        ((start + timedelta(minutes=5)).timestamp(), 1.0),
        ((start + timedelta(minutes=15)).timestamp(), 0.0),
    ]
    assert recorded == ["1", "unknown", "0"]
    issues = [
        issue
        for (domain, _), issue in ir.async_get(hass).issues.items()
        if domain == "sensor" and entity_id in (issue.translation_placeholders or {}).values()
    ]
    assert issues == []
