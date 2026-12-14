"""Issues #282 and #281: a dropped duplicate that disagrees must not read as clear.

Records with one ID are still merged first-wins (#282 stays open). When a
dropped copy disagrees and concerns the monitored location, the snapshot is
incomplete, so nothing reads "off" or "none". Synthetic feed only.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator

PERSON = "person.synthetic"
LAT, LON = -33.8688, 151.2093
FAR = (155.6, -33.8688)  # about 410 km east
NEAR = (151.25, -33.87)
MODES = (INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON)


def _card(
    incident_id: str,
    tier: str = "Emergency",
    *,
    covering: bool = True,
    centre: tuple[float, float] = FAR,
    headline: str = "Synthetic warning",
) -> dict[str, Any]:
    level = {"Emergency": "extreme", "Watch and Act": "severe", "Advice": "moderate"}
    now = datetime.now(UTC).isoformat()
    point = {"type": "Point", "coordinates": list(centre)}
    geometry: dict[str, Any] = point
    if covering:
        ring = [
            [LON - 0.5, LAT - 0.5],
            [centre[0] + 0.5, LAT - 0.5],
            [centre[0] + 0.5, LAT + 0.5],
            [LON - 0.5, LAT + 0.5],
            [LON - 0.5, LAT - 0.5],
        ]
        geometry = {
            "type": "GeometryCollection",
            "geometries": [point, {"type": "Polygon", "coordinates": [ring]}],
        }
    return {
        "id": incident_id,
        "headline": headline,
        "to": f"/emergency/warning/{incident_id}",
        "alertLevelInfoPrepared": {
            "text": tier,
            "level": level.get(tier, "minor"),
            "style": level.get(tier, "minor"),
        },
        "emergencyTimestampPrepared": {
            "date": now,
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": now,
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": "Bushfire", "status": "Going", "source": "Synthetic Agency"},
        "geometry": geometry,
    }


def _far_minor(incident_id: str = "DUP") -> dict[str, Any]:
    return _card(incident_id, "", covering=False)


def _feed(*cards: dict[str, Any]) -> dict[str, Any]:
    return {
        "emergencies": list(cards),
        "features": [{"id": card["id"], "properties": {"state": "nsw"}} for card in cards],
        "mapBound": [[140.0, -38.0], [156.0, -28.0]],
        "stateName": "nsw",
        "incidentsNumber": len(cards),
        "stateCount": len(cards),
    }


class _Loaded:
    def __init__(self, hass: HomeAssistant, entry: MockConfigEntry, fetch: AsyncMock) -> None:
        self.hass, self.entry, self.fetch = hass, entry, fetch

    async def refresh(self, feed: dict[str, Any]) -> None:
        self.fetch.return_value = feed
        await self.hass.data[DOMAIN][self.entry.entry_id].async_refresh()
        await self.hass.async_block_till_done()

    def state(self, platform: str, key: str) -> Any:
        entity_id = er.async_get(self.hass).async_get_entity_id(
            platform, DOMAIN, f"{self.entry.entry_id}_{key}"
        )
        assert entity_id is not None
        state = self.hass.states.get(entity_id)
        assert state is not None
        return state

    def binary(self, key: str) -> str:
        return str(self.state("binary_sensor", key).state)

    def complete(self) -> bool:
        return bool(self.state("sensor", "warning_state").attributes["feed_complete"])


async def _load(hass: HomeAssistant, mode: str, feed: dict[str, Any]) -> _Loaded:
    data: dict[str, Any] = {CONF_INSTANCE_TYPE: mode}
    if mode == INSTANCE_TYPE_PERSON:
        hass.states.async_set(PERSON, "not_home", {"latitude": LAT, "longitude": LON})
        data |= {CONF_PERSON_ENTITY_ID: PERSON, CONF_PERSON_NAME: "Synthetic"}
    else:
        data |= {CONF_ZONE_NAME: "Synthetic", "latitude": LAT, "longitude": LON}
    entry = MockConfigEntry(domain=DOMAIN, data=data, version=3, unique_id=mode)
    entry.add_to_hass(hass)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_cls:
        fetch = AsyncMock(return_value=feed)
        client_cls.return_value.async_get_emergencies_by_state = fetch
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return _Loaded(hass, entry, fetch)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    "hidden",
    [_card("DUP"), _card("DUP", covering=False, centre=NEAR)],
    ids=["covering", "nearby"],
)
async def test_hidden_local_emergency_never_reads_clear(
    hass: HomeAssistant, mode: str, hidden: dict[str, Any]
) -> None:
    loaded = await _load(hass, mode, _feed(_far_minor(), hidden))

    assert loaded.complete() is False
    for key in ("active_alert", "emergency_warning", "watch_and_act", "advice"):
        assert loaded.binary(key) == "unavailable"
    assert loaded.state("sensor", "warning_state").state == "unknown"
    assert loaded.state("sensor", "highest_alert_level").state == "unknown"


@pytest.mark.parametrize("mode", MODES)
async def test_weaker_first_copy_is_marked_incomplete(hass: HomeAssistant, mode: str) -> None:
    """The published record is unchanged (#282); a higher tier is not ruled out."""
    loaded = await _load(hass, mode, _feed(_card("DUP", "Advice"), _card("DUP")))

    assert loaded.complete() is False
    assert loaded.binary("advice") == "on"
    assert loaded.binary("emergency_warning") == "unavailable"


@pytest.mark.parametrize("mode", MODES)
async def test_agreeing_copies_stay_complete(hass: HomeAssistant, mode: str) -> None:
    """Headline and source time are not safety facts."""
    loaded = await _load(
        hass, mode, _feed(_card("DUP", "Advice"), _card("DUP", "Advice", headline="Other"))
    )

    assert loaded.complete() is True
    assert loaded.binary("emergency_warning") == "off"


async def test_conflict_far_from_the_location_changes_nothing(hass: HomeAssistant) -> None:
    other = _card("DUP", "Advice", covering=False)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _feed(_far_minor(), other))

    assert loaded.complete() is True
    assert loaded.binary("active_alert") == "off"


async def test_unreadable_dropped_copy_is_incomplete(hass: HomeAssistant) -> None:
    broken = _card("DUP")
    broken["geometry"] = {"type": "Point", "coordinates": []}
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _feed(_far_minor(), broken))

    assert loaded.complete() is False


async def test_conflicting_map_entries_are_incomplete(hass: HomeAssistant) -> None:
    """The map tier of one ID is last-wins, so a disagreement is flagged."""
    card = _card("DUP", "")
    feed = _feed(card)
    feed["features"] = [
        {"id": "DUP", "properties": {"state": "nsw", "alertLevel": "Emergency"}},
        {"id": "DUP", "properties": {"state": "nsw", "alertLevel": "Advice"}},
    ]
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, feed)

    assert loaded.complete() is False
    assert loaded.binary("emergency_warning") == "unavailable"


async def test_conflict_does_not_retain_unrelated_cleared_warnings(hass: HomeAssistant) -> None:
    conflict = (_far_minor(), _card("DUP", "Advice"))
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _feed(_card("OLD"), *conflict))
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    assert loaded.binary("emergency_warning") == "on"

    await loaded.refresh(_feed(*conflict))

    assert loaded.complete() is False
    assert loaded.binary("emergency_warning") == "unavailable"
    assert [event.data["incident_id"] for event in exited] == ["OLD"]


async def test_conflicted_warning_fires_no_exit(hass: HomeAssistant) -> None:
    """A dropped covering copy cannot prove that the location left the area."""
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _feed(_card("DUP")))
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")

    await loaded.refresh(_feed(_far_minor(), _card("DUP")))

    assert exited == []
    assert loaded.binary("emergency_warning") == "unavailable"


async def test_unrelated_lowered_warning_still_gets_a_notice(hass: HomeAssistant) -> None:
    conflict = (_far_minor(), _card("DUP", "Advice", covering=False, centre=NEAR))
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _feed(_card("OWN"), *conflict))

    def notice() -> tuple[str, int | None]:
        record = loaded.state("sensor", "nearest_incident").attributes["notification_incident"]
        return record["id"], record.get("notice_id")

    first = notice()
    await loaded.refresh(_feed(_card("OWN", "Watch and Act"), *conflict))

    assert first[0] == notice()[0] == "OWN"
    assert notice()[1] is not None
    assert notice()[1] != first[1]


async def test_disputed_lower_copy_reports_no_reduction(hass: HomeAssistant) -> None:
    """A lower first copy of a disputed ID is not a lowered warning."""
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _feed(_card("DUP")))
    changed = async_capture_events(hass, "abc_emergency_containment_severity_changed")

    def notice() -> int | None:
        record = loaded.state("sensor", "nearest_incident").attributes["notification_incident"]
        return record.get("notice_id")

    first = notice()
    await loaded.refresh(_feed(_card("DUP", "Advice"), _card("DUP")))

    assert changed == []
    assert first is not None
    assert notice() is None

    # Once the records agree, the reduction is reported.
    await loaded.refresh(_feed(_card("DUP", "Advice")))

    assert [event.data["new_alert_level"] for event in changed] == ["moderate"]


async def test_disputed_higher_copy_is_still_reported(hass: HomeAssistant) -> None:
    """A dispute never holds back a higher published level."""
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _feed(_card("DUP", "Advice")))
    changed = async_capture_events(hass, "abc_emergency_containment_severity_changed")

    await loaded.refresh(_feed(_card("DUP"), _card("DUP", "Advice")))

    assert [event.data["new_alert_level"] for event in changed] == ["extreme"]
    assert loaded.binary("emergency_warning") == "on"


async def test_location_loss_during_a_conflict_holds_every_warning(hass: HomeAssistant) -> None:
    loaded = await _load(
        hass,
        INSTANCE_TYPE_PERSON,
        _feed(_card("OWN"), _far_minor(), _card("DUP", "Advice")),
    )
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")

    hass.states.async_set(PERSON, "unknown", {})
    await loaded.refresh(_feed())

    assert exited == []
    assert loaded.complete() is False


async def test_dropped_copy_with_missing_fields_does_not_fail_the_update(
    hass: HomeAssistant,
) -> None:
    broken = _card("DUP")
    del broken["eventLabelPrepared"]
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _feed(_far_minor(), broken))

    assert loaded.complete() is False


async def test_conflict_check_runs_off_the_event_loop(hass: HomeAssistant) -> None:
    """Polygon parsing of disputed copies must not block Home Assistant."""
    threads: list[int] = []
    original = ABCEmergencyCoordinator._local_conflicts

    def record(self: ABCEmergencyCoordinator, *args: Any) -> frozenset[str]:
        threads.append(threading.get_ident())
        return original(self, *args)

    with patch.object(ABCEmergencyCoordinator, "_local_conflicts", record):
        await _load(hass, INSTANCE_TYPE_ZONE, _feed(_far_minor(), _card("DUP")))

    assert threads
    assert threading.get_ident() not in threads
