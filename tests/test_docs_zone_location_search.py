"""Zone setup docs describe Home Assistant's built-in place search and its limits (#142)."""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).parents[1] / "docs"


def _location_selection_section() -> str:
    text = (DOCS / "configuration.md").read_text(encoding="utf-8")
    start = text.index("### Location Selection")
    end = text.index("\n### ", start + 1)
    return text[start:end]


def test_location_selection_names_built_in_search_and_version() -> None:
    """Search is Home Assistant's own feature and needs 2026.12 or later."""
    section = _location_selection_section()
    assert "**Searching for a place** (Home Assistant 2026.12 or later)" in section
    assert "Before 2026.12 there is no search box." in section
    # HA 2026.12.0 pins home-assistant-frontend 20261125.4, the first release with search.
    assert "frontend 20261125.4" in section


def test_location_selection_quotes_home_assistant_disclosure() -> None:
    """The privacy note cites the notice Home Assistant itself shows under the box."""
    section = _location_selection_section()
    assert (
        "Searches are sent directly to OpenStreetMap, which may receive your IP "
        "address. See its privacy policy." in section
    )
    assert "https://wiki.osmfoundation.org/wiki/Privacy_Policy" in section


def test_location_selection_discloses_openstreetmap() -> None:
    """Users are told the search text goes to OpenStreetMap and how to avoid it."""
    section = _location_selection_section()
    assert "directly to OpenStreetMap, which may receive your IP address" in section
    assert "use the map or enter coordinates" in section


def test_location_selection_warns_about_postcode_and_duplicate_names() -> None:
    """Results lack a postcode; duplicate suburb names must be checked on the map."""
    section = _location_selection_section()
    assert "never the postcode" in section
    assert "Richmond" in section
    assert "may not pinpoint your home" in section
    assert "Check the pin on the map" in section


def test_manual_location_paths_remain_documented() -> None:
    """Map click and manual coordinates stay available without search."""
    section = _location_selection_section()
    assert "**Clicking on the map**" in section
    assert "**Manual coordinates**" in section
