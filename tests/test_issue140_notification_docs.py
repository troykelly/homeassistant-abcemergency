"""Issue #140: validate warning links in additional notification examples."""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).parents[1] / "docs"


def test_notification_guide_offers_no_setup_or_message_to_copy() -> None:
    """The guide is withdrawn, so no example can carry a wrong link."""
    text = (DOCS / "notifications.md").read_text(encoding="utf-8")

    assert "withdrawn" in text.lower()
    assert "```" not in text
    assert "notify." not in text


def test_containment_examples_open_only_the_selected_warning() -> None:
    """Recognition copies keep the exact warning URL."""
    for doc_name, heading, next_heading in (
        (
            "automations.md",
            "### Critical Alert: Inside Emergency Warning Zone",
            "### Family Member Inside Emergency Zone",
        ),
        (
            "containment-safety.md",
            "### Maximum Urgency: Inside Emergency Warning Zone",
            "### Entered Emergency Zone Alert",
        ),
    ):
        doc = (DOCS / doc_name).read_text(encoding="utf-8")
        section = doc.split(heading, 1)[1].split(next_heading, 1)[0]
        section = section.split("```yaml", 1)[1].split("```", 1)[0]
        assert "warning_url" in section
        assert "incidents[0].warning_url" in section
        assert "else []" in section
        assert "else ('https://www.abc.net.au/emergency/warning/'" not in section
        assert "else 'https://www.abc.net.au/emergency'" not in section
        action_template = section.split("actions: >-", 1)[1].split("priority:", 1)[0]
        assert (
            "{% set incidents = state_attr('binary_sensor.abc_emergency_home_inside_emergency_warning', 'incidents') %}"
            in action_template
        )
        assert "incidents[0].warning_url" in action_template
        assert "else []" in action_template
