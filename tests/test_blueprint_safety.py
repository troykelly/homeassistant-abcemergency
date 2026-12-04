"""Safety contracts for the critical containment blueprint."""

from __future__ import annotations

from pathlib import Path

import yaml

BLUEPRINT = (
    Path(__file__).parents[1] / "blueprints/automation/abc_emergency_inside_emergency_warning.yaml"
)


def test_critical_notification_never_invents_protective_action() -> None:
    """Keep urgency, but direct people to the issuing authority for action."""
    document = yaml.load(BLUEPRINT.read_text(), Loader=yaml.BaseLoader)
    action = document["action"][0]

    assert action["title"] == "Emergency Warning"
    assert "EVACUATE" not in action["title"].upper()
    assert "check the official warning now for protective actions" in action["message"].lower()
    assert "evacuate" not in action["message"].lower()
    assert action["data"]["priority"] == "critical"
    assert action["data"]["ttl"] == "0"
    assert action["data"]["push"]["sound"]["critical"] == "1"


def test_notification_keeps_official_warning_action_visible() -> None:
    """Provide a direct action to open official warning information."""
    document = yaml.load(BLUEPRINT.read_text(), Loader=yaml.BaseLoader)
    action = document["action"][0]
    notification_actions = action["data"]["actions"]

    assert notification_actions == [
        {
            "action": "URI",
            "title": "Open official ABC warning",
            "uri": "https://www.abc.net.au/emergency",
        }
    ]


def test_missing_incident_does_not_claim_containment() -> None:
    """Avoid asserting that the person is inside without incident context."""
    document = yaml.load(BLUEPRINT.read_text(), Loader=yaml.BaseLoader)
    message = document["action"][0]["message"].lower()

    assert "inside" not in message
    assert "may affect your area" in message
    assert "location status is unavailable or stale" in message
