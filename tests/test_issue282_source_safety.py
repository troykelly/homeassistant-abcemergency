"""Issue #282: source freshness and conflicting duplicate IDs stay safe.

Each test loads the integration in Home Assistant with synthetic feeds only.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_mock_service,
)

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
from custom_components.abcemergency.sources import (
    join_features,
    readable_features,
    readable_geometry,
)
from tests.test_blueprint_notifications import _automation_from_blueprint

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
        "incidentsNumber": len({c["id"] for c in cards}),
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
        if self.entry.data[CONF_INSTANCE_TYPE] == INSTANCE_TYPE_STATE:
            # State entries have no warning_state sensor.
            return bool(self.hass.data[DOMAIN][self.entry.entry_id].data.feed_complete)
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
    feeds = _feeds(
        _advice(updated=older.isoformat()), _advice(updated=newer.isoformat()), layout, False
    )

    loaded = await _load(hass, INSTANCE_TYPE_ZONE, feeds)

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
    assert [e.data["incident_id"] for e in exited] == ["OLD"]

    await loaded.refresh(_by_state(nsw=_feed(_advice())))

    assert [e.data["incident_id"] for e in exited] == ["OLD"]  # not repeated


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
    assert readable_features("junk") == ([], frozenset(), True, False)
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


def _other_record_feature(**properties: Any) -> dict[str, Any]:
    """A feature of the same ID that describes a distant record of agency B."""
    return {
        "id": "DUP",
        "geometry": {"type": "Point", "coordinates": list(FAR)},
        "properties": {"state": "nsw", "orgName": "Agency B", **properties},
    }


@pytest.mark.parametrize(
    "properties",
    [
        {"alertLevel": "Emergency", "alertType": "warning"},
        {"state": "vic"},
        {"alertLevel": "Emergency", "alertType": "warning", "state": "vic"},
    ],
)
async def test_single_feature_of_another_record_is_not_joined(
    hass: HomeAssistant, properties: dict[str, Any]
) -> None:
    card = _card(covering=True, source="Agency A")
    feed = _feed(card)
    feed["features"] = [_other_record_feature(**properties)]
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    marker = loaded.markers()[0].attributes
    assert marker["official_warning_tier"] is None
    assert marker.get("source_name") != "Agency B"
    assert loaded.binary("inside_polygon") == "on"
    assert loaded.complete() is False


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mismatch", ["agency", "geometry"])
async def test_tier_needs_both_geometry_and_agency(
    hass: HomeAssistant, reverse: bool, mismatch: str
) -> None:
    card = _card(covering=True, source="Agency A")
    feed = _feed(card)
    feed["features"][0]["geometry"] = card["geometry"]
    wrong = _other_record_feature(alertLevel="Emergency", alertType="warning")
    if mismatch == "agency":
        wrong["geometry"] = card["geometry"]
    else:
        wrong["properties"]["orgName"] = "Agency A"
    feed["features"].append(wrong)
    if reverse:
        feed["features"].reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.markers()[0].attributes["official_warning_tier"] is None
    assert loaded.complete() is False


@pytest.mark.parametrize("reverse", ORDERS)
async def test_feature_with_two_ids_cannot_exclude_a_covering_emergency(
    hass: HomeAssistant, reverse: bool
) -> None:
    feed = _feed(_emergency(covering=True), _card("OTHER"))
    feed["features"][0]["properties"].update(id="SOMETHING-ELSE", state="vic")
    if reverse:
        feed["features"].reverse()
        feed["emergencies"].reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.complete() is False


@pytest.mark.parametrize("reverse", ORDERS)
async def test_conflicting_state_tags_keep_the_covering_record(
    hass: HomeAssistant, reverse: bool
) -> None:
    covering = _emergency(covering=True, source="Agency A")
    feed = _feed(covering)
    feed["features"] = [_other_record_feature(state="nsw"), _other_record_feature(state="vic")]
    feed["features"][0]["geometry"] = covering["geometry"]
    feed["features"][0]["properties"].update(orgName="Agency A", state="vic")
    feed["features"][1]["properties"]["state"] = "nsw"
    if reverse:
        feed["features"].reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.binary("inside_emergency_warning") == "on"


async def test_incident_marker_against_card_tier_is_not_complete(hass: HomeAssistant) -> None:
    feed = _feed(_emergency(covering=True))
    feed["features"][0]["properties"]["alertType"] = "incident"
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.complete() is False
    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.sensor("warning_state").state == "inside"


BAD_POINTS = (["x", -36.08], [None, -36.08], [float("nan"), 1.0], [True, 1.0], [10**400, 1.0], "xy")


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("point", BAD_POINTS, ids=range(len(BAD_POINTS)))
@pytest.mark.parametrize("shape", ["point", "polygon", "multipolygon", "nested_point"])
async def test_bad_coordinates_are_isolated(
    hass: HomeAssistant, reverse: bool, point: object, shape: str
) -> None:
    broken = _card("BROKEN")
    ring = [point, [147.0, -36.0], [147.0, -36.2], point]
    broken["geometry"] = {
        "point": {"type": "Point", "coordinates": point},
        "polygon": {"type": "Polygon", "coordinates": [ring]},
        "multipolygon": {"type": "MultiPolygon", "coordinates": [[ring]]},
        "nested_point": {
            "type": "GeometryCollection",
            "geometries": [{"type": "Point", "coordinates": point}],
        },
    }[shape]
    cards = [broken, _emergency(covering=True)]
    if reverse:
        cards.reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(*cards)))

    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.complete() is False


async def test_bad_centre_point_keeps_the_covering_polygon(hass: HomeAssistant) -> None:
    card = _emergency(covering=True)
    card["geometry"]["geometries"][0]["coordinates"] = ["x", "y"]
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(card)))

    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.complete() is False


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("stamp", ["9999-12-31T23:59:59-23:00", "0001-01-01T00:00:00+23:00"])
async def test_overflowing_time_is_unknown_not_fatal(
    hass: HomeAssistant, reverse: bool, stamp: str
) -> None:
    cards = [_card("OLD", updated=stamp), _emergency(covering=True, updated=stamp)]
    if reverse:
        cards.reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(*cards)))

    assert loaded.binary("inside_emergency_warning") == "on"
    assert {m.attributes["warning_freshness"] for m in loaded.markers()} == {"unknown"}


@pytest.mark.parametrize("value", [None, "junk", 7])
async def test_emergencies_that_are_not_a_list_fail_no_entity(
    hass: HomeAssistant, value: object
) -> None:
    feed = _feed()
    feed["emergencies"] = value
    loaded = await _load(
        hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed, vic=_feed(_emergency(), state="vic"))
    )

    assert loaded.binary("emergency_warning") == "on"
    assert loaded.complete() is False


@pytest.mark.parametrize("reverse", ORDERS)
async def test_persistent_ambiguous_join_keeps_positives_and_poll_health(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, reverse: bool
) -> None:
    feed = _feed(_card(covering=False), _emergency(incident_id="NEW"))
    feed["features"][0:1] = [_other_record_feature(alertLevel="Emergency", alertType="warning")]
    if reverse:
        feed["features"].reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed()))
    first = loaded.sensor("last_successful_feed_check").state

    freezer.tick(timedelta(minutes=10))
    await loaded.refresh(_by_state(nsw=feed))

    assert loaded.complete() is False
    assert loaded.binary("emergency_warning") == "on"
    assert loaded.sensor("warning_state").state == "nearby"
    assert loaded.sensor("last_successful_feed_check").state > first


@pytest.mark.parametrize("reverse", ORDERS)
async def test_warning_state_nearby_survives_an_ambiguous_join(
    hass: HomeAssistant, reverse: bool
) -> None:
    feed = _feed(_card(), _card("NEW", tier="Emergency", hazard="extreme"))
    feed["features"][0:1] = [_other_record_feature(alertLevel="Emergency", alertType="warning")]
    if reverse:
        feed["emergencies"].reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.sensor("warning_state").state == "nearby"


@pytest.mark.parametrize("reverse", ORDERS)
async def test_state_of_another_record_cannot_exclude_a_covering_card(
    hass: HomeAssistant, reverse: bool
) -> None:
    covering = _emergency(covering=True, source="Agency A")
    other = _card(centre=FAR, source="Agency B")
    feed = _feed(covering, other)
    own, theirs = feed["features"]
    own["geometry"] = covering["geometry"]
    del own["properties"]["state"]
    theirs["geometry"] = other["geometry"]
    theirs["properties"]["state"] = "vic"
    if reverse:
        feed["emergencies"].reverse()
        feed["features"].reverse()
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.complete() is False


async def test_two_id_feature_cannot_de_escalate_a_covering_record(hass: HomeAssistant) -> None:
    def feed() -> dict[str, Any]:
        value = _feed(_card(covering=True))
        value["features"][0]["properties"].update(alertLevel="Emergency", alertType="warning")
        return value

    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed()))
    assert loaded.binary("inside_emergency_warning") == "on"
    changed = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    broken = feed()
    broken["features"][0]["properties"]["id"] = "SOMETHING-ELSE"
    await loaded.refresh(_by_state(nsw=broken))

    assert not changed
    assert loaded.complete() is False


@pytest.mark.parametrize(
    ("geometry", "kept"),
    [
        ({"type": "MultiPolygon", "coordinates": "x"}, None),
        ({"type": "GeometryCollection", "geometries": "x"}, None),
        ({"type": "Point", "coordinates": [1.0]}, None),
    ],
)
def test_unreadable_geometry_containers_are_dropped(geometry: object, kept: object) -> None:
    assert readable_geometry(geometry) == (kept, True)


@pytest.mark.parametrize(
    ("card_shape", "feature_shape", "tier"),
    [
        ("point", "near_point", "Emergency Warning"),
        ("point", "far_point", None),
        ("multi", "polygon", "Emergency Warning"),
        ("broken", "polygon", None),
        ("polygon", "near_point", "Emergency Warning"),
        ("inner_point", "polygon", "Emergency Warning"),
    ],
)
def test_feature_place_must_agree_with_the_card(
    card_shape: str, feature_shape: str, tier: str | None
) -> None:
    ring = [_square(LON, LAT)]
    shapes: dict[str, Any] = {
        "point": {"type": "Point", "coordinates": list(NEAR)},
        "near_point": {"type": "Point", "coordinates": [NEAR[0] + 0.001, NEAR[1]]},
        "inner_point": {"type": "Point", "coordinates": [LON, LAT]},
        "far_point": {"type": "Point", "coordinates": list(FAR)},
        "polygon": {"type": "Polygon", "coordinates": ring},
        "multi": {"type": "MultiPolygon", "coordinates": [ring]},
        "broken": {"type": "GeometryCollection", "geometries": ["x"]},
    }
    if card_shape == "polygon":
        shapes["near_point"]["coordinates"] = [LON, LAT]
    card = _card()
    card["geometry"] = shapes[card_shape]
    feature = {
        "id": "DUP",
        "geometry": shapes[feature_shape],
        "properties": {"alertLevel": "Emergency"},
    }
    joined, disputed = join_features(cast(Any, [card]), cast(Any, [feature]))

    assert joined[0]["properties"].get("alertLevel") == ("Emergency" if tier else None)
    assert disputed is (tier is None)


async def test_id_alone_does_not_give_a_feature_tier(hass: HomeAssistant) -> None:
    feed = _feed(_card(covering=True))
    feed["features"] = [{"id": "DUP", "properties": {"alertLevel": "Emergency"}}]
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.markers()[0].attributes["official_warning_tier"] is None
    assert loaded.complete() is False


@pytest.mark.parametrize("mode", [INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON])
async def test_losing_a_feature_tier_is_not_a_clear(hass: HomeAssistant, mode: str) -> None:
    good = _with_features(_card(covering=True), tier_on=0)
    loaded = await _load(hass, mode, _by_state(nsw=good))
    assert loaded.binary("inside_emergency_warning") == "on"
    changed = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    moved = _with_features(_card(covering=True), tier_on=0)
    moved["features"][0]["geometry"] = {"type": "Point", "coordinates": list(FAR)}
    await loaded.refresh(_by_state(nsw=moved))

    assert loaded.binary("inside_emergency_warning") == "unavailable"
    assert loaded.binary("inside_polygon") == "on"
    assert loaded.sensor("warning_state").state == "inside"
    assert not changed
    assert not exited


async def test_agency_spelling_without_a_dropped_tier_stays_complete(
    hass: HomeAssistant,
) -> None:
    card = _card(covering=True, source="Australian Government Bureau of Meteorology")
    feed = _feed(card)
    feed["features"][0]["geometry"] = card["geometry"]
    feed["features"][0]["properties"].update(orgName="Bureau of Meteorology", alertType="warning")
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.complete() is True


MODES = [INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON, INSTANCE_TYPE_STATE]


def _mapped(card: dict[str, Any], **properties: Any) -> dict[str, Any]:
    """A map entry of this card's ID, place and agency, with changes."""
    return {
        "id": card["id"],
        "geometry": card["geometry"],
        "properties": {"state": "nsw", "orgName": card["cardBody"]["source"], **properties},
    }


def _with_map(card: dict[str, Any], entry: dict[str, Any], reverse: bool) -> dict[str, Any]:
    feed = _feed(card, _card("OTHER"))
    feed["features"][0] = entry
    if reverse:
        feed["emergencies"].reverse()
        feed["features"].reverse()
    return feed


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    "change",
    [
        {"orgName": "Agency B", "state": "vic"},
        {"state": "unknown"},
        {"state": "VICTORIA"},
    ],
    ids=["other_agency_vic", "unknown_state", "state_name"],
)
async def test_unverified_state_never_removes_a_covering_card(
    hass: HomeAssistant, reverse: bool, mode: str, change: dict[str, str]
) -> None:
    card = _emergency(covering=True, source="Agency A")
    good = _feed(card, _card("OTHER"))
    loaded = await _load(hass, mode, _by_state(nsw=good))
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    bad = _with_map(card, _mapped(card, **change), reverse)
    await loaded.refresh(_by_state(nsw=bad))

    assert loaded.binary("emergency_warning") == "on"
    assert loaded.complete() is False
    assert not exited


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mode", MODES)
async def test_incident_marker_keeps_the_stated_card_tier(
    hass: HomeAssistant, reverse: bool, mode: str
) -> None:
    card = _emergency(covering=True)
    feed = _with_map(card, _mapped(card, alertType="incident"), reverse)
    loaded = await _load(hass, mode, _by_state(nsw=feed))

    assert loaded.binary("emergency_warning") == "on"
    assert loaded.complete() is False


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("stated", ORDERS)
async def test_map_point_inside_the_card_area_is_the_same_record(
    hass: HomeAssistant, reverse: bool, mode: str, stated: bool
) -> None:
    card = (_emergency if stated else _card)(covering=True)
    entry = _mapped(card, alertLevel="Emergency", alertType="warning")
    entry["geometry"] = {"type": "Point", "coordinates": [NEAR[0] + 0.035, NEAR[1]]}
    loaded = await _load(hass, mode, _by_state(nsw=_with_map(card, entry, reverse)))

    assert loaded.binary("emergency_warning") == "on"
    assert loaded.complete() is True


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("kind", ["hole", "moved_vertex"])
async def test_a_different_area_with_the_same_bounds_gives_no_tier(
    hass: HomeAssistant, reverse: bool, mode: str, kind: str
) -> None:
    card = _card(covering=True)
    ring = _square(LON, LAT)
    if kind == "hole":
        rings = [ring, _square(LON, LAT, 0.10)[::-1]]
    else:
        rings = [[ring[0], ring[1], [LON, LAT], *ring[3:]]]
    entry = _mapped(card, alertLevel="Emergency", alertType="warning")
    entry["geometry"] = {"type": "Polygon", "coordinates": rings}
    loaded = await _load(hass, mode, _by_state(nsw=_with_map(card, entry, reverse)))

    assert loaded.binary("emergency_warning") == "unavailable"
    assert loaded.complete() is False


@pytest.mark.parametrize("reverse", ORDERS)
async def test_same_area_written_differently_is_the_same_record(
    hass: HomeAssistant, reverse: bool
) -> None:
    card = _card(covering=True)
    ring = _square(LON, LAT)[:-1]
    ring = [*ring[2:], *ring[:2]][::-1]
    entry = _mapped(card, alertLevel="Emergency", alertType="warning")
    entry["geometry"] = {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_with_map(card, entry, reverse)))

    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.complete() is True


async def test_longer_agency_name_is_the_same_agency(hass: HomeAssistant) -> None:
    card = _card(covering=True, source="Australian Government Bureau of Meteorology")
    entry = _mapped(card, alertLevel="Emergency", alertType="warning")
    entry["properties"]["orgName"] = "Bureau of Meteorology"
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_with_map(card, entry, False)))

    assert loaded.binary("inside_emergency_warning") == "on"
    assert loaded.complete() is True


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mode", MODES)
async def test_an_id_alone_never_removes_a_covering_card(
    hass: HomeAssistant, reverse: bool, mode: str
) -> None:
    card = _emergency(covering=True)
    entry = {"id": card["id"], "properties": {"state": "vic"}}
    loaded = await _load(hass, mode, _by_state(nsw=_with_map(card, entry, reverse)))

    assert loaded.binary("emergency_warning") == "on"
    assert loaded.complete() is False


async def test_a_map_only_tier_under_an_incident_type_is_disputed(hass: HomeAssistant) -> None:
    card = _card(covering=True)
    entry = _mapped(card, alertLevel="Emergency", alertType="incident")
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_with_map(card, entry, False)))

    assert loaded.binary("emergency_warning") == "unavailable"
    assert loaded.complete() is False


def test_an_unbuildable_area_proves_no_place() -> None:
    card = _card(covering=True)
    entry = _mapped(card, alertLevel="Emergency")
    short_ring = [[[LON, LAT], [LON + 1, LAT]]]
    entry["geometry"] = {"type": "Polygon", "coordinates": short_ring}
    joined, disputed = join_features(cast(Any, [card]), cast(Any, [entry]))

    assert "alertLevel" not in joined[0]["properties"]
    assert disputed

    no_shape = _card()
    del no_shape["geometry"]
    joined, _ = join_features(cast(Any, [no_shape]), cast(Any, [_mapped(card, areaDesc="A")]))
    assert joined[0]["properties"]["areaDesc"] == "A"


def _emergency_marker(loaded: _Loaded) -> Any:
    return next(
        m.attributes
        for m in loaded.markers()
        if m.attributes.get("official_warning_tier") == "Emergency Warning"
    )


def _redundant_ring() -> list[list[float]]:
    """The covering square with one extra point on an edge."""
    ring = _square(LON, LAT)
    return [ring[0], [LON, ring[0][1]], *ring[1:]]


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("state", ["nsw", "vic"])
async def test_another_agency_at_the_same_place_supplies_nothing(
    hass: HomeAssistant, reverse: bool, state: str
) -> None:
    card = _emergency(covering=True, source="Agency A")
    entry = _mapped(
        card,
        state=state,
        orgName="Agency B",
        orgWeb="https://agency-b.invalid",
        areaDesc="Unrelated Place B",
        textSummary="Instructions for B",
    )
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_with_map(card, entry, reverse)))

    marker = _emergency_marker(loaded)
    shown = str(dict(marker))
    assert "Agency B" not in shown and "agency-b" not in shown
    assert "Unrelated Place B" not in shown and "Instructions for B" not in shown
    assert loaded.binary("inside_emergency_warning") == "on"
    # The vic tag cannot be verified, so the record is kept and flagged.
    assert loaded.complete() is (state == "nsw")


@pytest.mark.parametrize("reverse", ORDERS)
async def test_an_id_alone_supplies_no_area(hass: HomeAssistant, reverse: bool) -> None:
    card = _emergency(covering=True)
    entry = {"id": card["id"], "properties": {"state": "nsw", "areaDesc": "Other area"}}
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_with_map(card, entry, reverse)))

    assert _emergency_marker(loaded).get("area_description") != "Other area"


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mode", MODES)
async def test_an_area_with_an_extra_edge_point_is_the_same_area(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, reverse: bool, mode: str
) -> None:
    card = _card(covering=True)
    entry = _mapped(card, alertLevel="Emergency", alertType="warning")
    entry["geometry"] = {"type": "Polygon", "coordinates": [_redundant_ring()]}
    loaded = await _load(hass, mode, _by_state(nsw=_feed()))
    for _ in range(2):
        freezer.tick(timedelta(minutes=5))
        await loaded.refresh(_by_state(nsw=_with_map(card, entry, reverse)))
        assert loaded.complete() is True
        assert loaded.binary("emergency_warning") == "on"


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize(
    ("geometry", "expected"),
    [
        ({"type": "Point", "coordinates": [LON - 0.2, LAT]}, True),
        ({"type": "Point", "coordinates": [NEAR[0] + 0.0019, NEAR[1]]}, True),
    ],
    ids=["on_boundary", "about_170_m"],
)
async def test_a_covered_or_adjacent_point_is_the_same_place(
    hass: HomeAssistant, reverse: bool, geometry: dict[str, Any], expected: bool
) -> None:
    card = _card(covering=geometry["coordinates"][1] == LAT)
    entry = _mapped(card, alertLevel="Emergency", alertType="warning")
    entry["geometry"] = geometry
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_with_map(card, entry, reverse)))

    assert loaded.complete() is expected
    assert loaded.binary("emergency_warning") == "on"


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("kind", ["point_in_hole", "over_200_m", "unbuildable", "bowtie"])
async def test_an_unproven_place_gives_no_tier(
    hass: HomeAssistant, reverse: bool, kind: str
) -> None:
    card = _card(covering=kind != "over_200_m")
    entry = _mapped(card, alertLevel="Emergency", alertType="warning")
    if kind == "point_in_hole":
        card = _card(covering=True, centre=(LON + 0.1, LAT))
        card["geometry"]["geometries"][1]["coordinates"].append(_square(LON + 0.1, LAT, 0.04))
        entry["geometry"] = {"type": "Point", "coordinates": [LON + 0.101, LAT]}
    elif kind == "over_200_m":
        entry["geometry"] = {
            "type": "Point",
            "coordinates": [NEAR[0] + 0.00195, NEAR[1] + 0.00195],
        }
    else:
        ring = [[LON, LAT], [LON + 1, LAT]]
        if kind == "bowtie":
            ring = [*ring, [LON, LAT + 1], [LON + 1, LAT + 1], [LON, LAT]]
        entry["geometry"] = {"type": "Polygon", "coordinates": [ring]}
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_with_map(card, entry, reverse)))

    assert loaded.binary("emergency_warning") == "unavailable"
    assert loaded.complete() is False


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("kind", ["unknown_copy", "no_state_copy", "bad_point", "two_ids"])
async def test_unresolved_state_evidence_never_clears(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, reverse: bool, mode: str, kind: str
) -> None:
    card = _emergency(covering=True, source="Agency A")
    loaded = await _load(hass, mode, _by_state(nsw=_feed(card)))
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    checked = None if mode == INSTANCE_TYPE_STATE else loaded.sensor("last_successful_feed_check")
    entries = [_mapped(card, state="vic")]
    if kind == "unknown_copy":
        entries.append(_mapped(card, state="unknown"))
    elif kind == "no_state_copy":
        entries.append(_mapped(card))
        del entries[1]["properties"]["state"]
    elif kind == "bad_point":
        entries[0]["geometry"] = {"type": "Point", "coordinates": ["bad", LAT]}
    else:
        entries[0]["properties"]["id"] = "SOMETHING-ELSE"
        entries.append(_mapped(_card("OTHER")))
    feed = _feed(card)
    feed["features"] = entries[::-1] if reverse else entries
    freezer.tick(timedelta(minutes=5))
    await loaded.refresh(_by_state(nsw=feed))

    assert loaded.binary("emergency_warning") == "on"
    assert loaded.complete() is False
    assert not exited
    if checked is not None and kind in ("unknown_copy", "bad_point"):
        assert loaded.sensor("last_successful_feed_check").state == checked.state


@pytest.mark.parametrize("reverse", ORDERS)
async def test_verified_entries_of_another_state_still_filter(
    hass: HomeAssistant, reverse: bool
) -> None:
    card, other = _emergency(covering=True), _card("OTHER")
    feed = _with_map(card, _mapped(card, state="vic"), reverse)
    loaded = await _load(hass, INSTANCE_TYPE_STATE, _by_state(nsw=feed))

    assert loaded.binary("emergency_warning") == "off"
    assert loaded.complete() is True
    assert other["id"] == "OTHER"


@pytest.mark.parametrize("reverse", ORDERS)
async def test_an_area_in_adjacent_parts_is_judged_by_its_union(
    hass: HomeAssistant, reverse: bool
) -> None:
    card = _card(covering=True)
    west = [
        [LON - 0.2, LAT - 0.2],
        [LON, LAT - 0.2],
        [LON, LAT + 0.2],
        [LON - 0.2, LAT + 0.2],
        [LON - 0.2, LAT - 0.2],
    ]
    east = [[x + 0.2, y] for x, y in west]
    card["geometry"]["geometries"][1] = {"type": "MultiPolygon", "coordinates": [[west], [east]]}
    entry = _mapped(card, alertLevel="Emergency", alertType="warning")
    entry["geometry"] = {"type": "Point", "coordinates": [LON, LAT]}
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_with_map(card, entry, reverse)))

    assert loaded.complete() is True
    assert loaded.binary("emergency_warning") == "on"


def _bowtie() -> dict[str, Any]:
    a, b, c, d, _ = _square(LON, LAT)
    return {"type": "Polygon", "coordinates": [[a, c, b, d, a]]}


def _rewritten(ring: list[list[float]]) -> list[list[float]]:
    """The same ring with the other winding and another start point."""
    other = ring[-2::-1]
    return [*other[1:], other[0], other[1]]


def _raw(cards: list[dict[str, Any]], entries: list[dict[str, Any]], reverse: bool) -> Any:
    feed = _feed(*cards)
    feed["features"] = list(entries)
    if reverse:
        feed["features"].reverse()
        feed["emergencies"].reverse()
    return _by_state(nsw=feed)


@pytest.mark.parametrize("reverse", ORDERS)
async def test_an_identical_invalid_area_proves_nothing(hass: HomeAssistant, reverse: bool) -> None:
    card = _card(covering=True)
    card["geometry"]["geometries"][1] = _bowtie()
    entry = _mapped(card, alertLevel="Emergency", alertType="warning")
    other = _card("OTHER")
    loaded = await _load(
        hass, INSTANCE_TYPE_ZONE, _raw([card, other], [entry, _mapped(other)], reverse)
    )

    assert loaded.binary("emergency_warning") == "unavailable"
    assert loaded.binary("inside_emergency_warning") == "unavailable"
    assert loaded.complete() is False


@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_a_card_area_that_turns_invalid_is_not_a_clear(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mode: str
) -> None:
    old = _emergency(covering=True)
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    checked = loaded.sensor("last_successful_feed_check").state
    card = _emergency(covering=True)
    card["geometry"]["geometries"][1] = _bowtie()
    freezer.tick(timedelta(minutes=5))
    await loaded.refresh(_raw([card], [_mapped(card, state="vic")], False))

    assert loaded.complete() is False
    assert loaded.binary("inside_emergency_warning") != "off"
    assert not exited
    assert loaded.sensor("last_successful_feed_check").state == checked


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("has_id", ORDERS)
async def test_map_entry_without_a_card_is_not_a_clear(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    reverse: bool,
    mode: str,
    has_id: bool,
) -> None:
    old = _emergency(covering=True)
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    checked = loaded.sensor("last_successful_feed_check").state
    orphan = _mapped(old, alertLevel="Emergency", alertType="warning")
    if not has_id:
        del orphan["id"]
    freezer.tick(timedelta(minutes=5))
    await loaded.refresh(_raw([], [orphan], reverse))

    assert loaded.complete() is False
    assert loaded.binary("inside_emergency_warning") != "off"
    assert not exited
    assert loaded.sensor("last_successful_feed_check").state == checked


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mode", MODES)
async def test_equal_areas_of_two_agencies_share_no_unnamed_entry(
    hass: HomeAssistant, reverse: bool, mode: str
) -> None:
    first = _card(covering=True, source="Agency A", tier="Advice")
    second = _card(covering=True, source="Agency B")
    ring = _square(LON, LAT)
    first["geometry"] = {"type": "Polygon", "coordinates": [ring]}
    second["geometry"] = {"type": "Polygon", "coordinates": [_rewritten(ring)]}
    entry = _mapped(second, alertLevel="Emergency", alertType="warning", areaDesc="Only one")
    del entry["properties"]["orgName"]
    loaded = await _load(hass, mode, _raw([first, second], [entry], reverse))

    assert loaded.binary("emergency_warning") != "on"
    assert loaded.complete() is False
    assert all(m.attributes.get("area_description") is None for m in loaded.markers())


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_a_disagreement_holds_only_its_own_exit(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, reverse: bool, mode: str
) -> None:
    old = _emergency(covering=True)
    held = _emergency(incident_id="HELD", covering=True)
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old, held)))
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    moved = {"type": "Polygon", "coordinates": [_square(LON + 0.15, LAT, 0.04)]}
    contracted = _emergency(covering=True)
    contracted["geometry"]["geometries"][1] = moved
    disputed = _card("HELD", covering=True)
    disputed["geometry"]["geometries"][1] = moved
    gap = {"id": "HELD", "properties": {"state": "nsw", "alertLevel": "Emergency"}}
    feed = _raw([contracted, disputed], [_mapped(contracted), gap], reverse)

    for _ in range(3):
        freezer.tick(timedelta(minutes=5))
        await loaded.refresh(feed)

    assert loaded.complete() is False
    assert [event.data["incident_id"] for event in exited] == ["DUP"]


@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_an_unexplained_gap_holds_every_exit(hass: HomeAssistant, mode: str) -> None:
    loaded = await _load(hass, mode, _by_state(nsw=_feed(_emergency(covering=True))))
    exited = async_capture_events(hass, "abc_emergency_exited_polygon")
    contracted = _emergency(covering=True)
    contracted["geometry"]["geometries"][1] = {
        "type": "Polygon",
        "coordinates": [_square(LON + 0.15, LAT, 0.04)],
    }
    orphan = {"properties": {"state": "nsw"}}
    await loaded.refresh(_raw([contracted], [_mapped(contracted), orphan], False))

    assert loaded.complete() is False
    assert not exited


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "kind", ["empty-ring-set", "empty-multipolygon", "empty-nested-collection", "unknown-type"]
)
async def test_indeterminate_cover_does_not_exit(hass, freezer, reverse, kind):
    old = _emergency(covering=True)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(old)))
    successful = loaded.sensor("last_successful_feed_check").state
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    current = deepcopy(old)
    current["geometry"]["geometries"][1] = {
        "empty-ring-set": {"type": "Polygon", "coordinates": []},
        "empty-multipolygon": {"type": "MultiPolygon", "coordinates": []},
        "empty-nested-collection": {"type": "GeometryCollection", "geometries": []},
        "unknown-type": {"type": "LinearRing", "coordinates": _square(LON, LAT)},
    }[kind]
    outsider = _card("OTHER")
    freezer.tick(timedelta(minutes=5))
    await loaded.refresh(_raw([current, outsider], [_mapped(current), _mapped(outsider)], reverse))
    outcome = (
        loaded.complete(),
        loaded.binary("inside_emergency_warning"),
        len(exits),
        loaded.sensor("last_successful_feed_check").state == successful,
    )
    assert outcome[0] is False and outcome[1] != "off" and outcome[2:] == (0, True), outcome


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "kind", ["feature-missing", "feature-nan", "card-missing-icon", "card-bowtie"]
)
async def test_known_record_uncertainty_does_not_pin_unrelated_verified_exit(hass, reverse, kind):
    old = _emergency(covering=True)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(old)))
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    contraction = deepcopy(old)
    contraction["geometry"]["geometries"][1]["coordinates"] = [_square(LON + 0.15, LAT, 0.04)]
    other = _card("OTHER", covering=True)
    entry = _mapped(other)
    if kind == "feature-nan":
        entry["geometry"] = {"type": "Point", "coordinates": [LON, float("nan")]}
    elif kind == "card-missing-icon":
        del other["eventLabelPrepared"]["icon"]
    elif kind == "card-bowtie":
        a, b, c, d, _ = _square(LON, LAT)
        other["geometry"]["geometries"][1]["coordinates"] = [[a, c, b, d, a]]
    entries = [] if kind == "feature-missing" else [entry]
    await loaded.refresh(_raw([contraction, other], [_mapped(contraction), *entries], reverse))
    assert not loaded.complete()
    assert [e.data["incident_id"] for e in exits] == [old["id"]]


@pytest.mark.parametrize("reverse", [False, True])
async def test_duplicate_geometryless_features_do_not_set_cardinality(hass, reverse):
    original = _advice(covering=True)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(original)))
    escalations = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    local = _card(covering=True)
    far = _card(centre=FAR)
    tier = _mapped(far, alertLevel="Emergency", alertType="warning")
    tier.pop("geometry")
    await loaded.refresh(_raw([local, far], [tier, deepcopy(tier)], reverse))
    outcome = (
        loaded.complete(),
        loaded.binary("inside_emergency_warning"),
        [(e.data["incident_id"], e.data.get("new_alert_level")) for e in escalations],
    )
    assert outcome[0:2] == (False, "unavailable") and not any(
        level == "extreme" for _, level in outcome[2]
    ), outcome


@pytest.mark.parametrize("mode", [INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON])
@pytest.mark.parametrize("kind", ["transport", "orphan-no-id", "count-gap"])
async def test_missing_records_cannot_prove_local_exit(hass, freezer, mode, kind):
    old = _emergency(covering=True)
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    successful = loaded.sensor("last_successful_feed_check").state
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    contraction = deepcopy(old)
    contraction["geometry"]["geometries"][1]["coordinates"] = [_square(LON + 0.15, LAT, 0.04)]
    feed = _feed(contraction) if kind != "count-gap" else _feed()
    other = _feed(state="vic")
    if kind == "transport":
        other = ABCEmergencyConnectionError("synthetic")
    elif kind == "orphan-no-id":
        f = _mapped(old, alertLevel="Emergency", alertType="warning")
        f.pop("id")
        feed["features"].append(f)
    else:
        feed["incidentsNumber"] = 1
        feed["stateCount"] = 1
    freezer.tick(timedelta(minutes=5))
    await loaded.refresh(_by_state(nsw=feed, vic=other))
    outcome = (
        loaded.complete(),
        loaded.binary("inside_emergency_warning"),
        len(exits),
        loaded.sensor("last_successful_feed_check").state == successful,
    )
    assert outcome == (False, "on", 0, True), outcome


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "kind", ["one-verified-tier", "two-inconsistent-tiers", "unknown-same-site-agency"]
)
async def test_stated_advice_does_not_make_critical_evidence_disappear(hass, reverse, kind):
    old = _emergency(covering=True)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(old)))
    changes = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    current = _advice(covering=True)
    companion = _card("OTHER")
    urgent = _mapped(current, alertLevel="Emergency", alertType="warning")
    maps = [urgent, _mapped(companion)]
    if kind == "two-inconsistent-tiers":
        maps.append(_mapped(current, alertLevel="Advice", alertType="warning"))
    elif kind == "unknown-same-site-agency":
        urgent["properties"]["orgName"] = "Another agency"
    await loaded.refresh(_raw([current, companion], maps, reverse))
    outcome = (
        loaded.complete(),
        loaded.binary("inside_emergency_warning"),
        [e.data.get("new_alert_level") for e in changes],
    )
    assert outcome[0] is False and outcome[1] != "off" and "moderate" not in outcome[2], outcome


@pytest.mark.parametrize("reverse", [False, True])
async def test_shared_unnamed_map_cannot_bind_to_two_agencies_across_states(hass, reverse):
    local = _card(covering=True, source="Covering Agency")
    other = _card(source="Point Agency")
    ambiguous = _mapped(other, alertLevel="Emergency", alertType="warning")
    ambiguous["properties"].pop("orgName")
    if reverse:
        local, other = other, local
    nsw, vic = _feed(local), _feed(other, state="vic")
    nsw["features"] = [deepcopy(ambiguous)]
    vic["features"] = [deepcopy(ambiguous)]
    vic["features"][0]["properties"]["state"] = "vic"
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=nsw, vic=vic))
    outcome = (
        loaded.complete(),
        loaded.binary("inside_emergency_warning"),
        loaded.sensor("warning_state").attributes,
    )
    assert outcome[0:2] == (False, "unavailable"), outcome


@pytest.mark.parametrize("reverse", [False, True])
async def test_conflicting_map_point_collection_does_not_give_tier(hass, reverse):
    card = _card(covering=True)
    unrelated = _card("OTHER")
    ambiguous = _mapped(card, alertLevel="Emergency", alertType="warning")
    ambiguous["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [LON, LAT]},
            {"type": "Point", "coordinates": list(FAR)},
        ],
    }
    if reverse:
        ambiguous["geometry"]["geometries"].reverse()
    loaded = await _load(
        hass, INSTANCE_TYPE_ZONE, _raw([card, unrelated], [ambiguous, _mapped(unrelated)], reverse)
    )
    outcome = loaded.complete(), loaded.binary("inside_emergency_warning")
    assert outcome == (False, "unavailable"), outcome


@pytest.mark.parametrize("mode", [INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON])
@pytest.mark.parametrize("partial", [False, True])
async def test_reused_id_does_not_escalate_the_other_agencys_warning(hass, mode, partial):
    local = _advice(covering=True, source="Old Agency")
    loaded = await _load(hass, mode, _by_state(nsw=_feed(local)))
    changes = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    update = _emergency(covering=True, source="New Agency")
    other = _feed(state="vic") if not partial else ABCEmergencyConnectionError("synthetic")
    await loaded.refresh(_by_state(nsw=_feed(update), vic=other))
    assert loaded.binary("inside_emergency_warning") == "on"
    assert not changes, [
        (e.data.get("source"), e.data.get("previous_alert_level"), e.data.get("new_alert_level"))
        for e in changes
    ]


@pytest.mark.parametrize("reverse", [False, True])
async def test_cancellation_cannot_mask_active_status_when_copies_retain_tier(
    hass, freezer, reverse
):
    active = _emergency(covering=True)
    freezer.tick(timedelta(minutes=1))
    cancelled = _emergency(covering=True, status="Cancelled")
    loaded = await _load(
        hass, INSTANCE_TYPE_ZONE, _raw([active, cancelled], [_mapped(active)], reverse)
    )
    assert loaded.binary("inside_emergency_warning") == "on"
    assert not loaded.complete()
    actual = loaded.markers()[0].attributes["status"]
    assert actual != "Cancelled", actual


def test_a_map_area_that_cannot_be_built_is_not_the_same_place() -> None:
    card = _card(covering=True)
    entry = _mapped(card, alertLevel="Emergency")
    entry["geometry"] = {"type": "Polygon", "coordinates": [[[LON, LAT]] * 2]}
    joined, disputed = join_features(cast(Any, [card]), cast(Any, [entry]))

    assert "alertLevel" not in joined[0]["properties"]
    assert disputed


@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_a_record_fault_cannot_prove_an_absent_warning_gone(
    hass: HomeAssistant, mode: str
) -> None:
    cleared = [_emergency(incident_id="GONE-1"), _emergency(incident_id="GONE-2")]
    other = _card("OTHER", centre=(NEAR[0] + 0.05, NEAR[1]))
    loaded = await _load(hass, mode, _by_state(nsw=_feed(*cleared, other)))
    broken = deepcopy(other)
    del broken["eventLabelPrepared"]["icon"]
    await loaded.refresh(_by_state(nsw=_feed(broken)))

    assert loaded.complete() is False
    assert loaded.sensor("incidents_nearby").state == "3"
    assert loaded.sensor("incidents_total").state == "3"
    listed = loaded.sensor("incidents_nearby").attributes["incidents"]
    assert {item["id"] for item in listed} == {"GONE-1", "GONE-2", "OTHER"}


@pytest.mark.parametrize("reverse", ORDERS)
async def test_two_verified_entries_with_different_tiers_give_none(
    hass: HomeAssistant, reverse: bool
) -> None:
    card = _card(covering=True)
    entries = [
        _mapped(card, alertLevel="Advice", alertType="warning"),
        _mapped(card, alertLevel="Watch and Act", alertType="warning"),
    ]
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _raw([card], entries, reverse))

    assert loaded.binary("emergency_warning") == "unavailable"
    assert loaded.complete() is False


def test_an_area_that_cannot_be_combined_proves_nothing() -> None:
    card = _card(covering=True)
    entry = _mapped(card, alertLevel="Emergency")
    entry["geometry"] = {"type": "Point", "coordinates": [LON, LAT]}
    with patch("custom_components.abcemergency.sources.unary_union", side_effect=ValueError):
        joined, disputed = join_features(cast(Any, [card]), cast(Any, [entry]))

    assert "alertLevel" not in joined[0]["properties"]
    assert disputed


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("mistake", ["truncated", "duplicate-padding", "state-count-only"])
async def test_counts_and_real_coverage(hass, freezer, reverse, mistake):
    old = _emergency(incident_id="LOCAL", covering=True)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(old)))
    success = loaded.sensor("last_successful_feed_check").state
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    other = _card("OTHER")
    peer = deepcopy(other) if mistake == "duplicate-padding" else _card("SECOND")
    feed = _feed(*(peer, other) if reverse else (other, peer))
    feed["incidentsNumber"] = 3 if mistake == "truncated" else 2
    feed["stateCount"] = 125
    freezer.tick(timedelta(minutes=5))
    await loaded.refresh(_by_state(nsw=feed))
    outcome = (
        loaded.complete(),
        loaded.binary("inside_emergency_warning"),
        len(exits),
        loaded.sensor("last_successful_feed_check").state == success,
    )
    if mistake == "state-count-only":
        assert outcome == (True, "off", 1, False), outcome
    else:
        assert outcome == (False, "on", 0, True), outcome


@pytest.mark.parametrize("reverse", [False, True])
async def test_valid_marker_for_different_agency_does_not_stain_peer(hass, reverse):
    local = _advice(incident_id="DUP", covering=True, source="Local Bureau")
    far = _card("DUP", centre=FAR, source="External Bureau")
    # Both are in the same search harvest, but a same-ID feature at the local site
    # cannot verify either record when it names the other agency.
    wrong = _mapped(local, orgName="External Bureau", alertLevel="Emergency", alertType="warning")
    outsider = _card("OTHER")
    loaded = await _load(
        hass,
        INSTANCE_TYPE_ZONE,
        _raw(
            [local, far, outsider],
            [_mapped(local), wrong, _mapped(far), _mapped(outsider)],
            reverse,
        ),
    )
    assert not loaded.complete()
    assert loaded.binary("inside_advice") == "on"
    assert loaded.binary("inside_emergency_warning") != "on"


@pytest.mark.parametrize("reverse", [False, True])
async def test_geometryless_map_cannot_prove_tier_across_records_of_same_agency(hass, reverse):
    old = _advice(covering=True)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(old)))
    escalations = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    local, far = _card(covering=True), _card(centre=FAR, source=" SYNTHETIC bureau ")
    nsw, vic = _feed(local), _feed(far, state="vic")
    urgent = _mapped(far, orgName="Synthetic Bureau", alertLevel="Emergency", alertType="warning")
    urgent.pop("geometry")
    nsw["features"] = [urgent]
    if reverse:
        nsw, vic = vic, nsw
        nsw["features"][0]["properties"]["state"] = "nsw"
        vic["features"][0]["properties"]["state"] = "vic"
    await loaded.refresh(_by_state(nsw=nsw, vic=vic))
    outcome = (
        loaded.complete(),
        loaded.binary("inside_emergency_warning"),
        [e.data.get("new_alert_level") for e in escalations],
    )
    assert outcome[0] is False and outcome[1] != "on" and "extreme" not in outcome[2], outcome


@pytest.mark.parametrize("reverse", [False, True])
async def test_reused_id_exit_uses_actual_exiting_record(hass, reverse):
    old = _emergency(incident_id="DUP", covering=True, source="Old Agency")
    old["headline"] = "Old agency local warning"
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(old)))
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    replacement = _advice(incident_id="DUP", source="New Agency")
    replacement["headline"] = "New agency unrelated incident"
    other = _card("OTHER")
    await loaded.refresh(
        _raw([replacement, other], [_mapped(replacement), _mapped(other)], reverse)
    )
    assert loaded.complete()
    assert len(exits) == 1
    assert "Old agency local warning" in str(exits[0].data), exits[0].data


@pytest.mark.parametrize("reverse", [False, True])
async def test_partial_type_count_agrees_with_published_incidents(hass, reverse):
    old = _emergency(incident_id="LOCAL", covering=True)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(old)))
    new = _emergency(incident_id="NEW", covering=True)
    feed = _feed(new)
    transport = ABCEmergencyConnectionError("synthetic")
    if reverse:
        feed["features"][0]["properties"]["state"] = "vic"
        feeds = _by_state(nsw=transport, vic=feed)
    else:
        feeds = _by_state(nsw=feed, vic=transport)
    await loaded.refresh(feeds)
    fires = loaded.sensor("bushfires")
    assert {i["id"] for i in fires.attributes["incidents"]} == {"LOCAL", "NEW"}
    assert fires.state == "2", fires


@pytest.mark.parametrize("reverse", [False, True])
async def test_dateline_shape_does_not_cover_mainland(hass, reverse):
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state())
    entries = async_capture_events(hass, "abc_emergency_entered_polygon")
    far = _emergency(incident_id="TASMAN", covering=True, centre=(179.5, LAT))
    ring = [[179, -36.4], [-179, -36.4], [-179, -35.8], [179, -35.8], [179, -36.4]]
    far["geometry"]["geometries"][1]["coordinates"] = [ring[::-1] if reverse else ring]
    other = _card("OTHER")
    await loaded.refresh(_raw([far, other], [_mapped(far), _mapped(other)], reverse))
    outcome = (
        loaded.complete(),
        loaded.binary("inside_emergency_warning"),
        [e.data["incident_id"] for e in entries],
    )
    assert outcome[1] != "on" and "TASMAN" not in outcome[2], outcome


@pytest.mark.parametrize("reverse", [False, True])
async def test_semantically_identical_case_variant_map_does_not_drop_positive(hass, reverse):
    local = _card(covering=True)
    other = _card("OTHER")
    one = _mapped(local, alertLevel="Emergency", alertType="warning")
    two = _mapped(
        local, alertLevel="EMERGENCY", alertType="WARNING", orgName="  synthetic   BUREAU  "
    )
    loaded = await _load(
        hass, INSTANCE_TYPE_ZONE, _raw([local, other], [one, two, _mapped(other)], reverse)
    )
    outcome = loaded.complete(), loaded.binary("inside_emergency_warning")
    assert outcome == (True, "on"), outcome


def _reordered(value: object) -> Any:
    """Return the same JSON with every object's keys in reverse order."""
    if isinstance(value, dict):
        return {key: _reordered(value[key]) for key in reversed(list(value))}
    if isinstance(value, list):
        return [_reordered(item) for item in value]
    return value


def _repeat(card: dict[str, Any], kind: str) -> dict[str, Any]:
    """Return the same listed record, written another way."""
    copy = deepcopy(card)
    area = copy["geometry"]["geometries"][1] if "geometries" in copy["geometry"] else None
    if kind == "key-order":
        return cast("dict[str, Any]", _reordered(copy))
    if kind == "update-time":
        copy["emergencyTimestampPrepared"]["updatedTime"] = "2026-01-02T00:00:00+00:00"
    elif kind == "spacing":
        copy["cardBody"]["source"] = f"  {copy['cardBody']['source'].upper()} "
    elif kind == "no-crs":
        copy["geometry"].pop("crs", None)
    elif kind == "ring-start" and area:
        ring = area["coordinates"][0]
        area["coordinates"] = [[*ring[1:], ring[1]]]
    elif kind == "number-form":
        copy["extra"], card["extra"] = 1.0, 1
    return copy


REPEATS = (
    "exact",
    "key-order",
    "update-time",
    "spacing",
    "no-crs",
    "ring-start",
    "number-form",
)


@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("kind", REPEATS)
async def test_a_repeated_card_does_not_stand_in_for_a_lost_one(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mode: str, reverse: bool, kind: str
) -> None:
    old = _emergency(incident_id="LOCAL", covering=True)
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    success = loaded.sensor("last_successful_feed_check").state
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    card = _emergency(incident_id="OTHER", centre=FAR, covering=True)
    cards = [card, _repeat(card, kind)]
    feed = _feed(*(cards[::-1] if reverse else cards))
    feed["incidentsNumber"] = 2
    elsewhere = _feed(_card("VIC", centre=FAR), state="vic")
    freezer.tick(timedelta(minutes=5))

    await loaded.refresh(_by_state(nsw=feed, vic=elsewhere))

    assert loaded.complete() is False
    assert loaded.binary("inside_emergency_warning") == "on"
    assert not exits
    assert loaded.sensor("last_successful_feed_check").state == success


@pytest.mark.parametrize("count", [2.0, 3])
async def test_a_count_in_any_number_form_is_checked(hass: HomeAssistant, count: float) -> None:
    feed = _feed(_card("OTHER", centre=FAR))
    feed["incidentsNumber"] = count
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.complete() is False


TWINS = ("status", "place", "agency", "tier", "time", "extra", "same")
ALL_MODES = (*LOCATION_MODES, INSTANCE_TYPE_STATE)


def _twin(card: dict[str, Any], difference: str) -> dict[str, Any]:
    """Return a second listing of one ID."""
    copy = deepcopy(card)
    if difference == "status":
        copy["cardBody"]["status"] = "Contained"
    elif difference == "place":
        copy["geometry"] = _card("OTHER", centre=(FAR[0] + 1, FAR[1]))["geometry"]
    elif difference == "agency":
        copy["cardBody"]["source"] = "Another agency"
    elif difference == "tier":
        copy["alertLevelInfoPrepared"] = {
            "text": "Advice",
            "level": "moderate",
            "style": "moderate",
        }
    elif difference == "time":
        copy["emergencyTimestampPrepared"]["updatedTime"] = "2026-01-02T00:00:00+00:00"
    elif difference == "extra":
        copy["extra"] = 1
    return copy


@pytest.mark.parametrize("mode", ALL_MODES)
@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("difference", TWINS)
async def test_one_id_listed_twice_cannot_hide_a_lost_warning(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mode: str,
    reverse: bool,
    difference: str,
) -> None:
    old = _emergency(incident_id="LOCAL", covering=True)
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    success = loaded.sensor("last_successful_feed_check").state
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    card = _emergency(incident_id="OTHER", centre=FAR, covering=True)
    cards = [card, _twin(card, difference)]
    # ABC counts two incidents and only one ID is listed.
    feed = _feed(*(cards[::-1] if reverse else cards))
    feed["incidentsNumber"] = 2
    freezer.tick(timedelta(minutes=5))

    await loaded.refresh(_by_state(nsw=feed))

    assert loaded.binary("emergency_warning") == "on"
    assert not exits
    assert loaded.sensor("last_successful_feed_check").state == success


@pytest.mark.parametrize("difference", TWINS)
async def test_one_id_listed_twice_and_counted_once_loses_nothing(
    hass: HomeAssistant, difference: str
) -> None:
    old = _emergency(incident_id="LOCAL", covering=True)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(old)))
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    card = _emergency(incident_id="OTHER", centre=FAR, covering=True)
    feed = _feed(card, _twin(card, difference))

    await loaded.refresh(_by_state(nsw=feed))

    assert [event.data["incident_id"] for event in exits] == ["LOCAL"]


@pytest.mark.parametrize("mode", ALL_MODES)
async def test_one_id_listed_by_two_states_is_complete(hass: HomeAssistant, mode: str) -> None:
    """Each response counts its own search."""
    card = _card("BORDER", covering=True)
    feeds = _by_state(nsw=_feed(card), vic=_feed(card, state="vic"))
    loaded = await _load(hass, mode, feeds)

    assert loaded.sensor("incidents_total").state == "1"
    if mode != INSTANCE_TYPE_STATE:
        assert loaded.complete() is True


def test_key_order_does_not_tell_copies_apart() -> None:
    card = _card(covering=True)
    entry = _mapped(card, alertLevel="Emergency")
    cards = [card, _reordered(card)]
    joined, disputed = join_features(cast(Any, cards), cast(Any, [entry]))

    assert [feature["properties"]["alertLevel"] for feature in joined] == ["Emergency"] * 2
    assert not disputed


@pytest.mark.parametrize("reverse", ORDERS)
async def test_a_reordered_twin_does_not_account_for_a_higher_map_tier(
    hass: HomeAssistant, reverse: bool
) -> None:
    card = _advice(covering=True)
    entry = _mapped(card, alertLevel="Emergency", alertType="warning")
    cards = [card, _reordered(card)]
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _raw(cards, [entry], reverse))

    assert loaded.complete() is False
    assert loaded.binary("emergency_warning") == "unavailable"


@pytest.mark.parametrize("count", ["2", True, float("nan")])
async def test_an_unreadable_count_is_not_complete(hass: HomeAssistant, count: object) -> None:
    feed = _feed(_card("OTHER", centre=FAR))
    feed["incidentsNumber"] = count
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.complete() is False


@pytest.mark.parametrize("identifier", [{"a": 1}, ["a"], "", None])
async def test_a_card_without_a_usable_id_is_not_counted(
    hass: HomeAssistant, identifier: object
) -> None:
    nameless = _card("OTHER", centre=FAR)
    nameless["id"] = identifier
    feed = _feed(_card("SECOND", centre=FAR))
    feed["emergencies"].append(nameless)
    feed["incidentsNumber"] = 2
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=feed))

    assert loaded.complete() is False


@pytest.mark.parametrize("mode", ALL_MODES)
@pytest.mark.parametrize("reverse", ORDERS)
async def test_count_gap_keeps_covering_emergency_with_lost_identity(hass, freezer, mode, reverse):
    old = _emergency(incident_id="LOCAL", covering=True)
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    before = loaded.sensor("last_successful_feed_check").state
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    a, b = _card("A", centre=FAR), _card("B", centre=FAR)
    feed = _feed(*(b, a) if reverse else (a, b))
    # 'B' still provides a real, usable ID. A record with an unreadable icon must
    # not manufacture a count gap if ABC's count really describes those IDs.
    del b["eventLabelPrepared"]["icon"]
    feed["incidentsNumber"] = 3
    freezer.tick(timedelta(minutes=5))
    await loaded.refresh(_by_state(nsw=feed))
    assert (
        loaded.complete(),
        loaded.binary("emergency_warning"),
        loaded.sensor("last_successful_feed_check").state,
        len(exits),
    ) == (False, "on", before, 0)


@pytest.mark.parametrize("mode", ALL_MODES)
@pytest.mark.parametrize("reverse", ORDERS)
async def test_agency_only_reuse_cannot_establish_old_emergency_downgrade(
    hass, freezer, mode, reverse
):
    old = _emergency("DUP") if False else _emergency(covering=True, source="First Agency")
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    level = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    a = _advice(covering=True, source="Second Agency")
    b = deepcopy(a)
    b["cardBody"]["source"] = "Third Agency"
    feed = _feed(*(b, a) if reverse else (a, b))
    freezer.tick(timedelta(minutes=5))
    await loaded.refresh(_by_state(nsw=feed))
    observed = (
        loaded.complete(),
        loaded.binary("emergency_warning"),
        [e.data["new_alert_level"] for e in level],
    )
    assert observed[0] is False and observed[1] != "off" and "moderate" not in observed[2], observed


@pytest.mark.parametrize("mode", [INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON])
@pytest.mark.parametrize("reverse", ORDERS)
async def test_count_gap_same_agency_different_impact_area_cannot_fake_escalation(
    hass, mode, reverse
):
    old = _advice(covering=True)
    old["to"] = "/emergency/warning/local-advice"
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    level = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    new = _emergency(covering=True)
    new["to"] = "/emergency/warning/different-emergency"
    new["geometry"]["geometries"][1]["coordinates"] = [_square(LON + 0.05, LAT, 0.09)]
    irrelevant = _card(centre=FAR, source="Another agency")
    feed = _feed(*(irrelevant, new) if reverse else (new, irrelevant))
    feed["incidentsNumber"] = 2
    await loaded.refresh(_by_state(nsw=feed))
    assert not loaded.complete()
    assert loaded.binary("inside_emergency_warning") == "on"
    assert not level, [
        (
            e.data["source"],
            e.data["warning_url"],
            e.data["previous_alert_level"],
            e.data["new_alert_level"],
        )
        for e in level
    ]


def _reverse_keys(item):
    if isinstance(item, dict):
        return {k: _reverse_keys(v) for k, v in reversed(tuple(item.items()))}
    if isinstance(item, list):
        return [_reverse_keys(v) for v in item]
    return item


@pytest.mark.parametrize("mode", ALL_MODES)
@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize(
    "kind",
    [
        "outer",
        "nested",
        "tier",
        "status",
        "agency",
        "cancel",
        "time",
        "numeric",
        "equality",
        "unicode",
    ],
)
async def test_missing_count_keeps_known_positive(hass, freezer, mode, reverse, kind):
    old = _emergency(incident_id="ORIGINAL", covering=True)
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    before = loaded.sensor("last_successful_feed_check").state
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    severity = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    a = _card("OTHER", centre=FAR)
    b = deepcopy(a)
    if kind == "outer":
        b = dict(reversed(tuple(b.items())))
    elif kind == "nested":
        b = {k: _reverse_keys(v) for k, v in b.items()}
    elif kind == "tier":
        b["alertLevelInfoPrepared"].update(text="Advice", level="moderate", style="moderate")
    elif kind == "status":
        b["cardBody"]["status"] = "Contained"
    elif kind == "agency":
        b["cardBody"]["source"] = "Another agency"
    elif kind == "cancel":
        b["alertLevelInfoPrepared"]["text"] = "Cancelled"
        b["cardBody"]["status"] = "Cancelled"
    elif kind == "time":
        b["emergencyTimestampPrepared"]["updatedTime"] = "2026-12-01T00:00:00Z"
    elif kind == "numeric":
        a["extra"], b["extra"] = 1, 1.0
    elif kind == "equality":
        a["extra"], b["extra"] = 1, True
    elif kind == "unicode":
        a["cardBody"]["source"], b["cardBody"]["source"] = "Café Agency", "Cafe\u0301 Agency"
    feed = _feed(*(b, a) if reverse else (a, b))
    feed.update(incidentsNumber=2, stateCount=177)
    freezer.tick(timedelta(minutes=5))
    await loaded.refresh(_by_state(nsw=feed))
    assert (
        loaded.complete(),
        loaded.binary("emergency_warning"),
        loaded.sensor("last_successful_feed_check").state,
        len(exits),
        len(severity),
    ) == (False, "on", before, 0, 0)
    if mode != INSTANCE_TYPE_STATE:
        assert loaded.sensor("warning_state").state == "inside"
        assert loaded.binary("inside_emergency_warning") == "on"


@pytest.mark.parametrize("mode", ALL_MODES)
@pytest.mark.parametrize("reverse", ORDERS)
async def test_legitimate_id_reuse_does_not_move_tier_across_geometries(hass, mode, reverse):
    advice = _advice(covering=True, source="Local Agency")
    emergency = _emergency(source="External Agency")
    loaded = await _load(hass, mode, _by_state())
    entered = async_capture_events(hass, "abc_emergency_entered_polygon")
    severity = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    cards = [advice, emergency][:: -1 if reverse else 1]
    feed = _feed(*cards)
    feed["features"] = [_mapped(c) for c in cards[::-1]]
    feed["incidentsNumber"] = 2
    await loaded.refresh(_by_state(nsw=feed))
    assert not loaded.complete()
    assert loaded.binary("emergency_warning") == "on"
    assert [m.attributes["source_name"] for m in loaded.markers()] == ["External Agency"]
    assert not severity
    if mode != INSTANCE_TYPE_STATE:
        assert loaded.binary("inside_advice") == "on"
        assert loaded.binary("inside_emergency_warning") != "on"
        assert [(e.data["source"], e.data["official_warning_tier"]) for e in entered] == [
            ("Local Agency", "Advice")
        ]
        if mode == INSTANCE_TYPE_PERSON:
            assert all(
                entered[0].data.get(k) is None
                for k in (
                    "latitude",
                    "longitude",
                    "monitored_latitude",
                    "monitored_longitude",
                    "distance_km",
                    "direction",
                    "bearing",
                )
            )


@pytest.mark.parametrize("mode", ALL_MODES)
@pytest.mark.parametrize("bad_id", [None, [], {}, 1, 1.0, True, ""])
async def test_unusable_id_does_not_answer_count_or_suppress_positive(hass, mode, bad_id):
    good, bad = (
        _emergency("GOOD") if False else _emergency(incident_id="GOOD", covering=True),
        _card("BAD", centre=FAR),
    )
    feed = _feed(good, bad)
    if bad_id is None:
        bad.pop("id")
    else:
        bad["id"] = bad_id
    feed["features"] = feed["features"][:1]
    loaded = await _load(hass, mode, _by_state(nsw=feed))
    assert not loaded.complete()
    assert loaded.binary("emergency_warning") == "on"
    assert all(
        m.attributes["official_warning_tier"] == "Emergency Warning" for m in loaded.markers()
    )


@pytest.mark.parametrize("mode", ALL_MODES)
@pytest.mark.parametrize("wanted_count", [None, 0, 2, 2.0, 3, "2", False, -1, 1.5])
async def test_count_semantics_and_exact_id_equality(hass, mode, wanted_count):
    feed = _feed(_card("Café"), _card("Cafe\u0301"))
    feed.update(incidentsNumber=wanted_count, stateCount=999)
    loaded = await _load(hass, mode, _by_state(nsw=feed))
    assert loaded.sensor("incidents_total").state == "2"
    assert loaded.complete() is (wanted_count is None or repr(wanted_count) in ("0", "2", "2.0"))


@pytest.mark.parametrize("mode", ALL_MODES)
@pytest.mark.parametrize("reverse", ORDERS)
async def test_bad_field_in_listed_card_cannot_hide_different_missing_record(
    hass, freezer, mode, reverse
):
    old = _emergency(incident_id="ORIGINAL", covering=True)
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    a, b = _card("A", centre=FAR), _card("B", centre=FAR)
    feed = _feed(*(b, a) if reverse else (a, b))
    del b["eventLabelPrepared"]["icon"]
    freezer.tick(timedelta(minutes=5))
    await loaded.refresh(_by_state(nsw=feed))
    assert not loaded.complete()
    observed = (loaded.binary("emergency_warning"), [e.data["incident_id"] for e in exits])
    assert observed == ("on", []), observed


@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("change", ["polygon", "cancelled_copy", "no_source", "same"])
async def test_a_severity_change_needs_the_same_warning(
    hass: HomeAssistant, mode: str, change: str
) -> None:
    old = _advice(covering=True)
    new = _emergency(covering=True)
    old["to"] = new["to"] = "/emergency/warning/local"
    if change == "no_source":
        del old["to"], new["to"]
        old["cardBody"]["source"] = new["cardBody"]["source"] = ""
        new["geometry"]["geometries"][1]["coordinates"] = [_square(LON + 0.05, LAT, 0.09)]
    elif change == "polygon":
        new["geometry"]["geometries"][1]["coordinates"] = [_square(LON + 0.05, LAT, 0.09)]
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    level = async_capture_events(hass, "abc_emergency_containment_severity_changed")
    entered = async_capture_events(hass, "abc_emergency_entered_polygon")
    cards = [new]
    if change == "cancelled_copy":
        cards.append(_emergency(covering=True, status="Cancelled"))

    await loaded.refresh(_by_state(nsw=_feed(*cards)))

    assert loaded.binary("inside_emergency_warning") == "on"
    if change == "no_source":
        # Neither the agency nor the area shows that this is the same warning.
        assert [e.data["continuity"] for e in level] == ["unverified"]
        assert len(entered) == 1
    else:
        assert [e.data["new_alert_level"] for e in level] == ["extreme"]
        assert not entered


@pytest.mark.parametrize("count", [-1, -1.0, 1.5, 0.5, float("inf"), float("-inf"), [1], {}])
async def test_an_impossible_count_keeps_the_known_warning(
    hass: HomeAssistant, count: object
) -> None:
    old = _emergency(incident_id="LOCAL", covering=True)
    loaded = await _load(hass, INSTANCE_TYPE_ZONE, _by_state(nsw=_feed(old)))
    exits = async_capture_events(hass, "abc_emergency_exited_polygon")
    feed = _feed(_card("OTHER", centre=FAR))
    feed["incidentsNumber"] = count

    await loaded.refresh(_by_state(nsw=feed))

    assert loaded.complete() is False
    assert loaded.binary("emergency_warning") == "on"
    assert not exits


def _linked(card: dict[str, Any], link: str | None) -> dict[str, Any]:
    if link is None:
        del card["to"]
    else:
        card["to"] = f"/emergency/warning/{link}"
    return card


def _events(hass: HomeAssistant) -> dict[str, list[Any]]:
    return {
        name: async_capture_events(hass, f"abc_emergency_{name}")
        for name in ("entered_polygon", "exited_polygon", "containment_severity_changed")
    }


@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("link", ["changed", "added", "removed"])
async def test_a_higher_level_under_one_id_and_agency_is_never_silent(
    hass: HomeAssistant, mode: str, reverse: bool, link: str
) -> None:
    old = _linked(_advice(covering=True), None if link == "added" else "first")
    new = _linked(_emergency(covering=True), None if link == "removed" else "second")
    new["geometry"]["geometries"][1]["coordinates"] = [_square(LON + 0.05, LAT, 0.09)]
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    events = _events(hass)
    cards = [new, _card("OTHER", centre=FAR)]

    await loaded.refresh(_by_state(nsw=_feed(*(cards[::-1] if reverse else cards))))

    (change,) = events["containment_severity_changed"]
    assert change.data["escalated"] is True
    assert change.data["new_alert_text"] == "Emergency Warning"
    assert change.data["continuity"] == "unverified"
    assert [e.data["incident_id"] for e in events["entered_polygon"]] == ["DUP"]
    assert not events["exited_polygon"]


@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_an_update_of_one_linked_warning_is_verified(hass: HomeAssistant, mode: str) -> None:
    loaded = await _load(hass, mode, _by_state(nsw=_feed(_advice(covering=True))))
    events = _events(hass)

    await loaded.refresh(_by_state(nsw=_feed(_emergency(covering=True))))

    (change,) = events["containment_severity_changed"]
    assert change.data["continuity"] == "matched"
    assert not events["entered_polygon"]


@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_a_lower_level_of_an_unverified_record_is_not_a_reduction(
    hass: HomeAssistant, mode: str
) -> None:
    old = _linked(_emergency(covering=True), "first")
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    events = _events(hass)

    await loaded.refresh(_by_state(nsw=_feed(_linked(_advice(covering=True), "second"))))

    assert not events["containment_severity_changed"]
    assert len(events["entered_polygon"]) == 1
    assert not events["exited_polygon"]


@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("difference", ["link", "event_type"])
async def test_a_replacement_at_the_same_level_is_announced_once(
    hass: HomeAssistant, mode: str, difference: str
) -> None:
    loaded = await _load(hass, mode, _by_state(nsw=_feed(_advice(covering=True))))
    events = _events(hass)
    new = _advice(covering=True)
    if difference == "link":
        _linked(new, "second")
    else:
        new["eventLabelPrepared"]["labelText"] = "Flood"

    await loaded.refresh(_by_state(nsw=_feed(new)))
    await loaded.refresh(_by_state(nsw=_feed(new)))

    assert len(events["entered_polygon"]) == 1
    assert not events["containment_severity_changed"]


@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_a_different_hazard_under_one_id_is_no_escalation(
    hass: HomeAssistant, mode: str
) -> None:
    loaded = await _load(hass, mode, _by_state(nsw=_feed(_advice(covering=True))))
    events = _events(hass)
    new = _emergency(covering=True)
    new["eventLabelPrepared"]["labelText"] = "Flood"

    await loaded.refresh(_by_state(nsw=_feed(new)))

    assert not events["containment_severity_changed"]
    assert len(events["entered_polygon"]) == 1


@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("link", [None, "first"])
async def test_an_exit_never_takes_the_headline_of_a_replacement(
    hass: HomeAssistant, mode: str, link: str | None
) -> None:
    old = _linked(_emergency(covering=True), link)
    old["headline"] = "Left warning"
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    events = _events(hass)
    new = _linked(_advice(centre=FAR), link and "second")
    new["headline"] = "Another warning"

    await loaded.refresh(_by_state(nsw=_feed(new)))

    (left,) = events["exited_polygon"]
    assert left.data["headline"] == "Left warning"


@pytest.mark.parametrize("mode", LOCATION_MODES)
@pytest.mark.parametrize("link", ["same", "changed"])
async def test_the_escalation_blueprint_hears_a_higher_level(
    hass: HomeAssistant, mode: str, link: str
) -> None:
    calls = async_mock_service(hass, "test", "notify")
    loaded = await _load(hass, mode, _by_state(nsw=_feed(_advice(covering=True))))
    config = _automation_from_blueprint(
        "abc_emergency_severity_escalation.yaml", {"notify_device": "phone"}, None
    )
    assert await async_setup_component(hass, "automation", {"automation": config})
    new = _emergency(covering=True)
    if link == "changed":
        _linked(new, "second")

    await loaded.refresh(_by_state(nsw=_feed(new)))
    await hass.async_block_till_done()

    assert [call.data["title"] for call in calls] == ["ALERT LEVEL INCREASED"]


@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_the_same_link_with_another_area_is_not_a_proven_update(
    hass: HomeAssistant, mode: str
) -> None:
    """The link is built from the ID, so it alone proves no continuity."""
    loaded = await _load(hass, mode, _by_state(nsw=_feed(_advice(covering=True))))
    events = _events(hass)
    new = _emergency(covering=True)
    new["headline"] = "Another warning"
    new["geometry"]["geometries"][1]["coordinates"] = [_square(LON + 0.05, LAT, 0.09)]

    await loaded.refresh(_by_state(nsw=_feed(new)))

    (change,) = events["containment_severity_changed"]
    assert change.data["escalated"] is True
    assert change.data["continuity"] == "unverified"


@pytest.mark.parametrize("mode", LOCATION_MODES)
async def test_an_exit_keeps_the_left_headline_under_the_same_link(
    hass: HomeAssistant, mode: str
) -> None:
    old = _emergency(covering=True)
    old["headline"] = "Left warning"
    loaded = await _load(hass, mode, _by_state(nsw=_feed(old)))
    events = _events(hass)
    new = _advice(centre=FAR)
    new["headline"] = "Another warning"

    await loaded.refresh(_by_state(nsw=_feed(new)))

    (left,) = events["exited_polygon"]
    assert left.data["headline"] == "Left warning"
