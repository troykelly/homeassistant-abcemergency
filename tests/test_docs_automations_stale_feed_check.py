"""Issue #144: a documented automation for the stale-feed-check use case.

The last successful ABC feed check is now exposed as its own sensor,
separate from any incident's own update time (which can stay unchanged for
hours on a long-running warning, and is absent entirely when there is no
warning at all). This module validates the documented automation example
that uses ``sensor.abc_emergency_*_last_successful_feed_check`` to detect a
stalled feed, independent of whether any incident is currently active.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from jinja2 import Environment

DOCS = Path(__file__).parents[1] / "docs"
AUTOMATION_ID = "abc_emergency_stale_feed_alert"
FEED_CHECK_ENTITY = "sensor.abc_emergency_home_last_successful_feed_check"


def _yaml_blocks(name: str) -> list[object]:
    """Return every parsed ```yaml fenced block of a docs page, in order."""
    text = (DOCS / name).read_text()
    blocks: list[object] = []
    for chunk in text.split("```yaml")[1:]:
        body = chunk.split("```", 1)[0]
        blocks.append(yaml.safe_load(body))
    return blocks


def _find_automation(alias_id: str) -> dict[str, object]:
    """Return the documented automation with ``id`` == alias_id."""
    for block in _yaml_blocks("automations.md"):
        if isinstance(block, dict) and "automation" in block:
            items = block["automation"]
            assert isinstance(items, list)
            for item in items:
                if isinstance(item, dict) and item.get("id") == alias_id:
                    return item
    msg = f"automation {alias_id!r} not found in docs/automations.md"
    raise AssertionError(msg)


def _render_trigger_template(template: str, *, feed_check_state: str, now_ts: float) -> bool:
    """Render the documented trigger's value_template against fake state."""

    def states_fn(entity: str) -> str:
        assert entity == FEED_CHECK_ENTITY
        return feed_check_state

    def as_timestamp(value: object) -> float:
        if value == "now_marker":
            return now_ts
        if isinstance(value, str) and value in ("unknown", "unavailable"):
            msg = "as_timestamp of unknown/unavailable should not be called"
            raise ValueError(msg)
        return float(value)

    def now() -> str:
        return "now_marker"

    env = Environment(autoescape=False)
    rendered = env.from_string(template).render(
        states=states_fn,
        as_timestamp=as_timestamp,
        now=now,
    )
    return rendered.strip() == "True"


def test_stale_feed_automation_exists() -> None:
    """The documented automations page covers the stale-feed-check use case."""
    automation = _find_automation(AUTOMATION_ID)

    assert automation.get("alias")
    assert automation.get("trigger")


def test_trigger_references_the_feed_check_sensor_not_an_incident_field() -> None:
    """The trigger must key off the feed-check sensor, not an incident timestamp."""
    automation = _find_automation(AUTOMATION_ID)
    triggers = automation["trigger"]
    assert isinstance(triggers, list)
    template_triggers = [t for t in triggers if t.get("platform") == "template"]
    assert template_triggers, "expected a template trigger"

    value_template = str(template_triggers[0]["value_template"])
    assert FEED_CHECK_ENTITY in value_template
    # Must not key off an incident's own 'updated' field for this use case.
    assert "nearest_incident" not in value_template


def test_trigger_does_not_fire_before_first_successful_check() -> None:
    """Truthful initial state: unknown must never be treated as stale/overdue."""
    automation = _find_automation(AUTOMATION_ID)
    value_template = str(
        next(t for t in automation["trigger"] if t.get("platform") == "template")["value_template"]
    )

    fired = _render_trigger_template(value_template, feed_check_state="unknown", now_ts=10_000.0)

    assert fired is False


def test_trigger_does_not_fire_when_feed_check_is_recent() -> None:
    """A feed check from a few minutes ago must not be reported as stale."""
    automation = _find_automation(AUTOMATION_ID)
    value_template = str(
        next(t for t in automation["trigger"] if t.get("platform") == "template")["value_template"]
    )

    now_ts = 10_000.0
    recent_check_ts = now_ts - 300  # 5 minutes ago
    fired = _render_trigger_template(
        value_template, feed_check_state=str(recent_check_ts), now_ts=now_ts
    )

    assert fired is False


def test_trigger_fires_when_feed_check_is_stale() -> None:
    """A feed check older than the documented threshold is reported as stale."""
    automation = _find_automation(AUTOMATION_ID)
    value_template = str(
        next(t for t in automation["trigger"] if t.get("platform") == "template")["value_template"]
    )

    now_ts = 10_000.0
    stale_check_ts = now_ts - 1900  # well over 30 minutes ago
    fired = _render_trigger_template(
        value_template, feed_check_state=str(stale_check_ts), now_ts=now_ts
    )

    assert fired is True


def test_trigger_also_fires_when_feed_check_sensor_stays_unavailable() -> None:
    """A failed poll makes the sensor unavailable, so a template alone never fires.

    The timestamp sensor is unavailable after a failed poll. The example must
    therefore also trigger when the sensor stays unavailable for the threshold.
    """
    automation = _find_automation(AUTOMATION_ID)
    state_triggers = [t for t in automation["trigger"] if t.get("platform") == "state"]

    assert state_triggers, "expected a state trigger for an unavailable feed-check sensor"
    trigger = state_triggers[0]
    assert trigger["entity_id"] == FEED_CHECK_ENTITY
    assert trigger["to"] == "unavailable"
    assert trigger["for"] == "00:30:00"


def test_message_distinguishes_feed_check_from_incident_update_time() -> None:
    """The example must explain this timestamp is not an incident's update time.

    This is the exact confusion the issue reports: a long-running warning's
    own timestamp can be unchanged for hours despite successful checks, and a
    no-warning snapshot has no incident timestamp at all. The documented
    example must make the distinction explicit so users do not conflate the
    two.
    """
    automation = _find_automation(AUTOMATION_ID)
    action = automation["action"]
    assert isinstance(action, list)
    message = str(action[0]["data"]["message"])

    assert FEED_CHECK_ENTITY in message
    assert "incident" in message.lower()
