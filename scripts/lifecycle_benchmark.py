"""Offline multi-entry outage, unload and restart evidence for #244."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from typing import NotRequired, TypedDict
from unittest.mock import MagicMock, patch

from homeassistant import loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.config_entries import SOURCE_USER, ConfigEntries, ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_STATE_CHANGED, EVENT_STATE_REPORTED, MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import recorder as recorder_helper
from homeassistant.helpers.recorder import get_instance
from homeassistant.setup import async_setup_component

from custom_components.abcemergency import coordinator as coordinator_module
from custom_components.abcemergency import warning_levels
from custom_components.abcemergency.api import ABCEmergencyClient
from custom_components.abcemergency.const import DOMAIN
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from scripts import refresh_benchmark as bench

PERSON = "person.bench"
PERSON_ENTRY = "bench_person"
HOME = {"latitude": -35.20, "longitude": 149.00}


class Phase(TypedDict):
    active_entries: int
    configured_entries: int
    listeners: dict[str, int]
    unload_callbacks: dict[str, int]
    successful: dict[str, bool]
    feed_incomplete: dict[str, bool]
    retired_callbacks: NotRequired[int]
    gps_changes: NotRequired[int]
    containment: dict[str, list[str]]
    events: list[str]
    outputs: bench._Snapshot
    entity_ids: list[str]
    map_links: dict[str, str]
    counts: dict[str, int]
    recorder: dict[str, int]
    retired_listeners: NotRequired[int]
    retired_unload_callbacks: NotRequired[int]


def _person_entry() -> ConfigEntry:
    title = "ABC Emergency (Person)"
    data = dict(bench._entry("Home").data) | {
        "instance_type": "person",
        "entity_source": title,
        "person_entity_id": PERSON,
        "person_name": "Bench",
    }
    kwargs: dict[str, object] = {
        "data": data,
        "discovery_keys": MappingProxyType({}),
        "domain": DOMAIN,
        "entry_id": PERSON_ENTRY,
        "minor_version": 1,
        "options": {},
        "source": SOURCE_USER,
        "title": title,
        "unique_id": PERSON_ENTRY,
        "version": 3,
    }
    if "subentries_data" in inspect.signature(ConfigEntry).parameters:
        kwargs["subentries_data"] = ()
    return ConfigEntry(**kwargs)  # type: ignore[arg-type]


async def _boot(hass: HomeAssistant, observer: bench._Observer, *, restart: bool) -> None:
    loader.async_setup(hass)
    hass.config.skip_pip = True
    hass.config_entries = ConfigEntries(hass, {})
    recorder_helper.async_initialize_recorder(hass)
    await async_load_base_functionality(hass)
    config = {"recorder": {"db_url": f"sqlite:///{Path(hass.config.config_dir) / 'benchmark.db'}"}}
    if not await async_setup_component(hass, "recorder", config):
        raise RuntimeError("Recorder setup failed")
    hass.states.async_set(PERSON, "home", HOME)
    hass.bus.async_listen(MATCH_ALL, observer.integration_event)
    hass.bus.async_listen(EVENT_STATE_CHANGED, observer.state_changed)
    hass.bus.async_listen(
        EVENT_STATE_REPORTED, observer.state_reported, event_filter=bench._reported_filter
    )
    if restart and not await async_setup_component(hass, DOMAIN, {}):
        raise RuntimeError("Integration restart failed")
    await hass.async_start()
    await get_instance(hass).async_recorder_ready.wait()


async def _run(config_dir: str, observer: bench._Observer) -> dict[str, Phase]:
    phases: dict[str, Phase] = {}
    hass = HomeAssistant(config_dir)
    outage: set[str] = set()

    async def fake_request(
        _client: ABCEmergencyClient, _endpoint: str, params: dict[str, str] | None = None
    ) -> dict[str, object]:
        state = (params or {})["state"]
        observer.counts[f"requests:{state}"] += 1
        await asyncio.sleep(0)
        if state in outage:
            raise ABCEmergencyConnectionError("Synthetic feed outage")
        response: dict[str, object] = json.loads(
            observer.feeds.get(state, b'{"emergencies": [], "features": []}')
        )
        return response

    async def capture(name: str) -> None:
        await hass.async_block_till_done()
        recorder = get_instance(hass)
        await recorder.async_block_till_done()
        recorded = await recorder.async_add_executor_job(bench._recorded, hass)
        entries = hass.config_entries.async_entries(DOMAIN)
        active: dict[str, ABCEmergencyCoordinator] = hass.data[DOMAIN]
        states = [
            state
            for state in hass.states.async_all()
            if bench._is_benchmark_entity(state.entity_id)
        ]
        normalized_events = [
            (
                event,
                {key: value for key, value in data.items() if key not in bench._CLOCK_ATTRIBUTES},
            )
            for event, data in observer.events
        ]
        phases[name] = {
            "active_entries": len(active),
            "configured_entries": len(entries),
            # These per-owner snapshots distinguish duplicates from legitimate sensor growth.
            "listeners": {key: len(coordinator._listeners) for key, coordinator in active.items()},
            "unload_callbacks": {entry.entry_id: len(entry._on_unload or ()) for entry in entries},
            "successful": {key: c.last_update_success for key, c in active.items()},
            "feed_incomplete": {
                key: c.data.feed_incomplete for key, c in active.items() if c.data is not None
            },
            "containment": {
                key: sorted(str(i.alert_level) for i in (c.data.containing_incidents or ()))
                for key, c in active.items()
                if c.data is not None
            },
            "events": sorted(event for event, _ in normalized_events),
            "outputs": bench._snapshot(hass, observer, normalized_events),
            "entity_ids": sorted(state.entity_id for state in states),
            "map_links": {
                state.entity_id: state.attributes["warning_url"]
                for state in states
                if state.domain == "geo_location" and "warning_url" in state.attributes
            },
            "counts": dict(observer.counts),
            "recorder": dict(recorded),
        }

    def begin(*, escalate: bool = True) -> None:
        observer.counts.clear()
        observer.events.clear()
        observer.polls_started += 1
        observer.feeds = bench._feeds(10, escalated=escalate, unique_ids=True)

    async def poll(name: str, *, gps: bool = True, failed_states: tuple[str, ...] = ()) -> None:
        begin()
        outage.clear()
        outage.update(failed_states)
        hass.states.async_set(PERSON, "home", HOME if gps else {})
        await hass.async_block_till_done()
        await asyncio.gather(*(c.async_refresh() for c in hass.data[DOMAIN].values()))
        await capture(name)

    with patch.object(ABCEmergencyClient, "_async_request", fake_request):
        try:
            begin(escalate=False)
            await _boot(hass, observer, restart=False)
            person = _person_entry()
            for entry in (*(bench._entry(name) for name in bench._ENTRY_NAMES), person):
                await hass.config_entries.async_add(entry)
                if entry.state is not ConfigEntryState.LOADED:
                    raise RuntimeError(f"{entry.entry_id} failed to load: {entry.reason}")
            await capture("setup")
            await poll("escalated")
            await poll("partial_outage", failed_states=("act",))
            await poll("gps_lost", gps=False)
            await poll("gps_still_lost", gps=False)
            await poll("recovered")

            begin()
            retired = hass.data[DOMAIN][PERSON_ENTRY]
            if not await hass.config_entries.async_unload(PERSON_ENTRY):
                raise RuntimeError("Person unload failed")
            await capture("unloaded")
            phases["unloaded"]["retired_listeners"] = len(retired._listeners)
            phases["unloaded"]["retired_unload_callbacks"] = len(person._on_unload or ())

            # Dispatch a real source change without refreshing any coordinator. Observe
            # integration jobs rather than counting Core's own state/Recorder listeners.
            begin()
            previous_fix = hass.states.get(PERSON)
            with patch.object(
                HomeAssistant,
                "async_run_hass_job",
                autospec=True,
                side_effect=HomeAssistant.async_run_hass_job,
            ) as dispatched:
                hass.states.async_set(PERSON, "away", HOME | {"longitude": 149.05})
                await capture("gps_while_unloaded")
            moved = phases["gps_while_unloaded"]
            moved["retired_callbacks"] = sum(
                getattr(inspect.unwrap(call.args[1].target), "__module__", "").startswith(
                    "custom_components.abcemergency"
                )
                for call in dispatched.call_args_list
                if len(call.args) > 1
            )
            moved["gps_changes"] = int(hass.states.get(PERSON) != previous_fix)
            hass.states.async_set(PERSON, "home", HOME)
            await hass.async_block_till_done()

            begin()
            if not await hass.config_entries.async_setup(PERSON_ENTRY):
                raise RuntimeError("Person reload failed")
            await capture("reloaded")
        finally:
            await hass.async_stop(force=True)

        hass = HomeAssistant(config_dir)
        try:
            begin()
            await _boot(hass, observer, restart=True)
            await capture("restarted")
            await poll("first_poll_after_restart")
        finally:
            await hass.async_stop(force=True)
    return phases


def main() -> None:
    """Print one JSON report; use a fresh directory for each scenario."""
    observer = bench._Observer()
    clock = bench._fixed_clock(observer)
    logging.basicConfig(level=logging.CRITICAL)
    with (
        TemporaryDirectory(prefix="abc-emergency-lifecycle-") as config_dir,
        patch("custom_components.abcemergency.async_get_clientsession", return_value=MagicMock()),
        patch.object(coordinator_module, "datetime", clock),
        patch.object(warning_levels, "datetime", clock),
    ):
        print(json.dumps(asyncio.run(_run(config_dir, observer), debug=False), sort_keys=True))


if __name__ == "__main__":
    main()
