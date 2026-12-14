"""Issue #282: source freshness and conflicting duplicate IDs stay safe.

Each test loads the integration in Home Assistant with synthetic feeds only.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.diagnostics import async_get_config_entry_diagnostics
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.sources import join_features, readable_features

PERSON = "person.synthetic"
# Albury: a 50 km radius reaches both the NSW and the VIC feed.
LAT, LON = -36.08, 146.92
NEAR = (146.99, -36.08)
FAR = (150.5, -33.0)
LOCATION_MODES = (INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON)
ORDERS = (False, True)


def _square(lon: float, lat: float, half: float = 0.2) -> list[list[float]]:
    return [
        [lon - half, lat - half],
        [lon + half, lat - half],
        [lon + half, lat + half],
        [lon - half, lat + half],
        [lon - half, lat - half],
    ]


def _card(
    incident_id: str = "DUP",
    *,
    tier: str = "",
    hazard: str = "minor",
    covering: bool = False,
    centre: tuple[float, float] = NEAR,
    status: str = "Going",
    source: str = "Synthetic Bureau",
    updated: object = None,
) -> dict[str, Any]:
    stamp = datetime.now(UTC).isoformat() if updated is None else updated
    point = {"type": "Point", "coordinates": list(centre)}
    geometry: dict[str, Any] = point
    if covering:
        geometry = {
            "type": "GeometryCollection",
            "geometries": [point, {"type": "Polygon", "coordinates": [_square(LON, LAT)]}],
        }
    return {
        "id": incident_id,
        "headline": f"Synthetic {incident_id} {tier or hazard}",
        "to": f"/emergency/warning/{incident_id}",
        "alertLevelInfoPrepared": {"text": tier, "level": hazard, "style": hazard},
        "emergencyTimestampPrepared": {
            "date": stamp,
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": stamp,
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"type": None, "size": None, "status": status, "source": source},
        "geometry": geometry,
    }


def _emergency(**kw: Any) -> dict[str, Any]:
    return _card(tier="Emergency", hazard="extreme", **kw)


def _advice(**kw: Any) -> dict[str, Any]:
    return _card(tier="Advice", hazard="moderate", **kw)


def _feed(*cards: dict[str, Any], state: str = "nsw") -> dict[str, Any]:
    return {
        "emergencies": list(cards),
        "features": [
            {"id": c["id"], "properties": {"state": state, "orgName": c["cardBody"]["source"]}}
            for c in cards
        ],
        "mapBound": [[140.0, -38.0], [156.0, -28.0]],
        "stateName": state,
        "incidentsNumber": len(cards),
        "stateCount": len(cards),
    }


def _by_state(**feeds: dict[str, Any]) -> Any:
    async def fetch(state: str) -> dict[str, Any]:
        value = feeds.get(state, _feed(state=state))
        if isinstance(value, Exception):
            raise value
        return value

    return fetch


class _Loaded:
    def __init__(self, hass: HomeAssistant, entry: MockConfigEntry, fetch: AsyncMock) -> None:
        self.hass = hass
        self.entry = entry
        self.fetch = fetch

    async def refresh(self, side_effect: Any) -> None:
        self.fetch.side_effect = side_effect
        await self.hass.data[DOMAIN][self.entry.entry_id].async_refresh()
        await self.hass.async_block_till_done()

    def get(self, platform: str, key: str) -> Any:
        entity_id = er.async_get(self.hass).async_get_entity_id(
            platform, DOMAIN, f"{self.entry.entry_id}_{key}"
        )
        assert entity_id is not None
        state = self.hass.states.get(entity_id)
        assert state is not None
        return state

    def binary(self, key: str) -> str:
        return str(self.get("binary_sensor", key).state)

    def sensor(self, key: str) -> Any:
        return self.get("sensor", key)

    def markers(self) -> list[Any]:
        return list(self.hass.states.async_all("geo_location"))

    def complete(self) -> bool:
        return bool(self.sensor("warning_state").attributes["feed_complete"])


async def _load(hass: HomeAssistant, mode: str, side_effect: Any) -> _Loaded:
    data: dict[str, Any] = {CONF_INSTANCE_TYPE: mode}
    if mode == INSTANCE_TYPE_PERSON:
        hass.states.async_set(PERSON, "not_home", {"latitude": LAT, "longitude": LON})
        data |= {CONF_PERSON_ENTITY_ID: PERSON, CONF_PERSON_NAME: "Synthetic"}
    elif mode == INSTANCE_TYPE_ZONE:
        data |= {CONF_ZONE_NAME: "Synthetic", "latitude": LAT, "longitude": LON}
    else:
        data |= {CONF_STATE: "nsw"}
    entry = MockConfigEntry(domain=DOMAIN, data=data, version=3, title="Synthetic", unique_id=mode)
    entry.add_to_hass(hass)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_cls:
        fetch = AsyncMock(side_effect=side_effect)
        client_cls.return_value.async_get_emergencies_by_state = fetch
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return _Loaded(hass, entry, fetch)


def _feeds(first: dict[str, Any], second: dict[str, Any], layout: str, reverse: bool) -> Any:
    """Put two records in one response, or one in each of two state responses."""
    if reverse:
        first, second = second, first
    if layout == "one_response":
        return _by_state(nsw=_feed(first, second))
    if layout == "each_state_tagged":
        return _by_state(nsw=_feed(first), vic=_feed(second, state="vic"))
    # The VIC response repeats the NSW incident with its NSW tag (issue #117 filter).
    return _by_state(nsw=_feed(first), vic=_feed(second))


LAYOUTS = ("one_response", "each_state_tagged", "neighbour_copy")


@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("reverse", ORDERS)
async def test_distant_minor_copy_never_drops_covering_emergency(
    hass: HomeAssistant, mode: str, layout: str, reverse: bool
) -> None:
    loaded = await _load(
        hass,
        mode,
        _feeds(_card(centre=FAR), _emergency(covering=True, centre=FAR), layout, reverse),
    )

    assert loaded.binary("emergency_warning") == "on"
    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.sensor("warning_state").state == "inside"
    assert loaded.sensor("incidents_total").state == "1"
    assert loaded.complete() is False
    assert len(loaded.markers()) == 1
    assert loaded.markers()[0].attributes["official_warning_tier"] == "Emergency Warning"


@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("reverse", ORDERS)
async def test_tier_and_relation_stay_paired(
    hass: HomeAssistant, mode: str, layout: str, reverse: bool
) -> None:
    """Covering Advice plus nearby Emergency must not become 'inside Emergency'."""
    loaded = await _load(
        hass,
        mode,
        _feeds(
            _advice(covering=True, source="Advice Agency"),
            _emergency(source="Emergency Agency"),
            layout,
            reverse,
        ),
    )

    assert loaded.binary("emergency_warning") == "on"
    assert loaded.binary("inside_advice") == "on"
    assert loaded.binary("inside_emergency_warning") != "on"
    attrs = loaded.sensor("warning_state").attributes
    assert attrs["inside_official_warning_tier"] == "Advice"
    assert attrs["nearby_official_warning_tier"] == "Emergency Warning"
    record = loaded.sensor("nearest_incident").attributes["notification_incident"]
    assert record["official_warning_tier"] == "Emergency Warning"
    assert record["contains_point"] is False
    listed = loaded.sensor("incidents_total").attributes["incidents"]
    assert [(i["official_warning_tier"], i["source"]) for i in listed] == [
        ("Emergency Warning", "Emergency Agency")
    ]
    inside = loaded.get("binary_sensor", "inside_polygon").attributes["incidents"]
    assert [(i["official_warning_tier"], i["source"]) for i in inside] == [
        ("Advice", "Advice Agency")
    ]
    assert loaded.sensor("incidents_nearby").state == "1"
    assert loaded.complete() is False


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("reverse", ORDERS)
async def test_cancellation_copy_never_hides_active_warning(
    hass: HomeAssistant, layout: str, reverse: bool
) -> None:
    cancelled = _card(tier="Cancelled", covering=True, status="Cancelled")
    loaded = await _load(
        hass,
        INSTANCE_TYPE_ZONE,
        _feeds(cancelled, _emergency(covering=True), layout, reverse),
    )

    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.markers()[0].attributes["status"] == "Going"
    assert loaded.complete() is False


@pytest.mark.parametrize("reverse", ORDERS)
async def test_status_only_conflict_is_deterministic_and_incomplete(
    hass: HomeAssistant, reverse: bool
) -> None:
    """No status text is ranked as cancelled: the pick ignores feed order."""
    stamp = datetime.now(UTC).isoformat()
    loaded = await _load(
        hass,
        INSTANCE_TYPE_ZONE,
        _feeds(
            _advice(status="Going", updated=stamp),
            _advice(status="Safe", updated=stamp),
            "one_response",
            reverse,
        ),
    )

    assert loaded.markers()[0].attributes["status"] == "Going"
    assert loaded.complete() is False


@pytest.mark.parametrize("layout", LAYOUTS)
async def test_identical_copies_are_one_complete_incident(hass: HomeAssistant, layout: str) -> None:
    newer = datetime.now(UTC) - timedelta(minutes=1)
    older = newer - timedelta(hours=5)
    loaded = await _load(
        hass,
        INSTANCE_TYPE_ZONE,
        _feeds(
            _advice(updated=older.isoformat()),
            _advice(updated=newer.isoformat()),
            layout,
            False,
        ),
    )

    assert loaded.complete() is True
    assert loaded.sensor("incidents_total").state == "1"
    assert loaded.markers()[0].attributes["warning_freshness"] == "current"


@pytest.mark.parametrize("reverse", ORDERS)
async def test_state_mode_keeps_the_most_urgent_copy(hass: HomeAssistant, reverse: bool) -> None:
    loaded = await _load(
        hass,
        INSTANCE_TYPE_STATE,
        _feeds(_card(), _emergency(), "one_response", reverse),
    )

    assert loaded.binary("emergency_warning") == "on"
    assert loaded.sensor("incidents_total").state == "1"
    assert loaded.sensor("highest_official_warning_tier").state == "Emergency Warning"
    assert loaded.sensor("highest_hazard_severity").state == "extreme"


async def test_conflict_does_not_pin_unrelated_cleared_warnings(hass: HomeAssistant) -> None:
    """Nothing is missing in a conflict, so a cleared warning leaves at once."""
    disagreeing = [_advice(status="Going"), _advice(status="Safe")]
    loaded = await _load(
        hass,
        INSTANCE_TYPE_ZONE,
        _by_state(nsw=_feed(_emergency(incident_id="OLD", covering=True), *disagreeing)),
    )
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    assert loaded.binary("emergency_warning") == "on"

    await loaded.refresh(_by_state(nsw=_feed(*disagreeing)))

    assert loaded.complete() is False
    assert loaded.binary("emergency_warning") == "unavailable"
    assert loaded.sensor("incidents_total").state == "1"
    assert not exited  # held until a complete poll

    await loaded.refresh(_by_state(nsw=_feed(_advice())))

    assert [e.data["incident_id"] for e in exited] == ["OLD"]


async def test_conflict_far_from_the_location_changes_nothing(hass: HomeAssistant) -> None:
    loaded = await _load(
        hass,
        INSTANCE_TYPE_ZONE,
        _by_state(nsw=_feed(_card(centre=FAR), _emergency(centre=FAR))),
    )

    assert loaded.complete() is True
    assert loaded.binary("emergency_warning") == "off"
    assert loaded.sensor("incidents_total").state == "1"


BAD_TIMES = ("", "not a time", 12345, False, "2026-01-01T00:00:00", "2999-01-01T00:00:00+00:00")


@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("stamp", [*BAD_TIMES, "missing", "no_block", "null"])
async def test_unusable_source_time_is_unknown_not_current(
    hass: HomeAssistant, mode: str, stamp: object
) -> None:
    card = _emergency(covering=True, updated=stamp)
    if stamp == "missing":
        del card["emergencyTimestampPrepared"]["updatedTime"]
    elif stamp == "no_block":
        del card["emergencyTimestampPrepared"]
    elif stamp == "null":
        card["emergencyTimestampPrepared"]["updatedTime"] = None
    loaded = await _load(hass, mode, _by_state(nsw=_feed()))
    new = async_capture_events(hass, "abc_emergency_new_incident")
    entered = async_capture_events(hass, "abc_emergency_entered_polygon")

    await loaded.refresh(_by_state(nsw=_feed(card)))

    assert loaded.binary("inside_emergency_warning") == "on"
    marker = loaded.markers()[0].attributes
    assert marker["updated"] is None
    assert marker["warning_freshness"] == "unknown"
    assert marker["warning_status"] == "unknown"
    assert marker["warning_age_seconds"] is None
    assert marker["warning_age_text"] is None
    listed = loaded.sensor("incidents_total").attributes["incidents"][0]
    assert listed["warning_freshness"] == "unknown"
    assert listed["warning_age_seconds"] is None
    assert [e.data["updated"] for e in new] == [None]
    assert [e.data["updated"] for e in entered] == [None]
    if mode == INSTANCE_TYPE_PERSON:
        assert new[0].data["latitude"] is None
        assert entered[0].data["monitored_latitude"] is None


@pytest.mark.parametrize("failure", ["one_state", "unidentified"])
async def test_retained_records_keep_ageing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, failure: str
) -> None:
    """A record kept from an older poll must not stay labelled current."""
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(_advice(covering=True))))
    assert loaded.markers()[0].attributes["warning_freshness"] == "current"
    freezer.tick(timedelta(hours=4))
    second: Any = (
        _by_state(vic=ABCEmergencyConnectionError("synthetic"))
        if failure == "one_state"
        else _by_state(nsw=_feed(_card("")))
    )

    await loaded.refresh(second)

    inside = loaded.get("binary_sensor", "inside_polygon").attributes["incidents"]
    assert [i["warning_freshness"] for i in inside] == ["stale"]


async def test_gps_loss_does_not_keep_claiming_current(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    loaded = await _load(hass, INSTANCE_TYPE_PERSON, _by_state(nsw=_feed(_advice(covering=True))))
    freezer.tick(timedelta(hours=4))
    hass.states.async_set(PERSON, "unknown", {})

    await loaded.refresh(loaded.fetch.side_effect)

    data = hass.data[DOMAIN][loaded.entry.entry_id].data
    assert [i.warning_freshness for i in data.containing_incidents] == ["stale"]


async def test_conflict_events_and_recovery(hass: HomeAssistant) -> None:
    """One event per incident, never an exit or all-clear while records disagree."""
    conflict = _by_state(nsw=_feed(_card(centre=FAR), _emergency(covering=True, centre=FAR)))
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed()))
    new = async_capture_events(hass, "abc_emergency_new_incident")
    entered = async_capture_events(hass, "abc_emergency_entered_polygon")
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")

    await loaded.refresh(conflict)
    await loaded.refresh(conflict)

    assert [e.data["official_warning_tier"] for e in entered] == ["Emergency Warning"]
    assert len(new) <= 1
    assert not exited
    diagnostics = await async_get_config_entry_diagnostics(hass, loaded.entry)
    assert "DUP" not in str(diagnostics)

    # Only the distant copy remains, then the other feed disagrees no more.
    await loaded.refresh(_by_state(nsw=_feed(_card(centre=FAR))))

    assert loaded.complete() is True
    assert loaded.binary("emergency_warning") == "off"
    assert [e.data["incident_id"] for e in exited] == ["DUP"]


@pytest.mark.parametrize("field", ["eventLabelPrepared", "alertLevelInfoPrepared", "headline"])
async def test_missing_event_field_keeps_record_and_marks_incomplete(
    hass: HomeAssistant, field: str
) -> None:
    broken = _emergency(covering=True, incident_id="BROKEN", centre=FAR)
    del broken[field]
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(broken)))

    assert loaded.binary("inside_polygon") == "on"
    expected = "off" if field == "alertLevelInfoPrepared" else "on"
    if expected == "on":
        assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.complete() is False


@pytest.mark.parametrize(
    "geometry", ["missing", None, {"type": "Point"}, {"type": "GeometryCollection"}]
)
async def test_unreadable_record_does_not_drop_the_others(
    hass: HomeAssistant, geometry: object
) -> None:
    broken = _card("BROKEN")
    if geometry == "missing":
        del broken["geometry"]
    else:
        broken["geometry"] = geometry
    loaded = await _load(
        hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(broken, _emergency(covering=True)))
    )

    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.complete() is False


@pytest.mark.parametrize("junk", [None, "text", 7, []])
async def test_non_record_entry_is_skipped_and_incomplete(
    hass: HomeAssistant, junk: object
) -> None:
    feed = _feed(_emergency(covering=True))
    feed["emergencies"].append(junk)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.complete() is False


@pytest.mark.parametrize(
    ("block", "key"),
    [
        ("alertLevelInfoPrepared", "text"),
        ("alertLevelInfoPrepared", "level"),
        ("eventLabelPrepared", "labelText"),
    ],
)
async def test_wrongly_typed_field_keeps_the_record(
    hass: HomeAssistant, block: str, key: str
) -> None:
    broken = _emergency(covering=True)
    broken[block][key] = 5
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(broken)))

    assert loaded.binary("inside_polygon") == "on"
    assert loaded.complete() is False


def _with_features(*cards: dict[str, Any], tier_on: int, geometry: bool = True) -> dict[str, Any]:
    """Build a feed whose tier exists only on one feature."""
    feed = _feed(*cards)
    for feature, card in zip(feed["features"], feed["emergencies"], strict=True):
        if geometry:
            feature["geometry"] = {**card["geometry"], "crs": {"type": "name"}}
    feed["features"][tier_on]["properties"].update(alertLevel="Emergency", alertType="warning")
    return feed


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("covering_tier", ORDERS)
async def test_feature_only_tier_follows_its_own_geometry(
    hass: HomeAssistant, reverse: bool, covering_tier: bool
) -> None:
    feed = _with_features(
        _card(covering=True, centre=FAR, source="Polygon Agency"),
        _card(centre=FAR if covering_tier else NEAR, source="Point Agency"),
        tier_on=0 if covering_tier else 1,
    )
    if reverse:
        feed["features"].reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.binary("emergency_warning") == "on"
    attrs = loaded.sensor("warning_state").attributes
    expected = "Emergency Warning" if covering_tier else None
    assert attrs["inside_official_warning_tier"] == expected
    marker = loaded.markers()[0].attributes
    assert marker["agency"] == marker["source_name"]
    assert marker["agency"] == ("Polygon Agency" if covering_tier else "Point Agency")


@pytest.mark.parametrize("reverse", ORDERS)
async def test_feature_tier_is_matched_by_agency_without_geometry(
    hass: HomeAssistant, reverse: bool
) -> None:
    feed = _with_features(
        _card(source="First Agency"),
        _card(source="Second Agency"),
        tier_on=1,
        geometry=False,
    )
    if reverse:
        feed["features"].reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.binary("emergency_warning") == "on"
    listed = loaded.sensor("incidents_total").attributes["incidents"]
    assert [i["source"] for i in listed] == ["Second Agency"]


@pytest.mark.parametrize("reverse", ORDERS)
async def test_unverifiable_feature_tier_is_not_guessed(hass: HomeAssistant, reverse: bool) -> None:
    feed = _with_features(_card(), _card(centre=FAR), tier_on=0, geometry=False)
    if reverse:
        feed["features"].reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.binary("emergency_warning") == "unavailable"
    assert loaded.complete() is False
    assert loaded.markers()[0].attributes["official_warning_tier"] is None


def test_one_feature_is_not_shared_between_different_records() -> None:
    cards = [_card(covering=True), _card(), _card(centre=FAR)]
    features = readable_features(_with_features(_card(centre=(1.0, 1.0)), tier_on=0)["features"])[0]

    joined, ambiguous = join_features(cards, features)

    assert ambiguous is True
    assert all("alertLevel" not in f["properties"] for f in joined)


def test_unreadable_feature_list_and_geometry() -> None:
    assert readable_features("junk") == ([], True)
    card = _card()
    card["geometry"] = "junk"
    features = readable_features(_feed(card, _card())["features"])[0]

    joined, ambiguous = join_features([card, _card()], features)

    assert len(joined) == 2
    assert ambiguous is False


@pytest.mark.parametrize(
    "kind",
    [
        "no_icon",
        "feature_null",
        "properties_null",
        "nested_no_text",
        "region_text",
        "org_number",
        "feature_id_list",
        "card_id_list",
    ],
)
async def test_malformed_neighbour_record_is_isolated(hass: HomeAssistant, kind: str) -> None:
    broken = _card("BROKEN")
    feed = _feed(broken, _emergency(covering=True))
    if kind == "no_icon":
        del broken["eventLabelPrepared"]["icon"]
    elif kind == "feature_null":
        feed["features"].insert(0, None)
    elif kind == "properties_null":
        feed["features"][0]["properties"] = None
    elif kind == "nested_no_text":
        feed["features"][0]["properties"]["alertLevelInfoPrepared"] = {"level": "minor"}
    elif kind == "region_text":
        feed["features"][0]["properties"]["affectedAbcRegion"] = "sydney"
    elif kind == "org_number":
        feed["features"][0]["properties"]["orgName"] = 5
    elif kind == "feature_id_list":
        feed["features"][0]["id"] = ["BROKEN"]
    else:
        broken["id"] = ["BROKEN"]
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.complete() is False


@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("reverse", ORDERS)
async def test_partial_feed_never_moves_a_nearby_tier_onto_coverage(
    hass: HomeAssistant, mode: str, reverse: bool
) -> None:
    loaded = await _load(
        hass, mode, _by_state(nsw=_feed(_advice(covering=True, source="Advice Agency")))
    )
    changed = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    cards = [_emergency(source="Emergency Agency"), _card(centre=FAR)]
    if reverse:
        cards.reverse()

    await loaded.refresh(_by_state(nsw=_feed(*cards), vic=ABCEmergencyConnectionError("synthetic")))

    assert loaded.binary("emergency_warning") == "on"
    assert loaded.binary("inside_emergency_warning") != "on"
    inside = loaded.get("binary_sensor", "inside_polygon").attributes["incidents"]
    assert [(i["official_warning_tier"], i["source"]) for i in inside] == [
        ("Advice", "Advice Agency")
    ]
    assert not changed


async def test_persistent_conflict_keeps_positives_and_poll_health(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed()))
    first = loaded.sensor("last_successful_feed_check").state
    feed = _by_state(
        nsw=_feed(_advice(status="Going"), _advice(status="Safe"), _emergency(incident_id="NEW"))
    )

    freezer.tick(timedelta(minutes=10))
    await loaded.refresh(feed)

    assert loaded.sensor("warning_state").state == "nearby"
    assert loaded.sensor("warning_state").attributes["feed_complete"] is False
    assert loaded.binary("emergency_warning") == "on"
    assert loaded.sensor("last_successful_feed_check").state > first


@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_partial_feed_keeps_the_missing_feeds_higher_nearby_record(
    hass: HomeAssistant, mode: str
) -> None:
    low = _feed(_advice(source="Advice Agency"))
    high = _feed(_emergency(source="Emergency Agency", centre=(146.95, -36.09)), state="vic")
    loaded = await _load(hass, mode, _by_state(nsw=low, vic=high))
    assert loaded.binary("emergency_warning") == "on"

    await loaded.refresh(_by_state(nsw=low, vic=ABCEmergencyConnectionError("synthetic")))

    assert loaded.binary("emergency_warning") == "on"
    listed = loaded.sensor("incidents_total").attributes["incidents"]
    assert [(i["official_warning_tier"], i["source"]) for i in listed] == [
        ("Emergency Warning", "Emergency Agency")
    ]
    record = loaded.sensor("nearest_incident").attributes["notification_incident"]
    assert record["official_warning_tier"] == "Emergency Warning"


@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_no_de_escalation_while_the_copies_disagree(hass: HomeAssistant, mode: str) -> None:
    covering = _emergency(covering=True, source="Covering Agency")
    loaded = await _load(hass, mode, _by_state(nsw=_feed(covering)))
    changed = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    conflict = _by_state(
        nsw=_feed(
            _advice(covering=True, source="Covering Agency"),
            _emergency(source="Emergency Agency"),
        )
    )

    await loaded.refresh(conflict)
    await loaded.refresh(conflict)

    assert not changed
    assert loaded.binary("emergency_warning") == "on"
    assert loaded.binary("inside_emergency_warning") != "off"

    # Once the copies agree, the lower tier is reported.
    await loaded.refresh(_by_state(nsw=_feed(_advice(covering=True, source="Covering Agency"))))

    assert [(e.data["previous_alert_text"], e.data["new_alert_text"]) for e in changed] == [
        ("Emergency Warning", "Advice")
    ]
