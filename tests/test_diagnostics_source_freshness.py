"""Source freshness counts in diagnostics (issues #253, #282).

A real loaded entry with a synthetic feed. Only counts leave the module.
An undated warning is reported as ``unknown``, never as ``current``.
"""

from __future__ import annotations

import json
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.abcemergency.diagnostics import async_get_config_entry_diagnostics

from .test_diagnostics_coverage import (
    _emergency,
    _load,
    _refresh,
    _response,
    _zone_entry,
)


@pytest.fixture
def fetch() -> Generator[AsyncMock]:
    """Patch the ABC client with a synthetic fetch."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        mock = AsyncMock(return_value=_response())
        client.return_value.async_get_emergencies_by_state = mock
        yield mock


def _dated(emergency_id: str, when: str | None) -> dict[str, object]:
    record = _emergency(emergency_id)
    stamp = record["emergencyTimestampPrepared"]
    assert isinstance(stamp, dict)
    if when is None:
        del stamp["updatedTime"]
    else:
        stamp["updatedTime"] = when
    return record


def _ago(hours: float) -> str:
    return (datetime.now(UTC) - timedelta(hours=hours)).isoformat()


async def _freshness(hass: HomeAssistant, entry: object) -> object:
    report = await async_get_config_entry_diagnostics(hass, entry)  # type: ignore[arg-type]
    serialized = json.dumps(report)
    for secret in ("Wallaby", "Quokka", "AUREMER", "151.2", "-33.8", "2026-"):
        assert secret not in serialized
    return report["source_freshness"]


async def test_mixed_freshness_counts_each_label(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """Current, stale and undated warnings are counted apart."""
    fetch.return_value = _response(
        _dated("A-1", _ago(0.5)),
        _dated("A-2", _ago(5)),
        _dated("A-3", None),
        _dated("A-4", "not a time"),
    )
    entry = _zone_entry()
    await _load(hass, entry)

    assert await _freshness(hass, entry) == {"current": 1, "stale": 1, "unknown": 2}


async def test_clean_empty_feed_reports_no_freshness(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """With nothing seen there is nothing to count, and no zero is claimed."""
    entry = _zone_entry()
    await _load(hass, entry)

    assert await _freshness(hass, entry) is None


async def test_failed_refresh_keeps_earlier_counts(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """After a failed check the earlier counts stay, under the earlier basis."""
    fetch.return_value = _response(_dated("A-1", None))
    entry = _zone_entry()
    await _load(hass, entry)
    fetch.side_effect = TimeoutError("raw")
    await _refresh(hass, entry)

    assert await _freshness(hass, entry) == {"unknown": 1}


async def test_unloaded_entry_reports_no_freshness(hass: HomeAssistant, fetch: AsyncMock) -> None:
    """An unloaded entry has no data to describe."""
    fetch.return_value = _response(_dated("A-1", None))
    entry = _zone_entry()
    await _load(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert await _freshness(hass, entry) is None
