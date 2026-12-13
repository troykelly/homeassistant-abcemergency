"""Offline refresh-cost benchmark for the real ABC Emergency coordinator."""

from __future__ import annotations

import asyncio
import copy
import json
import platform
import subprocess
import time
import tracemalloc
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal, TypedDict, cast
from unittest.mock import AsyncMock, MagicMock, patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from .const import (
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
    AffectedAbcRegion,
    AlertLevelInfo,
    Emergency,
    EmergencySearchResponse,
    Feature,
    Geometry,
    GeometryCollectionGeometry,
)
from .coordinator import ABCEmergencyCoordinator
from .models import CoordinatorData, EmergencyIncident


class TimingSummary(TypedDict):
    p50: float
    p95: float
    p99: float


class BenchmarkResult(TypedDict):
    baseline_revision: str
    environment: dict[str, str]
    peak_memory_bytes: int
    cases: dict[str, dict[str, int | str]]
    parity: dict[str, bool]
    timing: dict[str, TimingSummary]


def _percentile(values: Sequence[float], percentile: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, int((len(ordered) - 1) * percentile))
    return round(ordered[index], 3)


def _fixtures(size: int) -> EmergencySearchResponse:
    """Create an offline feed in the same shape accepted by the coordinator."""
    emergencies: list[Emergency] = []
    features: list[Feature] = []
    for index in range(size):
        incident_id = f"AUREMER-BENCH-{index:04d}"
        severity = "severe" if index == 0 else "moderate"
        warning = "Watch and Act" if index == 0 else "Advice"
        x = 151.0 + index * 0.001
        y = -33.87
        emergencies.append(
            {
                "id": incident_id,
                "headline": f"Synthetic incident {index}",
                "to": f"/emergency/warning/{incident_id}",
                "alertLevelInfoPrepared": {"text": warning, "level": severity, "style": severity},
                "emergencyTimestampPrepared": {
                    "date": "2025-01-01T00:00:00+00:00",
                    "formattedTime": "10:00 am AEDT",
                    "prefix": "Effective from",
                    "updatedTime": "2025-01-01T00:00:00+00:00",
                },
                "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                "cardBody": {
                    "type": "Bush Fire",
                    "size": "10 ha",
                    "status": "Active",
                    "source": "Synthetic",
                },
                "geometry": cast(
                    Geometry,
                    {
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "type": "GeometryCollection",
                        "geometries": [
                            {
                                "type": "Polygon",
                                "coordinates": [
                                    [
                                        [x, y],
                                        [x + 0.01, y],
                                        [x + 0.01, y + 0.01],
                                        [x, y + 0.01],
                                        [x, y],
                                    ],
                                    [
                                        [x + 0.002, y + 0.002],
                                        [x + 0.004, y + 0.002],
                                        [x + 0.004, y + 0.004],
                                        [x + 0.002, y + 0.002],
                                    ],
                                ],
                            }
                        ],
                    },
                ),
            }
        )
        features.append(
            cast(
                Feature,
                {
                    "type": "Feature",
                    "id": incident_id,
                    "geometry": {
                        "type": "Point",
                        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                        "coordinates": [x, y],
                    },
                    "properties": {
                        "id": incident_id,
                        "state": "nsw",
                        "headline": f"Synthetic incident {index}",
                    },
                },
            )
        )
    # Add one duplicated cross-border feature. The coordinator must retain its
    # feed ordering and use its existing state filter behavior.
    if features:
        features.append(copy.deepcopy(features[0]))
    return {
        "emergencies": emergencies,
        "features": features,
        "mapBound": [[150.0, -34.0], [153.0, -32.0]],
        "stateName": "nsw",
        "incidentsNumber": len(emergencies),
        "stateCount": len(emergencies),
    }


def _revision() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"


def _run_case(
    size: int, repeats: int
) -> tuple[dict[str, int | str], list[object], list[float], list[float]]:
    """Run real coordinator refreshes in Home Assistant with a fake feed."""
    hass = MagicMock()
    hass.data = {}
    hass.config.config_dir = "/tmp/abcemergency-benchmark"
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_STATE: "nsw"}, unique_id=f"bench-{size}")
    entry.add_to_hass(hass)
    client = MagicMock()
    feed = _fixtures(size)
    client.async_get_emergencies_by_state = AsyncMock(
        side_effect=lambda _state: copy.deepcopy(feed)
    )
    with (
        patch("custom_components.abcemergency.coordinator.DataUpdateCoordinator.__init__"),
        patch("custom_components.abcemergency.coordinator.Store") as store_class,
    ):
        coordinator = ABCEmergencyCoordinator(
            hass, client, entry, instance_type=INSTANCE_TYPE_STATE, state="nsw"
        )
    saves: list[object] = []
    store_class.return_value.async_save = AsyncMock(side_effect=lambda value: saves.append(value))
    coordinator._store = store_class.return_value
    snapshots: list[list[tuple[str, str, str, bool | None]]] = []
    original_extract = coordinator._extract_location_and_geometry
    original_create = coordinator._create_incident
    preparation_count = 0
    projection_count = 0

    def count_extract(geometry: Geometry) -> tuple[object, str | None, list[object] | None]:
        nonlocal preparation_count
        preparation_count += 1
        return cast(tuple[object, str | None, list[object] | None], original_extract(geometry))

    def count_create(
        emergency: Emergency,
        *,
        latitude: float | None,
        longitude: float | None,
        feature_alert_level: str | None = None,
        feature_alert_type: Literal["warning", "incident"] | None = None,
        feature_alert_info: AlertLevelInfo | None = None,
        feature_area_description: str | None = None,
        feature_summary: str | None = None,
        feature_source_name: str | None = None,
        feature_source_url: str | None = None,
        feature_affected_abc_region: AffectedAbcRegion | None = None,
    ) -> EmergencyIncident | None:
        nonlocal projection_count
        projection_count += 1
        return original_create(
            emergency,
            latitude=latitude,
            longitude=longitude,
            feature_alert_level=feature_alert_level,
            feature_alert_type=feature_alert_type,
            feature_alert_info=feature_alert_info,
            feature_area_description=feature_area_description,
            feature_summary=feature_summary,
            feature_source_name=feature_source_name,
            feature_source_url=feature_source_url,
            feature_affected_abc_region=feature_affected_abc_region,
        )

    timings: list[float] = []
    loop_delays: list[float] = []
    with (
        patch.object(coordinator, "_extract_location_and_geometry", side_effect=count_extract),
        patch.object(coordinator, "_create_incident", side_effect=count_create),
        patch("custom_components.abcemergency.coordinator.datetime") as clock,
        patch("custom_components.abcemergency.coordinator.Store") as store_class,
    ):
        clock.now.return_value = datetime(2025, 1, 1, tzinfo=UTC)
        clock.fromisoformat = datetime.fromisoformat
        store_class.return_value.async_save = AsyncMock(
            side_effect=lambda value: saves.append(value)
        )
        coordinator._store = store_class.return_value
        for poll in range(repeats + 1):
            if poll == repeats and feed["emergencies"]:
                changed = copy.deepcopy(feed)
                emergency = changed["emergencies"][0]
                assert isinstance(emergency, dict)
                emergency["alertLevelInfoPrepared"] = {
                    "text": "Emergency",
                    "level": "extreme",
                    "style": "extreme",
                }
                feed = changed

            async def measured_refresh() -> tuple[CoordinatorData, float, float]:
                started = time.perf_counter()
                result = await coordinator._async_update_data()
                duration_ms = (time.perf_counter() - started) * 1000
                scheduled = time.perf_counter()
                await asyncio.sleep(0)
                loop_delay_ms = (time.perf_counter() - scheduled) * 1000
                return result, duration_ms, loop_delay_ms

            data, duration_ms, loop_delay_ms = asyncio.run(measured_refresh())
            timings.append(duration_ms)
            loop_delays.append(loop_delay_ms)
            snapshot = [
                (incident.id, incident.alert_level, incident.alert_text, incident.contains_point)
                for incident in data.incidents
            ]
            snapshots.append(snapshot)
    result: dict[str, int | str] = {
        "upstream_requests": client.async_get_emergencies_by_state.await_count,
        "geometry_preparations": preparation_count,
        "incident_projections": projection_count,
        "store_saves": len(saves),
        "state_writes": sum(len(snapshot) for snapshot in snapshots),
        "state_changes": sum(
            snapshots[index] != snapshots[index - 1] for index in range(1, len(snapshots))
        ),
        "attribute_bytes_estimate": sum(
            len(
                json.dumps(
                    [
                        {"entity_id": incident[0], "warning": incident[2], "contains": incident[3]}
                        for incident in snapshot
                    ]
                ).encode()
            )
            for snapshot in snapshots
        ),
        "recorder_measurement": "estimate_only",
        "unchanged_poll_state_changes": int(snapshots[1] != snapshots[0]) if repeats > 1 else -1,
        "changed_warning_state_changes": int(snapshots[-1] != snapshots[-2]),
        "border_duplicate_count": sum(
            feature["id"] == feed["emergencies"][0]["id"] for feature in feed["features"]
        )
        - 1,
        "polygon_hole_count": sum(
            len(
                cast(GeometryCollectionGeometry, emergency["geometry"])["geometries"][0][
                    "coordinates"
                ]
            )
            > 1
            for emergency in feed["emergencies"]
        ),
    }
    return result, [snapshots[0], snapshots[1:-1], snapshots[-1]], timings, loop_delays


def run_benchmark(*, sizes: Sequence[int] = (10, 1000), repeats: int = 2) -> BenchmarkResult:
    """Measure real offline coordinator refresh flows and report observed counts."""
    if not sizes or any(size <= 0 for size in sizes) or repeats <= 0:
        raise ValueError("sizes and repeats must be positive")
    tracemalloc.start()
    cases: dict[str, dict[str, int | str]] = {}
    timings: list[float] = []
    loop_delays: list[float] = []
    parity = True
    parity_fields: dict[str, bool] = {
        "warning_levels": True,
        "containment": True,
        "ordering": True,
        "events": True,
    }
    for size in sizes:
        result, events, case_timings, delays = _run_case(size, repeats)
        cases[str(size)] = result
        timings.extend(case_timings)
        loop_delays.extend(delays)
        first_snapshot, unchanged_snapshots, changed_snapshot = cast(
            tuple[
                list[tuple[str, str, str, bool | None]],
                list[list[tuple[str, str, str, bool | None]]],
                list[tuple[str, str, str, bool | None]],
            ],
            events,
        )
        unchanged_matches = all(item == first_snapshot for item in unchanged_snapshots)
        changed_differs = changed_snapshot != first_snapshot
        parity = parity and unchanged_matches and changed_differs
        parity_fields["warning_levels"] = parity_fields["warning_levels"] and all(
            item[1:3] == first_snapshot[index][1:3]
            for snapshot in unchanged_snapshots
            for index, item in enumerate(snapshot)
        )
        parity_fields["containment"] = parity_fields["containment"] and all(
            item[3] == first_snapshot[index][3]
            for snapshot in unchanged_snapshots
            for index, item in enumerate(snapshot)
        )
        parity_fields["ordering"] = parity_fields["ordering"] and all(
            [item[0] for item in snapshot] == [item[0] for item in first_snapshot]
            for snapshot in unchanged_snapshots
        )
        parity_fields["events"] = parity_fields["events"] and unchanged_matches and changed_differs
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "baseline_revision": _revision(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "timestamp_utc": datetime.now(UTC).isoformat(),
        },
        "peak_memory_bytes": peak,
        "cases": cases,
        "parity": {"repeat_runs": parity, **parity_fields},
        "timing": {
            "refresh_ms": {
                "p50": _percentile(timings, 0.50),
                "p95": _percentile(timings, 0.95),
                "p99": _percentile(timings, 0.99),
            },
            "event_loop_delay_ms": {
                "p50": _percentile(loop_delays, 0.50),
                "p95": _percentile(loop_delays, 0.95),
                "p99": _percentile(loop_delays, 0.99),
            },
        },
    }


def main() -> str:
    """Print and return one JSON report."""
    report = json.dumps(run_benchmark(), indent=2, sort_keys=True)
    print(report)
    return report


if __name__ == "__main__":  # pragma: no cover
    main()
