"""Keep the documented radio-station card accessible and links-only (issue #147)."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment

DOCS = Path(__file__).parents[1] / "docs"
_ENTITY = "sensor.abc_emergency_home_nearest_incident"


def _radio_card_template() -> str:
    """Return the Jinja body of the documented accessible radio station card."""
    text = (DOCS / "entities.md").read_text()
    section = text.split("### Accessible Radio Station Links", 1)[1]
    section = section.split("\n## Using Entities in Automations", 1)[0]
    return section.split("content: |", 1)[1].split("```", 1)[0]


def _render_card(station: str | None, station_url: str | None) -> str:
    """Render the documented card with a stub nearest-incident attribute lookup."""
    template = _radio_card_template()

    def state_attr(entity_id: str, name: str) -> object:
        if entity_id != _ENTITY:
            return None
        if name == "abc_radio_station":
            return station
        if name == "abc_radio_url":
            return station_url
        return None

    env = Environment(autoescape=False)
    return env.from_string(template).render(state_attr=state_attr)


def test_card_shows_station_for_sydney_region() -> None:
    """Sydney's station renders with its link and a regional-broadcast disclaimer."""
    rendered = _render_card("ABC Radio Sydney", "https://www.abc.net.au/sydney/live")

    assert "ABC Radio Sydney" in rendered
    assert "[Listen to ABC Radio Sydney](https://www.abc.net.au/sydney/live)" in rendered
    assert "not the official warning instruction" in rendered


def test_card_shows_station_for_a_different_region() -> None:
    """A second, distinct region renders its own station name and link."""
    rendered = _render_card("ABC South East NSW", "https://www.abc.net.au/southeastnsw/live")

    assert "[Listen to ABC South East NSW](https://www.abc.net.au/southeastnsw/live)" in rendered
    assert "ABC Radio Sydney" not in rendered


def test_card_shows_station_name_with_no_dead_link_when_url_missing() -> None:
    """A station lookup failure (no safe link) shows the name but no link markup."""
    rendered = _render_card("ABC Weird Region", None)

    assert "ABC Weird Region" in rendered
    assert "[Listen to" not in rendered
    assert "None" not in rendered


def test_card_is_empty_when_no_regional_metadata_at_all() -> None:
    """With no station at all, the whole block is skipped: no stray text or 'None'."""
    rendered = _render_card(None, None)

    assert rendered.strip() == ""
    assert "None" not in rendered


def test_card_link_text_names_the_station_not_a_bare_url() -> None:
    """The link's accessible name is the station name, not the raw URL (keyboard/SR usable)."""
    rendered = _render_card("ABC Radio Sydney", "https://www.abc.net.au/sydney/live")
    assert "[https://www.abc.net.au" not in rendered


def test_card_template_has_no_aria_label_markup() -> None:
    """The Lovelace markdown card has no aria-label support; none should be used."""
    template = _radio_card_template()
    assert "aria-label" not in template
