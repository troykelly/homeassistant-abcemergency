"""Run the #244 household lifecycle on a real Home Assistant core."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.lifecycle_benchmark import Phase

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="module")
def steps() -> dict[str, Phase]:
    result = subprocess.run(
        [sys.executable, "-m", "scripts.lifecycle_benchmark"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    report: dict[str, Phase] = json.loads(result.stdout)
    return report


def test_unload_reload_and_restart_keep_one_live_coordinator_per_entry(
    steps: dict[str, Phase],
) -> None:
    setup, unloaded, reloaded, restarted = (
        steps[name] for name in ("setup", "unloaded", "reloaded", "restarted")
    )
    assert setup["active_entries"] == 4
    assert unloaded["active_entries"] == 3
    assert unloaded["configured_entries"] == 4
    assert unloaded["retired_listeners"] == unloaded["retired_unload_callbacks"] == 0
    assert unloaded["listeners"] == {
        key: count for key, count in setup["listeners"].items() if key != "bench_person"
    }
    for phase in (reloaded, restarted):
        assert phase["active_entries"] == phase["configured_entries"] == 4
        assert phase["listeners"] == setup["listeners"]
        assert phase["unload_callbacks"] == setup["unload_callbacks"]
        assert phase["entity_ids"] == setup["entity_ids"]
        assert phase["map_links"] == setup["map_links"]
        assert not phase["events"]


def test_outages_do_not_manufacture_exit_and_warning_recovers(steps: dict[str, Phase]) -> None:
    assert steps["setup"]["containment"]["bench_person"] == ["severe"]
    assert steps["escalated"]["containment"]["bench_person"] == ["extreme"]
    assert steps["partial_outage"]["successful"]["bench_state nsw"]
    assert steps["partial_outage"]["map_links"] == steps["setup"]["map_links"]
    assert steps["gps_lost"]["counts"].get("requests:act", 0) > 0  # The zones still poll.
    # The last containment snapshot is retained, not turned into a confirmed exit.
    assert steps["gps_lost"]["containment"]["bench_person"] == ["extreme"]
    assert steps["gps_lost"]["map_links"] == steps["unloaded"]["map_links"]
    for name in ("partial_outage", "gps_lost", "gps_still_lost", "recovered"):
        assert not any("exit" in event for event in steps[name]["events"])
    assert steps["recovered"]["containment"]["bench_person"] == ["extreme"]
    assert steps["recovered"]["map_links"] == steps["setup"]["map_links"]
    assert steps["setup"]["map_links"]
    assert steps["setup"]["recorder"]["recorded_state_rows"] > 0
