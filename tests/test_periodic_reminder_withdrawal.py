"""Guard the withdrawal of unscoped periodic reminders (#276, #307)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT / "docs"
BLUEPRINT = "ABC Emergency - Periodic Zone Reminder"
BLUEPRINT_FILE = "abc_emergency_periodic_zone_reminder.yaml"
TABLE_HEADER = "| Blueprint | Description | Import |"
CASES = (
    (
        "automations.md",
        "### Periodic Reminder While Inside Zone",
        "Periodic Reminder While Inside Zone",
        "abc_emergency_periodic_inside_reminder",
        "periodic-reminder-while-inside-zone",
        "Each matching event can trigger a run.",
    ),
    (
        "containment-safety.md",
        "## Periodic Reminders While Inside Zone",
        "Periodic Inside Zone Reminder",
        "abc_emergency_periodic_reminder",
        "periodic-reminders-while-inside-zone",
        "The time condition accepts only the first five minutes of each quarter hour. "
        "It does not count events.",
    ),
)


def _section(text: str, heading: str) -> str:
    _, marker, rest = text.partition(f"\n{heading}\n")
    assert marker, heading
    return re.split(r"\n(?:#{1,6} |---\s*$)", rest, maxsplit=1, flags=re.MULTILINE)[0]


@pytest.mark.parametrize(("guide", "heading", "alias", "legacy_id", "anchor", "timing"), CASES)
def test_distinct_notice_and_actions(
    guide: str, heading: str, alias: str, legacy_id: str, anchor: str, timing: str
) -> None:
    """Identify the exact copied reminder and warn above the actual blueprint table."""
    page = (GUIDES / guide).read_text(encoding="utf-8")
    section = " ".join(_section(page, heading).split())
    assert f"**Disable copies of {alias}** (`{legacy_id}`)" in section
    assert "Search for the title **STILL INSIDE EMERGENCY ZONE** even if you renamed" in section
    assert f"**Do not use {BLUEPRINT} as a replacement.**" in section
    assert f"Disable automations that use this imported blueprint (`{BLUEPRINT_FILE}`)" in section
    notice = (
        f"**Do not import {BLUEPRINT}.** Disable installed automations that use it. "
        f"See the [reminder safety notice](#{anchor})."
    )
    table_intro = [intro.rsplit("\n\n", 1)[-1] for intro in page.split(f"\n\n{TABLE_HEADER}")[:-1]]
    assert notice in [" ".join(paragraph.split()) for paragraph in table_intro]
    assert timing in section
    for phrase in (
        "Updates do not change your copies.",
        "never checks `config_entry_id`",
        "A warning for entry B can reach the phone you intended only for entry A",
        "Notifications and saved traces can reveal private location or incident details.",
        "There is no guaranteed schedule. A reminder does not confirm your location.",
        "Silence does not confirm exit. Keep independent warning channels active.",
        "has no entry input or check",
        "This advisory does not change or disable your automations.",
        "incomplete update",
        "Check official warnings.",
    ):
        assert phrase in section


@pytest.mark.parametrize("guide", [case[0] for case in CASES])
def test_no_runnable_legacy_reminders_or_blueprint_imports(guide: str) -> None:
    """Reject either runnable legacy example or import row anywhere in either guide."""
    page = (GUIDES / guide).read_text(encoding="utf-8")
    for _, _, alias, legacy_id, _, _ in CASES:
        for key, value in (("alias", alias), ("id", legacy_id)):
            assert not re.search(
                rf"^[ \t]*(?:-[ \t]*)?{key}[ \t]*:[ \t]*[\"']?{re.escape(value)}[\"']?[ \t]*(?:#[^\n]*)?$",
                page,
                flags=re.MULTILINE,
            )
    assert not re.search(r'^\s*title:\s*["\']?STILL INSIDE EMERGENCY ZONE', page, re.MULTILINE)
    assert not re.search(r"(?mi)^\s*\|[^\n]*Periodic Zone Reminder[^\n]*\|", page)
    assert not re.search(rf"(?i)blueprint_import[^\s)]*{re.escape(BLUEPRINT_FILE)}", page)
    assert TABLE_HEADER in page


def test_changelog_links_both_withdrawals_and_names_imported_blueprint() -> None:
    """Each copied reminder has its own changelog destination."""
    changes = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    advisory = _section(changes, "### Safety advisory")
    (bullet,) = [
        line
        for line in advisory.splitlines()
        if line.startswith("- **Disable copies of [Periodic Reminder")
    ]
    for guide, _, alias, _, anchor, _ in CASES:
        assert f"[{alias}](docs/{guide}#{anchor})" in bullet
    assert f"Also disable automations that use the imported **{BLUEPRINT}** blueprint." in bullet
    assert "Updates do not change copies. Keep independent alerts active" in bullet
    assert "(#276, #307)" in bullet
