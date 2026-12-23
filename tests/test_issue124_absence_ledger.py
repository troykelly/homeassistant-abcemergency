"""Issue #124: the 30-day absence clock for unchanged map markers.

Unit tests of the ledger alone. A marker qualifies only after repeated complete
checks over 30 days, with no gap longer than a day between checks, wall time
that agrees with monotonic time while Home Assistant keeps running, and at
least one checked interval in the running process.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.abcemergency.marker_absence import (
    CLOCK_JUMP_TOLERANCE,
    MAX_CHECK_GAP,
    RECORD_INTERVAL,
    RETIRE_AFTER,
    MarkerAbsenceLedger,
)

T0 = datetime(2026, 12, 1, tzinfo=UTC)
UID = "Mock Title_AUREMER-1"
OTHER = "Mock Title_AUREMER-2"


def _run(
    ledger: MarkerAbsenceLedger, days: float, *, start: datetime = T0, mono: float = 0.0
) -> set[str]:
    """Observe the UID every 12 hours from ``start`` for ``days`` days."""
    due: set[str] = set()
    for step in range(int(days * 2) + 1):
        offset = timedelta(hours=12 * step)
        due = ledger.observe(start + offset, mono + offset.total_seconds(), {UID})
    return due


def test_constants_match_owner_decision() -> None:
    """30 days, a one-day gap limit, hourly records and a small tolerance."""
    assert timedelta(days=30) == RETIRE_AFTER
    assert timedelta(hours=24) == MAX_CHECK_GAP
    assert timedelta(hours=1) == RECORD_INTERVAL
    assert timedelta(0) < CLOCK_JUMP_TOLERANCE <= timedelta(minutes=10)


def test_first_observation_only_starts_the_clock() -> None:
    """A missing time starts the clock; it never makes a marker due."""
    ledger = MarkerAbsenceLedger()
    assert ledger.observe(T0, 0.0, {UID}) == set()
    assert ledger.since(UID) == T0


def test_due_only_after_thirty_days_of_repeated_checks() -> None:
    """Twelve-hourly checks for 29.5 days are not enough; 30 days are."""
    assert _run(MarkerAbsenceLedger(), 29.5) == set()
    assert _run(MarkerAbsenceLedger(), 30) == {UID}


def test_gap_longer_than_a_day_restarts_the_clock() -> None:
    """Elapsed time after an outage is not evidence of absence."""
    ledger = MarkerAbsenceLedger()
    _run(ledger, 20)
    resumed = T0 + timedelta(days=20) + MAX_CHECK_GAP + timedelta(minutes=1)
    assert ledger.observe(resumed, (resumed - T0).total_seconds(), {UID}) == set()
    assert ledger.since(UID) == resumed
    assert _run(ledger, 29.5, start=resumed, mono=(resumed - T0).total_seconds()) == set()


def test_clock_moving_backwards_restarts_the_clock() -> None:
    """A check that appears earlier than the last one restarts the clock."""
    ledger = MarkerAbsenceLedger()
    _run(ledger, 29)
    earlier = T0 + timedelta(days=28)
    assert ledger.observe(earlier, 30 * 86400.0, {UID}) == set()
    assert ledger.since(UID) == earlier


def test_forward_jump_while_running_restarts_the_clock() -> None:
    """Wall time that outruns monotonic time is a clock jump, not absence."""
    ledger = MarkerAbsenceLedger()
    ledger.observe(T0, 0.0, {UID})
    ledger.observe(T0 + timedelta(hours=1), 3600.0, {UID})
    jumped = T0 + timedelta(hours=23)
    # Only five minutes passed on the monotonic clock.
    assert ledger.observe(jumped, 3600.0 + 300.0, {UID}) == set()
    assert ledger.since(UID) == jumped


def test_repeated_small_forward_jumps_cannot_fake_thirty_days() -> None:
    """Forty 23-hour wall jumps in a few monotonic hours never make a marker due."""
    ledger = MarkerAbsenceLedger()
    for step in range(40):
        due = ledger.observe(T0 + timedelta(hours=23 * step), 300.0 * step, {UID})
        assert due == set()


def test_small_correction_is_tolerated() -> None:
    """A correction within the tolerance does not restart the clock."""
    ledger = MarkerAbsenceLedger()
    ledger.observe(T0, 0.0, {UID})
    later = T0 + timedelta(minutes=5) + CLOCK_JUMP_TOLERANCE / 2
    ledger.observe(later, 300.0, {UID})
    assert ledger.since(UID) == T0


def test_restart_needs_a_checked_interval_before_deleting() -> None:
    """After a restart the first check only revalidates the clock."""
    ledger = MarkerAbsenceLedger()
    _run(ledger, 29.5)
    since, checked = ledger.export()
    restarted = MarkerAbsenceLedger()
    restarted.load(since, checked)
    assert restarted.since(UID) == T0
    resumed = T0 + timedelta(days=30, hours=1)
    # Monotonic restarts near zero in a new process.
    assert restarted.observe(resumed, 5.0, {UID}) == set()
    assert restarted.observe(resumed + timedelta(minutes=5), 305.0, {UID}) == {UID}


def test_restart_after_long_downtime_restarts_the_clock() -> None:
    """Downtime longer than a day restarts the clock after a restart."""
    ledger = MarkerAbsenceLedger()
    _run(ledger, 29.5)
    restarted = MarkerAbsenceLedger()
    restarted.load(*ledger.export())
    resumed = T0 + timedelta(days=31)
    assert restarted.observe(resumed, 5.0, {UID}) == set()
    assert restarted.since(UID) == resumed


def test_present_or_unlisted_rows_leave_the_ledger() -> None:
    """A row that is not an absent candidate loses its clock."""
    ledger = MarkerAbsenceLedger()
    ledger.observe(T0, 0.0, {UID, OTHER})
    ledger.observe(T0 + timedelta(hours=2), 7200.0, {OTHER})
    assert ledger.since(UID) is None
    assert ledger.since(OTHER) == T0
    assert len(ledger) == 1


def test_records_are_hourly() -> None:
    """Five-minute checks change the stored check time at most once an hour."""
    ledger = MarkerAbsenceLedger()
    ledger.observe(T0, 0.0, {UID})
    revision = ledger.revision
    for minutes in range(5, 60, 5):
        ledger.observe(T0 + timedelta(minutes=minutes), minutes * 60.0, {UID})
    assert ledger.revision == revision
    ledger.observe(T0 + timedelta(hours=1), 3600.0, {UID})
    assert ledger.revision == revision + 1
    assert ledger.export()[1] == [(T0 + timedelta(hours=1)).isoformat()]


def test_forget_removes_and_revises() -> None:
    """Forgetting a row drops its clock and marks the ledger changed."""
    ledger = MarkerAbsenceLedger()
    ledger.observe(T0, 0.0, {UID})
    revision = ledger.revision
    ledger.forget([UID, "never-seen"])
    assert ledger.since(UID) is None
    assert ledger.revision == revision + 1
    ledger.forget(["never-seen"])
    assert ledger.revision == revision + 1


def test_is_due_reads_the_current_clock() -> None:
    """is_due needs the row, 30 days and no backwards step since the last check."""
    ledger = MarkerAbsenceLedger()
    _run(ledger, 30)
    now = T0 + timedelta(days=30)
    assert ledger.is_due(UID, now)
    assert not ledger.is_due(UID, now - timedelta(minutes=1))
    assert not ledger.is_due(OTHER, now)
    assert not MarkerAbsenceLedger().is_due(UID, now)


def test_load_discards_invalid_records() -> None:
    """Unreadable, naive or inverted times restart, never delete."""
    ledger = MarkerAbsenceLedger()
    checked = [(T0 + timedelta(days=1)).isoformat()]
    ledger.load(
        {
            "ok": T0.isoformat(),
            "bad": "yesterday",
            "naive": "2026-12-01T00:00:00",
            "inverted": (T0 + timedelta(days=2)).isoformat(),
        },
        checked,
    )
    assert ledger.since("ok") == T0
    for key in ("bad", "naive", "inverted"):
        assert ledger.since(key) is None
    assert len(ledger) == 1
    assert ledger.export() == ({"ok": T0.isoformat()}, checked)


def test_load_without_a_valid_check_time_keeps_nothing() -> None:
    """Start times without a valid last check are not evidence."""
    for checked in (None, [], ["a", "b"], ["yesterday"], ["2026-12-01T00:00:00"], {"x": "y"}):
        ledger = MarkerAbsenceLedger()
        ledger.load({UID: T0.isoformat()}, checked)
        assert len(ledger) == 0
        assert ledger.export() == ({}, [])


def test_load_ignores_non_mappings() -> None:
    """Missing or malformed storage means no evidence."""
    ledger = MarkerAbsenceLedger()
    ledger.load(None, [T0.isoformat()])
    ledger.load(["x"], [T0.isoformat()])
    ledger.load({1: T0.isoformat(), UID: 5}, [T0.isoformat()])
    assert len(ledger) == 0


def test_load_then_observe_keeps_the_stored_start() -> None:
    """Loaded evidence within the gap limit keeps its stored start time."""
    ledger = MarkerAbsenceLedger()
    ledger.load({UID: T0.isoformat()}, [(T0 + timedelta(hours=20)).isoformat()])
    ledger.observe(T0 + timedelta(hours=30), 1.0, {UID})
    assert ledger.since(UID) == T0
