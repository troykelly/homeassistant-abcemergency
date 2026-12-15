"""Advanced docs must not claim 'no alerts' when active_alert is unavailable.

Issue #178: found in review of #174. ``docs/advanced.md`` (Nearest Incident
Summary Sensor, Family Safety Status Sensor, and the Emergency Status Card)
show "No active alerts" or "All Clear" for the else/default branch of the
``active_alert`` binary sensor template. That branch also renders when the
sensor is ``unavailable`` or ``unknown``, not only when it is truly ``off``.
The templates must distinguish the unknown/unavailable state from the real
off state, matching the fix already applied for scripts.md/automations.md
in issue #190.
"""

from __future__ import annotations

from dataclasses import dataclass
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
_MUM_ALERT: Final = "binary_sensor.abc_emergency_mum_active_alert"
_DAD_ALERT: Final = "binary_sensor.abc_emergency_dad_active_alert"
_CHILD_ALERT: Final = "binary_sensor.abc_emergency_child_active_alert"


@dataclass(frozen=True)
class _Now:
    """Stub for the Jinja ``now()`` helper."""

    def strftime(self, fmt: str) -> str:
        del fmt
        return "2026-01-01 00:00"


def _extract_yaml_jinja_blocks(text: str) -> list[str]:
    """Return every fenced ```yaml code block body from a docs page."""
    blocks: list[str] = []
    for chunk in text.split("```yaml")[1:]:
        blocks.append(chunk.split("```", 1)[0])
    return blocks


def _render(template: str, states: dict[str, str]) -> str:
    """Render a documented Jinja template against a fake state machine."""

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
        now=_Now,
    )


def _assert_no_false_clear(rendered: str) -> None:
    for phrase in _FORBIDDEN_WHEN_UNKNOWN:
        assert phrase not in rendered, f"unknown state rendered {phrase!r}"
    assert "unknown" in rendered.lower()


def _advanced_text() -> str:
    return (DOCS / "advanced.md").read_text(encoding="utf-8")


def _nearest_incident_summary_state_template() -> str:
    """Return the ``state:`` Jinja template of the Nearest Incident Summary Sensor."""
    text = _advanced_text()
    marker = "### Nearest Incident Summary Sensor"
    start = text.index(marker)
    block = _extract_yaml_jinja_blocks(text[start:])[0]
    state_marker = "state: >"
    state_start = block.index(state_marker) + len(state_marker)
    attributes_start = block.index("attributes:", state_start)
    return block[state_start:attributes_start]


def _family_safety_status_state_template() -> str:
    """Return the ``state:`` Jinja template of the Family Safety Status Sensor."""
    text = _advanced_text()
    marker = "### Family Safety Status Sensor"
    start = text.index(marker)
    block = _extract_yaml_jinja_blocks(text[start:])[0]
    state_marker = "state: >"
    state_start = block.index(state_marker) + len(state_marker)
    attributes_start = block.index("attributes:", state_start)
    return block[state_start:attributes_start]


def _emergency_status_card_markdown_template() -> str:
    """Return the markdown ``content:`` Jinja template of the Emergency Status Card."""
    text = _advanced_text()
    marker = "### Emergency Status Card"
    start = text.index(marker)
    block = _extract_yaml_jinja_blocks(text[start:])[0]
    content_marker = "content: |"
    content_start = block.index(content_marker) + len(content_marker)
    entities_start = block.index("  - type: entities", content_start)
    return block[content_start:entities_start]


def test_nearest_incident_summary_unavailable_is_unknown_not_no_active_alerts() -> None:
    """Nearest Incident Summary Sensor with active_alert unavailable says unknown."""
    template = _nearest_incident_summary_state_template()
    states = {_HOME_ALERT: "unavailable"}
    rendered = _render(template, states)
    _assert_no_false_clear(rendered)


def test_nearest_incident_summary_off_still_says_no_active_alerts() -> None:
    """Nearest Incident Summary Sensor with active_alert off keeps the quiet wording."""
    template = _nearest_incident_summary_state_template()
    states = {_HOME_ALERT: "off"}
    rendered = _render(template, states)
    assert "No active alerts" in rendered


def test_family_safety_status_unavailable_is_unknown_not_all_clear() -> None:
    """Family Safety Status Sensor with every active_alert unavailable says unknown."""
    template = _family_safety_status_state_template()
    states = {
        _MUM_ALERT: "unavailable",
        _DAD_ALERT: "unavailable",
        _CHILD_ALERT: "unavailable",
    }
    rendered = _render(template, states)
    _assert_no_false_clear(rendered)


def test_family_safety_status_all_off_still_says_all_clear() -> None:
    """Family Safety Status Sensor with every active_alert off keeps All Clear."""
    template = _family_safety_status_state_template()
    states = {
        _MUM_ALERT: "off",
        _DAD_ALERT: "off",
        _CHILD_ALERT: "off",
    }
    rendered = _render(template, states)
    assert "All Clear" in rendered


def test_emergency_status_card_unavailable_is_unknown_not_no_emergencies() -> None:
    """Emergency Status Card with active_alert unavailable says unknown."""
    template = _emergency_status_card_markdown_template()
    states = {_HOME_ALERT: "unavailable"}
    rendered = _render(template, states)
    _assert_no_false_clear(rendered)


def test_emergency_status_card_off_still_says_no_active_emergencies() -> None:
    """Emergency Status Card with active_alert off keeps the quiet wording."""
    template = _emergency_status_card_markdown_template()
    states = {_HOME_ALERT: "off"}
    rendered = _render(template, states)
    assert "No active emergencies" in rendered
