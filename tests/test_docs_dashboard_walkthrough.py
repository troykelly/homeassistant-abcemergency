"""Validate the warning_state dashboard walkthrough's YAML structure (issue #148).

A Lovelace Conditional card accepts exactly one child card (its `card` key is
a single mapping, not a list). These tests parse the documented YAML example
and assert that contract holds for every Conditional card, that the inside
state wraps its tier cards in a Vertical stack (not as siblings directly
under the outer Conditional), and that the untiered fallback is itself gated
by its own condition instead of always rendering alongside the tiers. The
untiered fallback must match the attribute's reported value `"unknown"`,
never YAML `null`, because the frontend never matches a null attribute
against a literal null condition value.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

DOCS = Path(__file__).parents[1] / "docs"
WALKTHROUGH = DOCS / "dashboard-walkthrough.md"


def _yaml_blocks() -> list[str]:
    """Return every fenced ```yaml block in the walkthrough, in document order."""
    text = WALKTHROUGH.read_text()
    return re.findall(r"```yaml\n(.*?)\n```", text, re.S)


def _dashboard_yaml() -> dict[str, Any]:
    """Return the parsed first (full-dashboard) YAML block."""
    blocks = _yaml_blocks()
    assert blocks, "walkthrough has no YAML example to validate"
    data = yaml.safe_load(blocks[0])
    assert isinstance(data, dict)
    return data


def _iter_cards(card: Any) -> list[dict[str, Any]]:
    """Return every card in a card tree, including the root, depth-first."""
    if not isinstance(card, dict):
        return []
    found = [card]
    if card.get("type") == "conditional":
        child = card.get("card")
        assert isinstance(child, dict), (
            "a conditional card's 'card' key must be a single mapping (one "
            "child card), never a list of sibling cards"
        )
        found.extend(_iter_cards(child))
    elif "cards" in card:
        for sub in card["cards"]:
            found.extend(_iter_cards(sub))
    return found


def test_walkthrough_yaml_parses() -> None:
    """The documented dashboard YAML is valid YAML."""
    data = _dashboard_yaml()
    assert data["views"][0]["cards"]


def test_every_conditional_card_has_exactly_one_child_card() -> None:
    """Every conditional card in the walkthrough has a single mapping 'card', not a list.

    _iter_cards asserts this for each conditional card it visits while
    walking the tree; actually walking the whole tree here is the test.
    """
    data = _dashboard_yaml()
    root_cards = data["views"][0]["cards"]
    for card in root_cards:
        _iter_cards(card)


def _find_inside_conditional(root_cards: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the top-level conditional card gated on warning_state == inside."""
    for card in root_cards:
        if card.get("type") != "conditional":
            continue
        conditions = card["conditions"]
        if any(c.get("condition") == "state" and c.get("state") == "inside" for c in conditions):
            return card
    raise AssertionError("no top-level conditional card for warning_state == 'inside'")


def test_inside_conditional_wraps_tier_cards_in_a_single_vertical_stack() -> None:
    """The inside conditional's one child is a vertical-stack, not several sibling cards."""
    data = _dashboard_yaml()
    root_stack = data["views"][0]["cards"]
    # The documented top-level layout is itself one vertical-stack of states.
    assert len(root_stack) == 1
    assert root_stack[0]["type"] == "vertical-stack"
    state_cards = root_stack[0]["cards"]

    inside_conditional = _find_inside_conditional(state_cards)
    inner = inside_conditional["card"]
    assert inner["type"] == "vertical-stack", (
        "the inside conditional's single child card must be a vertical-stack "
        "holding the tier cards, because a conditional card cannot hold "
        "several sibling child cards directly"
    )
    tier_cards = inner["cards"]
    assert len(tier_cards) == 4, "expected one card per tier plus one null-tier fallback"
    assert all(card["type"] == "conditional" for card in tier_cards)


def test_each_tier_card_is_individually_conditioned_on_the_tier_attribute() -> None:
    """Each of the four inner cards is its own conditional on inside_official_warning_tier."""
    data = _dashboard_yaml()
    state_cards = data["views"][0]["cards"][0]["cards"]
    inside_conditional = _find_inside_conditional(state_cards)
    tier_cards = inside_conditional["card"]["cards"]

    tier_states = []
    for card in tier_cards:
        conditions = card["conditions"]
        assert len(conditions) == 1
        condition = conditions[0]
        assert condition["condition"] == "state"
        assert condition["entity"] == "sensor.abc_emergency_treehouse_warning_state"
        assert condition["attribute"] == "inside_official_warning_tier"
        tier_states.append(condition["state"])
        # Each tier card's own single child must be exactly one tile.
        assert card["card"]["type"] == "tile"

    assert tier_states == ["Emergency Warning", "Watch and Act", "Advice", "unknown"]


def test_fallback_tier_condition_matches_unknown_not_null() -> None:
    """The untiered fallback tile is inside its own conditional, so it only shows

    when inside_official_warning_tier reports as unknown, instead of always
    rendering alongside the three tier-specific tiles.

    Semantic regression guard: the Home Assistant frontend's state/attribute
    condition reports a null attribute value as the literal text "unknown",
    never as YAML null (see check-conditions.ts in home-assistant/frontend).
    A condition using `state: null` therefore never matches a real untiered
    warning_state entity and the fallback tile would never show. This test
    fails if the documented condition regresses to `state: null` or to any
    value other than the string "unknown".
    """
    data = _dashboard_yaml()
    state_cards = data["views"][0]["cards"][0]["cards"]
    inside_conditional = _find_inside_conditional(state_cards)
    tier_cards = inside_conditional["card"]["cards"]

    fallback = tier_cards[-1]
    assert fallback["type"] == "conditional"
    fallback_state = fallback["conditions"][0]["state"]
    assert fallback_state is not None, (
        "the fallback condition must not use YAML null: the frontend never "
        "matches a null attribute against state: null"
    )
    assert fallback_state == "unknown"
    assert fallback["card"]["name"] == "Inside warning zone"


def test_walkthrough_never_uses_null_for_the_tier_condition() -> None:
    """No condition anywhere in the walkthrough matches an attribute with YAML null.

    A bare `state: null` can never match a real entity's reported attribute
    value, so it must never appear as a state/attribute condition value in
    this walkthrough -- not even reintroduced for a different tier or a
    future added fallback.
    """
    data = _dashboard_yaml()
    for card in data["views"][0]["cards"]:
        for node in _iter_cards(card):
            for condition in node.get("conditions", []):
                if condition.get("condition") == "state" and "attribute" in condition:
                    assert condition["state"] is not None, (
                        f"condition on attribute {condition['attribute']!r} must not "
                        "use YAML null as its matched state"
                    )


def test_walkthrough_documents_no_live_browser_check() -> None:
    """The walkthrough must state its visual-validation limits honestly.

    It must not claim a live browser/screenshot check actually ran.
    """
    text = WALKTHROUGH.read_text()
    assert "not run" in text
    assert "no browser" in text.lower() or "no headless browser" in text.lower()


def test_part_a_prose_describes_one_child_per_conditional() -> None:
    """Part A's visual-editor prose must describe the single-child contract.

    Pins the fix for review finding: the prose must not instruct adding
    several sibling tier cards directly under the outer 'inside'
    conditional; it must route them through one inner vertical stack.
    """
    text = WALKTHROUGH.read_text()
    part_a = text.split("## Part A", 1)[1].split("## Part B", 1)[0]
    assert "only **one** child card" in part_a
    assert "Vertical\n   stack" in part_a or "Vertical stack" in part_a
    assert "never as a second direct child" in part_a
