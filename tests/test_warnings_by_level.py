"""Tests for the warnings-by-level sensor (issue #150)."""

from __future__ import annotations

from datetime import UTC, datetime

from custom_components.abcemergency.const import AlertLevel
from custom_components.abcemergency.models import CoordinatorData, EmergencyIncident
from custom_components.abcemergency.sensor import COMMON_SENSOR_DESCRIPTIONS


def _incident(
    number: int,
    alert_level: str,
    official_tier: str | None,
    event_type: str = "Storm",
) -> EmergencyIncident:
    """Build a minimal incident with an explicit official tier."""
    return EmergencyIncident(
        id=f"AUREMER-{number}",
        headline=f"Incident {number}",
        alert_level=alert_level,
        alert_text=official_tier or "",
        event_type=event_type,
        event_icon="weather",
        status="Developing",
        size=None,
        source="Test",
        location=None,
        updated=datetime(2025, 1, 15, 9, 0, 0, tzinfo=UTC),
        official_warning_tier=official_tier,
    )


def _issue_example_data() -> CoordinatorData:
    """2 Advice, 1 Watch and Act, 1 Emergency Warning, 3 information incidents."""
    incidents = [
        _incident(1, AlertLevel.ADVICE, "Advice"),
        _incident(2, AlertLevel.ADVICE, "Advice"),
        _incident(3, AlertLevel.WATCH_AND_ACT, "Watch and Act"),
        _incident(4, AlertLevel.EMERGENCY, "Emergency Warning"),
        _incident(5, AlertLevel.INFORMATION, None),
        _incident(6, AlertLevel.INFORMATION, None),
        _incident(7, "", None),
    ]
    return CoordinatorData(incidents=incidents, total_count=len(incidents))


def _description() -> object:
    """Return the warnings_by_level sensor description."""
    return next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "warnings_by_level")


class TestWarningsByLevel:
    """Exact disjoint official-tier counts."""

    def test_state_is_sum_of_official_tiers_not_total(self) -> None:
        """Information incidents must not be counted in the state."""
        desc = _description()
        assert desc.value_fn(_issue_example_data()) == 4  # type: ignore[attr-defined]

    def test_attributes_give_exact_per_tier_counts(self) -> None:
        """Each official tier has its own exact count."""
        desc = _description()
        attrs = desc.attr_fn(_issue_example_data())  # type: ignore[attr-defined]
        assert attrs["advice"] == 2
        assert attrs["watch_and_act"] == 1
        assert attrs["emergency_warning"] == 1
        assert attrs["information"] == 3

    def test_zero_when_no_warnings(self) -> None:
        """No official tier yields zero, not unknown."""
        desc = _description()
        empty = CoordinatorData(incidents=[], total_count=0)
        assert desc.value_fn(empty) == 0  # type: ignore[attr-defined]
        attrs = desc.attr_fn(empty)  # type: ignore[attr-defined]
        assert attrs["advice"] == 0
        assert attrs["watch_and_act"] == 0
        assert attrs["emergency_warning"] == 0
