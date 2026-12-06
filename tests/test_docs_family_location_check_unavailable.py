"""Family Location Check must not show 'Clear' when an alert sensor is unknown.

Issue #192: when a family member's ``active_alert`` sensor is unavailable or
unknown, the state is not known to be off. The documented script must not
render 'Clear' for that member. The off-state 'Clear' must stay unchanged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import yaml
from jinja2 import Environment

DOCS = Path(__file__).parents[1] / "docs"

_MEMBERS: Final = {
    "Home": "binary_sensor.abc_emergency_home_active_alert",
    "Dad": "binary_sensor.abc_emergency_dad_active_alert",
    "Mum": "binary_sensor.abc_emergency_mum_active_alert",
}
_UNKNOWN_STATES: Final = ("unavailable", "unknown")


def _family_message() -> str:
    """Return the rendered-ready Jinja message of the family_location_check script."""
    text = (DOCS / "scripts.md").read_text()
    for chunk in text.split("```yaml")[1:]:
        body = chunk.split("```", 1)[0]
        block = yaml.safe_load(body)
        if isinstance(block, dict) and "script" in block:
            scripts = block["script"]
            if isinstance(scripts, dict) and "family_location_check" in scripts:
                sequence = scripts["family_location_check"]["sequence"]
                assert isinstance(sequence, list)
                return str(sequence[0]["data"]["message"])
    msg = "family_location_check script not found"
    raise AssertionError(msg)


def _render(template: str, states: dict[str, str]) -> str:
    """Render the documented template against a fake state machine."""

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


def _member_line(rendered: str, label: str) -> str:
    """Return the status line for one family member."""
    for line in rendered.splitlines():
        if f" {label}:" in line:
            return line
    msg = f"no status line for {label}"
    raise AssertionError(msg)


def test_unavailable_alert_sensor_never_renders_clear() -> None:
    """Each member with an unavailable or unknown sensor must not show Clear."""
    template = _family_message()
    for state in _UNKNOWN_STATES:
        for label, entity in _MEMBERS.items():
            states = dict.fromkeys(_MEMBERS.values(), "off")
            states[entity] = state
            rendered = _render(template, states)
            line = _member_line(rendered, label)
            assert "Clear" not in line, f"{label} with {state} rendered Clear"
            assert "Unknown" in line, f"{label} with {state} has no unknown wording"


def test_off_alert_sensor_still_renders_clear() -> None:
    """A sensor that is off keeps the Clear wording."""
    template = _family_message()
    states = dict.fromkeys(_MEMBERS.values(), "off")
    rendered = _render(template, states)
    for label in _MEMBERS:
        assert "Clear" in _member_line(rendered, label)


def test_on_alert_sensor_still_renders_alert() -> None:
    """A sensor that is on keeps the ALERT wording."""
    template = _family_message()
    states = dict.fromkeys(_MEMBERS.values(), "on")
    rendered = _render(template, states)
    for label in _MEMBERS:
        assert "ALERT" in _member_line(rendered, label)
