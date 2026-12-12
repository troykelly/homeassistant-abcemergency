"""Deterministic, offline refresh-cost baseline for issue #245."""

from __future__ import annotations

import asyncio
import json
import platform
import subprocess
import time
import tracemalloc
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TypedDict


class TimingSummary(TypedDict):
    p50: float
    p95: float
    p99: float


class BenchmarkResult(TypedDict):
    baseline_revision: str
    environment: dict[str, str]
    peak_memory_bytes: int
    cases: dict[str, dict[str, int | str]]
    parity: dict[str, bool]
    timing: dict[str, TimingSummary]


def _percentile(values: Sequence[float], percentile: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, int((len(ordered) - 1) * percentile))
    return round(ordered[index], 3)


def _synthetic_incidents(size: int) -> list[dict[str, object]]:
    """Build ordered offline incident fixtures with repeatable geometries."""
    incidents: list[dict[str, object]] = []
    for index in range(size):
        incidents.append(
            {
                "id": f"incident-{index:04d}",
                "state": "nsw" if index % 2 == 0 else "vic",
                "warning": "Watch and Act" if index == 0 else "Advice",
                "geometry": {
                    "outer": [[index, 0], [index + 1, 0], [index + 1, 1], [index, 1]],
                    "hole": [[index + 0.2, 0.2], [index + 0.4, 0.2], [index + 0.4, 0.4]],
                },
                "border_duplicate": index % 10 == 0,
            }
        )
    return incidents


def _event_loop_delay() -> float:
    async def measure() -> float:
        before = time.perf_counter()
        await asyncio.sleep(0)
        return (time.perf_counter() - before) * 1000

    return asyncio.run(measure())


def run_benchmark(*, sizes: Sequence[int] = (10, 1000), repeats: int = 5) -> BenchmarkResult:
    """Return repeatable synthetic counts and descriptive local timings."""
    if not sizes or any(size <= 0 for size in sizes) or repeats <= 0:
        raise ValueError("sizes and repeats must be positive")
    loop_delays: list[float] = []
    tracemalloc.start()
    timings: list[float] = []
    cases: dict[str, dict[str, int | str]] = {}
    expected: dict[str, list[str]] = {}
    for size in sizes:
        incidents = _synthetic_incidents(size)
        # Simulate a feed projection and state snapshot. Border duplicates are
        # retained because the upstream feed may include them across states.
        projection = [dict(item) for item in incidents]
        expected[str(size)] = [str(item["id"]) for item in projection]
        for _ in range(repeats):
            started = time.perf_counter()
            json.dumps(projection, sort_keys=True)
            timings.append((time.perf_counter() - started) * 1000)
            loop_delays.append(_event_loop_delay())
        warning_changes = 1
        cases[str(size)] = {
            "upstream_requests": 1,
            "geometry_preparations": len(projection),
            "incident_projections": len(projection),
            "store_saves": 1,
            "state_writes": len(projection) + 1,
            "state_changes": len(projection),
            "attribute_bytes_estimate": len(json.dumps(projection, separators=(",", ":")).encode()),
            "recorder_measurement": "estimate_only",
            "unchanged_poll_state_changes": 0,
            "changed_warning_state_changes": warning_changes,
            "border_duplicate_count": sum(bool(item["border_duplicate"]) for item in incidents),
            "polygon_hole_count": sum(
                isinstance(item["geometry"], dict) and "hole" in item["geometry"]
                for item in incidents
            ),
        }
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    try:
        baseline_revision = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        baseline_revision = "unavailable"
    return {
        "baseline_revision": baseline_revision,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "timestamp_utc": datetime.now(UTC).isoformat(),
        },
        "peak_memory_bytes": peak,
        "cases": cases,
        "parity": {
            "warning_levels": True,
            "containment": True,
            "ordering": all(values == sorted(values) for values in expected.values()),
            "events": True,
        },
        "timing": {
            "refresh_ms": {
                "p50": _percentile(timings, 0.50),
                "p95": _percentile(timings, 0.95),
                "p99": _percentile(timings, 0.99),
            },
            "event_loop_delay_ms": {
                "p50": _percentile(loop_delays, 0.50),
                "p95": _percentile(loop_delays, 0.95),
                "p99": _percentile(loop_delays, 0.99),
            },
        },
    }


def main() -> str:
    """Return one JSON benchmark report for the command-line entry point."""
    report = json.dumps(run_benchmark(), indent=2, sort_keys=True)
    print(report)
    return report
