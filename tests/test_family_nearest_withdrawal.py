"""Keep the two misleading Person notification recipes out of the guides (#278)."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("path", "heading", "alias"),
    [
        ("README.md", "### Family Member Safety Alert", "Family Member Near Emergency"),
        ("docs/automations.md", "## Family Member Safety Alerts", "Dad Near Emergency"),
    ],
)
def test_person_nearest_alert_withdrawn(path: str, heading: str, alias: str) -> None:
    """Preserve existing links and help users locate copies without publishing the YAML."""
    page = (ROOT / path).read_text()
    section = page.split(heading, 1)[1].split("\n#", 1)[0]
    assert 'title: "Emergency Near Dad"' not in page
    assert "binary_sensor.abc_emergency_dad_active_alert" not in section
    assert alias in section and "Do not use" in section
    assert "polygon" in section and "unrelated" in section
    assert "official warnings" in section and "copies" in section
    if path == "docs/automations.md":
        assert "ABC Emergency - Family Member Emergency Warning" in section
        assert "abc_emergency_family_emergency_warning" in section
        assert "_emergency_warning" in section and "Disable" in section
        assert "- id: abc_emergency_family_emergency_warning" not in page


def test_person_nearest_upgrade_advisory() -> None:
    """Both aliases must be searchable in the upgrade notes."""
    text = (ROOT / "CHANGELOG.md").read_text()
    assert "Dad Near Emergency" in text and "Family Member Near Emergency" in text
