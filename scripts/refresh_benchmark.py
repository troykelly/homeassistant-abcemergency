#!/usr/bin/env python3
"""Offline refresh and Recorder cost benchmark on a real Home Assistant instance.

Each case boots Home Assistant in a temporary configuration directory, starts a
SQLite Recorder, and adds real ABC Emergency config entries. The integration's
own setup, coordinators, platforms, entities, events and storage then run. Only
the HTTP transport is replaced with a synthetic feed, so no ABC traffic occurs.

This is a developer tool and is not part of the released integration.
Run it from the repository root: ``python scripts/refresh_benchmark.py``.
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import hashlib
import importlib.metadata
import inspect
import json
import logging
import os
import platform
import subprocess
import sys
import tempfile
import time
import tracemalloc
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from types import MappingProxyType
from typing import Self, TypedDict
from unittest.mock import MagicMock, patch

from homeassistant import loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.components.recorder.db_schema import (
    MAX_STATE_ATTRS_BYTES,
    StateAttributes,
    States,
    StatesMeta,
)
from homeassistant.config_entries import SOURCE_USER, ConfigEntries, ConfigEntry, ConfigEntryState
from homeassistant.const import (
    CONF_LATITUDE,
    CONF_LONGITUDE,
    EVENT_STATE_CHANGED,
    EVENT_STATE_REPORTED,
    MATCH_ALL,
)
from homeassistant.const import __version__ as ha_version
from homeassistant.core import Event, EventStateChangedData, EventStateReportedData, HomeAssistant
from homeassistant.core import callback as ha_callback
from homeassistant.helpers import recorder as recorder_helper
from homeassistant.helpers.json import json_bytes
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component
from shapely.geometry import Polygon
from shapely.prepared import PreparedGeometry, prep

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # pragma: no cover - direct script execution
    sys.path.insert(0, str(ROOT))

from custom_components.abcemergency import coordinator as coordinator_module  # noqa: E402
from custom_components.abcemergency import helpers_geo, warning_levels  # noqa: E402
from custom_components.abcemergency.api import ABCEmergencyClient  # noqa: E402
from custom_components.abcemergency.const import (  # noqa: E402
    CONF_ENTITY_SOURCE,
    CONF_INSTANCE_TYPE,
    CONF_RADIUS_BUSHFIRE,
    CONF_RADIUS_EARTHQUAKE,
    CONF_RADIUS_FIRE,
    CONF_RADIUS_FLOOD,
    CONF_RADIUS_HEAT,
    CONF_RADIUS_OTHER,
    CONF_RADIUS_STORM,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.coordinator import STORAGE_KEY_PREFIX, ABCEmergencyCoordinator  # noqa: E402
from custom_components.abcemergency.models import CoordinatorData, EmergencyIncident  # noqa: E402

# The clock advances by the integration's poll cadence before every refresh.
CLOCK_START = datetime(2025, 1, 1, 1, 0, tzinfo=UTC)
CLOCK_STEP = timedelta(minutes=5)
_SAMPLE_INTERVAL = 0.001
_RADIUS_KM = 100
_WARNING_UPDATED = "2025-01-01T00:00:00+00:00"
# Zone "Home" is inside the large warning polygon; "Cabin" is inside its hole.
_ZONES: dict[str, tuple[float, float]] = {"Home": (-35.20, 149.00), "Cabin": (-35.35, 149.25)}
# Attributes and states that move with the clock even when the feed does not.
_CLOCK_ATTRIBUTES = frozenset(
    {"warning_age_seconds", "warning_age_text", "last_successful_feed_check"}
)


class Distribution(TypedDict):
    """Summary of a set of millisecond samples."""

    samples: int
    p50: float
    p95: float
    max: float


class PhaseCounts(TypedDict):
    """Costs observed during one phase (summed over the polls of the phase)."""

    polls: int
    peak_in_flight_requests: int
    upstream_requests: int
    upstream_requests_by_state: dict[str, int]
    geometry_preparations: int
    incident_projections: int
    store_saves: int
    state_writes: int
    reported_writes: int
    state_changes: int
    state_value_changes: int
    published_attribute_bytes: int
    oversized_attribute_writes: int
    recorded_state_rows: int
    recorded_attribute_rows: int
    recorded_attribute_bytes: int
    events: dict[str, int]


class EntryOutput(TypedDict):
    """User-visible result of one config entry after the last refresh."""

    incident_count: int
    order_head: list[str]
    alert_levels: dict[str, int]
    containing: list[str]


class Outputs(TypedDict):
    """Canonical digests of each refresh, for parity checks and comparisons."""

    warnings: list[str]
    containment: list[str]
    ordering: list[str]
    events: list[str]
    states: list[str]


class Timing(TypedDict):
    """Machine-specific timings, kept apart per phase."""

    setup_ms: float
    setup_entry_ms: dict[str, float]
    setup_event_loop_delay_ms: Distribution
    unchanged_refresh_ms: Distribution
    unchanged_update_ms: Distribution
    unchanged_publish_ms: Distribution
    changed_refresh_ms: Distribution
    unchanged_event_loop_delay_ms: Distribution
    changed_event_loop_delay_ms: Distribution


class CaseResult(TypedDict):
    """Result of one feed size."""

    incidents: int
    entities: int
    data_check_entities: int
    counts: dict[str, PhaseCounts]
    outputs: Outputs
    entries: dict[str, EntryOutput]
    timing: Timing
    peak_traced_memory_bytes: int


class BenchmarkResult(TypedDict):
    """Complete benchmark report."""

    baseline_revision: str
    working_tree_modified: bool
    environment: dict[str, str]
    recorder_measurement: str
    repeats: int
    fixture: str
    cases: dict[str, CaseResult]
    parity: dict[str, bool]


def _percentile(values: Sequence[float], percentile: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * percentile))
    return round(ordered[index], 3)


def _distribution(values: Sequence[float]) -> Distribution:
    return {
        "samples": len(values),
        "p50": _percentile(values, 0.50),
        "p95": _percentile(values, 0.95),
        "max": round(max(values), 3),
    }


def _digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


# --- Synthetic feed -------------------------------------------------------


def _square(west: float, south: float, east: float, north: float) -> list[list[float]]:
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def _incident_id(index: int) -> str:
    return f"AUREMER-BENCH-{index:05d}"


def _card(index: int, *, escalated: bool) -> dict[str, object]:
    """Build one emergency card with a Point and a polygon with a hole."""
    lon = 149.10 + (index % 100) * 0.001
    lat = -35.30 - (index // 100) * 0.001
    if index == 0:
        rings = [
            _square(148.90, -35.50, 149.40, -35.10),
            _square(149.20, -35.40, 149.30, -35.30),
        ]
        level, text = ("extreme", "Emergency") if escalated else ("severe", "Watch and Act")
    else:
        rings = [
            _square(lon - 0.004, lat - 0.004, lon + 0.004, lat + 0.004),
            _square(lon - 0.001, lat - 0.001, lon + 0.001, lat + 0.001),
        ]
        level, text = "moderate", "Advice"
    return {
        "id": _incident_id(index),
        "headline": f"Synthetic incident {index}",
        "to": f"/emergency/warning/{_incident_id(index)}",
        "alertLevelInfoPrepared": {"text": text, "level": level, "style": level},
        "emergencyTimestampPrepared": {
            "date": _WARNING_UPDATED,
            "formattedTime": "11:00 am AEDT",
            "prefix": "Effective from",
            "updatedTime": _WARNING_UPDATED,
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {
            "type": "Bush Fire",
            "size": "10 ha",
            "status": "Active",
            "source": "Synthetic",
        },
        "geometry": {
            "type": "GeometryCollection",
            "geometries": [
                {"type": "Point", "coordinates": [lon, lat]},
                {"type": "Polygon", "coordinates": rings},
            ],
        },
    }


def _response(cards: list[tuple[int, str]], *, escalated: bool) -> bytes:
    """Encode an emergencySearch response for (incident index, state tag) pairs."""
    emergencies = [_card(index, escalated=escalated) for index, _ in cards]
    features = [
        {
            "type": "Feature",
            "id": _incident_id(index),
            "geometry": {"type": "Point", "coordinates": [149.1, -35.3]},
            "properties": {"id": _incident_id(index), "state": state},
        }
        for index, state in cards
    ]
    return json.dumps(
        {"emergencies": emergencies, "features": features, "incidentsNumber": len(cards)}
    ).encode()


def _feeds(size: int, *, escalated: bool, unique_ids: bool = False) -> dict[str, bytes]:
    """Split ``size`` distinct incidents between the NSW and ACT responses.

    Every fifth incident belongs to the ACT. By default incident 0 is also returned by the
    ACT query tagged ``act``. This conflicts with the NSW state tag, so it
    supplies a second observation for the same legacy marker ID. The NSW
    response also carries one ACT-tagged incident (which the NSW filter drops).
    """
    act = [index for index in range(size) if index % 5 == 4]
    if not act and size > 1:
        act = [size - 1]
    nsw_cards = [(index, "nsw") for index in range(size) if index not in act]
    act_cards = [(index, "act") for index in act]
    if not unique_ids:
        nsw_cards += [(index, "act") for index in act[:1]]
        act_cards.insert(0, (0, "act"))
    return {
        "nsw": _response(nsw_cards, escalated=escalated),
        "act": _response(act_cards, escalated=escalated),
    }


# --- Observation ----------------------------------------------------------


@dataclass
class _Observer:
    """Counts the work the running integration really performs."""

    unique_ids: bool = False
    counts: Counter[str] = field(default_factory=Counter)
    events: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    update_started: float | None = None
    update_ended: float = 0.0
    publish_ms: float = 0.0
    in_flight: int = 0
    peak_in_flight: int = 0
    polls_started: int = 0
    feeds: dict[str, bytes] = field(default_factory=dict)
    reported_writes: int = 0

    def now(self) -> datetime:
        return CLOCK_START + CLOCK_STEP * self.polls_started

    @ha_callback
    def state_changed(self, event: Event[EventStateChangedData]) -> None:
        new_state = event.data["new_state"]
        if new_state is None or not _is_benchmark_entity(new_state.entity_id):
            return
        self.counts["state_writes"] += 1
        self.counts["state_changes"] += 1
        old_state = event.data["old_state"]
        if old_state is None or old_state.state != new_state.state:
            self.counts["state_value_changes"] += 1
        size = len(json_bytes(new_state.attributes))
        self.counts["oversized_attribute_writes"] += size > MAX_STATE_ATTRS_BYTES
        self.counts["published_attribute_bytes"] += size

    @ha_callback
    def state_reported(self, event: Event[EventStateReportedData]) -> None:
        """Count a write that left state and attributes unchanged."""
        if not _is_benchmark_entity(event.data["entity_id"]):
            return
        self.counts["state_writes"] += 1
        self.reported_writes += 1

    @ha_callback
    def integration_event(self, event: Event[dict[str, object]]) -> None:
        if str(event.event_type).startswith("abc_emergency_"):
            self.events.append((str(event.event_type), dict(event.data)))


def _is_benchmark_entity(entity_id: str) -> bool:
    return entity_id.split(".", 1)[1].startswith("abc_emergency_")


def _is_data_check_entity(entity_id: str) -> bool:
    """Tell the Data Check sensors from the other benchmark entities."""
    return _is_benchmark_entity(entity_id) and entity_id.endswith("_data_check")


@ha_callback
def _reported_filter(data: EventStateReportedData) -> bool:
    return _is_benchmark_entity(data["entity_id"])


def _fixed_clock(observer: _Observer) -> type[datetime]:
    class _Clock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            moment = observer.now()
            if tz is None:
                moment = moment.replace(tzinfo=None)
            return cls.combine(moment.date(), moment.time(), moment.tzinfo)

    return _Clock


def _entry(name: str) -> ConfigEntry:
    """Build the config entry of the state instance or of one zone."""
    title = f"ABC Emergency ({name})"
    data: dict[str, object] = {CONF_ENTITY_SOURCE: title}
    if name in _ZONES:
        latitude, longitude = _ZONES[name]
        data |= {
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: name,
            CONF_LATITUDE: latitude,
            CONF_LONGITUDE: longitude,
        }
        data |= dict.fromkeys(
            (
                CONF_RADIUS_BUSHFIRE,
                CONF_RADIUS_EARTHQUAKE,
                CONF_RADIUS_STORM,
                CONF_RADIUS_FLOOD,
                CONF_RADIUS_FIRE,
                CONF_RADIUS_HEAT,
                CONF_RADIUS_OTHER,
            ),
            _RADIUS_KM,
        )
    else:
        data |= {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"}
    kwargs: dict[str, object] = {
        "data": data,
        "discovery_keys": MappingProxyType({}),
        "domain": DOMAIN,
        "entry_id": f"bench_{name.lower()}",
        "minor_version": 1,
        "options": {},
        "source": SOURCE_USER,
        "title": title,
        "unique_id": f"bench_{name.lower()}",
        "version": 3,
    }
    if "subentries_data" in inspect.signature(ConfigEntry).parameters:
        kwargs["subentries_data"] = ()
    return ConfigEntry(**kwargs)  # type: ignore[arg-type]


_ENTRY_NAMES = ("State NSW", *_ZONES)


def _recorded(hass: HomeAssistant) -> Counter[str]:
    """Read what the SQLite Recorder has really stored for benchmark entities."""
    with session_scope(hass=hass, read_only=True) as session:
        rows = (
            session.query(
                StatesMeta.entity_id, StateAttributes.attributes_id, StateAttributes.shared_attrs
            )
            .select_from(States)
            .join(StatesMeta, States.metadata_id == StatesMeta.metadata_id)
            .join(StateAttributes, States.attributes_id == StateAttributes.attributes_id)
            .all()
        )
    attributes: dict[int, int] = {}
    state_rows = 0
    for entity_id, attributes_id, shared_attrs in rows:
        if _is_benchmark_entity(entity_id):
            state_rows += 1
            attributes[attributes_id] = len(shared_attrs.encode())
    return Counter(
        recorded_state_rows=state_rows,
        recorded_attribute_rows=len(attributes),
        recorded_attribute_bytes=sum(attributes.values()),
    )


async def _sample_loop_delay(samples: list[float], stop: asyncio.Event) -> None:
    """Record how late a short timer fires while other work runs on the loop."""
    while not stop.is_set():
        started = time.perf_counter()
        await asyncio.sleep(_SAMPLE_INTERVAL)
        samples.append(max(0.0, (time.perf_counter() - started - _SAMPLE_INTERVAL) * 1000))


def _without_clock(value: object) -> object:
    """Drop clock-derived values at any depth, so only feed content is compared."""
    if isinstance(value, dict):
        return {
            key: _without_clock(item) for key, item in value.items() if key not in _CLOCK_ATTRIBUTES
        }
    if isinstance(value, list | tuple):
        return [_without_clock(item) for item in value]
    return value


def _event_digest(events: list[tuple[str, dict[str, object]]]) -> str:
    """Digest the events of one refresh, in the order each entry fired them.

    Entries refresh concurrently, so only the interleaving between entries is
    ignored.
    """
    by_entry: dict[str, list[tuple[str, dict[str, object]]]] = {}
    for event in events:
        by_entry.setdefault(str(event[1].get("config_entry_id")), []).append(event)
    return _digest(by_entry)


def _incident_key(incident: EmergencyIncident) -> list[object]:
    return [
        incident.id,
        incident.alert_level,
        incident.alert_text,
        incident.official_warning_tier,
        incident.hazard_severity,
    ]


class _Snapshot(TypedDict):
    warnings: str
    containment: str
    ordering: str
    events: str
    states: str


def _snapshot(
    hass: HomeAssistant, observer: _Observer, events: list[tuple[str, dict[str, object]]]
) -> _Snapshot:
    """Digest the outputs a household can see after one refresh."""
    data: dict[str, CoordinatorData] = {
        entry_id: coordinator.data for entry_id, coordinator in hass.data[DOMAIN].items()
    }
    states = {
        state.entity_id: [
            None if state.attributes.get("device_class") == "timestamp" else state.state,
            # A one-refresh notification batch is not stable incident state.
            _without_clock(
                {
                    k: v
                    for k, v in state.attributes.items()
                    if k not in {"secondary_notices", "handoff_id", "handoff_epoch"}
                }
            ),
        ]
        for state in hass.states.async_all()
        if _is_benchmark_entity(state.entity_id)
    }
    return {
        "warnings": _digest(
            {
                key: sorted(_incident_key(incident) for incident in value.incidents)
                for key, value in data.items()
            }
        ),
        "containment": _digest(
            {
                key: sorted(
                    [incident.id, incident.alert_level]
                    for incident in value.containing_incidents or []
                )
                for key, value in data.items()
            }
        ),
        "ordering": _digest(
            {key: [incident.id for incident in value.incidents] for key, value in data.items()}
        ),
        "events": _event_digest(events),
        "states": _digest(states),
    }


def _entry_output(data: CoordinatorData) -> EntryOutput:
    return {
        "incident_count": len(data.incidents),
        "order_head": [incident.id for incident in data.incidents[:5]],
        "alert_levels": dict(Counter(incident.alert_level for incident in data.incidents)),
        "containing": sorted(incident.id for incident in data.containing_incidents or []),
    }


class _CaseRun(TypedDict):
    entities: int
    data_check_entities: int
    counts: dict[str, PhaseCounts]
    snapshots: list[_Snapshot]
    entries: dict[str, EntryOutput]
    timing: Timing


def _phase_counts(polls: int, peak: int, counts: Counter[str], events: Counter[str]) -> PhaseCounts:
    return {
        "polls": polls,
        "peak_in_flight_requests": peak,
        "upstream_requests": counts["upstream_requests"],
        "upstream_requests_by_state": {
            key.removeprefix("requests:"): value
            for key, value in sorted(counts.items())
            if key.startswith("requests:")
        },
        "geometry_preparations": counts["geometry_preparations"],
        "incident_projections": counts["incident_projections"],
        "store_saves": counts["store_saves"],
        "state_writes": counts["state_writes"],
        "reported_writes": counts["reported_writes"],
        "state_changes": counts["state_changes"],
        "state_value_changes": counts["state_value_changes"],
        "published_attribute_bytes": counts["published_attribute_bytes"],
        "oversized_attribute_writes": counts["oversized_attribute_writes"],
        "recorded_state_rows": counts["recorded_state_rows"],
        "recorded_attribute_rows": counts["recorded_attribute_rows"],
        "recorded_attribute_bytes": counts["recorded_attribute_bytes"],
        "events": dict(sorted(events.items())),
    }


async def _drive(hass: HomeAssistant, observer: _Observer, size: int, repeats: int) -> _CaseRun:
    """Set up the entries, then run unchanged polls and one changed warning."""
    hass.bus.async_listen(EVENT_STATE_CHANGED, observer.state_changed)
    hass.bus.async_listen(
        EVENT_STATE_REPORTED, observer.state_reported, event_filter=_reported_filter
    )
    hass.bus.async_listen(MATCH_ALL, observer.integration_event)

    phase_polls: Counter[str] = Counter()
    phase_peaks: Counter[str] = Counter()
    phase_counts: dict[str, Counter[str]] = {}
    phase_events: dict[str, Counter[str]] = {}
    totals: Counter[str] = Counter()
    snapshots: list[_Snapshot] = []
    setup_entry_ms: dict[str, float] = {}
    refresh_ms: dict[str, list[float]] = {"initial": [], "unchanged": [], "changed": []}
    update_ms: list[float] = []
    publish_ms: list[float] = []
    loop_delays: dict[str, list[float]] = {"initial": [], "unchanged": [], "changed": []}
    recorded: Counter[str] = Counter()
    recorder = get_instance(hass)

    for phase in ("initial", *["unchanged"] * repeats, "changed"):
        observer.feeds = _feeds(size, escalated=phase == "changed", unique_ids=observer.unique_ids)
        observer.counts.clear()
        observer.reported_writes = 0
        observer.events.clear()
        observer.update_started = None
        observer.publish_ms = 0.0
        observer.peak_in_flight = 0
        stop = asyncio.Event()
        samples: list[float] = []
        sampler = asyncio.create_task(_sample_loop_delay(samples, stop))
        await asyncio.sleep(0)  # The sampler's first timer is now pending.
        started = time.perf_counter()
        if phase == "initial":
            # One at a time: the overlap of concurrent setups depends on executor
            # timing, so their counts would not repeat between runs.
            for name in _ENTRY_NAMES:
                entry = _entry(name)
                entry_started = time.perf_counter()
                await hass.config_entries.async_add(entry)
                setup_entry_ms[entry.entry_id] = round(
                    (time.perf_counter() - entry_started) * 1000, 3
                )
                if entry.state is not ConfigEntryState.LOADED:
                    raise RuntimeError(f"Benchmark entry {name} failed to load: {entry.reason}")
        else:
            observer.polls_started += 1
            # Refresh together, as entries with coinciding poll timers do.
            coordinators = list(hass.data[DOMAIN].values())
            await asyncio.gather(*(coordinator.async_refresh() for coordinator in coordinators))
            for coordinator in coordinators:
                if not coordinator.last_update_success:
                    raise RuntimeError(f"Refresh failed: {coordinator.last_exception}")
        await hass.async_block_till_done()
        elapsed = (time.perf_counter() - started) * 1000
        stop.set()
        await sampler

        refresh_ms[phase].append(elapsed)
        loop_delays[phase].extend(samples)
        if phase == "unchanged":
            assert observer.update_started is not None
            update_ms.append((observer.update_ended - observer.update_started) * 1000)
            publish_ms.append(observer.publish_ms)

        await recorder.async_block_till_done()
        stored = await recorder.async_add_executor_job(_recorded, hass)
        counts = observer.counts + Counter(
            {key: value - recorded[key] for key, value in stored.items()}
        )
        counts["reported_writes"] = observer.reported_writes
        recorded = stored
        events = Counter(event_type for event_type, _ in observer.events)
        phase_polls[phase] += 1
        phase_peaks[phase] = max(phase_peaks[phase], observer.peak_in_flight)
        phase_counts.setdefault(phase, Counter()).update(counts)
        phase_events.setdefault(phase, Counter()).update(events)
        totals.update(counts)
        snapshots.append(_snapshot(hass, observer, list(observer.events)))

    entity_ids = hass.states.async_entity_ids()
    return {
        "entities": sum(_is_benchmark_entity(entity_id) for entity_id in entity_ids),
        "data_check_entities": sum(_is_data_check_entity(entity_id) for entity_id in entity_ids),
        "counts": {
            phase: _phase_counts(
                phase_polls[phase], phase_peaks[phase], phase_counts[phase], phase_events[phase]
            )
            for phase in phase_counts
        },
        "snapshots": snapshots,
        "entries": {
            entry_id: _entry_output(coordinator.data)
            for entry_id, coordinator in hass.data[DOMAIN].items()
        },
        "timing": {
            "setup_ms": round(refresh_ms["initial"][0], 3),
            "setup_entry_ms": setup_entry_ms,
            "setup_event_loop_delay_ms": _distribution(loop_delays["initial"]),
            "unchanged_refresh_ms": _distribution(refresh_ms["unchanged"]),
            "unchanged_update_ms": _distribution(update_ms),
            "unchanged_publish_ms": _distribution(publish_ms),
            "changed_refresh_ms": _distribution(refresh_ms["changed"]),
            "unchanged_event_loop_delay_ms": _distribution(loop_delays["unchanged"]),
            "changed_event_loop_delay_ms": _distribution(loop_delays["changed"]),
        },
    }


async def _run_in_home_assistant(
    config_dir: str, observer: _Observer, size: int, repeats: int
) -> _CaseRun:
    """Boot Home Assistant with a SQLite Recorder, run one case and stop it."""
    hass = HomeAssistant(config_dir)
    try:
        loader.async_setup(hass)
        hass.config.skip_pip = True
        hass.config_entries = ConfigEntries(hass, {})
        recorder_helper.async_initialize_recorder(hass)
        await async_load_base_functionality(hass)
        # Home Assistant's default commit interval; block_till_done forces a commit.
        recorder_config = {"db_url": f"sqlite:///{config_dir}/benchmark.db"}
        if not await async_setup_component(hass, "recorder", {"recorder": recorder_config}):
            raise RuntimeError("Recorder setup failed")
        await hass.async_start()
        await get_instance(hass).async_recorder_ready.wait()
        return await _drive(hass, observer, size, repeats)
    finally:
        await hass.async_stop(force=True)


def _run_case(size: int, repeats: int, *, unique_ids: bool) -> _CaseRun:
    """Run one case with the transport faked and the costly calls counted."""
    observer = _Observer(unique_ids=unique_ids)

    async def fake_request(
        _client: ABCEmergencyClient, _endpoint: str, params: dict[str, str] | None = None
    ) -> dict[str, object]:
        state = (params or {})["state"]
        observer.counts["upstream_requests"] += 1
        observer.counts[f"requests:{state}"] += 1
        observer.in_flight += 1
        observer.peak_in_flight = max(observer.peak_in_flight, observer.in_flight)
        await asyncio.sleep(0)
        observer.in_flight -= 1
        body = observer.feeds.get(state, b'{"emergencies": [], "features": []}')
        response: dict[str, object] = json.loads(body)
        return response

    original_create = ABCEmergencyCoordinator._create_incident
    original_update = ABCEmergencyCoordinator._async_update_data
    original_save = Store.async_save
    original_publish = ABCEmergencyCoordinator.async_update_listeners

    def counted_prep(polygon: Polygon) -> PreparedGeometry[Polygon]:
        observer.counts["geometry_preparations"] += 1
        return prep(polygon)

    @functools.wraps(original_create)
    def counted_create(
        self: ABCEmergencyCoordinator, *args: object, **kwargs: object
    ) -> EmergencyIncident | None:
        observer.counts["incident_projections"] += 1
        return original_create(self, *args, **kwargs)  # type: ignore[arg-type]

    async def timed_update(self: ABCEmergencyCoordinator) -> CoordinatorData:
        if observer.update_started is None:
            observer.update_started = time.perf_counter()
        try:
            return await original_update(self)
        finally:
            observer.update_ended = time.perf_counter()

    def timed_publish(self: ABCEmergencyCoordinator) -> None:
        started = time.perf_counter()
        original_publish(self)
        observer.publish_ms += (time.perf_counter() - started) * 1000

    async def counted_save(self: Store[dict[str, object]], data: dict[str, object]) -> None:
        if self.key.startswith(STORAGE_KEY_PREFIX):
            observer.counts["store_saves"] += 1
        await original_save(self, data)

    clock = _fixed_clock(observer)
    with (
        tempfile.TemporaryDirectory(prefix="abcemergency-benchmark-") as config_dir,
        patch(
            "custom_components.abcemergency.async_get_clientsession",
            return_value=MagicMock(),
        ),
        patch.object(ABCEmergencyClient, "_async_request", fake_request),
        patch.object(helpers_geo, "prep", counted_prep),
        patch.object(ABCEmergencyCoordinator, "_create_incident", counted_create),
        patch.object(ABCEmergencyCoordinator, "_async_update_data", timed_update),
        patch.object(ABCEmergencyCoordinator, "async_update_listeners", timed_publish),
        patch.object(Store, "async_save", counted_save),
        patch.object(coordinator_module, "datetime", clock),
        patch.object(warning_levels, "datetime", clock),
    ):
        # Asyncio debug mode (PYTHONASYNCIODEBUG) would dominate the timings.
        return asyncio.run(_run_in_home_assistant(config_dir, observer, size, repeats), debug=False)


def _git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], check=True, capture_output=True, text=True, cwd=ROOT
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"


def _environment() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_count": str(os.cpu_count()),
        "homeassistant": ha_version,
        "shapely": importlib.metadata.version("shapely"),
        "sqlalchemy": importlib.metadata.version("sqlalchemy"),
    }


def run_benchmark(
    *, sizes: Sequence[int] = (10, 1000), repeats: int = 5, unique_ids: bool = False
) -> BenchmarkResult:
    """Run every size twice: once for timing, once for memory and repeat parity."""
    if not sizes or any(size <= 0 for size in sizes) or repeats <= 0:
        raise ValueError("sizes and repeats must be positive")
    cases: dict[str, CaseResult] = {}
    repeat_runs = True
    unchanged = dict.fromkeys(("warnings", "containment", "ordering", "events", "states"), True)
    escalation_seen = True
    for size in sizes:
        timed = _run_case(size, repeats, unique_ids=unique_ids)
        # Tracing slows Python down, so memory is measured apart from timing.
        tracemalloc.start()
        try:
            traced = _run_case(size, repeats, unique_ids=unique_ids)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        snapshots = timed["snapshots"]
        repeat_runs &= {**timed, "timing": None} == {**traced, "timing": None}
        initial, *polls, changed = snapshots
        for poll in polls:
            unchanged["warnings"] &= poll["warnings"] == initial["warnings"]
            unchanged["containment"] &= poll["containment"] == initial["containment"]
            unchanged["ordering"] &= poll["ordering"] == initial["ordering"]
            # The first refresh fires no containment events, so compare polls.
            unchanged["events"] &= poll["events"] == polls[0]["events"]
            unchanged["states"] &= poll["states"] == initial["states"]
        escalation_seen &= (
            changed["warnings"] != initial["warnings"]
            and changed["states"] != initial["states"]
            and changed["events"] != polls[0]["events"]
        )
        cases[str(size)] = {
            "incidents": size,
            "entities": timed["entities"],
            "data_check_entities": timed["data_check_entities"],
            "counts": timed["counts"],
            "outputs": {
                "warnings": [snapshot["warnings"] for snapshot in snapshots],
                "containment": [snapshot["containment"] for snapshot in snapshots],
                "ordering": [snapshot["ordering"] for snapshot in snapshots],
                "events": [snapshot["events"] for snapshot in snapshots],
                "states": [snapshot["states"] for snapshot in snapshots],
            },
            "entries": timed["entries"],
            "timing": timed["timing"],
            "peak_traced_memory_bytes": peak,
        }

    status = _git("status", "--porcelain")
    return {
        "baseline_revision": _git("rev-parse", "HEAD"),
        "working_tree_modified": status not in ("", "unavailable"),
        "environment": _environment(),
        "recorder_measurement": "local_sqlite_recorder",
        "repeats": repeats,
        "fixture": "unique_ids" if unique_ids else "border_conflict",
        "cases": cases,
        "parity": {
            "repeat_runs": repeat_runs,
            **{f"unchanged_{key}": value for key, value in unchanged.items()},
            "changed_warning_observed": escalation_seen,
        },
    }


def main(argv: Sequence[str] | None = None) -> str:
    """Print and return one JSON report."""
    parser = argparse.ArgumentParser(description="Offline ABC Emergency refresh benchmark")
    parser.add_argument("--sizes", type=int, nargs="+", default=[10, 1000])
    parser.add_argument("--repeats", type=int, default=5, help="unchanged polls per case")
    parser.add_argument(
        "--unique-ids",
        action="store_true",
        help="omit cross-state duplicate cards to measure full geometry reuse",
    )
    args = parser.parse_args(argv)
    # Keep stdout to the JSON report. Oversized attributes are counted, not logged.
    logging.basicConfig(level=logging.ERROR)
    report = json.dumps(
        run_benchmark(sizes=args.sizes, repeats=args.repeats, unique_ids=args.unique_ids),
        indent=2,
        sort_keys=True,
    )
    print(report)
    return report


if __name__ == "__main__":  # pragma: no cover
    main()
