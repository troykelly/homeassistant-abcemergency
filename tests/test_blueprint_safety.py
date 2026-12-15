"""Safety contracts for the critical containment blueprint."""

from __future__ import annotations

from pathlib import Path

import yaml
from jinja2 import Environment

BLUEPRINT = (
    Path(__file__).parents[1] / "blueprints/automation/abc_emergency_inside_emergency_warning.yaml"
)


def render_notification(incidents: list[dict[str, str]]) -> tuple[str, str]:
    """Render blueprint variables and the message with a source fixture."""
    document = yaml.load(BLUEPRINT.read_text(), Loader=yaml.BaseLoader)
    environment = Environment()
    variables = document["variables"]
    warning_headline = environment.from_string(variables["warning_headline"]).render(
        incidents=incidents
    )
    warning_id = environment.from_string(variables["warning_id"]).render(incidents=incidents)
    warning_url = environment.from_string(variables["warning_url"]).render(incidents=incidents)
    warning_instructions = environment.from_string(variables["warning_instructions"]).render(
        incidents=incidents
    )
    message = environment.from_string(document["action"][0]["message"]).render(
        warning_headline=warning_headline,
        warning_id=warning_id,
        warning_instructions=warning_instructions,
    )
    return message, warning_url


def test_blueprint_relays_evacuation_and_shelter_source_actions() -> None:
    """Keep source-specific evacuation and shelter instructions intact."""
    evacuation, _ = render_notification(
        [
            {
                "id": "AUREMER-evacuation",
                "headline": "Evacuate Koolewong now",
                "instructions": "Leave immediately via the northern route.",
                "warning_url": "https://www.abc.net.au/emergency/warning/AUREMER-evacuation",
            }
        ]
    )
    shelter, _ = render_notification(
        [
            {
                "id": "AUREMER-shelter",
                "headline": "Shelter indoors at Koolewong",
                "instructions": "Shelter indoors. Keep doors and windows closed.",
                "warning_url": "https://www.abc.net.au/emergency/warning/AUREMER-shelter",
            }
        ]
    )

    assert "Evacuate Koolewong now" in evacuation
    assert "Leave immediately via the northern route." in evacuation
    assert "Shelter indoors at Koolewong" in shelter
    assert "Shelter indoors. Keep doors and windows closed." in shelter


def test_missing_instructions_use_official_source_fallback() -> None:
    """Direct to ABC Emergency when the source has no instructions."""
    message, _ = render_notification(
        [
            {
                "id": "AUREMER-no-instructions",
                "headline": "Emergency Warning for Koolewong",
                "instructions": "",
                "warning_url": "",
            }
        ]
    )

    assert "Emergency Warning for Koolewong" in message
    assert "AUREMER-no-instructions" in message
    assert "Check the official ABC Emergency warning for protective actions." in message


def test_warning_action_uses_specific_url_with_generic_fallback() -> None:
    """Use source URL, derived ID URL, or the generic official page in that order."""
    document = yaml.load(BLUEPRINT.read_text(), Loader=yaml.BaseLoader)
    specific, specific_url = render_notification(
        [
            {
                "id": "AUREMER-123",
                "headline": "Warning",
                "instructions": "",
                "warning_url": "https://abc.example/warning/123",
            }
        ]
    )
    derived, derived_url = render_notification(
        [{"id": "AUREMER-123", "headline": "Warning", "instructions": "", "warning_url": ""}]
    )
    generic, generic_url = render_notification([])

    assert "Warning" in specific and specific_url == "https://abc.example/warning/123"
    assert "AUREMER-123" in derived
    assert derived_url == "https://www.abc.net.au/emergency/warning/AUREMER-123"
    assert "Emergency Warning" in generic
    assert generic_url == "https://www.abc.net.au/emergency"
    uri = document["action"][0]["data"]["actions"][0]["uri"]
    assert uri == "{{ warning_url }}"
    assert "https://www.abc.net.au" not in uri


def test_documented_containment_examples_do_not_prefix_absolute_warning_urls() -> None:
    """Do not prepend the ABC host to an already absolute warning URL."""
    for path in (
        Path(__file__).parents[1] / "docs/automations.md",
        Path(__file__).parents[1] / "docs/containment-safety.md",
    ):
        text = path.read_text()
        assert "'https://www.abc.net.au' ~ incidents[0].warning_url" not in text


def test_warning_identity_and_critical_delivery_are_preserved() -> None:
    """Keep incident identity and urgent delivery settings in the alert."""
    document = yaml.load(BLUEPRINT.read_text(), Loader=yaml.BaseLoader)
    action = document["action"][0]

    assert "warning_headline" in action["message"]
    assert "warning_id" in action["message"]
    assert action["title"] == "Emergency Warning"
    assert action["data"]["priority"] == "critical"
    assert action["data"]["ttl"] == "0"
    assert action["data"]["push"]["sound"]["critical"] == "1"
