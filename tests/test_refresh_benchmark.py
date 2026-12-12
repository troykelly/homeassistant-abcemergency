"""Regression tests for the offline refresh benchmark."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from custom_components.abcemergency.refresh_benchmark import _percentile, main, run_benchmark


def test_benchmark_reports_deterministic_costs_and_parity() -> None:
    result = run_benchmark(sizes=(10, 1000), repeats=3)

    assert result["baseline_revision"]
    assert result["environment"]["python"]
    assert result["cases"]["10"]["upstream_requests"] == 1
    assert result["cases"]["1000"]["upstream_requests"] == 1
    assert result["cases"]["1000"]["incident_projections"] == 1000
    assert result["cases"]["1000"]["geometry_preparations"] == 1000
    assert result["cases"]["1000"]["store_saves"] == 1
    assert result["cases"]["1000"]["state_writes"] >= result["cases"]["1000"]["state_changes"]
    assert result["cases"]["1000"]["attribute_bytes_estimate"] > 0
    assert result["cases"]["1000"]["recorder_measurement"] == "estimate_only"
    assert result["parity"]["warning_levels"] is True
    assert result["parity"]["containment"] is True
    assert result["parity"]["ordering"] is True
    assert result["parity"]["events"] is True
    assert result["timing"]["refresh_ms"]["p50"] >= 0
    assert result["timing"]["event_loop_delay_ms"]["p99"] >= 0
    assert result["peak_memory_bytes"] > 0


def test_unchanged_and_changed_warning_runs_are_distinguished() -> None:
    result = run_benchmark(sizes=(10,), repeats=2)
    case = result["cases"]["10"]

    assert case["unchanged_poll_state_changes"] == 0
    assert case["changed_warning_state_changes"] == 1
    assert case["border_duplicate_count"] > 0
    assert case["polygon_hole_count"] > 0


def test_benchmark_rejects_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="positive"):
        run_benchmark(sizes=(0,))
    with pytest.raises(ValueError, match="positive"):
        run_benchmark(repeats=0)


def test_percentile_sorts_values() -> None:
    assert _percentile([9, 1, 5], 0.5) == 5


def test_main_prints_report(capsys: pytest.CaptureFixture[str]) -> None:
    report = main()
    assert '"baseline_revision"' in report
    assert capsys.readouterr().out.strip() == report


def test_revision_falls_back_when_git_is_unavailable() -> None:
    with patch(
        "custom_components.abcemergency.refresh_benchmark.subprocess.run",
        side_effect=FileNotFoundError,
    ):
        result = run_benchmark(sizes=(1,), repeats=1)
    assert result["baseline_revision"] == "unavailable"
