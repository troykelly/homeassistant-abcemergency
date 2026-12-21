"""Automation and script docs must not claim 'no alerts' when active_alert is unavailable.

Issue #190: when ``active_alert`` is unavailable the state is unknown. The
documented automation and script templates must not say 'All Clear',
'No active alerts' or 'No active emergencies' in that case. The off-state
wording must stay unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

import yaml
from jinja2 import Environment

from .withdrawn_briefing import historical_briefing
from .withdrawn_summaries import historical_summaries

DOCS = Path(__file__).parents[1] / "docs"

_FORBIDDEN_WHEN_UNKNOWN: Final = (
    "No active alerts",
    "All Clear",
    "No active emergencies",
)

_HOME_ALERT: Final = "binary_sensor.abc_emergency_home_active_alert"
_UNAVAILABLE: Final = ("unavailable", "unknown")


@dataclass(frozen=True)
class _Now:
    """Stub for the Jinja ``now()`` helper."""

    def strftime(self, fmt: str) -> str:
        del fmt
        return "2026-01-01 00:00"


def _yaml_blocks(name: str) -> list[object]:
    """Return every parsed ```yaml block of a docs page."""
    if name == "abc_emergency_all_clear":
        text = (DOCS.parent / "tests/fixtures/withdrawn_all_clear.txt").read_text(encoding="utf-8")
    elif name == "emergency_briefing":
        text = historical_briefing()
    elif name == "emergency_summary":
        text = historical_summaries()
    else:
        text = (DOCS / name).read_text()
    blocks: list[object] = []
    for chunk in text.split("```yaml")[1:]:
        body = chunk.split("```", 1)[0]
        blocks.append(yaml.safe_load(body))
    return blocks


def _script(name: str, key: str) -> dict[str, object]:
    """Keep #190 coverage for both withdrawn scripts."""
    source = key if key in {"emergency_briefing", "emergency_summary"} else "scripts.md"
    for block in _yaml_blocks(source):
        if isinstance(block, dict) and "script" in block:
            scripts = block["script"]
            if isinstance(scripts, dict) and key in scripts:
                script = scripts[key]
                assert isinstance(script, dict), name
                return script
    msg = f"script {key!r} not found"
    raise AssertionError(msg)


def test_no_all_clear_from_pending_zone_snapshot() -> None:
    """A new covering polygon can be waiting on history while old sensors agree."""
    guide = (DOCS / "automations.md").read_text(encoding="utf-8")
    notice = guide.split("## All-Clear Notification", 1)[1].split("\n##", 1)[0]
    assert "```" not in notice and "id: abc_emergency_all_clear" not in guide
    assert "Disable all copies" in notice and "official warnings" in notice
    assert "fixed_zone" in notice and "warning area" in notice
    changelog = (DOCS.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "Disable all copies of ABC Emergency - All Clear" in changelog
    assert "[revised example](docs/automations.md#all-clear-notification)" not in changelog


def _automation(alias_id: str) -> dict[str, object]:
    """Read the published automation or the last withdrawn All Clear for regression tests."""
    source = alias_id if alias_id == "abc_emergency_all_clear" else "automations.md"
    for block in _yaml_blocks(source):
        if isinstance(block, dict) and "automation" in block:
            for item in block["automation"]:
                if isinstance(item, dict) and item.get("id") == alias_id:
                    return item
    msg = f"automation {alias_id!r} not found"
    raise AssertionError(msg)


def _state_matches(value: object, current: str) -> bool:
    if isinstance(value, list):
        return current in value
    return current == str(value)


def _condition_ok(condition: dict[str, object], states: dict[str, str]) -> bool:
    """Evaluate one documented condition. Template conditions never match here."""
    kind = condition.get("condition")
    if kind == "state":
        entity = str(condition["entity_id"])
        current = states.get(entity, "unknown")
        return _state_matches(condition["state"], current)
    return False


def _choose_message(script: dict[str, object], states: dict[str, str]) -> str:
    """Return the message of the first matching choose branch, or the default."""
    sequence = script["sequence"]
    assert isinstance(sequence, list)
    choose = sequence[0]["choose"]
    for branch in choose:
        conditions = branch["conditions"]
        if all(_condition_ok(c, states) for c in conditions):
            return str(branch["sequence"][0]["data"]["message"])
    default = sequence[0]["default"]
    return str(default[0]["data"]["message"])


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


def _unavailable_home() -> dict[str, str]:
    return {_HOME_ALERT: "unavailable"}


def test_briefing_unavailable_active_alert_is_unknown_not_no_emergencies() -> None:
    """Emergency Briefing with active_alert unavailable must say unknown."""
    script = _script("briefing", "emergency_briefing")
    message = _choose_message(script, _unavailable_home())
    rendered = _render(message, _unavailable_home())
    _assert_no_false_clear(rendered)


def test_briefing_off_active_alert_still_says_no_active_emergencies() -> None:
    """Reproduce the unsafe historical fallback, not a desired all-clear (#281)."""
    states = {_HOME_ALERT: "off"}
    script = _script("briefing", "emergency_briefing")
    message = _choose_message(script, states)
    rendered = _render(message, states)
    assert "No active emergencies" in rendered


def test_info_summary_unavailable_active_alert_is_unknown_not_no_alerts() -> None:
    """Emergency Info Summary with active_alert unavailable must say unknown."""
    script = _script("summary", "emergency_summary")
    sequence = script["sequence"]
    assert isinstance(sequence, list)
    template = str(sequence[0]["data"]["message"])
    rendered = _render(template, _unavailable_home())
    _assert_no_false_clear(rendered)


def test_info_summary_off_active_alert_still_says_no_active_alerts() -> None:
    """Emergency Info Summary with active_alert off keeps the quiet wording."""
    script = _script("summary", "emergency_summary")
    sequence = script["sequence"]
    assert isinstance(sequence, list)
    template = str(sequence[0]["data"]["message"])
    rendered = _render(template, {_HOME_ALERT: "off"})
    assert "No active alerts near home" in rendered


def test_unhandled_emergency_mode_prompt_is_withdrawn() -> None:
    """No generic confirmation for a warning that may have been replaced (#278, #286)."""
    guide = (DOCS / "advanced.md").read_text(encoding="utf-8")
    section = guide.split("### Automation Safety", 1)[1].split("---", 1)[0]
    assert "```" not in section
    assert 'action: "ACTIVATE_EMERGENCY"' not in guide
    assert "Emergency Mode with Confirmation" in section
    assert "ACTIVATE_EMERGENCY" in section and "official warnings" in section
    assert "scripts.md#emergency-mode-activation" in section
    advisory = (DOCS.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "Disable copies of Emergency Mode with Confirmation" in advisory


def test_emergency_mode_examples_are_withdrawn() -> None:
    """Do not confuse manual house mode or centre distance with polygon safety (#278)."""
    guide = (DOCS / "scripts.md").read_text(encoding="utf-8")
    warning = guide.split("## Emergency Mode Activation", 1)[1].split("---", 1)[0]
    assert "```" not in warning
    for key in ("emergency_mode_on", "emergency_mode_off"):
        assert f"script.{key}" in warning
        assert f"  {key}:" not in guide
        assert f"service: script.{key}" not in guide
    assert "Nearest Incident" in warning and "polygon" in warning
    assert "All Clear" in warning and "official warnings" in warning
    advisory = (DOCS.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "Disable copies of Emergency Mode On and Emergency Mode Off" in advisory


def test_evacuation_checklist_and_callers_are_withdrawn() -> None:
    """Do not describe the distance to a covering warning with Nearest Incident (#278)."""
    guide = (DOCS / "scripts.md").read_text(encoding="utf-8")
    assert "  evacuation_checklist:" not in guide
    assert "service: script.evacuation_checklist" not in guide
    assert "- id: abc_emergency_trigger_evacuation" not in guide
    for title in (
        "Evacuation Checklist Trigger",
        "Using Scripts in Automations",
        "Script Dashboard Card",
    ):
        section = guide.split(f"## {title}", 1)[1].split("---", 1)[0]
        assert "```" not in section
        assert "Evacuation Checklist" in section
    warning = guide.split("## Evacuation Checklist Trigger", 1)[1].split("---", 1)[0]
    assert "inside" in warning and "polygon" in warning and "Nearest Incident" in warning
    assert "official warnings" in warning
    assert "abc_emergency_trigger_evacuation" in guide
    advisory = (DOCS.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "Disable copies of Evacuation Checklist" in advisory


def test_multi_zone_summary_is_withdrawn() -> None:
    """Nearby counts alone omit polygons covering the monitored location (#278)."""
    guide = (DOCS / "automations.md").read_text(encoding="utf-8")
    assert "- id: abc_emergency_multi_zone_summary" not in guide
    section = guide.split("## Multi-Zone Monitoring", 1)[1].split("---", 1)[0]
    assert "```" not in section
    advisory = (DOCS.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "Disable copies of ABC Emergency - Multi-Zone Summary" in advisory
    assert "ABC Emergency - Multi-Zone Summary" in section
    assert "Morning Emergency Summary" in section
    assert "Disable" in section and "0 nearby" in section and "polygon" in section
    assert "official warnings" in section


def test_all_clear_automation_trigger_only_fires_from_on_to_off() -> None:
    """The All Clear automation fires only on a real on -> off transition.

    An unavailable active_alert is neither "on" nor "off", so an unknown state
    can never reach the All Clear branch.
    """
    automation = _automation("abc_emergency_all_clear")
    triggers = automation["trigger"]
    assert isinstance(triggers, list)
    trigger = triggers[0]
    assert isinstance(trigger, dict)
    assert trigger["entity_id"] == _HOME_ALERT
    assert str(trigger["from"]) == "on"
    assert str(trigger["to"]) == "off"
    for state in _UNAVAILABLE:
        assert str(trigger["to"]) != state
        assert str(trigger["from"]) != state


def test_all_clear_automation_keeps_off_state_message() -> None:
    """The All Clear automation keeps the off-state announcement."""
    automation = _automation("abc_emergency_all_clear")
    action = automation["action"]
    assert isinstance(action, list)
    notify = next(step for step in action if step.get("service") == "notify.mobile_app_your_phone")
    message = str(notify["data"]["message"])
    assert "No active emergencies" in message
