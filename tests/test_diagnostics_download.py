"""The file that Home Assistant really serves for a diagnostics download (issue #253).

These tests cover the ``data`` section, which the integration writes. Newer
Core also appends an ``issues`` section with every repair issue of the domain,
which an integration cannot filter (issue #288). Nothing here claims that
the whole file is free of another entry's details.
"""

from __future__ import annotations

import json
from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.abcemergency.const import CONF_STATE, DOMAIN

EMPTY = {
    "emergencies": [],
    "features": [],
    "mapBound": [[140.0, -38.0], [154.0, -28.0]],
    "stateName": "nsw",
    "incidentsNumber": 0,
    "stateCount": 0,
}


@pytest.fixture(autouse=True)
def fetch() -> Generator[None]:
    """Patch the ABC client with a synthetic fetch."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = AsyncMock(return_value=EMPTY)
        yield


def _migrating_entry() -> MockConfigEntry:
    """A version 2 entry whose migration drops a named zone."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={"states": ["vic"], "zone_name": "Secret Farm", "latitude": -37.1, "longitude": 144.9},
        unique_id="legacy-v2",
        version=2,
    )


def _state_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"instance_type": "state", CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
        version=3,
    )


async def _download(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, entry: MockConfigEntry
) -> str:
    """Return the ``data`` section of the served file."""
    client = await hass_client()
    response = await client.get(f"/api/diagnostics/config_entry/{entry.entry_id}")
    assert response.status == 200
    return json.dumps(json.loads(await response.text())["data"])


async def test_data_of_each_entry_holds_nothing_of_the_other(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    """Neither entry's data names the other entry or its areas."""
    assert await async_setup_component(hass, "diagnostics", {})
    migrated, other = _migrating_entry(), _state_entry()
    for entry in (migrated, other):
        entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    for entry, foreign in ((migrated, other), (other, migrated)):
        data = await _download(hass, hass_client, entry)
        assert "Secret Farm" not in data
        assert foreign.entry_id not in data


async def test_restore_notice_is_stored_with_its_text(hass: HomeAssistant) -> None:
    """The notice survives a restart and a downgrade, which only the registry can give."""
    entry = _migrating_entry()
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"legacy_v2_restore_{entry.entry_id}")
    assert issue is not None
    stored = issue.to_json()

    assert stored["is_persistent"] is True
    assert stored["translation_placeholders"] == {"restore": "zone: Secret Farm"}


async def test_download_holds_no_upstream_label(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    """A hostile event label does not reach the served file."""
    assert await async_setup_component(hass, "diagnostics", {})
    record = {
        "id": "AUREMER-1",
        "headline": "x",
        "to": "/emergency/warning/AUREMER-1",
        "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {"date": "2026-01-27T05:00:00+00:00"},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Wallaby Crescent"},
        "cardBody": {"type": "x", "source": "x"},
        "geometry": {"type": "Point", "coordinates": [151.2, -33.8]},
    }
    entry = _state_entry()
    entry.add_to_hass(hass)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = AsyncMock(
            return_value={**EMPTY, "emergencies": [record]}
        )
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done()

    served = await _download(hass, hass_client, entry)

    assert '"unrecognised": 1' in served
    assert "Wallaby" not in served
