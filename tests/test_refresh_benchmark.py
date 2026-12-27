"""Regression tests for the offline refresh benchmark."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntry

from scripts.refresh_benchmark import (
    BenchmarkResult,
    _event_digest,
    _git,
    _percentile,
    run_benchmark,
)

ROOT = Path(__file__).parents[1]
BORDER = "AUREMER-BENCH-00000"
# Every fifth incident belongs to the ACT, so the NSW state entry must not list it.
ACT_ONLY = "AUREMER-BENCH-00009"


def _run_command(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the documented command in its own interpreter, as a developer does."""
    return subprocess.run(
        [sys.executable, "scripts/refresh_benchmark.py", *args],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
    )


def _report(*args: str) -> BenchmarkResult:
    result: BenchmarkResult = json.loads(_run_command(*args).stdout)
    return result


@pytest.fixture(scope="module")
def report() -> BenchmarkResult:
    """Run one real ten-incident case."""
    return _report("--sizes", "10", "--repeats", "2")


def test_counts_come_from_the_running_integration(report: BenchmarkResult) -> None:
    case = report["cases"]["10"]
    initial = case["counts"]["initial"]
    unchanged = case["counts"]["unchanged"]

    # Three entries: one NSW state entry and two zones which each fetch the
    # shared NSW and ACT feeds (and VIC, which is inside the 100 km radius).
    assert initial["upstream_requests_by_state"] == {"act": 2, "nsw": 3, "vic": 2}
    assert initial["upstream_requests"] == 7
    # Two polls. Reads overlapping across entries are shared (#246); NSW is
    # fetched again after the state entry's own read finishes.
    assert unchanged["upstream_requests_by_state"] == {"act": 2, "nsw": 4, "vic": 2}
    assert unchanged["upstream_requests"] == 8
    # Each zone receives 11 observations for 10 IDs. The border observation
    # conflicts on state attribution; both geometries are processed separately.
    assert initial["incident_projections"] == 30
    assert initial["geometry_preparations"] == 22
    # The unchanged poll reuses all unambiguous geometries.
    assert unchanged["geometry_preparations"] == 8
    assert initial["store_saves"] == 3
    assert unchanged["store_saves"] == 6
    assert case["entities"] > 28


def test_state_writes_and_recorder_rows_are_observed(report: BenchmarkResult) -> None:
    case = report["cases"]["10"]
    initial = case["counts"]["initial"]
    unchanged = case["counts"]["unchanged"]

    assert initial["state_writes"] == initial["state_changes"] + initial["reported_writes"]
    assert initial["state_changes"] == initial["recorded_state_rows"]
    assert unchanged["state_writes"] == unchanged["state_changes"] + unchanged["reported_writes"]
    changed = case["counts"]["changed"]
    assert changed["state_writes"] == changed["state_changes"] + changed["reported_writes"]
    assert changed["state_changes"] == changed["recorded_state_rows"]
    # The initial phase writes one state per benchmark entity. Each Data Check
    # sensor additionally writes two transitions (the early "starting" state
    # and its hand-over rewrite), so it has three transitions in total.
    data_checks = case["data_check_entities"]
    assert data_checks == 3  # One state entry and two zones.
    assert initial["state_changes"] == (case["entities"] - data_checks) + 3 * data_checks
    # An unchanged feed still rewrites entities; only some really change.
    # except the two zone Activity anchors, whose constant state is written once.
    assert unchanged["state_writes"] == 2 * (case["entities"] - 2)
    assert 0 < unchanged["state_changes"] < unchanged["state_writes"]
    assert unchanged["state_value_changes"] < unchanged["state_changes"]
    assert unchanged["recorded_state_rows"] == unchanged["state_changes"]
    # Only unrecorded attributes (warning ages) differ between unchanged polls, so
    # Recorder reuses every stored attribute row (#251).
    assert unchanged["recorded_attribute_rows"] == unchanged["recorded_attribute_bytes"] == 0
    for phase in (initial, case["counts"]["changed"]):
        assert 0 < phase["recorded_attribute_bytes"] <= phase["published_attribute_bytes"]
    assert report["recorder_measurement"] == "local_sqlite_recorder"


def test_events_and_outputs_match_expectations(report: BenchmarkResult) -> None:
    case = report["cases"]["10"]

    assert case["counts"]["initial"]["events"] == {}
    assert case["counts"]["unchanged"]["events"] == {"abc_emergency_inside_polygon": 2}
    # There is direct positive containment, but conflicting states provide no
    # continuity for an escalation event.
    assert case["counts"]["changed"]["events"] == {"abc_emergency_inside_polygon": 1}
    # Home is inside the polygon; Cabin is inside its hole.
    assert case["entries"]["bench_home"]["containing"] == [BORDER]
    assert case["entries"]["bench_cabin"]["containing"] == []
    # The border conflict keeps one legacy ID and ACT cards are filtered from NSW.
    home = case["entries"]["bench_home"]
    assert home["incident_count"] == 10
    assert home["order_head"][:2] == [BORDER, "AUREMER-BENCH-00001"]
    assert home["alert_levels"] == {"extreme": 1, "moderate": 9}
    assert case["entries"]["bench_state nsw"]["incident_count"] == 8
    assert ACT_ONLY not in case["entries"]["bench_state nsw"]["order_head"]
    assert report["parity"] == dict.fromkeys(report["parity"], True)


def test_unique_id_control_reuses_every_geometry(report: BenchmarkResult) -> None:
    control = _report("--sizes", "10", "--repeats", "2", "--unique-ids")
    assert control["fixture"] == "unique_ids"
    assert report["fixture"] == "border_conflict"
    case = control["cases"]["10"]
    assert all(control["parity"].values())
    assert case["entries"]["bench_home"]["containing"] == [BORDER]
    assert case["entries"]["bench_cabin"]["containing"] == []
    assert case["entries"]["bench_home"]["incident_count"] == 10
    assert case["counts"]["initial"]["geometry_preparations"] == 20
    assert case["counts"]["unchanged"]["geometry_preparations"] == 0
    assert case["counts"]["changed"]["geometry_preparations"] == 0
    assert case["counts"]["changed"]["events"]["abc_emergency_containment_severity_changed"] == 1


def test_setup_costs_are_distinct_from_poll_timings(report: BenchmarkResult) -> None:
    timing = report["cases"]["10"]["timing"]
    costs = timing["setup_entry_ms"]
    assert set(costs) == {"bench_state nsw", "bench_home", "bench_cabin"}
    assert all(cost > 0 for cost in costs.values())
    # Serial entry adds are part of setup; the outer timer also covers the drain.
    assert sum(costs.values()) <= timing["setup_ms"] + 0.002
    delay = timing["setup_event_loop_delay_ms"]
    assert delay["samples"] > 0
    assert 0 <= delay["p50"] <= delay["p95"] <= delay["max"]


def test_entries_refresh_the_shared_feeds_concurrently(report: BenchmarkResult) -> None:
    counts = report["cases"]["10"]["counts"]

    # Zone entries fetch the shared feeds concurrently; setup is serial.
    assert {phase: value["peak_in_flight_requests"] for phase, value in counts.items()} == {
        "initial": 3,
        "unchanged": 3,
        "changed": 3,
    }


def test_event_digest_keeps_the_firing_order_of_each_entry() -> None:
    def event(entry: str, incident: str) -> tuple[str, dict[str, object]]:
        data: dict[str, object] = {"config_entry_id": entry, "incident_id": incident}
        return ("abc_emergency_inside_polygon", data)

    first, second, other = event("a", "1"), event("a", "2"), event("b", "1")

    assert _event_digest([first, second]) != _event_digest([second, first])
    assert _event_digest([("abc_emergency_new_incident", first[1]), first]) != _event_digest(
        [first, ("abc_emergency_new_incident", first[1])]
    )
    # Concurrent entries may interleave differently; that is not an output change.
    assert _event_digest([first, other, second]) == _event_digest([other, first, second])


def test_observer_counts_state_reported_events_separately() -> None:
    from homeassistant.core import Event

    from scripts.refresh_benchmark import _Observer

    observer = _Observer()
    observer.state_reported(Event("state_reported", {"entity_id": "sensor.abc_emergency_sample"}))

    assert observer.counts["state_writes"] == 1
    assert observer.reported_writes == 1


def test_observer_ignores_reported_events_for_non_benchmark_entities() -> None:
    from homeassistant.core import Event

    from scripts.refresh_benchmark import _Observer

    observer = _Observer()
    observer.state_reported(Event("state_reported", {"entity_id": "sensor.other"}))

    assert observer.counts["state_writes"] == 0
    assert observer.reported_writes == 0


def test_counts_and_outputs_repeat_between_runs(report: BenchmarkResult) -> None:
    again = _report("--sizes", "10", "--repeats", "2")
    for key in ("counts", "outputs", "entries", "entities"):
        assert again["cases"]["10"][key] == report["cases"]["10"][key]


def test_timings_environment_and_memory_are_reported(report: BenchmarkResult) -> None:
    case = report["cases"]["10"]
    timing = case["timing"]

    assert report["baseline_revision"]
    assert report["environment"]["homeassistant"]
    assert case["peak_traced_memory_bytes"] > 0
    assert timing["setup_ms"] > 0
    assert timing["unchanged_refresh_ms"]["samples"] == 2
    assert timing["unchanged_update_ms"]["p50"] > 0
    assert timing["unchanged_publish_ms"]["p50"] > 0
    assert timing["changed_refresh_ms"]["samples"] == 1
    # Sampled while refreshes run, not once after each of them.
    assert timing["unchanged_event_loop_delay_ms"]["samples"] > 2
    assert timing["changed_event_loop_delay_ms"]["samples"] >= 1


@pytest.mark.parametrize(("sizes", "repeats"), [((), 1), ((0,), 1), ((1,), 0)])
def test_benchmark_rejects_invalid_inputs(sizes: tuple[int, ...], repeats: int) -> None:
    with pytest.raises(ValueError, match="positive"):
        run_benchmark(sizes=sizes, repeats=repeats)


def test_percentile_sorts_values() -> None:
    assert _percentile([9, 1, 5], 0.5) == 5


def test_report_survives_missing_git() -> None:
    with patch("scripts.refresh_benchmark.subprocess.run", side_effect=FileNotFoundError):
        assert _git("rev-parse", "HEAD") == "unavailable"


def test_entry_uses_only_supported_config_entry_fields() -> None:
    """The benchmark must construct entries on minimum Core as well as current Core."""
    from scripts.refresh_benchmark import _entry

    entry = _entry("State NSW")

    assert isinstance(entry, ConfigEntry)
    assert entry.entry_id == "bench_state nsw"
