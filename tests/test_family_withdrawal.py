"""Guard the withdrawal of a false-clear Person template (#278)."""

from pathlib import Path

import pytest

GUIDE = Path(__file__).parents[1] / "docs" / "advanced.md"


def test_family_sensor_no_longer_installable() -> None:
    """Do not distribute the unsafe aggregate or its individual Clear attributes."""
    text = GUIDE.read_text()
    section = text.split("### Family Safety Status Sensor", 1)[1].split("\n---", 1)[0]
    assert "```" not in section
    for snippet in (
        "unique_id: family_emergency_status",
        "mum_status:",
        "dad_status:",
        "child_status:",
    ):
        assert snippet not in text


@pytest.mark.parametrize(
    "required",
    [
        "Do not use Family Emergency Status or copies",
        "inside a warning polygon",
        "unknown or unavailable",
        "Updating the integration does not change existing copies",
    ],
)
def test_family_sensor_warns_existing_users(required: str) -> None:
    """Existing users need both failure modes and the limits of an update."""
    section = GUIDE.read_text().split("### Family Safety Status Sensor", 1)[1].split("\n---", 1)[0]
    assert required in " ".join(section.split())


def test_family_check_no_longer_distributed() -> None:
    """The group notification can also clear a person in a warning area."""
    scripts = (GUIDE.parent / "scripts.md").read_text()
    section = scripts.split("## Family Location Check", 1)[1].split("\n---", 1)[0]
    assert "```" not in section and "family_location_check:" not in scripts
    assert "Do not use Family Location Check or copies" in section
    assert "family_location_check" in section and "Family Emergency Check" in section


def test_changelog_warns_about_both_family_examples() -> None:
    """Existing users may not revisit the guides."""
    advisory = (
        (GUIDE.parents[1] / "CHANGELOG.md")
        .read_text()
        .split("### Safety advisory")[1]
        .split("\n### ")[0]
    )
    assert "Family Location Check" in advisory and "Family Emergency Status" in advisory
    assert "#278" in advisory
