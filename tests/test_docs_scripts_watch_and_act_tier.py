"""The Watch and Act briefing branch must name the tier-matched incident.

Issue #193 (point 2): the Watch and Act branch of the Emergency Briefing
script described ``nearest_incident``, the nearest incident of *any*
severity. When an untiered extreme hazard is nearer than the actual
Watch and Act incident, the spoken briefing named the wrong one. The
branch must instead describe ``notification_incident``, the single
incident selected for this location with an explicit official tier
first (see docs/entities.md and #130).
"""

from __future__ import annotations

from pathlib import Path

import yaml
from jinja2 import Environment

DOCS = Path(__file__).parents[1] / "docs"


def _yaml_blocks(name: str) -> list[object]:
    """Return every parsed ```yaml block of a docs page."""
    text = (DOCS / name).read_text()
    blocks: list[object] = []
    for chunk in text.split("```yaml")[1:]:
        body = chunk.split("```", 1)[0]
        blocks.append(yaml.safe_load(body))
    return blocks


def _watch_and_act_branch() -> dict[str, object]:
    """Return the Watch and Act choose-branch of the Emergency Briefing script."""
    for block in _yaml_blocks("scripts.md"):
        if isinstance(block, dict) and "script" in block:
            scripts = block["script"]
            if isinstance(scripts, dict) and "emergency_briefing" in scripts:
                script = scripts["emergency_briefing"]
                assert isinstance(script, dict)
                sequence = script["sequence"]
                assert isinstance(sequence, list)
                choose = sequence[0]["choose"]
                for branch in choose:
                    conditions = branch["conditions"]
                    for condition in conditions:
                        entity = condition.get("entity_id")
                        if entity == "binary_sensor.abc_emergency_home_watch_and_act":
                            return branch
    msg = "Watch and Act branch not found"
    raise AssertionError(msg)


def _render_watch_and_act(notification_incident: dict[str, object] | None) -> str:
    """Render the Watch and Act message with a stubbed notification_incident.

    ``state_attr`` for any other attribute name returns data belonging to a
    different (wrong, untiered) nearest incident so a test can prove the
    rendered text never leaks that wrong incident's fields.
    """
    branch = _watch_and_act_branch()
    message = str(branch["sequence"][0]["data"]["message"])

    def state_attr(entity: str, name: str) -> object:
        del entity
        if name == "notification_incident":
            return notification_incident
        if name == "event_type":
            return "Untiered Wrong Hazard"
        return "x"

    def states(entity: str) -> str:
        del entity
        return "99"

    env = Environment(autoescape=False)
    return str(env.from_string(message).render(state_attr=state_attr, states=states))


def test_watch_and_act_branch_uses_notification_incident_not_nearest_incident() -> None:
    """The branch template must reference notification_incident, not nearest attrs directly."""
    branch = _watch_and_act_branch()
    message = str(branch["sequence"][0]["data"]["message"])
    assert "notification_incident" in message
    # The old direct attribute reads on the (possibly untiered) nearest incident
    # must be gone from this branch.
    assert "state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type')" not in message


def test_watch_and_act_message_names_the_tier_matched_incident() -> None:
    """Rendering must surface the tier-matched incident's own event_type and distance."""
    rendered = _render_watch_and_act(
        {
            "id": "AUREMER-WA",
            "headline": "Koolewong",
            "official_warning_tier": "Watch and Act",
            "contains_point": False,
            "distance_km": 8.3,
            "event_type": "Bushfire",
            "hazard_severity": "severe",
        }
    )
    assert "Bushfire" in rendered
    assert "8.3" in rendered
    assert "Untiered Wrong Hazard" not in rendered


def test_watch_and_act_message_handles_missing_notification_incident() -> None:
    """With no notification_incident selected, rendering must not crash or fall back silently."""
    rendered = _render_watch_and_act(None)
    assert "Untiered Wrong Hazard" not in rendered
