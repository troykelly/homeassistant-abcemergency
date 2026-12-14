"""Every module of the integration must be in the commit, not only on disk (issue #253).

A module that .gitignore matches imports fine in a work tree and is missing
from every clone and release.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="not a git checkout")
def test_every_integration_module_is_tracked_by_git() -> None:
    """No module on disk is left out of the repository."""
    package = ROOT / "custom_components" / "abcemergency"
    on_disk = {path.relative_to(ROOT).as_posix() for path in package.rglob("*.py")}
    tracked = set(
        subprocess.run(
            ["git", "ls-files", "-z", "--", "custom_components/abcemergency"],
            cwd=ROOT,
            capture_output=True,
            check=True,
            text=True,
        ).stdout.split("\0")
    )

    assert on_disk
    assert on_disk - tracked == set()
