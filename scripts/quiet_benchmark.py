"""Compare a fixed historical #263 or #294 pair on a fresh Linux runner."""

from __future__ import annotations

import hashlib
import json
import os
import resource
import subprocess
import sys
import time
from pathlib import Path
from typing import TypedDict

REVISIONS = {
    "before": "17909f0009fbf56f7fcdfab3aa73fdfa9d2c7e54",
    "after": "b9b51082d2668b5df0e3c83d659c515c422341ac",
}
EPIC = {
    "baseline": "d91fe4aeb5a95efc67d574dbbeac3a241a5cb329",
    "reported": "cceff2fd06eedaf436c5d4ef94fec9980db4c55f",
}
ORDER = ("before", "after", "after", "before") * 2
PARITY = (
    "repeat_runs",
    "changed_warning_observed",
    "unchanged_containment",
    "unchanged_events",
    "unchanged_ordering",
    "unchanged_states",
    "unchanged_warnings",
)
DIGEST = "3070873765310c3f191960a10f5167b0edc40bdc46a35239b6d28edd47d61a2d"
REPORTED_DIGEST = "969a7a09acc3c3c2e2f5e5d8d0a20c40c745e30f51c7bb5e3ca03b7da5060db1"
DRIVER = "scripts/refresh_benchmark.py"


def order(pair: str) -> tuple[str, ...]:
    if pair == "geometry":
        return ORDER
    if pair == "epic":
        return ("baseline", "reported", "reported", "baseline") * 2
    raise ValueError("unknown historical pair")


def command(side: str) -> list[str]:
    args = ["--sizes", "1000", "--repeats", "2"]
    if side in REVISIONS:
        return [sys.executable, DRIVER, *args]
    # The epic baseline predates the harness. Run identical pinned source in
    # both working directories, keeping the driver root and Git status local.
    return [
        sys.executable,
        "-c",
        "from pathlib import Path; __file__='scripts/refresh_benchmark.py'; "
        "exec(compile(Path('../reported', __file__).read_bytes(), __file__, 'exec'))",
        *args,
    ]


class Case(TypedDict):
    outputs: object
    counts: dict[str, dict[str, int]]
    timing: dict[str, object]


class Report(TypedDict):
    baseline_revision: str
    working_tree_modified: bool
    recorder_measurement: str
    repeats: int
    parity: dict[str, bool]
    cases: dict[str, Case]


def validate(side: str, data: Report) -> None:
    """Do not accept a change in fixture, semantics or repeat preparation count."""
    if (
        data["baseline_revision"] != {**REVISIONS, **EPIC}[side]
        or data["working_tree_modified"] is not False
        or data["recorder_measurement"] != "local_sqlite_recorder"
        or data["repeats"] != 2
        or any(data["parity"].get(key) is not True for key in PARITY)
    ):
        raise ValueError("provenance or parity mismatch")
    case = data["cases"]["1000"]
    expected = 4000 if side in ("before", "baseline") else 0
    if case["counts"]["unchanged"]["geometry_preparations"] != expected:
        raise ValueError("unexpected geometry preparations")
    output = json.dumps(case["outputs"], sort_keys=True, separators=(",", ":"))
    digest = REPORTED_DIGEST if side == "reported" else DIGEST
    if hashlib.sha256(output.encode()).hexdigest() != digest:
        raise ValueError("unexpected output digest")


def ticks() -> tuple[int, ...]:
    with Path("/proc/stat").open() as stream:
        return tuple(map(int, stream.readline().split()[1:9]))


def busy(start: tuple[int, ...], end: tuple[int, ...]) -> float:
    """Count only idle ticks as idle. Guest ticks are already in user/nice."""
    total = sum(end) - sum(start)
    return 1 - (end[3] - start[3]) / total if total > 0 else 1.0


def admit(windows: list[float]) -> bool:
    return len(windows) >= 3 and all(0 <= sample <= 0.12 for sample in windows[-3:])


def child_cpu() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def main() -> None:
    sides = order(os.environ.get("BENCHMARK_PAIR", "geometry"))
    if "reported" in sides:
        driver = Path("reported", DRIVER).read_bytes()
        if (
            hashlib.sha256(driver).hexdigest()
            != "8d48cacb8992267b2c72d5db7ffd9f1e62aa078daae4a4543740dd4016279777"
        ):
            raise ValueError("unexpected historical driver")
    directory = Path("measurements")
    directory.mkdir()
    for number, side in enumerate(sides, 1):
        windows: list[float] = []
        start = ticks()
        for _ in range(30):
            time.sleep(2)
            end = ticks()
            windows.append(busy(start, end))
            start = end
            if admit(windows):
                break
        else:
            raise RuntimeError(f"No quiet window for {side}: {windows}")
        cpu = child_cpu()
        result = subprocess.run(
            command(side),
            cwd=side,
            stdout=subprocess.PIPE,
            check=True,
        )
        elapsed_cpu = child_cpu() - cpu
        end = ticks()
        capacity = (sum(end) - sum(start)) / os.sysconf("SC_CLK_TCK")
        residual = busy(start, end) - elapsed_cpu / capacity
        report: Report = json.loads(result.stdout)
        evidence = {
            "report": report,
            "admission": windows,
            "start": start,
            "end": end,
            "child_seconds": elapsed_cpu,
            "capacity_seconds": capacity,
            "residual_fraction": residual,
        }
        (directory / f"{number}-{side}.json").write_text(json.dumps(evidence, indent=2))
        validate(side, report)
        timing = report["cases"]["1000"]["timing"]
        print(
            number,
            side,
            windows[-3:],
            residual,
            timing["setup_ms"],
            timing["unchanged_event_loop_delay_ms"],
            flush=True,
        )
        if not -0.02 <= residual <= 0.12:
            raise RuntimeError("CPU accounting outside quiet range")


if __name__ == "__main__":
    main()
