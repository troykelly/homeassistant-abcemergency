"""Admission, provenance and parity checks for the historical #294 runner."""

from pathlib import Path

import pytest
import yaml

from scripts import quiet_benchmark as quiet


def test_isolated_job_is_manual_and_read_only() -> None:
    root = Path(__file__).parents[1]
    workflow = yaml.load(
        (root / ".github/workflows/cold-setup.yml").read_text(), Loader=yaml.BaseLoader
    )
    assert list(workflow["on"]) == ["workflow_dispatch"]
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["measure"]
    assert job["runs-on"] == "ubuntu-24.04"
    checkouts = [
        s["with"] for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@")
    ]
    assert all(c["persist-credentials"] == "false" for c in checkouts)
    assert {c["path"]: c["ref"] for c in checkouts if "path" in c} == quiet.REVISIONS
    assert any("python scripts/quiet_benchmark.py" in s.get("run", "") for s in job["steps"])


def test_three_quiet_windows_required() -> None:
    assert quiet.ORDER == ("before", "after", "after", "before") * 2
    assert quiet.admit([0.1, 0.11, 0.12])
    assert not quiet.admit([0.1, 0.11])
    assert not quiet.admit([0, 0.13, 0])
    assert not quiet.admit([0.13, 0, 0])
    assert not quiet.admit([0, 0, float("nan")])
    # Includes iowait and steal as non-idle, not guest again.
    assert quiet.busy((0,) * 8, (1, 1, 1, 90, 1, 1, 1, 4)) == pytest.approx(0.10)
    assert quiet.busy((1,) * 8, (1,) * 8) == 1


@pytest.mark.parametrize("side", ["before", "after"])
def test_require_exact_provenance_and_parity(side: str) -> None:
    case = {
        "outputs": {},
        "counts": {"unchanged": {"geometry_preparations": 4000 if side == "before" else 0}},
    }
    data = {
        "baseline_revision": quiet.REVISIONS[side],
        "working_tree_modified": False,
        "recorder_measurement": "local_sqlite_recorder",
        "repeats": 2,
        "parity": dict.fromkeys(quiet.PARITY, True),
        "cases": {"1000": case},
    }
    # A different output must never become the baseline by accident.
    with pytest.raises(ValueError, match="digest"):
        quiet.validate(side, data)
    for key, value in [
        ("working_tree_modified", True),
        ("baseline_revision", "wrong"),
        ("parity", {}),
        ("parity", dict.fromkeys(quiet.PARITY, False)),
        ("repeats", 1),
        ("recorder_measurement", "none"),
    ]:
        with pytest.raises(ValueError, match="provenance"):
            quiet.validate(side, {**data, key: value})
    case["counts"]["unchanged"]["geometry_preparations"] = 1
    with pytest.raises(ValueError, match="preparations"):
        quiet.validate(side, data)
