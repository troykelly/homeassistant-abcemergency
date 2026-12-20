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
