"""Keep unscoped containment copies out of the guides (#276, #307)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AUTO = "automations.md"
ZONE = "containment-safety.md"
ENTITIES = "entities.md"
EXIT = "ABC Emergency - Exited Zone Alert"
CONTAINMENT_EVENTS = ("entered_polygon", "exited_polygon", "containment_severity_changed")
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})([^\n]*)\n(.*?)^[ \t]*\1[ \t]*$", re.M | re.S)
TRIGGER_KEY = re.compile(
    r"(?m)(?:^|[,{])[ \t]*(?:-[ \t]*)?['\"]?(?:triggers?|wait_for_trigger)['\"]?[ \t]*:"
)
SCOPED_EXIT = (
    "If the exit trigger filters `config_entry_id` to the intended entry, "
    "this cross-entry warning does not apply. Still check saved traces."
)
NOTICE_CASES: tuple[tuple[str, str, tuple[tuple[str, str], ...], str], ...] = (
    (
        AUTO,
        "### Entered/Exited Polygon Events",
        (
            ("Entered Emergency Zone", "entered_polygon"),
            ("Exited Emergency Zone", "exited_polygon"),
        ),
        "An exit is not an all-clear.",
    ),
    (
        AUTO,
        "### Filter Entered Events by Alert Level",
        (("Entered Watch and Act Zone", "entered_watch_and_act"),),
        "A Watch and Act filter does not identify whose location triggered the event.",
    ),
    (
        AUTO,
        "### Severity Escalation Alert",
        (
            ("ABC Emergency - Severity Escalation", "severity_escalation"),
            ("ABC Emergency - Severity De-escalation", "severity_deescalation"),
        ),
        "A downgrade is not an all-clear.",
    ),
    (
        AUTO,
        "### Multiple Containment Events in One Automation",
        (("ABC Emergency - Comprehensive Containment Handler", "containment_comprehensive"),),
        "Neither an exit nor a downgrade proves safety.",
    ),
    (
        ZONE,
        "### Entered Emergency Zone Alert",
        (("Entered Emergency Zone", "entered_zone"),),
        "An entry message does not prove that anyone moved.",
    ),
    (
        ZONE,
        "### Exited Emergency Zone",
        (("Exited Emergency Zone", "exited_zone"),),
        "An exit message does not prove that anyone moved or that the danger passed.",
    ),
    (
        ZONE,
        "### Severity Escalation Alert",
        (("Emergency Escalated While Inside", "severity_escalated"),),
        "A severity filter does not identify whose location triggered the event. "
        "This copy can also speak the warning aloud on the living room speaker.",
    ),
    (
        ZONE,
        "### Severity De-escalation",
        (("Emergency De-escalated", "severity_deescalated"),),
        "A downgrade does not prove the danger passed. Other warnings may remain.",
    ),
    (
        ZONE,
        "## Comprehensive Handler Automation",
        (("ABC Emergency - Containment Handler", "containment_handler"),),
        "Neither an exit nor a downgrade proves safety.",
    ),
    (
        ZONE,
        "### Climate Control",
        (("HVAC Shutdown for Bushfire Zone", "hvac_shutdown"),),
        "Disabling the automation does not turn the equipment back on. Check its state. Follow official advice for smoke.",
    ),
)


def _guide(name: str) -> str:
    return (ROOT / "docs" / name).read_text(encoding="utf-8")


def _section(page: str, heading: str) -> str:
    level = heading.index(" ")
    _, marker, rest = page.partition(f"\n{heading}\n")
    assert marker, heading
    return re.split(rf"^#{{1,{level}}} |^---$", rest, maxsplit=1, flags=re.M)[0]


def _normalized(text: str) -> str:
    return " ".join(text.split())


def _yaml_blocks(text: str) -> list[str]:
    """Read YAML and unlabelled fences without mistaking other fence closers for openers."""
    return [
        block
        for _, info, block in FENCE.findall(text)
        if info.strip().lower() in ("", "yaml", "yml")
    ]


def _has_containment_trigger(block: str) -> bool:
    return bool(TRIGGER_KEY.search(block)) and any(
        re.search(rf"\babc_emergency_{event}\b", block) for event in CONTAINMENT_EVENTS
    )


@pytest.mark.parametrize(("guide", "heading", "copies", "specific_warning"), NOTICE_CASES)
def test_identifies_every_copy_and_explains_its_risks(
    guide: str, heading: str, copies: tuple[tuple[str, str], ...], specific_warning: str
) -> None:
    """Require a distinct disable notice with identifiers and operational caveats."""
    raw = _section(_guide(guide), heading)
    section = _normalized(raw)
    assert section.startswith("**Check official warnings now. Disable these standalone copies:**")
    assert not _yaml_blocks(raw)
    for alias, suffix in copies:
        assert f"- **{alias}** (`abc_emergency_{suffix}`)" in raw
    for warning in (
        specific_warning,
        "does not check `config_entry_id`",
        "An event for entry B can reach the device you chose for entry A",
        "Notifications and traces can expose another person's incident or location",
        "Disabling the copies does not erase old traces or messages",
        "Integration updates do not change your copies",
        "Keep independent warning channels active",
        "Home Assistant refuses runs above `max` and drops queued runs on restart",
        "Check warning entities too",
    ):
        assert warning in section
    if heading in ("### Entered/Exited Polygon Events", "### Exited Emergency Zone"):
        assert (
            f"Check older **{EXIT}** imports. Disable unfiltered copies. {SCOPED_EXIT}"
        ) in section


@pytest.mark.parametrize("guide", (AUTO, ZONE, ENTITIES))
def test_no_runnable_containment_event_copy_even_if_renamed(guide: str) -> None:
    """Match the trigger, not the alias, ID or mode; event payload samples are not triggers."""
    for block in _yaml_blocks(_guide(guide)):
        assert not _has_containment_trigger(block), block
        for _, _, copies, _ in NOTICE_CASES:
            for _, suffix in copies:
                assert not re.search(
                    rf"(?m)^\s*(?:-\s*)?id:\s*['\"]?abc_emergency_{suffix}\b", block
                )


@pytest.mark.parametrize("label", ("", "yaml"))
@pytest.mark.parametrize("key", ("trigger", "triggers", "wait_for_trigger"))
def test_guard_detects_id_less_event_subscribers(label: str, key: str) -> None:
    """A new alias, absent ID or missing fence label cannot hide an event subscriber."""
    snippet = (
        f"```{label}\nalias: Renamed\n{key}:\n  - event_type: abc_emergency_exited_polygon\n```\n"
    )
    (block,) = _yaml_blocks(snippet)
    assert _has_containment_trigger(block)


@pytest.mark.parametrize(
    ("guide", "heading", "anchor"),
    (
        (AUTO, "### Containment Safety Blueprints", "enteredexited-polygon-events"),
        (ZONE, "## Importable Blueprints", "entered-emergency-zone-alert"),
    ),
)
def test_blueprint_import_warning_precedes_the_table(guide: str, heading: str, anchor: str) -> None:
    """Hide the two unsafe imports, not the scoped Exited Zone blueprint."""
    page = _guide(guide)
    before, table, rows = _section(page, heading).partition("| Blueprint | Description | Import |")
    assert table and "abc_emergency_exited_zone.yaml)" in rows
    for retired in ("abc_emergency_entered_zone.yaml", "abc_emergency_severity_escalation.yaml"):
        assert retired not in page
    notice = _normalized(before)
    assert (
        "**Check official warnings now. Do not import ABC Emergency - Entered Zone Alert or ABC Emergency - Severity Escalation Alert.**"
        in notice
    )
    assert "Disable automations that already use either blueprint" in notice
    assert "The selected device does not limit which entry can trigger a notification" in notice
    assert "Updates do not change or disable installed copies" in notice
    assert f"[containment copy notice](#{anchor})" in notice
    assert (
        f"Check older **{EXIT}** automations too. Disable unfiltered copies. {SCOPED_EXIT}"
    ) in notice


def test_distinguishes_same_alias_copies_and_trace_retention() -> None:
    """Find the ID-less recipe by its title and warn that it can leave saved traces."""
    raw = _section(_guide(ENTITIES), "### abc_emergency_containment_severity_changed")
    section = _normalized(raw)
    assert not _yaml_blocks(raw)
    for detail in (
        "**Check official warnings now. Disable copies of Emergency Escalated While Inside.**",
        "This withdrawn example had no YAML `id`. Look for the title **⚠️ EMERGENCY ESCALATED**.",
        "[copy with the same alias](containment-safety.md#severity-escalation-alert) (ID `abc_emergency_severity_escalated`)",
        "Neither copy checks `config_entry_id`",
        "Messages can reveal private incident details. On some Home Assistant versions, even copies "
        "without an ID can leave saved traces that reveal private details. Check saved traces.",
        "Disabling automations does not erase earlier messages or traces. Updates do not change copies.",
        "Keep independent warning channels active",
        "Home Assistant refuses runs above `max` and drops queued runs on restart",
        "Check warning entities too",
    ):
        assert detail in section
    assert (
        "[copy with the same alias but no YAML ID](entities.md#abc_emergency_containment_severity_changed)"
        in _section(_guide(ZONE), "### Severity Escalation Alert")
    )


def test_unreleased_advisory_links_all_actions() -> None:
    """Warn upgraders about unsafe imports, both guides, ID-less copies and HVAC."""
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    safety = _section(_section(changelog, "## [Unreleased]"), "### Safety advisory")
    (bullet,) = (
        line for line in safety.splitlines() if "[standalone containment automations]" in line
    )
    for target in (
        "automations.md#enteredexited-polygon-events",
        "containment-safety.md#entered-emergency-zone-alert",
        "entities.md#abc_emergency_containment_severity_changed",
        "containment-safety.md#climate-control",
    ):
        assert f"](docs/{target})" in bullet
    for detail in (
        "Check official warnings now. Disable the withdrawn",
        "Do not import **ABC Emergency - Entered Zone Alert** or **ABC Emergency - Severity Escalation Alert**. "
        "Disable automations that already use either blueprint.",
        "Another entry can turn off your HVAC",
        "This does not turn the equipment back on",
        "Updates do not change copies",
        "Keep independent warning channels active",
        f"Check older Exited Zone Alert imports. Disable unfiltered copies. {SCOPED_EXIT.removesuffix('.')}",
        "(#276, #307)",
    ):
        assert detail in bullet


def test_synthetic_developer_tools_payloads_remain() -> None:
    """Retain examples that fire test events, not automations that subscribe to them."""
    page = _guide(ZONE)
    for heading, event in (
        ("### Developer Tools Events", "entered_polygon"),
        ("### Testing Severity Changes", "containment_severity_changed"),
    ):
        (block,) = _yaml_blocks(_section(page, heading))
        assert block.startswith(f"Event type: abc_emergency_{event}\nEvent data:\n")
        assert 'incident_id: "TEST-123"' in block
        assert not _has_containment_trigger(block)
