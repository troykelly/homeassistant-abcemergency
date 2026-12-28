"""Synthetic fixed-entry consent with real Home Assistant users and journal (#304)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic
from typing import cast
from unittest.mock import patch

import pytest
from homeassistant.auth.models import RefreshToken, User
from homeassistant.const import MAJOR_VERSION, MINOR_VERSION, PATCH_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import _attempts as attempts
from custom_components.abcemergency._attempt_binding import FixedBinding
from custom_components.abcemergency._attempts_http import async_register_attempt_views
from custom_components.abcemergency.const import DOMAIN

from .test_attempts import NORTH as BASE
from .test_attempts import DeadlineSubclass, GenerationSubclass, SnapshotSubclass
from .test_attempts_http import SEEN, HAClient, _private, _rows
from .test_notification_incident import _RADII, HOME_LAT, HOME_LON, _emergency, _response

CHANNEL = "ab" * 16
LINK = "https://www.abc.net.au/emergency/warning/"
NORTH = replace(BASE, action_link=LINK + BASE.source_id)
LEGACY = not PATCH_VERSION.isdecimal() or (MAJOR_VERSION, MINOR_VERSION, int(PATCH_VERSION)) < (
    2026,
    2,
    3,
)


@pytest.fixture
async def zone(
    hass: HomeAssistant, enable_custom_integrations: None, tmp_path: Path
) -> AsyncIterator[MockConfigEntry]:
    hass.config.config_dir = str(tmp_path)
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={
            "instance_type": "zone",
            "latitude": HOME_LAT,
            "longitude": HOME_LON,
            "zone_name": "Synthetic",
            **_RADII,
        },
    )
    entry.add_to_hass(hass)
    with patch("custom_components.abcemergency.ABCEmergencyClient", autospec=True) as client:
        feed = _response(
            _emergency(
                NORTH.source_id,
                "Inside",
                "Bushfire",
                "moderate",
                "Advice",
                HOME_LAT,
                polygon_half_size=0.01,
            ),
            _emergency("near", "Nearby", "Bushfire", "severe", "Watch and Act", HOME_LAT + 0.01),
            _emergency("raw", "Untiered", "Bushfire", "extreme", "", HOME_LAT),
            _emergency(
                "far",
                "Distant centre",
                "Bushfire",
                "extreme",
                "Emergency",
                HOME_LAT + 2,
                polygon_half_size=0.01,
            ),
        )
        for card in feed["emergencies"]:
            card["cardBody"]["instructions"] = NORTH.instructions
            feed["features"].append(
                {
                    "type": "Feature",
                    "id": card["id"],
                    "geometry": card["geometry"],
                    "properties": {
                        "id": card["id"],
                        "state": "nsw",
                        "systemArchivedTime": None,
                        "areaDesc": NORTH.affected_area,
                    },
                }
            )
        client.return_value.async_get_emergencies_by_state.return_value = feed
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        yield entry


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
async def test_seen_is_local_to_the_entry_for_the_same_warning(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken
) -> None:
    """Two monitored zones share the warning, recipient and channel, not Seen (#308)."""
    other = MockConfigEntry(domain=DOMAIN, version=3, data={**zone.data, "zone_name": "Second"})
    other.add_to_hass(hass)
    assert await hass.config_entries.async_setup(other.entry_id)
    await hass.async_block_till_done()
    user = session.user.id

    async def reserve(entry: MockConfigEntry) -> attempts.Attempts:
        binding = FixedBinding.create(hass, entry, session.user, session.id, CHANNEL, consent=True)
        assert binding is not None
        current = qualified(hass, entry)
        journal = await binding.async_open(lambda: current, initialize=True)
        assert journal is not None and await journal.async_refresh()
        assert (
            await journal.async_attempt(NORTH, user, CHANNEL, lambda: attempts.Outcome.UNKNOWN)
            is attempts.Outcome.UNKNOWN
        )
        return journal

    first = await reserve(zone)
    try:
        second = await reserve(other)
        try:
            (left,) = await first.async_list(user)
            (right,) = await second.async_list(user)
            assert not await second.async_seen(user, left.handle)
            assert await first.async_seen(user, left.handle)
            assert not await first.async_list(user)
            assert await second.async_seen(user, right.handle)
            assert not await second.async_list(user)
        finally:
            await second.async_close()
    finally:
        await first.async_close()


@pytest.fixture
async def session(hass: HomeAssistant, hass_read_only_user: User) -> RefreshToken:
    return await hass.auth.async_create_refresh_token(
        hass_read_only_user, client_id="https://example.invalid/"
    )


def snapshot(publication: object | None = None) -> attempts.Snapshot:
    return attempts.Snapshot("synthetic-generation", monotonic() + 300, (NORTH,), publication)


def qualified(hass: HomeAssistant, zone: MockConfigEntry) -> attempts.Snapshot:
    token = hass.data[DOMAIN][zone.entry_id].fixed_publication
    assert token is not None
    return snapshot(token)


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize(
    "bad",
    [
        replace(NORTH, source_id="absent"),
        replace(NORTH, source_id=cast(str, [])),
        replace(NORTH, tier="emergency_warning"),
        replace(NORTH, relation="nearby"),
        replace(NORTH, source_id="near", tier="watch_and_act", action_link=LINK + "near"),
        replace(
            NORTH,
            source_id="raw",
            tier="emergency_warning",
            relation="nearby",
            action_link=LINK + "raw",
        ),
        replace(
            NORTH,
            source_id="far",
            tier="emergency_warning",
            relation="nearby",
            action_link=LINK + "far",
        ),
        replace(NORTH, instructions="Invented"),
        replace(NORTH, affected_area="Different area"),
        replace(NORTH, action_link=BASE.action_link),
        replace(NORTH, action_link=LINK + "near"),
    ],
)
async def test_current_token_cannot_qualify_wrong_warning(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, bad: attempts.Warning
) -> None:
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    assert grant is not None
    data = hass.data[DOMAIN][zone.entry_id].data
    assert {i.id for i in data.containing_incidents} == {NORTH.source_id, "far"}
    assert {i.id for i in data.incidents} == {NORTH.source_id, "near", "raw"}
    near = replace(
        NORTH, source_id="near", tier="watch_and_act", relation="nearby", action_link=LINK + "near"
    )
    far = replace(NORTH, source_id="far", tier="emergency_warning", action_link=LINK + "far")
    companion = near if bad.source_id == "far" else far
    current = replace(qualified(hass, zone), warnings=(companion, bad))
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None
    before = journal._disk.path.read_bytes()
    assert not await journal.async_refresh()
    assert journal._disk.path.read_bytes() == before
    assert (
        await journal.async_attempt(
            companion, session.user.id, CHANNEL, lambda: pytest.fail("partial handoff")
        )
        is None
    )
    current = replace(current, warnings=(NORTH, near, far))
    assert await journal.async_refresh()
    await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize(
    ("card_text", "feature_text", "nested_text"),
    [
        ("Advice", "Emergency", ""),
        ("Advice", "", "Watch and Act"),
        ("Advice", "Advice", "Emergency Warning"),
        ("", "Advice", "Emergency"),
        ("Advice", "Unrecognised", "Advice"),
    ],
)
async def test_preferred_tier_cannot_hide_conflicting_evidence(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    card_text: str,
    feature_text: str,
    nested_text: str,
) -> None:
    """An ordinary Advice projection is not enough to authorise a private attempt."""
    coordinator = hass.data[DOMAIN][zone.entry_id]
    feed = coordinator._client.async_get_emergencies_by_state.return_value
    feed["emergencies"][0]["alertLevelInfoPrepared"]["text"] = card_text
    properties = feed["features"][0]["properties"]
    properties["alertLevel"] = feature_text
    properties["alertLevelInfoPrepared"] = {"text": nested_text, "level": "extreme", "style": "red"}
    await coordinator.async_refresh()
    current = qualified(hass, zone)
    incident = next(i for i in coordinator.data.containing_incidents if i.id == NORTH.source_id)
    assert incident.official_warning_tier == "Advice"
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    assert grant is not None
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None
    try:
        before = journal._disk.path.read_bytes()
        calls: list[str] = []

        def handoff() -> attempts.Outcome:
            calls.append("sent")
            return attempts.Outcome.HANDED_OFF

        accepted = await journal.async_refresh()
        await journal.async_attempt(NORTH, session.user.id, CHANNEL, handoff)
        assert not calls
        assert not accepted
        assert journal._disk.path.read_bytes() == before
        properties["alertLevel"] = " Advice "
        properties["alertLevelInfoPrepared"]["text"] = "ADVICE"
        await coordinator.async_refresh()
        current = qualified(hass, zone)
        assert await journal.async_refresh()
        assert await journal.async_attempt(NORTH, session.user.id, CHANNEL, handoff)
        assert calls == ["sent"]
    finally:
        await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize(
    "raw_area",
    [
        "synthetic <5 km east or >10 km west",
        "synthetic &lt;5 km east or &gt;10 km west",
        "synthetic <excluding valley> 10 km west",
        "synthetic\n10 km west",
    ],
)
async def test_display_area_cannot_authorise_lossy_material(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, raw_area: str
) -> None:
    """Display cleanup can swallow a boundary or exception, not just formatting."""
    coordinator = hass.data[DOMAIN][zone.entry_id]
    feed = coordinator._client.async_get_emergencies_by_state.return_value
    properties = feed["features"][0]["properties"]
    properties["areaDesc"] = raw_area
    await coordinator.async_refresh()
    target = replace(NORTH, affected_area="synthetic 10 km west")
    current = replace(qualified(hass, zone), warnings=(target,))
    incident = next(i for i in coordinator.data.containing_incidents if i.id == target.source_id)
    assert coordinator.data.feed_complete and incident.area_description == target.affected_area
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    assert grant is not None
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None
    calls: list[str] = []

    def handoff() -> attempts.Outcome:
        calls.append("sent")
        return attempts.Outcome.HANDED_OFF

    try:
        before = journal._disk.path.read_bytes()
        accepted = await journal.async_refresh()
        await journal.async_attempt(target, session.user.id, CHANNEL, handoff)
        assert not calls and not accepted
        assert journal._disk.path.read_bytes() == before
        properties["areaDesc"] = " synthetic  10 km west "
        await coordinator.async_refresh()
        current = replace(qualified(hass, zone), warnings=(target,))
        assert await journal.async_refresh()
        assert await journal.async_attempt(target, session.user.id, CHANNEL, handoff)
        assert calls == ["sent"]
    finally:
        await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("shape", ["absent", "remote", "point_only", "split", "split_reverse"])
async def test_private_relation_needs_matching_spatial_evidence(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, shape: str
) -> None:
    """Map metadata alone cannot corroborate a private containment claim."""
    coordinator = hass.data[DOMAIN][zone.entry_id]
    feed = coordinator._client.async_get_emergencies_by_state.return_value
    feature = feed["features"][0]
    geometry = feature.pop("geometry")
    point = geometry["geometries"][0]
    remote = {"type": "Point", "coordinates": [140.0, -30.0]}
    if shape == "remote":
        feature["geometry"] = {**geometry, "geometries": [remote, geometry["geometries"][1]]}
    elif shape == "point_only":
        feature["geometry"] = point
    elif shape.startswith("split"):
        # The public projection legitimately collapses complementary map layers.
        # A point card cannot verify a discarded, conflicting area layer.
        feature["geometry"] = point
        feed["emergencies"][0]["geometry"] = point
        area = {**feature, "geometry": geometry["geometries"][1]}
        feed["features"].insert(0 if shape == "split_reverse" else 1, area)
    target = replace(NORTH, relation="nearby") if shape.startswith("split") else NORTH
    await coordinator.async_refresh()
    current = replace(qualified(hass, zone), warnings=(target,))
    assert coordinator.data.feed_complete
    assert any(i.id == target.source_id for i in coordinator.data.containing_incidents) == (
        target.relation == "inside"
    )
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    assert grant is not None
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None
    calls: list[str] = []

    def handoff() -> attempts.Outcome:
        calls.append("sent")
        return attempts.Outcome.HANDED_OFF

    try:
        before = journal._disk.path.read_bytes()
        accepted = await journal.async_refresh()
        await journal.async_attempt(target, session.user.id, CHANNEL, handoff)
        assert not calls and not accepted
        assert journal._disk.path.read_bytes() == before
        if shape.startswith("split"):
            feed["features"].remove(area)
        feature["geometry"] = feed["emergencies"][0]["geometry"]
        await coordinator.async_refresh()
        current = replace(qualified(hass, zone), warnings=(target,))
        assert await journal.async_refresh()
        assert await journal.async_attempt(target, session.user.id, CHANNEL, handoff)
        assert calls == ["sent"]
    finally:
        await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("marker", ["missing", "2025-01-01T00:00:00Z", "invalid", False])
async def test_archive_change_invalidates_private_evidence(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, marker: object
) -> None:
    coordinator = hass.data[DOMAIN][zone.entry_id]
    feed = coordinator._client.async_get_emergencies_by_state.return_value
    props = feed["features"][0]["properties"]
    current = qualified(hass, zone)
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    assert grant is not None
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None
    try:
        assert await journal.async_refresh()
        if marker == "missing":
            del props["systemArchivedTime"]
        else:
            props["systemArchivedTime"] = marker
        await coordinator.async_refresh()
        current = qualified(hass, zone)
        assert not await journal.async_refresh()
    finally:
        await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("missing", ["instructions", "area", "link", "wrong_pair"])
async def test_no_provider_fallback_for_missing_or_misdirected_material(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, missing: str
) -> None:
    coordinator = hass.data[DOMAIN][zone.entry_id]
    feed = coordinator._client.async_get_emergencies_by_state.return_value
    card = feed["emergencies"][0]
    warning = NORTH
    if missing == "instructions":
        del card["cardBody"]["instructions"]
    elif missing == "area":
        del feed["features"][0]["properties"]["areaDesc"]
    elif missing == "link":
        card["to"] = "/emergency/warning/undefined"
    else:
        card["to"] = "/emergency/warning/near"
        warning = replace(NORTH, action_link=LINK + "near")
    await coordinator.async_refresh()
    current = replace(qualified(hass, zone), warnings=(warning,))
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    assert grant is not None
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None
    assert not await journal.async_refresh()
    await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("age", [None, -600, 10860])
async def test_provider_deadline_cannot_qualify_bad_source_time(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, age: int | None
) -> None:
    coordinator = hass.data[DOMAIN][zone.entry_id]
    feed = coordinator._client.async_get_emergencies_by_state.return_value
    stamp = feed["emergencies"][0]["emergencyTimestampPrepared"]
    stamp["updatedTime"] = (
        None if age is None else (datetime.now(UTC) - timedelta(seconds=age)).isoformat()
    )
    await coordinator.async_refresh()
    current = qualified(hass, zone)
    incident = next(i for i in coordinator.data.incidents if i.id == NORTH.source_id)
    assert incident.warning_freshness in {"unknown", "stale"}
    assert incident.official_warning_tier == "Advice"
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    assert grant is not None
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None
    before = journal._disk.path.read_bytes()
    assert not await journal.async_refresh()
    assert journal._disk.path.read_bytes() == before
    await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("delay", ["history", "listeners", "reinstall", "source"])
async def test_only_a_new_check_can_restart_the_poll_clock(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, delay: str
) -> None:
    """Stalled wall time cannot make an old poll eligible at listener time."""
    coordinator = hass.data[DOMAIN][zone.entry_id]
    saved = coordinator._save_seen_incidents
    if delay == "source":
        feed = coordinator._client.async_get_emergencies_by_state.return_value
        stamp = feed["emergencies"][0]["emergencyTimestampPrepared"]
        stamp["updatedTime"] = (datetime.now(UTC) - timedelta(hours=2, minutes=59)).isoformat()
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    assert grant is not None
    with patch("custom_components.abcemergency.coordinator.monotonic", return_value=1000) as clock:

        async def delay_save() -> None:
            await saved()
            if delay in {"history", "source"}:
                clock.return_value += 120 if delay == "source" else 300

        with patch.object(coordinator, "_save_seen_incidents", delay_save):
            await coordinator.async_refresh()
        assert coordinator.last_update_success
        if delay == "listeners":
            clock.return_value += 300
            coordinator.async_update_listeners()
        elif delay == "reinstall":
            coordinator.async_set_updated_data(coordinator.data)
        current = snapshot(coordinator.fixed_publication)
        journal = await grant.async_open(lambda: current, initialize=True)
        assert journal is not None
        try:
            before = journal._disk.path.read_bytes()
            calls: list[str] = []

            def handoff() -> attempts.Outcome:
                calls.append("attempt")
                return attempts.Outcome.HANDED_OFF

            accepted = await journal.async_refresh()
            await journal.async_attempt(NORTH, session.user.id, CHANNEL, handoff)
            assert not calls
            assert not accepted and journal._disk.path.read_bytes() == before
            if delay == "source":
                stamp["updatedTime"] = datetime.now(UTC).isoformat()
            await coordinator.async_refresh()
            current = qualified(hass, zone)
            assert await journal.async_refresh()
            assert await journal.async_attempt(NORTH, session.user.id, CHANNEL, handoff)
            assert calls == ["attempt"]
        finally:
            await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("offset", [-1, 120, 300, 0])
async def test_age_rechecked_after_reservation(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, offset: int
) -> None:
    coordinator = hass.data[DOMAIN][zone.entry_id]
    if offset == 120:
        feed = coordinator._client.async_get_emergencies_by_state.return_value
        stamp = feed["emergencies"][0]["emergencyTimestampPrepared"]
        stamp["updatedTime"] = (datetime.now(UTC) - timedelta(hours=2, minutes=59)).isoformat()
        await coordinator.async_refresh()
    checked = coordinator.data.last_successful_feed_check
    current = replace(qualified(hass, zone), valid_until=monotonic() + 3600)
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    assert grant is not None
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None and await journal.async_refresh()
    save = journal._save
    sent = []

    def handoff() -> attempts.Outcome:
        sent.append(True)
        return attempts.Outcome.HANDED_OFF

    with (
        patch(
            "custom_components.abcemergency._attempt_binding.time", return_value=checked.timestamp()
        ) as clock,
        patch(
            "custom_components.abcemergency.coordinator.monotonic",
            create=True,
            side_effect=lambda: monotonic() + (301 if advanced else 0),
        ),
    ):
        advanced = False

        async def delay(state: attempts._State) -> bool:
            nonlocal advanced
            result = await save(state)
            clock.return_value += offset
            advanced = offset == 0
            return result

        with patch.object(journal, "_save", delay):
            result = await journal.async_attempt(NORTH, session.user.id, CHANNEL, handoff)
        assert not sent
        assert result is None
        assert not await journal.async_refresh()
    # Restoring wall time alone must not revive the rejected publication.
    assert not await journal.async_refresh()
    await coordinator.async_refresh()
    current = qualified(hass, zone)
    assert await journal.async_refresh()
    assert await journal.async_attempt(NORTH, session.user.id, CHANNEL, handoff) is None
    assert not sent
    await journal.async_close()


async def test_cancelled_first_read_retires_private_publication(
    hass: HomeAssistant, zone: MockConfigEntry
) -> None:
    """Even Core versions retaining last_update_success must not revive the token."""
    coordinator = hass.data[DOMAIN][zone.entry_id]
    previous = coordinator.fixed_publication
    assert previous is not None
    started = asyncio.Event()

    async def wait_for_feed(state: str) -> None:
        started.set()
        await asyncio.Event().wait()

    with patch.object(coordinator._client, "async_get_emergencies_by_state", wait_for_feed):
        task = asyncio.create_task(coordinator.async_refresh())
        try:
            await asyncio.wait_for(started.wait(), 5)
            during = coordinator.fixed_publication
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    assert coordinator.fixed_publication is None
    assert during is None
    await coordinator.async_refresh()
    assert coordinator.fixed_publication is not None
    assert coordinator.fixed_publication is not previous


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("phase", ["fetch", "history"])
@pytest.mark.parametrize("operation", ["attempt", "reserved", "seen", "list"])
async def test_changed_instructions_wait_for_zone_publication(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, operation: str, phase: str
) -> None:
    """Do not act on old claims while fetching or saving changed instructions."""
    user = session.user
    coordinator = hass.data[DOMAIN][zone.entry_id]
    previous = coordinator.data
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    current = qualified(hass, zone)
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None and await journal.async_refresh()
    updated = replace(NORTH, source_time=11, instructions="Changed directions")
    feed = coordinator._client.async_get_emergencies_by_state.return_value
    feed["emergencies"][0]["cardBody"]["instructions"] = updated.instructions
    paused = asyncio.Event()
    release = asyncio.Event()
    saved = coordinator._save_seen_incidents
    reserve = journal._save
    calls: list[str] = []

    def handoff() -> attempts.Outcome:
        calls.append("old")
        return attempts.Outcome.HANDED_OFF

    async def delay_response(state: str) -> object:
        paused.set()
        await release.wait()
        return feed

    async def delay_history() -> None:
        paused.set()
        await release.wait()
        await saved()

    async def after_reservation(state: attempts._State) -> bool:
        result = await reserve(state)
        start.set()
        await asyncio.wait_for(paused.wait(), timeout=5)
        return result

    start = asyncio.Event()

    async def poll() -> None:
        await start.wait()
        await coordinator.async_refresh()

    try:
        if operation in {"seen", "list"}:
            assert await journal.async_attempt(
                NORTH, user.id, CHANNEL, lambda: attempts.Outcome.UNKNOWN
            )
            (row,) = await journal.async_list(user.id)
        delay = (
            patch.object(coordinator._client, "async_get_emergencies_by_state", delay_response)
            if phase == "fetch"
            else patch.object(coordinator, "_save_seen_incidents", delay_history)
        )
        with delay:
            task = asyncio.create_task(poll())
            try:
                if operation == "reserved":
                    with patch.object(journal, "_save", after_reservation):
                        await journal.async_attempt(NORTH, user.id, CHANNEL, handoff)
                else:
                    start.set()
                    await asyncio.wait_for(paused.wait(), timeout=5)
                    if operation == "seen":
                        assert not await journal.async_seen(user.id, row.handle)
                    elif operation == "list":
                        assert not await journal.async_list(user.id)
                    else:
                        await journal.async_attempt(NORTH, user.id, CHANNEL, handoff)
                assert not calls
                assert coordinator.data is previous and paused.is_set()
                assert coordinator.fixed_publication is None
            finally:
                start.set()
                release.set()
                await task
        assert not await journal.async_refresh()
        current = replace(qualified(hass, zone), warnings=(updated,))
        assert await journal.async_refresh()
        assert await journal.async_attempt(
            updated, user.id, CHANNEL, lambda: attempts.Outcome.UNKNOWN
        )
        (fresh,) = await journal.async_list(user.id)
        assert fresh.revision == 2 and await journal.async_seen(user.id, fresh.handle)
    finally:
        await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("change", ["failed", "partial", "replaced", "restored"])
async def test_publication_interrupts_private_reservation(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    """Never dispatch using an earlier poll even if the provider still returns it."""
    user = session.user
    coordinator = hass.data[DOMAIN][zone.entry_id]
    original = coordinator.data
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    current = qualified(hass, zone)
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None and await journal.async_refresh()
    save = journal._save

    async def interrupt(state: attempts._State) -> bool:
        result = await save(state)
        if change == "failed":
            coordinator.async_set_update_error(RuntimeError("synthetic"))
        elif change == "replaced":
            await coordinator.async_refresh()
        else:
            coordinator.async_set_updated_data(replace(original, feed_incomplete=True))
            if change == "restored":
                coordinator.async_set_updated_data(original)
        return result

    with monkeypatch.context() as patcher:
        patcher.setattr(journal, "_save", interrupt)
        assert (
            await journal.async_attempt(
                NORTH, user.id, CHANNEL, lambda: pytest.fail("stale handoff")
            )
            is None
        )
    assert not await journal.async_refresh()
    # A fresh poll may qualify the same warning but must not rearm the reservation.
    await coordinator.async_refresh()
    current = qualified(hass, zone)
    assert await journal.async_refresh()
    assert (
        await journal.async_attempt(NORTH, user.id, CHANNEL, lambda: pytest.fail("rearmed")) is None
    )
    await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize(
    "observation",
    [
        object(),
        SnapshotSubclass("synthetic-generation", monotonic() + 300, (NORTH,)),
        replace(snapshot(), generation=cast(str, 42)),
        replace(snapshot(), generation=GenerationSubclass("synthetic-generation")),
        replace(snapshot(), generation="\ud800"),
        replace(snapshot(), valid_until=10**400),
        replace(snapshot(), valid_until=DeadlineSubclass(monotonic() + 300)),
    ],
)
async def test_grant_holds_invalid_source_snapshot(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    observation: object,
) -> None:
    user = session.user
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    current = qualified(hass, zone)

    def read_snapshot() -> attempts.Snapshot:
        return current

    journal = await grant.async_open(read_snapshot, initialize=True)
    assert journal is not None and await journal.async_refresh()
    assert await journal.async_attempt(NORTH, user.id, CHANNEL, lambda: attempts.Outcome.HANDED_OFF)
    assert await journal.async_list(user.id)
    current = (
        replace(observation, publication=current.publication)
        if isinstance(observation, attempts.Snapshot)
        else cast(attempts.Snapshot, observation)
    )
    assert not await journal.async_list(user.id)
    assert not await journal.async_refresh()
    current = qualified(hass, zone)
    assert await journal.async_refresh()
    assert (
        await journal.async_attempt(NORTH, user.id, CHANNEL, lambda: attempts.Outcome.FAILED)
        is None
    )


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("probe", [False, True])
async def test_fixed_poll_binding_is_not_a_durable_revision(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, probe: bool
) -> None:
    user = session.user
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    current = snapshot()
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None and not await journal.async_refresh()
    current = snapshot(object())
    assert not await journal.async_refresh()
    current = snapshot("not an opaque token")
    assert not await journal.async_refresh()
    current = qualified(hass, zone)
    assert await journal.async_refresh()
    assert await journal.async_attempt(NORTH, user.id, CHANNEL, lambda: attempts.Outcome.HANDED_OFF)
    (first,) = await journal.async_list(user.id)
    coordinator = hass.data[DOMAIN][zone.entry_id]
    await coordinator.async_refresh()
    if probe:
        assert not await journal.async_seen(user.id, first.handle)
        assert not await journal.async_list(user.id)
    current = qualified(hass, zone)
    assert await journal.async_refresh()
    assert not await journal.async_seen(user.id, first.handle)
    (second,) = await journal.async_list(user.id)
    assert first.revision == second.revision and first.handle != second.handle
    assert await journal.async_seen(user.id, second.handle)
    await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("end", ["logout", "revoke", "reload", "close", "queued"])
async def test_fixed_session_views(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    hass_client: Callable[[str], Awaitable[HAClient]],
    end: str,
) -> None:
    assert await async_setup_component(hass, "http", {"http": {}})
    user = session.user
    alternate = await hass.auth.async_create_refresh_token(
        user, client_id="https://example.invalid/"
    )
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    resolved = asyncio.Event()

    def resolve(principal: str, session_id: str) -> attempts.Attempts | None:
        result = grant.resolve(principal, session_id)
        if result is not None:
            resolved.set()
        return result

    async_register_attempt_views(hass, resolve)
    owner = await hass_client(hass.auth.async_create_access_token(session))
    other = await hass_client(hass.auth.async_create_access_token(alternate))
    assert await _rows(owner) == []
    current = qualified(hass, zone)
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None and await journal.async_refresh()
    try:
        assert await journal.async_attempt(
            NORTH, user.id, CHANNEL, lambda: attempts.Outcome.UNKNOWN
        )
        (row,) = await _rows(owner)
        body = {"handle": row["handle"]}
        assert await _rows(other) == []
        _private(await other.post(SEEN, json=body), 404)
        assert await _rows(owner) == [row]
        _private(await owner.post(SEEN, json=body), 200)
        _private(await owner.post(SEEN, json=body), 404)
        assert not await _rows(owner)
        updated = replace(NORTH, source_time=11, instructions="Synthetic revision")
        coordinator = hass.data[DOMAIN][zone.entry_id]
        feed = coordinator._client.async_get_emergencies_by_state.return_value
        feed["emergencies"][0]["cardBody"]["instructions"] = updated.instructions
        await coordinator.async_refresh()
        current = replace(qualified(hass, zone), warnings=(updated,))
        assert await journal.async_refresh()
        assert await journal.async_attempt(
            updated, user.id, CHANNEL, lambda: attempts.Outcome.UNKNOWN
        )
        (next_row,) = await _rows(owner)
        assert next_row["revision"] == 2
        if end == "logout":
            hass.auth.async_remove_refresh_token(session)
        elif end == "revoke":
            grant.revoke()
        elif end == "close":
            await journal.async_close()
        elif end == "queued":
            resolved.clear()
            async with journal._lock:
                pending = asyncio.ensure_future(
                    owner.post(SEEN, json={"handle": next_row["handle"]})
                )
                await asyncio.wait_for(resolved.wait(), timeout=5)
                grant.revoke()
            _private(await pending, 404)
        else:
            assert await hass.config_entries.async_reload(zone.entry_id)
        assert not grant.resolve(user.id, session.id)
        assert not await _rows(other)
        assert (await owner.post(SEEN, json={"handle": next_row["handle"]})).status == (
            401 if end == "logout" else 404
        )
    finally:
        await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("during_write", [False, True])
async def test_reload_releases_owner_without_rearming(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    monkeypatch: pytest.MonkeyPatch,
    during_write: bool,
) -> None:
    """Unload must drain the old owner and keep its durable duplicate fence."""
    user = session.user
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    current = qualified(hass, zone)
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None and await journal.async_refresh()
    calls: list[str] = []

    def send() -> attempts.Outcome:
        calls.append("sent")
        return attempts.Outcome.UNKNOWN

    if during_write:
        saved = asyncio.Event()
        release = asyncio.Event()
        save = journal._save

        async def pause(state: attempts._State) -> bool:
            result = await save(state)
            saved.set()
            await release.wait()
            return result

        monkeypatch.setattr(journal, "_save", pause)
        attempt = hass.async_create_task(journal.async_attempt(NORTH, user.id, CHANNEL, send))
        await asyncio.wait_for(saved.wait(), 5)
        reload_entry = hass.async_create_task(hass.config_entries.async_reload(zone.entry_id))
        try:
            async with asyncio.timeout(5):
                while journal.available and not reload_entry.done():
                    await asyncio.sleep(0)
            assert not reload_entry.done()
        finally:
            release.set()
        assert await attempt is None
        assert await reload_entry
    else:
        assert (
            await journal.async_attempt(NORTH, user.id, CHANNEL, send) is attempts.Outcome.UNKNOWN
        )
        (row,) = await journal.async_list(user.id)
        assert await hass.config_entries.async_reload(zone.entry_id)
        assert not await journal.async_seen(user.id, row.handle)
    assert not journal.available
    assert not grant.channels(user.id)
    fresh = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert fresh is not None
    current = qualified(hass, zone)
    reopened = await fresh.async_open(lambda: current)
    assert reopened is not None and await reopened.async_refresh()
    assert not await reopened.async_list(user.id)
    assert await reopened.async_attempt(NORTH, user.id, CHANNEL, send) is None
    assert calls == ([] if during_write else ["sent"])
    await reopened.async_close()


async def test_no_implicit_grant(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, hass_admin_user: User
) -> None:
    for channel in ("", "notify.all", "A" * 32, CHANNEL + " "):
        assert (
            FixedBinding.create(hass, zone, session.user, session.id, channel, consent=True) is None
        )
    assert FixedBinding.create(hass, zone, session.user, session.id, CHANNEL) is None
    assert (
        FixedBinding.create(hass, zone, hass_admin_user, session.id, CHANNEL, consent=True) is None
    )
    assert FixedBinding.create(hass, zone, session.user, "missing", CHANNEL, consent=True) is None
    person = MockConfigEntry(domain=DOMAIN, data={"instance_type": "person"})
    person.add_to_hass(hass)
    assert (
        FixedBinding.create(hass, person, session.user, session.id, CHANNEL, consent=True) is None
    )
    system = await hass.auth.async_create_system_user("synthetic")
    token = await hass.auth.async_create_refresh_token(system)
    assert FixedBinding.create(hass, zone, system, token.id, CHANNEL, consent=True) is None


async def test_session_floor(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken
) -> None:
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    await hass.auth.async_deactivate_user(session.user)
    await hass.auth.async_activate_user(session.user)
    if LEGACY:
        assert grant is None
        assert (
            FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True) is None
        )
    else:
        assert grant is not None and not grant.channels(session.user.id)


@pytest.mark.parametrize(
    "change", ["logout", "disable", "delete", "unload", "options", "expire", "revoke"]
)
@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
async def test_revoke(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, change: str
) -> None:
    user = session.user
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    assert grant.channels(user.id) == (CHANNEL,)
    assert not grant.channels("different")
    for private in (zone.entry_id, user.id, session.id, CHANNEL):
        assert private not in repr(grant)
    if change == "logout":
        hass.auth.async_remove_refresh_token(session)
    elif change == "disable":
        await hass.auth.async_deactivate_user(user)
        await hass.auth.async_activate_user(user)
    elif change == "delete":
        await hass.auth.async_remove_user(user)
    elif change == "unload":
        assert await hass.config_entries.async_reload(zone.entry_id)
    elif change == "options":
        hass.config_entries.async_update_entry(zone, options={"synthetic": True})
    elif change == "expire":
        session.expire_at = 1
    else:
        grant.revoke()
    assert not grant.channels(user.id)
    assert await grant.async_open(snapshot, initialize=True) is None
    await hass.async_block_till_done()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
async def test_same_channel_reconsent_does_not_reveal_or_resend(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken
) -> None:
    user = session.user
    current = qualified(hass, zone)
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None and await journal.async_refresh()

    def sent() -> attempts.Outcome:
        return attempts.Outcome.HANDED_OFF

    assert await journal.async_attempt(NORTH, user.id, "wrong", sent) is None
    assert await journal.async_attempt(NORTH, user.id, CHANNEL, sent) is attempts.Outcome.HANDED_OFF
    (row,) = await journal.async_list(user.id)
    grant.revoke()
    assert not await journal.async_seen(user.id, row.handle)
    assert not await journal.async_list(user.id)
    await journal.async_close()
    fresh = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert fresh is not None
    journal = await fresh.async_open(lambda: current)
    assert journal is not None and await journal.async_refresh()
    assert not await journal.async_list(user.id)
    assert await journal.async_attempt(NORTH, user.id, CHANNEL, sent) is None
    await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize("change", ["zone", "options", "undo"])
async def test_new_consent_cannot_bind_a_superseded_poll(
    hass: HomeAssistant, zone: MockConfigEntry, session: RefreshToken, change: str
) -> None:
    """Consent after the edit cannot bind the old coordinator to new settings."""
    user = session.user
    coordinator = hass.data[DOMAIN][zone.entry_id]
    previous = qualified(hass, zone)
    handed_off: list[str] = []

    def handoff() -> attempts.Outcome:
        handed_off.append(NORTH.source_id)
        return attempts.Outcome.HANDED_OFF

    with patch.object(hass.config_entries, "async_reload", return_value=True) as reload_entry:
        if change == "options":
            assert hass.config_entries.async_update_entry(zone, options={"radius_bushfire": 150})
        else:
            original = dict(zone.data)
            assert hass.config_entries.async_update_entry(
                zone, data={**original, "latitude": HOME_LAT + 0.1}
            )
            if change == "undo":
                assert hass.config_entries.async_update_entry(zone, data=original)
        await hass.async_block_till_done()
        reload_entry.assert_awaited()
        grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
        if grant is not None:
            journal = await grant.async_open(lambda: previous, initialize=True)
            if journal is not None:
                try:
                    await journal.async_refresh()
                    await journal.async_attempt(NORTH, user.id, CHANNEL, handoff)
                finally:
                    await journal.async_close()
        assert not handed_off
        assert grant is None
        assert coordinator.fixed_publication is None

    request = coordinator._client.async_get_emergencies_by_state

    async def fetch_state(state: str) -> object:
        return (
            request.return_value
            if state == "nsw"
            else _response() | {"stateName": state, "stateCount": 0}
        )

    request.side_effect = fetch_state
    assert await hass.config_entries.async_reload(zone.entry_id)
    await hass.async_block_till_done()
    assert qualified(hass, zone).publication is not previous.publication
    assert FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True) is not None


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
async def test_logout_at_reservation(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current: attempts.Snapshot | None = None
    grant = FixedBinding.create(hass, zone, session.user, session.id, CHANNEL, consent=True)
    assert grant is not None
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None and not await journal.async_refresh()
    current = qualified(hass, zone)
    assert await journal.async_refresh()
    save = journal._save

    async def logout(state: attempts._State) -> bool:
        result = await save(state)
        hass.auth.async_remove_refresh_token(session)
        return result

    monkeypatch.setattr(journal, "_save", logout)
    reached = asyncio.Event()

    def handoff() -> attempts.Outcome:
        reached.set()
        return attempts.Outcome.HANDED_OFF

    assert await journal.async_attempt(NORTH, session.user.id, CHANNEL, handoff) is None
    assert not reached.is_set()
    await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
async def test_no_direct_or_interrupted_open(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = session.user
    direct = FixedBinding(hass, zone, user, session.id, CHANNEL)
    assert not direct.channels(user.id)
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    original = attempts._Disk.load
    loop = asyncio.get_running_loop()

    def revoke_on_load(disk: attempts._Disk, initialize: bool) -> attempts._State:
        loop.call_soon_threadsafe(grant.revoke)
        return original(disk, initialize)

    monkeypatch.setattr(attempts._Disk, "load", revoke_on_load)
    assert await grant.async_open(snapshot, initialize=True) is None
    new = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert new is not None
    journal = await new.async_open(snapshot)
    assert journal is not None
    await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize(
    ("published", "claimed", "allowed"),
    [
        (None, None, True),
        (NORTH.instructions, None, False),
        (None, NORTH.instructions, False),
    ],
)
async def test_absent_instructions_must_match_the_zone_poll(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    published: str | None,
    claimed: str | None,
    allowed: bool,
) -> None:
    """The live ABC search feed omits instructions. Neither side may guess (#304)."""
    user = session.user
    coordinator = hass.data[DOMAIN][zone.entry_id]
    feed = coordinator._client.async_get_emergencies_by_state.return_value
    body = feed["emergencies"][0]["cardBody"]
    if published is None:
        del body["instructions"]
    else:
        body["instructions"] = published
    await coordinator.async_refresh()
    warning = replace(NORTH, instructions=claimed)
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    current = replace(qualified(hass, zone), warnings=(warning,))
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None
    calls: list[bool] = []

    def handoff() -> attempts.Outcome:
        calls.append(True)
        return attempts.Outcome.HANDED_OFF

    try:
        assert await journal.async_refresh() is allowed
        await journal.async_attempt(warning, user.id, CHANNEL, handoff)
        assert calls == ([True] if allowed else [])
    finally:
        await journal.async_close()


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
async def test_malformed_instructions_cannot_pass_as_absent(
    hass: HomeAssistant, zone: MockConfigEntry
) -> None:
    """Validation drops a bad value, so the whole poll must not qualify (#304)."""
    coordinator = hass.data[DOMAIN][zone.entry_id]
    assert coordinator.fixed_publication is not None
    feed = coordinator._client.async_get_emergencies_by_state.return_value
    feed["emergencies"][0]["cardBody"]["instructions"] = ["bad"]
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator.fixed_publication is None
    del feed["emergencies"][0]["cardBody"]["instructions"]
    await coordinator.async_refresh()
    assert coordinator.fixed_publication is not None


@pytest.mark.skipif(LEGACY, reason="This Core does not support private grants")
@pytest.mark.parametrize(
    ("card_text", "feature", "claim", "allowed"),
    [
        ("", {}, {}, True),
        ("", {"alertLevel": None}, {}, True),
        ("", {"alertLevel": ""}, {}, True),
        ("", {}, {"headline": "Another headline"}, False),
        ("", {}, {"tier": "advice", "headline": None}, False),
        ("Advice", {}, {}, False),
        ("", {"alertLevel": "Advice"}, {}, False),
        ("Unrecognised", {}, {}, False),
        ("", {"alertLevel": "Unrecognised"}, {}, False),
        (
            "",
            {"alertLevelInfoPrepared": {"level": "minor", "text": "Odd", "style": "minor"}},
            {},
            False,
        ),
        ("", {"alertLevel": "Advice", "alertType": "incident"}, {}, False),
    ],
)
async def test_untiered_claim_needs_a_poll_with_no_tier_label(
    hass: HomeAssistant,
    zone: MockConfigEntry,
    session: RefreshToken,
    card_text: str,
    feature: dict[str, object],
    claim: dict[str, str | None],
    allowed: bool,
) -> None:
    """An unrecognised or suppressed label is a gap, never proof of no tier (#304)."""
    user = session.user
    coordinator = hass.data[DOMAIN][zone.entry_id]
    feed = coordinator._client.async_get_emergencies_by_state.return_value
    card = feed["emergencies"][0]
    card["alertLevelInfoPrepared"]["text"] = card_text
    next(f for f in feed["features"] if f["id"] == card["id"])["properties"].update(feature)
    await coordinator.async_refresh()
    warning = replace(NORTH, **{"tier": "untiered", "headline": card["headline"], **claim})
    grant = FixedBinding.create(hass, zone, user, session.id, CHANNEL, consent=True)
    assert grant is not None
    token = coordinator.fixed_publication
    assert token is not None
    current = replace(snapshot(token), warnings=(warning,))
    journal = await grant.async_open(lambda: current, initialize=True)
    assert journal is not None
    calls: list[bool] = []

    def handoff() -> attempts.Outcome:
        calls.append(True)
        return attempts.Outcome.HANDED_OFF

    try:
        assert await journal.async_refresh() is allowed
        await journal.async_attempt(warning, user.id, CHANNEL, handoff)
        assert calls == ([True] if allowed else [])
    finally:
        await journal.async_close()
