"""Issue #124: the user guide explains automatic marker deletion plainly."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _section(path: str, heading: str) -> str:
    text = (ROOT / path).read_text(encoding="utf-8")
    start = text.index(heading)
    following = re.search(r"\n#{1,3} ", text[start + len(heading) :])
    end = start + len(heading) + following.start() if following else len(text)
    # Compare prose, not line wrapping.
    return " ".join(text[start:end].split())


def test_dashboard_guide_explains_deletion() -> None:
    """What, when, never, how to keep, history and that nothing ended."""
    section = _section("docs/dashboard-maps.md", "## Old markers are deleted after 30 days")
    for phrase in (
        "30 days",
        "complete check",
        "more than a day",
        "unchanged",
        "Rename it",
        "never deleted",
        "another ABC Emergency entry",
        "currently listed",
        "covers your location",
        "recorded history",
        "is not deleted",
        "does not mean the incident has ended",
        "comes back",
        "dashboards",
        "automations",
        "#124",
    ):
        assert phrase.lower() in section.lower(), phrase
    # Review of #124: suffixed IDs are kept, and disabling or hiding only
    # protects while it lasts.
    for phrase in (
        "an added number such as `_2`",
        "keeps them all",
        "for as long as it stays disabled or hidden",
        "Disabling or hiding it keeps it only while it stays that way",
        "Daylight saving and time zone changes do not affect the count",
        "never deletes anything; a deletion needs a second one",
    ):
        assert phrase.lower() in section.lower(), phrase
    assert "any way" not in section
    assert not re.search(r"\b\d+\.\d+\.\d+\b", section)


def test_troubleshooting_no_longer_claims_rows_are_never_removed() -> None:
    """The diagnostics report is read-only; deletion happens elsewhere."""
    section = _section("docs/troubleshooting.md", "### Marker registry counts")
    assert "The report itself is read-only" in section
    assert "dashboard-maps.md#old-markers-are-deleted-after-30-days" in section


def test_changelog_entry_names_the_effect() -> None:
    """Unreleased entry refers to #124, dashboards and automations, without a version."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    start = text.index("## [Unreleased]")
    unreleased = text[start : text.index("\n## [", start + 1)]
    entry = next(
        line for line in unreleased.splitlines() if "**Unchanged map markers are deleted" in line
    )
    for phrase in (
        "30 days",
        "#124",
        "dashboards",
        "automations",
        "not deleted",
        "ended",
        "added number",
        "while they stay disabled or hidden",
    ):
        assert phrase in entry.lower(), phrase
    assert not re.search(r"\bv?\d+\.\d+\.\d+\b", entry)
