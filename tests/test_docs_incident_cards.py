"""Keep documented incident cards readable and free of unsupported claims."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment

DOCS = Path(__file__).parents[1] / "docs"

_CARD_LINK = (
    "**Official warning:** [Open ABC warning]"
    "({{ incident.attributes.get('warning_url', 'https://www.abc.net.au/emergency') }})"
)


def _containment_card_template() -> str:
    """Return the Jinja body of the documented containment card."""
    text = (DOCS / "advanced.md").read_text()
    section = text.split("### Containment Safety Dashboard", 1)[1]
    section = section.split("### Filter by Alert Level", 1)[0]
    return section.split("content: |", 1)[1].split("style:", 1)[0]


def test_containment_card_shows_authority_age_and_last_known_status() -> None:
    """Containment dashboard shows authority, age, and last-known status."""
    template = _containment_card_template()
    for attribute in ("source", "warning_age_text", "warning_status", "warning_url"):
        assert f"'{attribute}'" in template
    assert "- **Alert Level:**" not in template


def test_containment_card_renders_no_link_fallback_without_warning_url() -> None:
    """An incident with no source link must not render the literal text 'None'."""
    template = _containment_card_template()
    incident = {
        "attributes": {
            "headline": "Koolewong",
            "source": "NSW RFS",
            "alert_text": "Watch and Act",
            "warning_age_text": "2 hours ago",
            "warning_status": "current",
            "warning_url": None,
        }
    }
    env = Environment(autoescape=False)
    rendered = env.from_string(template).render(
        state_attr=lambda _entity, _name: ["binary_sensor.stub"],
        states={"binary_sensor": {"stub": incident}},
        incident=incident,
    )

    assert "(None)" not in rendered
    assert "No official link available" in rendered
    assert "Open ABC warning" not in rendered
    assert "**Issued by:** NSW RFS" in rendered
