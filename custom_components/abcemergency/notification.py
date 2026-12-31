"""Select the single incident a notification describes (issue #130).

Selection happens once per coordinator update so every notification consumer
reads one coherent record instead of re-deriving tiers from separate sensors.
"""

from __future__ import annotations

from dataclasses import replace
from itertools import chain

from .models import CoordinatorData, EmergencyIncident, NotificationIncident

_OFFICIAL_TIER_RANK: dict[str, int] = {
    "Emergency Warning": 3,
    "Watch and Act": 2,
    "Advice": 1,
}


def _rank_key(
    incident: EmergencyIncident,
) -> tuple[int, int, float, str, str, str, str]:
    """Order by explicit official tier, then containment, distance and id.

    The trailing copied fields only break ties between records that share an id,
    so the published record never depends on input order.
    """
    return (
        -_OFFICIAL_TIER_RANK.get(incident.official_warning_tier or "", 0),
        0 if incident.contains_point else 1,
        incident.distance_km if incident.distance_km is not None else float("inf"),
        incident.id,
        incident.headline,
        incident.event_type,
        incident.hazard_severity,
    )


def select_notification_incident(
    containing: list[EmergencyIncident],
    nearby: list[EmergencyIncident],
) -> NotificationIncident | None:
    """Return the record for the best incident containing the point OR nearby.

    Only an explicitly issued tier is copied; an untiered incident is a hazard
    with ``official_warning_tier`` None, never an inferred warning or all-clear.
    """
    # Rank every candidate: keying by id would let a later same-id record
    # overwrite a higher-tier one, making the winner depend on input order.
    candidates = [*containing, *nearby]
    if not candidates:
        return None
    return _notification_record(min(candidates, key=_rank_key))


def _notification_record(winner: EmergencyIncident) -> NotificationIncident:
    """Copy the fields needed to describe this warning."""
    tier = winner.official_warning_tier
    return NotificationIncident(
        id=winner.id,
        headline=winner.headline,
        official_warning_tier=tier if tier in _OFFICIAL_TIER_RANK else None,
        contains_point=winner.contains_point is True,
        distance_km=winner.distance_km,
        event_type=winner.event_type,
        hazard_severity=winner.hazard_severity,
        warning_url=winner.warning_url,
        notice_effective=winner.notice_effective,
        notice_sent=winner.notice_sent,
    )


class AnnouncedWarnings:
    """Number each feed record the first time it is selected (issue #286).

    "New" means new to this selection memory. It does not mean that the agency
    issued or updated the warning recently.

    Identity is the source ID alone: two IDs are never treated as one warning.
    The memory lives with the coordinator, so a restart or reload forgets it,
    and a doubtful case counts as new rather than staying silent.
    """

    def __init__(self) -> None:
        """Start with nothing announced."""
        # Source ID -> (official tier, area has covered the point)
        self._known: dict[str, tuple[str, bool]] = {}
        self._count = 0
        self._secondary_count = 0
        self._publication = 0
        self._sole_handoff: int | None = None
        self._active: dict[str, tuple[str, bool, int]] = {}
        # (source ID, number) while an announced warning stays selected
        self._selected: tuple[str, int] | None = None

    def interrupt(self) -> None:
        """Forget the selection after a refresh that published unavailable.

        A number repeated on recovery would then look new to an automation.
        """
        self._selected = None

    def reserve_published_numbers(self, candidate: AnnouncedWarnings) -> None:
        """Do not reuse a visible number when rejecting its candidate selection."""
        self._count = candidate._count
        self._secondary_count = candidate._secondary_count
        if self._publication != candidate._publication:
            # The reserved generation describes the rejected candidate, not
            # the sole warning in the last accepted snapshot.
            self._sole_handoff = None
        self._publication = candidate._publication

    def record_delivered_exit(self, incident_id: str) -> None:
        """Allow a new coverage notice without forgetting the announced tier."""
        if active := self._active.get(incident_id):
            self._active[incident_id] = (active[0], False, active[2])
        if known := self._known.get(incident_id):
            self._known[incident_id] = (known[0], False)

    def mark(self, data: CoordinatorData) -> CoordinatorData:
        """Keep legacy selection numbering independent of automation handoffs."""
        data = self._mark_selected(data)
        selected = data.notification_incident
        if selected is None or selected.official_warning_tier is None:
            self._sole_handoff = None
            if not data.feed_incomplete:
                self._active.clear()
            return data
        active = self._active.copy() if data.feed_incomplete else {}
        secondary: list[NotificationIncident] = []
        seen: set[str] = set()
        for incident in sorted(chain(data.containing_incidents, data.incidents), key=_rank_key):
            tier = incident.official_warning_tier
            if tier is None or tier not in _OFFICIAL_TIER_RANK or incident.id in seen:
                continue
            seen.add(incident.id)
            known = self._active.get(incident.id)
            covering = incident.contains_point is True
            if data.feed_incomplete:
                if incident.id != selected.id or selected.notice_id is None:
                    continue
                covering = covering or bool(known and known[1])
            if known is None or known[0] != tier or (covering and not known[1]):
                self._secondary_count += 1
                number = self._secondary_count
            else:
                number = known[2]
            active[incident.id] = (tier, covering, number)
            if incident.id != selected.id:
                secondary.append(replace(_notification_record(incident), notice_id=number))
        self._active = active
        handoff = active.get(selected.id)
        # Core compares *all* live attributes before Recorder applies its
        # exclusions. Only a backlog needs a fresh trigger on identical polls.
        sole = handoff[2] if handoff and not secondary else None
        if sole is None or sole != self._sole_handoff:
            self._publication += 1
        self._sole_handoff = sole
        return replace(
            data,
            secondary_notices=tuple(secondary),
            publication=self._publication,
            handoff_id=handoff[2]
            if handoff and handoff[0] == selected.official_warning_tier
            else None,
        )

    def _mark_selected(self, data: CoordinatorData) -> CoordinatorData:
        """Return the snapshot with ``notice_id`` set on its selected record."""
        if not data.feed_incomplete:
            self._forget_ended(data)
        record = data.notification_incident
        if record is None or record.official_warning_tier is None:
            self._selected = None
            return data
        tier = record.official_warning_tier
        known = self._known.get(record.id)
        if known is not None and known[0] != tier:
            # Missing coverage cannot establish that a warning was lowered.
            if data.feed_incomplete and _OFFICIAL_TIER_RANK[tier] < _OFFICIAL_TIER_RANK[known[0]]:
                self._selected = None
                return data
            known = None
        covered_before = known is not None and known[1]
        self._known[record.id] = (tier, record.contains_point or covered_before)
        if known is None or (record.contains_point and not covered_before):
            self._count += 1
            self._selected = (record.id, self._count)
        elif self._selected is not None and self._selected[0] != record.id:
            self._selected = None
        if self._selected is None:
            return data
        return replace(data, notification_incident=replace(record, notice_id=self._selected[1]))

    def _forget_ended(self, data: CoordinatorData) -> None:
        """Drop warnings a complete snapshot no longer shows at the same level."""
        if not self._known:
            return
        remaining: dict[str, tuple[str, bool]] = {}
        for report in chain(data.incidents, data.containing_incidents):
            known = self._known.get(report.id)
            if known is None or report.official_warning_tier != known[0]:
                continue
            # A nearby copy must not undo a same-tier covering match. Only
            # selection, not this cleanup, can start a coverage notice.
            if known[1] and report.contains_point:
                remaining[report.id] = known
            else:
                remaining.setdefault(report.id, (known[0], False))
        self._known = remaining
