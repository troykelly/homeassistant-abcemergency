"""Issue #140: validate warning links in additional notification examples."""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).parents[1] / "docs"


def test_containment_imports_distinguish_the_blueprint_from_the_yaml_example() -> None:
    """Warn before either import; the example alone omits the fallback action."""
    for guide, heading in (
        ("automations.md", "### Critical Alert: Inside Emergency Warning Zone"),
        ("containment-safety.md", "### Maximum Urgency: Inside Emergency Warning Zone"),
    ):
        text = (DOCS / guide).read_text(encoding="utf-8")
        before_import, badge, _ = text.partition("abc_emergency_inside_emergency_warning.yaml)")
        assert badge
        advice = before_import.split("| Blueprint | Description | Import |")[-2][-850:]
        assert "Inside Emergency Warning" in advice
        assert "incident ID" in advice
        assert "official warnings" in advice
        example = text.split(heading, 1)[1].split("```yaml", 1)[0]
        assert "imported blueprint" in example
        assert "omits the button" in example
        assert "warning_url" in example
    guide = (DOCS / "automations.md").read_text(encoding="utf-8")
    assert "does not verify that the page matches the incident" in guide


def test_notification_guide_has_companion_manual_setup_without_a_test_send() -> None:
    """Manual setup steps configure Companion, but never send a notification."""
    text = (DOCS / "notifications.md").read_text(encoding="utf-8")
    section = text.split("## Mobile App Notifications", 1)[1].split("## Critical Alerts", 1)[0]

    assert "register" in section.lower() or "registered" in section.lower()
    assert "notify.mobile_app_<device_name>" in section
    assert "Settings → Devices & Services" in section
    assert "does not send a test notification" in section.lower()
    setup_section = section.split("### Basic Notification", 1)[0]
    assert "service: notify.mobile_app_your_phone" not in setup_section


def test_additional_companion_examples_open_only_the_selected_warning() -> None:
    """Android, Telegram, Signal and email examples use the exact warning URL."""
    text = (DOCS / "notifications.md").read_text(encoding="utf-8")
    for heading, next_heading in (
        ("### Android Actionable Notification", "## Group Notifications"),
        ("### Send Alert", "### With Inline Buttons"),
        ("### Send Email", "### HTML Email"),
        ("### HTML Email", "---"),
    ):
        section = text.split(heading, 1)[1].split(next_heading, 1)[0]
        assert "notification_incident" in section
        assert "warning_url" in section
        assert "Open ABC warning" in section
        assert "https://www.abc.net.au/emergency)" not in section

    html_email = text.split("### HTML Email", 1)[1].split("---", 1)[0]
    assert "{{ warning_url }}" in html_email
    assert "{% if warning_url %}" in html_email
    assert 'href="https://www.abc.net.au/emergency"' not in html_email
    assert "automation or script action fragment" in html_email.lower()
    assert "action:" in html_email
    assert "- service: notify.email_emergency" in html_email
    assert "incident.get('event_type')" in html_email
    assert "incident.get('headline')" in html_email
    assert (
        "state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type')" not in html_email
    )
    assert "state_attr('sensor.abc_emergency_home_nearest_incident', 'headline')" not in html_email
    assert "states('sensor.abc_emergency_home_nearest_incident')" not in html_email
    assert "'direction'" not in html_email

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

    signal_start = text.index("## Signal Messenger")
    signal_section = text[signal_start:].split("\n---", 1)[0]
    assert "warning_url" in signal_section
    assert "Open ABC warning" in signal_section
