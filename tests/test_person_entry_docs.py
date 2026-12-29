"""Entry titles cannot identify a household member for a containment notice (#154)."""

from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_no_title_routed_person_notice() -> None:
    """Do not offer a family notification based on a substring such as Dad in Grandad."""
    guide = (ROOT / "docs/containment-safety.md").read_text(encoding="utf-8")
    section = guide.split("### Alert Family When Member Enters Zone", 1)[1].split("\n### ", 1)[0]
    assert "```yaml" not in section
    assert "'dad' in trigger.event.data.instance_name" not in guide
    assert "abc_emergency_dad_entered_zone" in section
    assert "Grandad" in section and "config_entry_id" in section
    assert "does not prove" in section and "official warnings" in section
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    for text in (section, changelog):
        assert "Disable copies of Dad Entered Emergency Zone" in text
        assert "Updates do not change copies" in text
