"""Keep the four withdrawn standalone family alert recipes out of the guides."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AUTOMATIONS = ROOT / "docs" / "automations.md"
CONTAINMENT = ROOT / "docs" / "containment-safety.md"
SHARED_ID = "abc_emergency_family_emergency_warning"


def _section(path: Path, heading: str) -> str:
    """Return the normalized text underneath one exact heading."""
    _, marker, rest = path.read_text(encoding="utf-8").partition(f"\n{heading}\n")
    assert marker, heading
    return " ".join(rest.split("\n#", 1)[0].split())


@pytest.mark.parametrize(
    ("guide", "heading", "alias", "suffix", "automation_id", "reason"),
    [
        (
            AUTOMATIONS,
            "## Family Member Safety Alerts",
            "ABC Emergency - Family Member Emergency Warning",
            "_emergency_warning",
            SHARED_ID,
            "It does not prove the person is inside",
        ),
        (
            AUTOMATIONS,
            "### Family Member Inside Emergency Zone",
            "Family Member Inside Emergency Zone",
            "_inside_polygon",
            "abc_emergency_family_member_inside_zone",
            "The first headline need not match the highest alert level",
        ),
        (
            CONTAINMENT,
            "### Family Member Inside Emergency Warning",
            "Family Member in Emergency Warning Zone",
            "_inside_emergency_warning",
            SHARED_ID,
            "coverage only",
        ),
        (
            CONTAINMENT,
            "### Track Multiple Family Members",
            "Any Family Member Inside Zone",
            "_inside_polygon",
            "abc_emergency_family_containment_any",
            "which can identify the wrong person",
        ),
    ],
)
def test_each_withdrawal_identifies_the_existing_copy(
    guide: Path, heading: str, alias: str, suffix: str, automation_id: str, reason: str
) -> None:
    """Match the disable instruction to the alias, trigger and original ID."""
    section = _section(guide, heading)
    notice = rf"\*\*Disable copies of {re.escape(alias)}\*\* \([^)]*`{suffix}`"
    assert re.search(notice, section), alias
    assert f"`{automation_id}`" in section
    assert reason in section


@pytest.mark.parametrize("guide", [AUTOMATIONS, CONTAINMENT], ids=lambda path: path.stem)
def test_withdrawn_family_yaml_cannot_be_copied_from_either_guide(guide: Path) -> None:
    """Reject moved or republished originals, including either use of the shared ID."""
    text = guide.read_text(encoding="utf-8")
    identities = (
        SHARED_ID,
        "abc_emergency_family_member_inside_zone",
        "abc_emergency_family_containment_any",
        "ABC Emergency - Family Member Emergency Warning",
        "Family Member Inside Emergency Zone",
        "Family Member in Emergency Warning Zone",
        "Any Family Member Inside Zone",
    )
    runnable_identity = (
        r"^\s*(?:-\s*)?(?:id|alias)\s*:\s*[\"']?(?:"
        + "|".join(map(re.escape, identities))
        + r")[\"']?[ \t]*(?:#[^\n]*)?$"
    )
    assert not re.search(runnable_identity, text, re.MULTILINE)
    assert not re.search(
        r"\bbinary_sensor\.abc_emergency_(?:mum|dad|child)_"
        r"(?:inside_polygon|inside_emergency_warning|emergency_warning)\b",
        text,
    )


def test_shared_id_notice_distinguishes_both_legacy_triggers() -> None:
    """An ID alone does not identify which runnable copy a user has."""
    nearby = _section(AUTOMATIONS, "## Family Member Safety Alerts")
    covering = _section(CONTAINMENT, "### Family Member Inside Emergency Warning")
    assert (
        "[Family Member in Emergency Warning Zone](containment-safety.md#family-member-inside-emergency-warning)"
        in nearby
    )
    assert "[nearby or covering example](automations.md#family-member-safety-alerts)" in covering
    assert "Disable both copies, even if renamed" in nearby
    for section in (nearby, covering):
        assert "`_emergency_warning`" in section and "`_inside_emergency_warning`" in section
        assert "Keep independent warning channels active" in section
        assert "does not" in section and "earlier traces or messages" in section
        assert "second warning" in section
        assert "Check official warnings" in section
    assert "Blueprint settings do not protect these copies" in nearby
    assert "Updates do not change copies" in covering
    assert "Home Assistant keeps automation traces by default for standalone copies" in " ".join(
        CONTAINMENT.read_text(encoding="utf-8").split()
    )


def test_safety_advisory_links_to_all_four_withdrawals() -> None:
    """Tell existing users that updates cannot disable their copied recipes."""
    advisory = _section(ROOT / "CHANGELOG.md", "### Safety advisory")
    assert "Disable copies of the four standalone family alerts" in advisory
    for target in (
        "docs/automations.md#family-member-safety-alerts",
        "docs/automations.md#family-member-inside-emergency-zone",
        "docs/containment-safety.md#family-safety-automations",
    ):
        assert f"]({target})" in advisory
    assert "(#276, #307)" in advisory
    assert "Updates do not change copies. Keep independent alerts active" in advisory
