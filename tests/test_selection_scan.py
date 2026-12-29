"""Selection memory after a long run of partial checks (#286)."""

from dataclasses import replace

from custom_components.abcemergency.models import CoordinatorData, EmergencyIncident
from custom_components.abcemergency.notification import (
    AnnouncedWarnings,
    select_notification_incident,
)


def test_complete_check_after_many_partial_selections() -> None:
    """Check each report once, keeping same-tier coverage from either list."""
    comparisons = 0

    class MeasuredID(str):
        __hash__ = str.__hash__

        def __eq__(self, other: object) -> bool:
            nonlocal comparisons
            comparisons += 1
            return super().__eq__(other)

    memory = AnnouncedWarnings()
    size = 256
    seed = EmergencyIncident(
        id="seed",
        headline="Flood",
        alert_level="extreme",
        alert_text="Emergency",
        event_type="Flood",
        event_icon="flood",
        status=None,
        size=None,
        source="Synthetic",
        location=(-33.0, 151.0),
        updated=None,
        official_warning_tier="Emergency Warning",
        contains_point=True,
    )

    def select(item: EmergencyIncident) -> int | None:
        result = memory.mark(
            CoordinatorData(
                feed_incomplete=True,
                containing_incidents=[item],
                notification_incident=select_notification_incident([item], []),
            )
        )
        assert result.notification_incident is not None
        return result.notification_incident.notice_id

    for i in range(size):
        assert select(replace(seed, id=MeasuredID(str(i)))) == i + 1
    nearby = [replace(seed, id=MeasuredID(str(i)), contains_point=False) for i in range(size - 1)]
    covering = [replace(item, contains_point=True) for item in nearby[::2]]
    covering.append(replace(nearby[1], contains_point=True, official_warning_tier="Advice"))
    comparisons = 0
    memory.mark(CoordinatorData(incidents=nearby, containing_incidents=covering))
    assert comparisons < 12 * size
    # Still covering, newly covering again, ended and returned, still covering.
    assert select(replace(seed, id="0")) is None
    assert select(replace(seed, id="1")) == size + 1
    assert select(replace(seed, id=str(size - 1))) == size + 2
    assert select(replace(seed, id="2")) is None
