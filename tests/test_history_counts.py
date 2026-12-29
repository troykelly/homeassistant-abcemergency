"""Exercise the offline history metadata check without a live config directory."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "history_counts.py"
KEY = "abcemergency_seen_incidents_private-entry"


def _run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-S", str(SCRIPT)],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )


def test_history_metadata_only(tmp_path: Path) -> None:
    storage = tmp_path / ".storage"
    storage.mkdir()
    (storage / "core.config_entries").write_bytes(b"not parsed")
    (storage / "unrelated").symlink_to(tmp_path)
    empty = _run(tmp_path)
    assert (empty.returncode, empty.stdout, empty.stderr) == (
        0,
        "matching=0 recovery_names=0 group_or_other_read=0\n",
        "",
    )
    for suffix, mode in [
        ("", 0o600),
        (".corrupt.2026-12-19T01:02:03+00:00", 0o644),
        ("2", 0o040),
        ("3", 0o000),
    ]:
        path = storage / (KEY + suffix)
        path.write_bytes(b"private-id\xff")
        path.chmod(mode)
    before = {p.name: p.lstat() for p in storage.iterdir()}
    result = _run(tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "matching=4 recovery_names=1 group_or_other_read=2\n",
        "",
    )
    assert before == {p.name: p.lstat() for p in storage.iterdir()}


@pytest.mark.parametrize("case", ["missing", "wrong", "link", "directory", "fifo", "linked_root"])
def test_incomplete_inventory_never_reports_zero(tmp_path: Path, case: str) -> None:
    storage = tmp_path / ".storage"
    if case == "linked_root":
        storage.symlink_to(tmp_path)
    elif case != "missing":
        storage.mkdir()
    if case not in ("wrong", "missing"):
        (storage / "core.config_entries").touch()
        (storage / KEY).touch()
        bad = storage / (KEY + ".corrupt.private")
        if case == "link":
            bad.symlink_to(storage / KEY)
        elif case == "directory":
            bad.mkdir()
        elif case == "fifo":
            os.mkfifo(bad)
    result = _run(tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        1,
        "",
        "History check incomplete. No counts available.\n",
    )
