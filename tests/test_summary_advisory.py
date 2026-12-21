"""Do not redistribute summaries that can falsely clear a person (#278)."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize(
    ("page", "heading", "identifier"),
    [
        ("advanced.md", "### Nearest Incident Summary Sensor", "emergency_summary"),
        ("advanced.md", "### Emergency Status Card", "Emergency Status"),
        ("scripts.md", "## Emergency Info Summary", "script.emergency_summary"),
    ],
)
def test_summary_withdrawal(page: str, heading: str, identifier: str) -> None:
    """Keep each old anchor and identify affected copies without offering YAML."""
    text = (ROOT / "docs" / page).read_text()
    section = text.split(heading, 1)[1].split("\n#", 1)[0]
    assert "```" not in section
    assert identifier in section
    assert "Do not use" in section and "Check official warnings" in section
    assert "Person" in section and "polygon" in section
    assert "copies" in section
    assert "script.emergency_summary" not in "".join(
        part.split("```", 1)[0] for part in text.split("```yaml")[1:]
    )
    advisory = (ROOT / "CHANGELOG.md").read_text().split("### Added", 1)[0]
    assert heading.lstrip("# ") in advisory
