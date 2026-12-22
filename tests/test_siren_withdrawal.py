"""Do not recommend unattended switch pulses for warning polygons (#278)."""

from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize(
    ("guide", "heading", "alias"),
    [
        ("automations.md", "## Siren/Alarm Activation", "ABC Emergency - Activate Siren"),
        (
            "containment-safety.md",
            "### Siren Activation",
            "Siren for Emergency Warning Containment",
        ),
    ],
)
def test_unsafe_siren_examples_are_withdrawn(guide: str, heading: str, alias: str) -> None:
    """Keep the old anchors and explain interruption before advising on copies."""
    text = (ROOT / "docs" / guide).read_text(encoding="utf-8")
    section = text.split(heading, 1)[1].split("\n##", 1)[0]
    assert "switch.emergency_siren" not in text
    assert "External sirens for critical alerts" not in text
    assert "Disable copies" in section and alias in section
    assert "30-second" in section and "switch off" in section
    assert "official warnings" in section and "check the switch" in section
    if guide == "automations.md":
        assert "overnight" in section and "unrelated" in section
    assert alias in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
