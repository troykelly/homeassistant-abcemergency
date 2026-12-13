"""Synthetic benchmark for repeated sensor projection reads."""

from __future__ import annotations

from datetime import UTC, datetime
from time import perf_counter
from unittest.mock import patch

from custom_components.abcemergency.binary_sensor import (
    BINARY_SENSOR_DESCRIPTIONS,
    _binary_incident_groups,
    _get_containment_attributes_for_level,
    _get_emergency_attrs,
)
from custom_components.abcemergency.const import AlertLevel
from custom_components.abcemergency.models import Coordinate, CoordinatorData, EmergencyIncident
from custom_components.abcemergency.sensor import (
    COMMON_SENSOR_DESCRIPTIONS,
    _get_incidents_list_attrs,
    _get_incidents_list_by_type_attrs,
    _incident_to_dict,
)


def test_projection_conversion_count_and_runtime_benchmark() -> None:
    """Record a deterministic workload and prove conversion reuse."""
    incidents = [
        EmergencyIncident(
            id=f"synthetic-{index}",
            headline=f"Synthetic incident {index}",
            alert_level=AlertLevel.ADVICE if index % 2 else AlertLevel.EMERGENCY,
            alert_text="Advice",
            event_type="Bushfire" if index % 3 else "Flood",
            event_icon="fire",
            status="Active",
            size=None,
            source="Synthetic fixture",
            location=Coordinate(latitude=-33.0, longitude=151.0),
            updated=datetime(2026, 1, 1, tzinfo=UTC),
            distance_km=float(index),
        )
        for index in range(500)
    ]
    data = CoordinatorData(incidents=incidents, containing_incidents=incidents[:50])
    started = perf_counter()
    with patch(
        "custom_components.abcemergency.sensor._incident_to_dict", wraps=_incident_to_dict
    ) as conversion:
        for _ in range(20):
            _get_incidents_list_attrs(data)
            _get_incidents_list_by_type_attrs(data, "Bushfire")
            _get_incidents_list_by_type_attrs(data, "Flood")
            _get_emergency_attrs(data, (AlertLevel.ADVICE, AlertLevel.EMERGENCY))
            _get_containment_attributes_for_level(data, (AlertLevel.EMERGENCY,))
            _ = _binary_incident_groups(data)
            for description in BINARY_SENSOR_DESCRIPTIONS:
                if description.attr_fn is not None:
                    description.attr_fn(data)
            for description in COMMON_SENSOR_DESCRIPTIONS:
                description.value_fn(data)
        conversions = conversion.call_count
    elapsed = perf_counter() - started
    print(
        "synthetic workload: 500 incidents, binary+containment and 120 reads; "
        f"conversions={conversions}; elapsed={elapsed:.6f}s"
    )
    assert conversions == len(incidents)
    assert len(data._sensor_projection.all_incidents) == len(incidents)  # type: ignore[attr-defined]
