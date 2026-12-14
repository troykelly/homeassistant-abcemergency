"""Handle source records that share one incident ID (issue #282).

Feeds can repeat an incident ID with facts that disagree. One whole record is
chosen, never a mix, so a tier, geometry, source and relation stay paired. The
choice does not depend on feed order.
"""

from __future__ import annotations

from .models import EmergencyIncident
from .sources import agency_name

_TIER_RANK: dict[str, int] = {"Emergency Warning": 3, "Watch and Act": 2, "Advice": 1}
_HAZARD_RANK: dict[str, int] = {"extreme": 4, "severe": 3, "moderate": 2, "minor": 1}


def _facts(incident: EmergencyIncident) -> str:
    """Return the safety facts of a record; copies that differ here conflict."""
    return repr(
        (
            agency_name(incident.source),
            incident.official_warning_tier,
            incident.alert_level,
            incident.hazard_severity,
            incident.status,
            incident.event_type,
            incident.instructions,
            incident.location.latitude,
            incident.location.longitude,
            incident.polygons,
        )
    )


def _preference(
    incident: EmergencyIncident,
) -> tuple[int, bool, int, int, float, float, str, str]:
    """Sort the record to show first: most urgent, then newest."""
    return (
        -_TIER_RANK.get(incident.official_warning_tier or "", 0),
        # A cancelled copy does not stand for an active one.
        str(incident.status or "").casefold().startswith("cancel"),
        0 if incident.contains_point else 1,
        -_HAZARD_RANK.get(incident.hazard_severity, 0),
        incident.distance_km if incident.distance_km is not None else float("inf"),
        -incident.updated.timestamp() if incident.updated else float("inf"),
        _facts(incident),
        repr(
            (
                incident.source,
                incident.headline,
                incident.size,
                incident.warning_url,
                incident.area_description,
                incident.summary,
                incident.source_name,
                incident.source_url,
            )
        ),
    )


def _by_id(incidents: list[EmergencyIncident]) -> dict[str, list[EmergencyIncident]]:
    groups: dict[str, list[EmergencyIncident]] = {}
    for incident in incidents:
        groups.setdefault(incident.id, []).append(incident)
    return groups


def one_per_id(incidents: list[EmergencyIncident]) -> list[EmergencyIncident]:
    """Return one record for each ID, in order of first appearance."""
    return [
        # The same record listed twice (nearby and containing) needs no comparison
        copies[0] if all(copy is copies[0] for copy in copies) else min(copies, key=_preference)
        for copies in _by_id(incidents).values()
    ]


def conflicting_ids(incidents: list[EmergencyIncident]) -> frozenset[str]:
    """Return the IDs whose records, or card and map data, disagree."""
    return frozenset(
        incident_id
        for incident_id, copies in _by_id(incidents).items()
        if any(copy.disputed for copy in copies)
        or (len(copies) > 1 and len({_facts(copy) for copy in copies}) > 1)
    )
