"""The file that Home Assistant really serves for a diagnostics download (issue #253).

Core adds every repair issue of the domain to each entry's file, so no issue
may carry another entry's private text.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.abcemergency import async_setup
from custom_components.abcemergency.const import CONF_STATE, DOMAIN

STORE = f"{DOMAIN}_restore_notices"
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
    client = await hass_client()
    response = await client.get(f"/api/diagnostics/config_entry/{entry.entry_id}")
    assert response.status == 200
    return await response.text()


def _legacy_issue(hass: HomeAssistant, entry_id: str) -> None:
    """The persistent issue that earlier releases created."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"legacy_v2_restore_{entry_id}",
        is_fixable=False,
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="legacy_v2_restore",
        translation_placeholders={"restore": "zone: Secret Farm"},
    )


def _notice(hass: HomeAssistant, entry_id: str) -> ir.IssueEntry:
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"legacy_v2_restore_{entry_id}")
    assert issue is not None
    return issue


async def test_download_never_holds_another_entrys_restore_notice(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    """A fresh migration shows the notice to the user but not in another file."""
    assert await async_setup_component(hass, "diagnostics", {})
    migrated, other = _migrating_entry(), _state_entry()
    for entry in (migrated, other):
        entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    assert "Secret Farm" in _notice(hass, migrated.entry_id).translation_placeholders["restore"]
    for entry in (migrated, other):
        assert "Secret Farm" not in await _download(hass, hass_client, entry)


async def test_existing_persistent_notice_is_converted(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, hass_storage: dict[str, Any]
) -> None:
    """A notice from an earlier release is kept for the user and leaves the file."""
    assert await async_setup_component(hass, "diagnostics", {})
    other = _state_entry()
    other.add_to_hass(hass)
    _legacy_issue(hass, "earlier-entry")

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    notice = _notice(hass, "earlier-entry")
    assert notice.is_persistent is False
    assert notice.translation_placeholders == {"restore": "zone: Secret Farm"}
    assert hass_storage[STORE]["data"] == {"earlier-entry": "zone: Secret Farm"}
    assert "Secret Farm" not in await _download(hass, hass_client, other)


async def test_notice_returns_after_restart_and_stays_ignored(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """The stored text restores the notice without undoing the user's choice."""
    hass_storage[STORE] = {"version": 1, "key": STORE, "data": {"kept": "states: qld"}}
    _legacy_issue(hass, "kept")
    ir.async_ignore_issue(hass, DOMAIN, "legacy_v2_restore_kept", True)
    dismissed = _notice(hass, "kept").dismissed_version

    assert await async_setup(hass, {})

    notice = _notice(hass, "kept")
    assert notice.active
    assert notice.dismissed_version == dismissed
    assert notice.translation_placeholders == {"restore": "zone: Secret Farm"}

    ir.async_delete_issue(hass, DOMAIN, "legacy_v2_restore_kept")
    assert await async_setup(hass, {})

    assert _notice(hass, "kept").translation_placeholders == {"restore": "zone: Secret Farm"}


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
