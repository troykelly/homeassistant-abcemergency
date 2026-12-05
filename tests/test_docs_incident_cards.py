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


def test_scripts_default_branch_is_only_reached_without_untiered_extreme() -> None:
    """The 'No active emergencies' fallback must sit after an untiered-extreme guard.

    The default announces 'No active emergencies'. For an untiered extreme
    hazard that line must never be reached, so the guard branch must come
    first and must match active_alert ON with hazard severity 'extreme'.
    """
    text = (DOCS / "scripts.md").read_text()
    default_index = text.index("# No active alerts")
    guard_index = text.index("Untiered extreme hazard")
    assert guard_index < default_index
    guard_block = text[guard_index:default_index]
    assert "binary_sensor.abc_emergency_home_active_alert" in guard_block
    assert '"extreme"' in guard_block
    assert "Emergency Warning" not in guard_block
    assert "all clear" not in guard_block.lower()


def _automation_section(heading: str) -> str:
    """Return the markdown body of one automations.md section."""
    text = (DOCS / "automations.md").read_text()
    return text.split(heading, 1)[1].split("\n## ", 1)[0]


def _yaml_blocks(section: str) -> str:
    """Return the concatenated YAML code blocks of a section (what users copy)."""
    return "\n".join(part.split("```", 1)[0] for part in section.split("```yaml")[1:])


def test_automations_untiered_extreme_automation_has_no_emergency_warning_wording() -> None:
    """The untiered extreme automation gives source instructions, not an official tier."""
    yaml_text = _yaml_blocks(_automation_section("## Severe Hazard With No Official Tier"))
    assert "highest_hazard_severity" in yaml_text
    assert '"extreme"' in yaml_text
    assert "priority: high" in yaml_text
    assert "Emergency Warning" not in yaml_text
    assert "all clear" not in yaml_text.lower()


def test_automations_exit_zone_does_not_imply_all_clear() -> None:
    """Leaving a polygon is not an all-clear; the exit automation must say so."""
    yaml_text = _yaml_blocks(_automation_section("## Entered/Exited Polygon Events"))
    assert "Left Emergency Zone" not in yaml_text
    assert "all clear" not in yaml_text.lower()


def test_entities_documents_highest_hazard_severity_untiered_extreme() -> None:
    """entities.md documents the hazard severity sensor and the untiered extreme case."""
    text = (DOCS / "entities.md").read_text()
    assert "highest_hazard_severity" in text
    assert "untiered" in text.lower() or "no official tier" in text.lower()
    active_alert = text.split("### active_alert", 1)[1].split("### emergency_warning", 1)[0]
    assert "untiered" in active_alert.lower() or "no official tier" in active_alert.lower()


def test_entities_alert_level_does_not_list_extreme_as_tier() -> None:
    """Alert-level text must not present 'extreme' as an AWS tier in the incident list."""
    text = (DOCS / "entities.md").read_text()
    assert "alert_level` (string): Warning level (extreme, severe, moderate, minor)" not in text
