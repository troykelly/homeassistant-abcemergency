"""The file that Home Assistant really serves for a diagnostics download (issue #253).

Most of these tests cover the ``data`` section, which the integration writes.
Newer Core also appends an ``issues`` section with every repair issue of the
domain (issue #288). An integration can ask Core to redact keys there only on a
Core with ``ISSUE_KEYS_TO_REDACT``. Nothing here claims that the whole file is
free of another entry's details.
"""

from __future__ import annotations

import json
import runpy
import subprocess
import sys
from collections.abc import Generator
from io import BytesIO, TextIOWrapper
from pathlib import Path
from string import Formatter
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import diagnostics as core_diagnostics
from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.abcemergency import diagnostics
from custom_components.abcemergency.const import CONF_STATE, DOMAIN

CORE_CAN_REDACT_ISSUES = (
    "issue_keys_to_redact" in core_diagnostics.DiagnosticsPlatformData.__dataclass_fields__
)
SUMMARY_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "diagnostics_summary.py"
SUMMARY_ERROR = "Could not summarize ABC Emergency diagnostics.\n"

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


def test_every_repair_placeholder_is_marked_for_redaction() -> None:
    """A repair text added later cannot reach another entry's file unnoticed."""
    strings = json.loads(
        (Path(diagnostics.__file__).parent / "strings.json").read_text(encoding="utf-8")
    )
    placeholders = {
        field
        for issue in strings["issues"].values()
        for text in issue.values()
        if isinstance(text, str)
        for _, field, _, _ in Formatter().parse(text)
        if field
    }

    assert placeholders
    assert placeholders <= set(diagnostics.ISSUE_KEYS_TO_REDACT)


async def test_redaction_keys_hide_the_areas_and_leave_the_repair_unchanged(
    hass: HomeAssistant,
) -> None:
    """Core's redaction helper removes the areas from the export copy only."""
    entry = _migrating_entry()
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    registry = ir.async_get(hass)
    issue_id = f"legacy_v2_restore_{entry.entry_id}"
    issue = registry.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    before = issue.to_json()

    exported = async_redact_data(
        issue.to_json()["translation_placeholders"], diagnostics.ISSUE_KEYS_TO_REDACT
    )

    assert exported == {"restore": REDACTED}
    assert registry.async_get_issue(DOMAIN, issue_id) is issue
    assert issue.to_json() == before


async def test_served_file_of_another_entry(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    """The whole file hides the areas only where Core offers the redaction hook.

    Without the hook this records the Core limit of #288, not a wanted result.
    """
    assert await async_setup_component(hass, "diagnostics", {})
    migrated, other = _migrating_entry(), _state_entry()
    for entry in (migrated, other):
        entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    client = await hass_client()
    response = await client.get(f"/api/diagnostics/config_entry/{other.entry_id}")
    assert response.status == 200
    served = json.loads(await response.text())

    if "issues" not in served:  # Core 2024.12 adds no issues section
        assert "Secret Farm" not in json.dumps(served)
    else:
        assert ("Secret Farm" in json.dumps(served)) is not CORE_CAN_REDACT_ISSUES


async def test_offline_summary_of_real_download_omits_foreign_repairs(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    """Run the standalone command against the unchanged HTTP download."""
    assert await async_setup_component(hass, "diagnostics", {})
    migrated, other = _migrating_entry(), _state_entry()
    for entry in (migrated, other):
        entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    registry = ir.async_get(hass)
    issue_id = f"legacy_v2_restore_{migrated.entry_id}"
    issue = registry.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    before = issue.to_json()
    assert before["translation_placeholders"] == {"restore": "zone: Secret Farm"}

    client = await hass_client()
    response = await client.get(f"/api/diagnostics/config_entry/{other.entry_id}")
    assert response.status == 200
    raw = await response.read()
    result = await hass.async_add_executor_job(_run_summary, raw)
    assert result.returncode == 0, result.stderr
    assert not result.stderr
    assert json.loads(result.stdout) == {
        "coverage_status": "completeness_unverified",
        "coverage_reason": "completeness_unverified",
        "loaded": True,
        "last_refresh_succeeded": True,
    }
    for marker in ("Secret Farm", issue_id, other.entry_id, "nsw"):
        assert marker.encode() not in result.stdout + result.stderr
    with patch.object(hass.config_entries, "async_reload", return_value=True) as reload_entry:
        assert hass.config_entries.async_update_entry(other, data={**other.data, CONF_STATE: "vic"})
        await hass.async_block_till_done()
        reload_entry.assert_awaited()
        pending = await client.get(f"/api/diagnostics/config_entry/{other.entry_id}")
        assert pending.status == 200
        raw = await pending.read()
        assert json.loads(raw)["data"]["coverage_reason"] == "configuration_changed"
        summary = await hass.async_add_executor_job(_run_summary, raw)
        assert summary.returncode == 0, summary.stderr
        assert not summary.stderr
        assert json.loads(summary.stdout) == {
            "coverage_status": "no_data",
            "coverage_reason": "configuration_changed",
            "loaded": True,
            "feed_incomplete": True,
        }
        for marker in ("Secret Farm", issue_id, other.entry_id, "nsw", "vic"):
            assert marker.encode() not in summary.stdout
    assert registry.async_get_issue(DOMAIN, issue_id) is issue
    assert issue.to_json() == before


def _run_summary(raw: bytes) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-I", str(SUMMARY_SCRIPT)],
        input=raw,
        capture_output=True,
        check=False,
        timeout=10,
    )


_SUMMARY_PAYLOAD = {
    "home_assistant": {"location": "SECRET-MARKER"},
    "integration_manifest": {"domain": "abcemergency"},
    "data": {
        "coverage_status": "not_loaded",
        "coverage_reason": "not_loaded",
        "loaded": False,
        "last_refresh_succeeded": None,
        "feed_incomplete": None,
        "incident": "SECRET-MARKER",
        "selected_state": "nsw",
        "total_count": 12345,
        "marker_registry": {"current": 67890},
    },
    "issues": [{"restore": "SECRET-MARKER"}],
}
_SUMMARY_INPUT = json.dumps(_SUMMARY_PAYLOAD).encode()


def test_setup_interrupted_summary() -> None:
    """Report interrupted setup without incident, location or registry details."""
    payload = json.loads(_SUMMARY_INPUT)
    expected = {
        "coverage_status": "setup_failed",
        "coverage_reason": "setup_interrupted",
        "loaded": False,
        "last_refresh_succeeded": False,
        "feed_incomplete": True,
    }
    payload["data"].update(expected)
    result = _run_summary(json.dumps(payload).encode())
    assert result.returncode == 0 and not result.stderr
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("status", ["failed", "incomplete", "not_loaded", "setup_failed"])
def test_setup_interrupted_summary_rejects_invalid_input(status: str) -> None:
    """Reject other statuses and a malformed setup flag without echoing input."""
    payload = json.loads(_SUMMARY_INPUT)
    payload["data"].update(coverage_status=status, coverage_reason="setup_interrupted")
    if status == "setup_failed":
        payload["data"]["loaded"] = "SECRET-MARKER"
    result = _run_summary(json.dumps(payload).encode())
    assert (result.returncode, result.stdout, result.stderr) == (1, b"", SUMMARY_ERROR.encode())


@pytest.mark.parametrize(
    "reason",
    ["polygon_rejected", "source_conflict", "publication_pending", "publication_cancelled"],
)
def test_specific_incomplete_reason_summary(reason: str) -> None:
    """Allow this fixed code only for incomplete coverage."""
    payload = json.loads(_SUMMARY_INPUT)
    expected = {
        "coverage_status": "incomplete",
        "coverage_reason": reason,
        "loaded": True,
        "last_refresh_succeeded": True,
        "feed_incomplete": True,
    }
    payload["data"].update(expected)
    result = _run_summary(json.dumps(payload).encode())
    assert result.returncode == 0 and not result.stderr
    assert json.loads(result.stdout) == expected
    payload["data"]["coverage_status"] = "failed"
    assert _run_summary(json.dumps(payload).encode()).returncode != 0


@pytest.mark.parametrize(
    "raw",
    [
        b'{"SECRET-MARKER":',
        b"\xffSECRET-MARKER",
        b"[]",
        b"{}",
        pytest.param(b"[" * 2000 + b"]" * 2000, id="deeply-nested"),
        pytest.param(_SUMMARY_INPUT + b" " * (1024 * 1024), id="over-size-limit"),
        _SUMMARY_INPUT.replace(b'"abcemergency"', b'"SECRET-MARKER"'),
        _SUMMARY_INPUT.replace(b'{"location": "SECRET-MARKER"}', b"[]"),
        _SUMMARY_INPUT.replace(b'{"domain": "abcemergency"}', b"[]"),
        _SUMMARY_INPUT.replace(b'"data":', b'"SECRET-MARKER":'),
        _SUMMARY_INPUT.replace(b'"coverage_status": "not_loaded"', b'"coverage_status": []'),
        _SUMMARY_INPUT.replace(b'"coverage_status": "not_loaded"', b'"coverage_status": null'),
        _SUMMARY_INPUT.replace(
            b'"coverage_reason": "not_loaded"', b'"coverage_reason": "api_error"'
        ),
        _SUMMARY_INPUT.replace(
            b'"coverage_reason": "not_loaded"', b'"coverage_reason": "configuration_changed"'
        ),
        _SUMMARY_INPUT.replace(
            b'"coverage_reason": "not_loaded"', b'"coverage_reason": "SECRET-MARKER"'
        ),
        _SUMMARY_INPUT.replace(b'"loaded": false', b'"loaded": 0'),
        _SUMMARY_INPUT.replace(b'"loaded": false', b'"loaded": false, "loaded": true'),
        _SUMMARY_INPUT.replace(b'"loaded": false', b'"loaded": false, "lo\\u0061ded": true'),
        _SUMMARY_INPUT.replace(b'"restore": "SECRET-MARKER"', b'"restore": 1, "restore": 2'),
        _SUMMARY_INPUT.replace(b'"restore": "SECRET-MARKER"', b'"restore": NaN'),
        _SUMMARY_INPUT.replace(b'"last_refresh_succeeded": null', b'"last_refresh_succeeded": 1'),
        _SUMMARY_INPUT.replace(b'"feed_incomplete": null', b'"feed_incomplete": "true"'),
        _SUMMARY_INPUT.replace(b'"feed_incomplete": null, ', b""),
    ],
)
def test_summary_fails_closed(
    raw: bytes, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    result = _run_summary(raw)
    assert (result.returncode, result.stdout, result.stderr) == (1, b"", SUMMARY_ERROR.encode())
    monkeypatch.setattr(sys, "stdin", TextIOWrapper(BytesIO(raw)))
    monkeypatch.setattr(sys, "argv", [str(SUMMARY_SCRIPT)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(SUMMARY_SCRIPT), run_name="__main__")
    assert exit_info.value.code == 1
    assert capsys.readouterr() == ("", SUMMARY_ERROR)


@pytest.mark.parametrize("incomplete", [None, True, False])
@pytest.mark.parametrize("code", ["not_loaded", "location_unverified"])
def test_summary_preserves_only_allowlisted_booleans(
    incomplete: bool | None,
    code: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    payload = json.loads(_SUMMARY_INPUT)
    payload["data"].update(coverage_status=code, coverage_reason=code)
    payload["data"]["feed_incomplete"] = incomplete
    raw = json.dumps(payload).encode()
    result = _run_summary(raw)
    monkeypatch.setattr(sys, "stdin", TextIOWrapper(BytesIO(raw)))
    monkeypatch.setattr(sys, "argv", [str(SUMMARY_SCRIPT)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(SUMMARY_SCRIPT), run_name="__main__")
    assert exit_info.value.code == 0
    stdout, stderr = capsys.readouterr()
    expected: dict[str, str | bool] = {
        "coverage_status": code,
        "coverage_reason": code,
        "loaded": False,
    }
    if incomplete is not None:
        expected["feed_incomplete"] = incomplete
    assert json.loads(stdout) == expected
    assert not stderr
    assert result.returncode == 0
    assert json.loads(result.stdout) == expected
    assert not result.stderr
