"""Do not attribute a tier to the nearest headline in copyable recipes (#286)."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("page", "heading", "alias"),
    [
        ("README.md", "### 3. Create Your First Automation", "Emergency Warning Alert"),
        ("README.md", "### Tiered Notifications by Warning Level", "Advice Notification"),
        ("docs/automations.md", "## Basic Alert Notification", "abc_emergency_basic_alert"),
    ],
)
def test_withdrawn_tier_examples(page: str, heading: str, alias: str) -> None:
    """Keep links to the warnings, not the original unsafe YAML."""
    text = (ROOT / page).read_text()
    section = text.split(heading, 1)[1].split("\n##", 1)[0]
    assert "```yaml" not in section
    assert alias in section and "Do not use" in section
    assert "unrelated" in section and "same tier" in section
    assert "official warnings" in section and "copies" in section
    assert "You'll now receive critical alerts" not in text


def test_upgrade_notes_distinguish_tier_examples_from_blueprints() -> None:
    text = (
        (ROOT / "CHANGELOG.md").read_text().split("### Safety advisory", 1)[1].split("\n##", 1)[0]
    )
    assert "Emergency Warning Alert" in text and "abc_emergency_basic_alert" in text
    assert "Nearest Incident" in text and "blueprints" in text
