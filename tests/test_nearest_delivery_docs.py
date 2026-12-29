"""Guard withdrawn nearest-based notification and speech recipes (#286)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("path", "heading", "identifier"),
    [
        ("docs/automations.md", "## Quiet Hours Handling", "abc_emergency_quiet_hours"),
        ("docs/automations.md", "## TTS Announcements", "abc_emergency_tts_alexa"),
        ("CLAUDE.md", "### Emergency Warning Notification", "ABC Emergency Warning Alert"),
    ],
)
def test_tier_automation_removed(path: str, heading: str, identifier: str) -> None:
    """Keep safety advice at the old link, not copyable trigger/action pairs."""
    section = (ROOT / path).read_text().split(heading, 1)[1].split("\n##", 1)[0]
    assert "```yaml" not in section
    assert identifier in section and "Do not use" in section
    assert "official warnings" in section and "copies" in section
    if "Quiet Hours" in heading:
        assert "escalation" in section and "Advice" in section


def test_notification_actions_never_describe_a_warning_from_raw_nearest_fields() -> None:
    """The selected notification record is distinct from direct nearest details."""
    guide = (ROOT / "docs/notifications.md").read_text()
    blocks = re.findall(r"```yaml\n(.*?)```", guide, re.DOTALL)
    assert any("notification_incident" in block for block in blocks)
    for block in blocks:
        for line in block.splitlines():
            if "_nearest_incident" in line:
                assert "'notification_incident'" in line
    for name in (
        "emergency_notify_advice",
        "emergency_notify_watch_and_act",
        "emergency_notify_emergency_warning",
    ):
        assert f"`{name}`" in guide
    assert "official warnings" in guide and "unrelated" in guide


def test_rate_limited_copies_withdrawn() -> None:
    """A timer cannot make Active Alert detect a replacement warning (#286)."""
    guide = (ROOT / "docs/notifications.md").read_text()
    section = guide.split("## Rate Limiting", 1)[1].split("\n##", 1)[0]
    assert "```" not in section
    assert "Disable copies" in section and "official warnings" in section
    assert "first" in section and "replacement" in section
    advisory = (ROOT / "CHANGELOG.md").read_text().split("### Safety advisory", 1)[1]
    for suffix in ("", "_v2"):
        identifier = f"abc_emergency_rate_limited{suffix}"
        assert f"`{identifier}`" in section
        assert f"- id: {identifier}" not in guide
    for alias in ("Rate Limited Notification", "Rate Limited v2"):
        assert alias in section and alias in advisory


def test_external_alert_copies_withdrawn() -> None:
    """A steady Emergency Warning can hide a replacement in both recipes (#286)."""
    guide = (ROOT / "docs/advanced.md").read_text()
    section = guide.split("## Integration with External Services", 1)[1].split("\n## ", 1)[0]
    assert "```" not in section
    advisory = (
        (ROOT / "CHANGELOG.md").read_text().split("### Safety advisory", 1)[1].split("\n##", 1)[0]
    )
    for alias in ("IFTTT Emergency Alert", "Pushover Emergency"):
        notice = section.split(f"Do not use {alias} or copies.", 1)[1].split("\n###", 1)[0]
        assert "unrelated" in notice and "stays on" in notice and "official warnings" in notice
        assert alias in advisory


def test_delivery_copy_upgrade_advisory() -> None:
    section = (
        (ROOT / "CHANGELOG.md").read_text().split("### Safety advisory", 1)[1].split("\n##", 1)[0]
    )
    assert "Quiet Hours Aware" in section and "TTS Announcement" in section
    assert "emergency_notify_" in section and "copies" in section
