"""Keep example files zone-neutral: placeholders, not one hardcoded zone name (#180)."""

from __future__ import annotations

import re
from pathlib import Path

EXAMPLES = Path(__file__).parents[1] / "examples"
ZONE_PLACEHOLDER = "your_zone"
TITLE_PLACEHOLDER = "ABC Emergency (Your Zone)"


def _example_files() -> list[Path]:
    """Return every example file that a user copies into Home Assistant."""
    return sorted(p for p in EXAMPLES.rglob("*") if p.is_file() and p.suffix in {".yaml", ".md"})


def _yaml_files() -> list[Path]:
    """Return the copyable YAML card and dashboard files, not the README prose."""
    return sorted(p for p in EXAMPLES.rglob("*.yaml") if p.is_file())


def test_examples_do_not_hardcode_treehouse_zone_name() -> None:
    """No example file names the treehouse zone in entity IDs or titles."""
    offenders = [
        f"{path.relative_to(EXAMPLES)}:{number}"
        for path in _example_files()
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if re.search(r"treehouse", line, re.IGNORECASE)
    ]
    assert offenders == []


def test_example_entity_ids_use_zone_placeholder() -> None:
    """Every abc_emergency entity ID in the examples uses the zone placeholder."""
    entity_ids = [
        match
        for path in _yaml_files()
        for match in re.findall(
            r"\b(?:sensor|binary_sensor|geo_location)\.abc_emergency_\w+", path.read_text()
        )
    ]
    assert entity_ids, "examples should reference ABC Emergency entities"
    unplaceholdered = [
        e
        for e in entity_ids
        if not e.startswith(f"sensor.abc_emergency_{ZONE_PLACEHOLDER}_")
        and not e.startswith(f"binary_sensor.abc_emergency_{ZONE_PLACEHOLDER}_")
        and not e.startswith(f"geo_location.abc_emergency_{ZONE_PLACEHOLDER}_")
    ]
    assert unplaceholdered == []


def test_example_config_entry_titles_use_title_placeholder() -> None:
    """Map source titles in the examples use the placeholder config-entry title."""
    titles = [
        match
        for path in _yaml_files()
        for line in path.read_text().splitlines()
        if not line.lstrip().startswith("#")
        for match in re.findall(r'"ABC Emergency \([^)]*\)"', line)
    ]
    assert titles, "examples should reference a config entry title"
    assert set(titles) == {f'"{TITLE_PLACEHOLDER}"'}


def test_examples_readme_documents_zone_substitution() -> None:
    """The examples README explains how to replace the zone placeholders."""
    text = (EXAMPLES / "README.md").read_text()
    assert f"`{ZONE_PLACEHOLDER}`" in text
    assert f"`{TITLE_PLACEHOLDER}`" in text
