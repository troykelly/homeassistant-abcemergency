"""Keep documented zone titles on the generic placeholder, not a personal name."""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).parents[1] / "docs"


def test_dashboard_maps_uses_placeholder_zone_title() -> None:
    """The dashboard map source table must not show the 'Treehouse' zone title."""
    text = (DOCS / "dashboard-maps.md").read_text(encoding="utf-8")
    assert "treehouse" not in text.lower()
    assert "ABC Emergency (Your Zone)" in text
