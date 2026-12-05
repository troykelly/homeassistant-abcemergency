"""Keep documented incident cards readable and free of unsupported claims."""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).parents[1] / "docs"


def test_containment_card_shows_authority_age_and_last_known_status() -> None:
    """Containment dashboard shows authority, age, and last-known status."""
    text = (DOCS / "advanced.md").read_text()
    section = text.split("### Containment Safety Dashboard", 1)[1].split(
        "### Filter by Alert Level", 1
    )[0]
    for attribute in ("source", "warning_age_text", "warning_status", "warning_url"):
        assert f"'{attribute}'" in section
    assert "- **Alert Level:**" not in section
