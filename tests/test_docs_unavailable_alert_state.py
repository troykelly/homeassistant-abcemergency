"""Advanced docs must not claim 'no alerts' when the alert sensor is unavailable.

Issue #178: when ``active_alert`` is unavailable the state is unknown. The
documented templates must not say 'No active alerts', 'All Clear' or
'No active emergencies' in that case.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from jinja2 import Environment

DOCS = Path(__file__).parents[1] / "docs"

_FORBIDDEN_WHEN_UNKNOWN: Final = (
    "No active alerts",
    "All Clear",
    "No active emergencies",
)

_HOME_ALERT: Final = "binary_sensor.abc_emergency_home_active_alert"
_MEMBER_ALERTS: Final = (
    "binary_sensor.abc_emergency_mum_active_alert",
    "binary_sensor.abc_emergency_dad_active_alert",
    "binary_sensor.abc_emergency_child_active_alert",
)


def _advanced() -> str:
    return (DOCS / "advanced.md").read_text()


def _summary_template() -> str:
    """Return the Jinja state body of the Emergency Summary sensor."""
    section = _advanced().split('name: "Emergency Summary"', 1)[1]
    return section.split("state: >", 1)[1].split("attributes:", 1)[0]


def _family_template() -> str:
    """Return the Jinja state body of the Family Emergency Status sensor."""
    section = _advanced().split('name: "Family Emergency Status"', 1)[1]
    return section.split("state: >", 1)[1].split("attributes:", 1)[0]


def _family_attributes_template() -> str:
    """Return the Jinja attribute bodies of the Family Emergency Status sensor."""
    section = _advanced().split('name: "Family Emergency Status"', 1)[1]
    return section.split("attributes:", 1)[1].split("### ", 1)[0].split("---", 1)[0]


def _card_template() -> str:
    """Return the Jinja markdown body of the Emergency Status card."""
    section = _advanced().split("### Emergency Status Card", 1)[1]
    return section.split("content: |", 1)[1].split("- type: entities", 1)[0]


def _render(template: str, states: dict[str, str]) -> str:
    """Render a documented template against a fake state machine."""

    def states_fn(entity: str) -> str:
        return states.get(entity, "unknown")

    def is_state(entity: str, value: str) -> bool:
        return states.get(entity) == value

    def state_attr(entity: str, name: str) -> str:
        del entity, name
        return "x"

    env = Environment(autoescape=False)
    return env.from_string(template).render(
        states=states_fn,
        is_state=is_state,
        state_attr=state_attr,
    )


def _unavailable_home() -> dict[str, str]:
    return {_HOME_ALERT: "unavailable"}


def _unavailable_family() -> dict[str, str]:
    return dict.fromkeys(_MEMBER_ALERTS, "unavailable")


def _assert_no_false_clear(rendered: str) -> None:
    for phrase in _FORBIDDEN_WHEN_UNKNOWN:
        assert phrase not in rendered, f"unknown state rendered {phrase!r}"
    assert "unknown" in rendered.lower()


def test_summary_unavailable_active_alert_is_unknown_not_no_alerts() -> None:
    """Emergency Summary with active_alert unavailable must say unknown."""
    rendered = _render(_summary_template(), _unavailable_home())
    _assert_no_false_clear(rendered)


def test_summary_off_active_alert_still_says_no_active_alerts() -> None:
    """Emergency Summary with active_alert off keeps the quiet wording."""
    rendered = _render(_summary_template(), {_HOME_ALERT: "off"})
    assert "No active alerts" in rendered


def test_family_unavailable_members_are_not_all_clear() -> None:
    """Family status with unavailable member sensors must not say All Clear."""
    rendered = _render(_family_template(), _unavailable_family())
    _assert_no_false_clear(rendered)


def test_family_unavailable_member_attributes_are_not_clear() -> None:
    """Family status member attributes must not report Clear when unknown."""
    rendered = _render(_family_attributes_template(), _unavailable_family())
    assert "Clear" not in rendered
    assert "Unknown" in rendered


def test_family_all_off_still_says_all_clear() -> None:
    """Family status with every member off keeps the All Clear wording."""
    states = dict.fromkeys(_MEMBER_ALERTS, "off")
    rendered = _render(_family_template(), states)
    assert "All Clear" in rendered


def test_card_unavailable_active_alert_is_unknown_not_no_emergencies() -> None:
    """Emergency Status card with active_alert unavailable must say unknown."""
    rendered = _render(_card_template(), _unavailable_home())
    _assert_no_false_clear(rendered)


def test_card_off_active_alert_still_says_no_active_emergencies() -> None:
    """Emergency Status card with active_alert off keeps the quiet wording."""
    rendered = _render(_card_template(), {_HOME_ALERT: "off"})
    assert "No active emergencies" in rendered
