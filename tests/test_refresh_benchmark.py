"""Regression tests for the offline refresh benchmark."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from custom_components.abcemergency.refresh_benchmark import (
    _percentile,
    main,
    run_benchmark,
)


def test_benchmark_runs_real_coordinator_and_reports_observed_counts() -> None:
    report = run_benchmark(sizes=(2,), repeats=2)
    case = report["cases"]["2"]

    assert report["baseline_revision"]
    assert report["environment"]["python"]
    assert case["upstream_requests"] == 3
    assert case["incident_projections"] == 6
    assert case["geometry_preparations"] == 6
    assert case["store_saves"] == 3
    assert case["unchanged_poll_state_changes"] == 0
    assert case["changed_warning_state_changes"] == 1
    assert case["border_duplicate_count"] == 1
    assert case["polygon_hole_count"] == 2
    assert case["attribute_bytes_estimate"] > 0
    assert case["recorder_measurement"] == "estimate_only"
    assert report["parity"]["repeat_runs"] is True
    assert report["parity"]["warning_levels"] is True
    assert report["parity"]["containment"] is True
    assert report["parity"]["ordering"] is True
    assert report["parity"]["events"] is True
    assert report["timing"]["refresh_ms"]["p50"] > 0
    assert report["timing"]["event_loop_delay_ms"]["p99"] >= 0
    assert report["peak_memory_bytes"] > 0


def test_unchanged_and_changed_warning_runs_are_distinguished() -> None:
    result = run_benchmark(sizes=(2,), repeats=2)
    case = result["cases"]["2"]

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


def test_benchmark_module_main_guard() -> None:
    import custom_components.abcemergency.refresh_benchmark as benchmark

    source = Path(benchmark.__file__).read_text()
    guard = source[source.rfind('if __name__ == "__main__":') :]
    namespace = {"__name__": "__main__", "main": main}
    with patch("custom_components.abcemergency.refresh_benchmark.main") as mocked_main:
        namespace["main"] = mocked_main
        exec(compile(guard, "benchmark_guard", "exec"), namespace)
    mocked_main.assert_called_once_with()


def test_revision_falls_back_when_git_is_unavailable() -> None:
    with patch(
        "custom_components.abcemergency.refresh_benchmark.subprocess.run",
        side_effect=FileNotFoundError,
    ):
        result = run_benchmark(sizes=(1,), repeats=1)
    assert result["baseline_revision"] == "unavailable"


def test_script_main_guard_executes() -> None:
    import custom_components.abcemergency.refresh_benchmark as benchmark

    source = Path(benchmark.__file__).read_text()
    guard = source[source.rfind('if __name__ == "__main__":') :]
    with patch.object(benchmark, "main") as benchmark_main:
        exec(
            compile(guard, "guard", "exec"),
            {"__name__": "__main__", "main": benchmark_main},
        )
    benchmark_main.assert_called_once_with()


def test_documented_module_command_emits_json() -> None:
    root = Path(__file__).parents[1]
    completed = subprocess.run(
        [sys.executable, "-m", "custom_components.abcemergency.refresh_benchmark"],
        cwd=root,
        capture_output=True,
        check=True,
        text=True,
    )
    assert '"cases"' in completed.stdout
    assert '"baseline_revision"' in completed.stdout


def test_documented_wrapper_command_emits_json() -> None:
    root = Path(__file__).parents[1]
    completed = subprocess.run(
        [sys.executable, "scripts/refresh-benchmark.py"],
        cwd=root,
        capture_output=True,
        check=True,
        text=True,
    )
    assert '"cases"' in completed.stdout
    assert '"baseline_revision"' in completed.stdout
