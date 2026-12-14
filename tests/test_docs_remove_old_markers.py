"""The native removal steps for old map markers must keep their safety limits.

Issue #124. Home Assistant can delete "Not provided" markers itself, but the same
filter also lists markers of active incidents when an entry did not load cleanly,
and "Select all" includes markers that the user changed. Each statement below was
observed on Home Assistant 2024.12.0 and 2026.2.3.
"""

from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).parents[1] / "docs"
HEADING = "### Remove old map markers"


def _section() -> str:
    text = (DOCS / "troubleshooting.md").read_text()
    assert HEADING in text, "troubleshooting.md has no removal section"
    body = text.split(HEADING, 1)[1]
    body = re.split(r"\n#{2,3} ", body, maxsplit=1)[0]
    return " ".join(body.split())


def test_states_that_removal_is_not_evidence_and_is_partial() -> None:
    section = _section()
    assert "does not mean that an incident has ended" in section
    assert "does not stop new old markers" in section
    assert "official" in section


def test_health_check_comes_before_the_delete_step() -> None:
    section = _section()
    check = section.index("unmatched_restored")
    assert "every ABC Emergency entry" in section[: section.index("**Delete selected**")]
    assert "only `total`" in section
    assert check < section.index("**Delete selected**")
    assert "cannot reach ABC" in section


def test_uses_both_filters_and_warns_about_changed_markers() -> None:
    section = _section()
    for label in ("**Not provided**", "**Geolocation**", "**Select all**"):
        assert label in section
    assert "also deletes markers that you renamed" in section
    assert "`customised`" in section


def test_limits_of_keyboard_and_large_numbers() -> None:
    section = _section()
    assert "2024.12.0" in section
    assert "do not respond to the keyboard" in section
    assert "can stop before the end" in section


def test_marker_count_section_links_to_the_steps() -> None:
    text = (DOCS / "troubleshooting.md").read_text()
    counts = text.split("### Marker registry counts", 1)[1].split("\n## ", 1)[0]
    assert "(#remove-old-map-markers)" in counts


def test_deleted_marker_returns_without_a_reload() -> None:
    section = _section()
    assert "creates the marker again at its next check after the incident returns" in section
    assert "you reload the entry" not in section
