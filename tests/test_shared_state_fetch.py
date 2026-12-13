"""Concurrent state reads are shared in flight, alert state is not (issue #246).

Every test uses the real API client over a synthetic session; no ABC traffic.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Generator
from datetime import timedelta
from types import TracebackType
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.abcemergency.api import ABCEmergencyClient
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.coordinator import (
    ABCEmergencyCoordinator,
    _async_fetch_state,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

SYDNEY = (-33.8688, 151.2093)
ALBURY = (-36.08, 146.91)


def _payload(*ids: str) -> str:
    """Return a synthetic NSW feed with one incident per ID."""
    return json.dumps(
        {
            "emergencies": [
                {
                    "id": incident_id,
                    "headline": f"Synthetic {incident_id}",
                    "geometry": {"type": "Point", "coordinates": [151.2093, -33.8688]},
                    "alertLevelInfoPrepared": {"level": "moderate", "text": "Advice"},
                    "eventLabelPrepared": {"labelText": "Bushfire", "icon": "fire"},
                    "emergencyTimestampPrepared": {"updatedTime": "2025-12-06T00:00:00+11:00"},
                }
                for incident_id in ids
            ],
            "features": [{"id": i, "properties": {"state": "nsw"}} for i in ids],
        }
    )


class _Response:
    """One synthetic HTTP exchange, held until the session gate opens."""

    def __init__(self, session: _Session, url: str) -> None:
        self._session = session
        self._url = url
        self._body = ""

    async def __aenter__(self) -> _Response:
        try:
            await self._session.gate.wait()
        except asyncio.CancelledError:
            self._session.cancelled += 1
            raise
        if self._session.error is not None:
            raise self._session.error
        if self._url.endswith(f"state={self._session.failing_state}"):
            raise TimeoutError("synthetic")
        self._body = self._session.body
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None

    def raise_for_status(self) -> None:
        return None

    async def json(self) -> object:
        return json.loads(self._body)


class _Session:
    """Synthetic aiohttp session that records every upstream call."""

    def __init__(self) -> None:
        self.urls: list[str] = []
        self.gate = asyncio.Event()
        self.gate.set()
        self.body = _payload("one")
        self.error: Exception | None = None
        self.failing_state = ""
        self.cancelled = 0

    def get(self, url: str, **_kwargs: object) -> _Response:
        self.urls.append(url)
        return _Response(self, url)

    def states(self) -> list[str]:
        return sorted(url.rsplit("=", 1)[1] for url in self.urls)


def _client(session: _Session, base_url: str = "https://synthetic.invalid") -> ABCEmergencyClient:
    return ABCEmergencyClient(session, base_url=base_url)  # type: ignore[arg-type]


def _requests(hass: HomeAssistant) -> int:
    """Return the number of state requests still registered."""
    return len(hass.data.get(f"_{DOMAIN}_state_requests", {}))


async def _settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


def _start(
    hass: HomeAssistant, client: ABCEmergencyClient, state: str = "nsw"
) -> asyncio.Task[object]:
    return hass.async_create_task(_async_fetch_state(hass, client, state))


def _coordinator(
    hass: HomeAssistant,
    session: _Session,
    entry_id: str,
    **kwargs: object,
) -> ABCEmergencyCoordinator:
    entry = MockConfigEntry(domain=DOMAIN, entry_id=entry_id, data={})
    return ABCEmergencyCoordinator(hass, _client(session), entry, **kwargs)  # type: ignore[arg-type]


def _state_zone_person(hass: HomeAssistant, session: _Session) -> list[ABCEmergencyCoordinator]:
    hass.states.async_set(
        "person.synthetic", "home", {"latitude": SYDNEY[0], "longitude": SYDNEY[1]}
    )
    return [
        _coordinator(hass, session, "state", instance_type=INSTANCE_TYPE_STATE, state="nsw"),
        _coordinator(
            hass,
            session,
            "zone",
            instance_type=INSTANCE_TYPE_ZONE,
            latitude=SYDNEY[0],
            longitude=SYDNEY[1],
        ),
        _coordinator(
            hass,
            session,
            "person",
            instance_type=INSTANCE_TYPE_PERSON,
            person_entity_id="person.synthetic",
        ),
    ]


async def _refresh_together(
    hass: HomeAssistant, session: _Session, coordinators: list[ABCEmergencyCoordinator]
) -> None:
    session.gate.clear()
    tasks = [hass.async_create_task(c.async_refresh()) for c in coordinators]
    await _settle()
    session.gate.set()
    await asyncio.gather(*tasks)


async def test_three_nsw_consumers_make_one_call_and_next_poll_is_fresh(
    hass: HomeAssistant,
) -> None:
    """State, zone and person share one NSW read; VIC stays separate."""
    session = _Session()
    coordinators = _state_zone_person(hass, session)
    border = _coordinator(
        hass,
        session,
        "border",
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=ALBURY[0],
        longitude=ALBURY[1],
    )

    await _refresh_together(hass, session, [*coordinators, border])
    # The border zone reads NSW (shared) and then VIC (its own request).
    assert session.states() == ["nsw", "vic"]
    assert all(c.last_update_success for c in [*coordinators, border])
    for coordinator in coordinators:
        assert [i.id for i in coordinator.data.incidents] == ["one"]

    session.urls.clear()
    session.body = _payload("one", "two")
    await _refresh_together(hass, session, coordinators)

    assert session.states() == ["nsw"]
    for coordinator in coordinators:
        assert sorted(i.id for i in coordinator.data.incidents) == ["one", "two"]
    assert _requests(hass) == 0


async def test_shared_read_keeps_entry_state_and_events_independent(
    hass: HomeAssistant,
) -> None:
    """Each entry computes its own distance, history and events."""
    session = _Session()
    near = _coordinator(
        hass,
        session,
        "near",
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=SYDNEY[0],
        longitude=SYDNEY[1],
    )
    far = _coordinator(
        hass,
        session,
        "far",
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=-31.95,
        longitude=149.0,
    )
    seen = _coordinator(
        hass,
        session,
        "seen",
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=SYDNEY[0],
        longitude=SYDNEY[1],
    )
    events: list[str] = []
    hass.bus.async_listen(
        "abc_emergency_new_incident", lambda e: events.append(e.data["config_entry_id"])
    )
    session.body = _payload()
    await _refresh_together(hass, session, [near, far, seen])
    seen._seen_incidents["two"] = dt_util.utcnow().isoformat()

    session.body = _payload("two")
    session.urls.clear()
    await _refresh_together(hass, session, [near, far, seen])
    await hass.async_block_till_done()

    assert session.states() == ["nsw"]
    assert events == ["near"]
    assert near.data.nearby_count == 1
    assert far.data.nearby_count == 0
    assert near.data.nearest_distance_km != far.data.nearest_distance_km


async def test_partial_failure_marks_only_the_entry_that_needed_the_state(
    hass: HomeAssistant,
) -> None:
    """A failed VIC read leaves an NSW-only entry complete."""
    session = _Session()
    local = _coordinator(hass, session, "local", instance_type=INSTANCE_TYPE_STATE, state="nsw")
    border = _coordinator(
        hass,
        session,
        "border",
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=ALBURY[0],
        longitude=ALBURY[1],
    )
    session.failing_state = "vic"

    await _refresh_together(hass, session, [local, border])

    assert session.states() == ["nsw", "vic"]
    assert local.last_update_success and border.last_update_success
    assert not local.data.feed_incomplete
    assert border.data.feed_incomplete


async def test_waiters_cannot_mutate_each_others_response(hass: HomeAssistant) -> None:
    """Nested response data is private to each waiter."""
    session = _Session()
    session.gate.clear()
    first = _start(hass, _client(session))
    second = _start(hass, _client(session))
    session.gate.set()
    one, two = await asyncio.gather(first, second)

    one["emergencies"][0]["geometry"]["coordinates"][0] = 0.0  # type: ignore[index]
    one["features"].clear()  # type: ignore[index]

    assert len(session.urls) == 1
    assert two == json.loads(session.body)


async def test_sessions_endpoints_and_hass_instances_are_isolated(
    hass: HomeAssistant,
) -> None:
    """Only the same session, endpoint and HA instance share a read."""
    shared, other = _Session(), _Session()
    shared.gate.clear()
    other.gate.clear()
    other_hass = MagicMock(spec=HomeAssistant)
    other_hass.data = {}
    other_hass.async_create_task = hass.async_create_task

    tasks = [
        _start(hass, _client(shared)),
        _start(hass, _client(shared), "NSW"),
        _start(hass, _client(shared, "https://mirror.invalid")),
        _start(hass, _client(other)),
        hass.async_create_task(_async_fetch_state(other_hass, _client(shared), "nsw")),
    ]
    await _settle()
    assert len(shared.urls) == 3
    assert len(other.urls) == 1
    shared.gate.set()
    other.gate.set()
    await asyncio.gather(*tasks)


async def test_cancelled_waiter_does_not_cancel_or_disturb_the_other(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """One cancelled reader leaves the request running for the rest, even if it fails."""
    session = _Session()
    session.gate.clear()
    cancelled = _start(hass, _client(session))
    survivor = _start(hass, _client(session))
    await _settle()
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    assert session.cancelled == 0

    session.error = TimeoutError("synthetic")
    session.gate.set()
    with pytest.raises(ABCEmergencyConnectionError):
        await survivor
    await _settle()

    assert len(session.urls) == 1
    assert "shielded future" not in caplog.text
    assert "never retrieved" not in caplog.text


async def test_orphaned_request_is_cancelled_and_released(hass: HomeAssistant) -> None:
    """When the last waiter leaves, the upstream read stops."""
    session = _Session()
    session.gate.clear()
    waiters = [_start(hass, _client(session)), _start(hass, _client(session))]
    await _settle()

    for waiter in waiters:
        waiter.cancel()
    await asyncio.gather(*waiters, return_exceptions=True)
    await _settle()

    assert session.cancelled == 1
    assert _requests(hass) == 0

    session.gate.set()
    await _async_fetch_state(hass, _client(session), "nsw")
    assert len(session.urls) == 2


async def test_shared_timeout_fails_each_entry_then_recovers(hass: HomeAssistant) -> None:
    """One upstream timeout marks every consumer failed; the next poll recovers."""
    session = _Session()
    coordinators = _state_zone_person(hass, session)
    session.error = TimeoutError("synthetic")

    await _refresh_together(hass, session, coordinators)

    assert len(session.urls) == 1
    assert [c.last_update_success for c in coordinators] == [False, False, False]
    assert _requests(hass) == 0

    session.error = None
    session.urls.clear()
    await _refresh_together(hass, session, coordinators)

    assert len(session.urls) == 1
    assert [c.last_update_success for c in coordinators] == [True, True, True]


@pytest.fixture
def shared_session() -> Generator[_Session]:
    """Route entry setup to one synthetic session."""
    session = _Session()
    with patch("custom_components.abcemergency.async_get_clientsession", return_value=session):
        yield session


async def _setup_state_entry(hass: HomeAssistant, name: str) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title=name,
        unique_id=f"synthetic_{name}",
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _poll_in_flight(hass: HomeAssistant, session: _Session, minutes: int) -> None:
    """Fire the scheduled polls and hold the upstream response."""
    session.urls.clear()
    session.gate.clear()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=minutes))
    await _settle()


async def test_reload_and_final_unload_during_a_shared_poll(
    hass: HomeAssistant, shared_session: _Session
) -> None:
    """Unloading a waiter spares the other; the last unload releases the request."""
    first = await _setup_state_entry(hass, "first")
    second = await _setup_state_entry(hass, "second")
    await _poll_in_flight(hass, shared_session, 6)
    assert len(shared_session.urls) == 1
    survivor = hass.data[DOMAIN][second.entry_id]

    reload = hass.async_create_task(hass.config_entries.async_reload(first.entry_id))
    await _settle()
    assert shared_session.cancelled == 0
    shared_session.body = _payload("one", "two")
    shared_session.gate.set()
    await reload
    await hass.async_block_till_done(wait_background_tasks=True)

    assert first.state is ConfigEntryState.LOADED
    assert survivor.last_update_success
    assert sorted(i.id for i in survivor.data.incidents) == ["one", "two"]
    assert _requests(hass) == 0

    await _poll_in_flight(hass, shared_session, 12)
    assert len(shared_session.urls) == 1
    assert await hass.config_entries.async_unload(first.entry_id)
    assert shared_session.cancelled == 0
    assert await hass.config_entries.async_unload(second.entry_id)
    await _settle()

    assert shared_session.cancelled == 1
    assert _requests(hass) == 0


async def test_shared_read_tolerates_text_the_fast_copy_rejects(hass: HomeAssistant) -> None:
    """A lone surrogate is valid for response.json() and must not fail a waiter."""
    session = _Session()
    session.body = _payload("cut\ud800")
    session.gate.clear()
    first = _start(hass, _client(session))
    second = _start(hass, _client(session))
    session.gate.set()

    one, two = await asyncio.gather(first, second)

    assert one == two == json.loads(session.body)
    assert one is not two
