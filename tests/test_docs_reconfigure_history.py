"""Keep the documented alert-history behaviour of reconfiguring an entry accurate."""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).parents[1] / "docs"


def _history_section() -> str:
    """Return the text of the reconfiguration alert-history section."""
    text = (DOCS / "configuration.md").read_text()
    assert "### Alert History When Reconfiguring" in text, (
        "docs/configuration.md must have an 'Alert History When Reconfiguring' section"
    )
    section = text.split("### Alert History When Reconfiguring", 1)[1]
    return section.split("\n## ", 1)[0].split("\n### ", 1)[0]


def test_history_section_states_thirty_day_retention() -> None:
    """The section states the 30-day retention rule from the code."""
    assert "30 days" in _history_section()


def test_history_section_states_reconfigure_keeps_entry_history() -> None:
    """The section states that reconfiguring keeps the entry's history."""
    section = _history_section().lower()
    assert "reconfigur" in section
    assert "keeps" in section
    assert "history" in section
