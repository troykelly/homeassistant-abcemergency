"""Tests for repository tooling configuration that must fail when checks drift."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_test_requirements_are_all_locked() -> None:
    """Ensure every declared test requirement appears in the pinned lock."""
    requirements = (ROOT / "requirements_test.txt").read_text().splitlines()
    lock = (ROOT / "requirements_test.lock").read_text().splitlines()
    locked_names = {line.split("=", maxsplit=1)[0].strip().lower() for line in lock}
    required_names = {
        line.split("=", maxsplit=1)[0].strip().lower()
        for line in requirements
        if line and not line.startswith("#")
    }

    assert required_names <= locked_names
    assert all("==" in line for line in lock)


def test_mypy_configuration_does_not_ignore_home_assistant() -> None:
    """Ensure strict mypy checks HA imports instead of silently skipping them."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    overrides = config["tool"]["mypy"].get("overrides", [])

    assert not any("homeassistant.*" in item.get("module", "") for item in overrides)
