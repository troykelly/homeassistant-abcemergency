"""Warn readers before any entry point to the unsafe briefing example (#281)."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "marker",
    [
        "emergency_briefing:",
        "script.emergency_briefing",
        "EmergencyBriefing:",
        "No active emergencies near your location.",
    ],
)
def test_no_installable_briefing_or_caller(marker: str) -> None:
    guide = (ROOT / "docs/scripts.md").read_text()
    assert marker not in "\n".join(guide.split("```")[1::2])
    assert "script.emergency_briefing" in guide
    assert "No active emergencies near your location." in guide


@pytest.mark.parametrize("index", ["README.md", "docs/README.md"])
def test_scripts_index_flags_briefing(index: str) -> None:
    row = next(line for line in (ROOT / index).read_text().splitlines() if "[Scripts]" in line)
    assert "Do not use Emergency Briefing" in row


def test_every_briefing_example_has_a_prior_warning() -> None:
    guide = (ROOT / "docs/scripts.md").read_text()
    for section in guide.split("\n## "):
        if "emergency_briefing" in section:
            assert "Do not use Emergency Briefing" in section.partition("```yaml")[0]
    advisory = guide.split("## Emergency Briefing Script", 1)[1].partition("```yaml")[0]
    for phrase in ("official warnings", "zone or person", "outside", "copied", "does not"):
        assert phrase in " ".join(advisory.lower().split())
