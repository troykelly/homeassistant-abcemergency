"""Tests for repository tooling configuration that must fail when checks drift."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_test_requirements_are_all_locked_with_hashes() -> None:
    """Ensure declared test tools appear in the hash-locked dependency file."""
    requirements = (ROOT / "requirements_test.txt").read_text().splitlines()
    lock = (ROOT / "requirements_test.lock").read_text()
    locked_names = {
        line.split("=", maxsplit=1)[0].strip().lower()
        for line in lock.splitlines()
        if line and not line.startswith(("#", " ")) and "==" in line
    }
    required_names = {
        line.split("=", maxsplit=1)[0].strip().lower()
        for line in requirements
        if line and not line.startswith("#")
    }

    assert required_names <= locked_names
    assert "--hash=sha256:" in lock


def test_contributor_setup_documents_pinned_lock_upgrade() -> None:
    """Ensure lock creation uses a deterministic, pinned command."""
    guide = (ROOT / "CONTRIBUTING.md").read_text()

    assert "pip==25.3 pip-tools==7.5.3" in guide
    assert "pip-compile --index-url https://pypi.org/simple" in guide
    assert "CUSTOM_COMPILE_COMMAND='pip-compile --index-url https://pypi.org/simple" in guide
    assert "pip-compile --index-url https://pypi.org/simple --generate-hashes" in guide
    assert "--allow-unsafe --resolver=backtracking --output-file requirements_test.lock" in guide


def test_mypy_configuration_does_not_ignore_home_assistant() -> None:
    """Ensure strict mypy checks HA imports instead of silently skipping them."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    overrides = config["tool"]["mypy"].get("overrides", [])

    assert not any("homeassistant.*" in item.get("module", "") for item in overrides)
