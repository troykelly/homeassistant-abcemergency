"""Malformed emergency entries never hide a valid sibling or clear a warning (#298)."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Generator
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import DOMAIN
from custom_components.abcemergency.diagnostics import async_get_config_entry_diagnostics
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

NOW = "2026-12-15T19:30:00+11:00"
WARNING_SENSOR = "binary_sensor.abc_emergency_home_emergency_warning"
Card = dict[str, Any]


def card(name: str = "valid", tier: str = "Emergency") -> Card:
    return {
        "id": name,
        "headline": "Synthetic " + name,
        "to": "/emergency/warning/" + name,
        "alertLevelInfoPrepared": {
            "text": tier,
            "level": "extreme" if tier == "Emergency" else "severe",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "emergencyTimestampPrepared": {"updatedTime": NOW},
        "cardBody": {"type": "Bush Fire", "status": "Active", "source": "Synthetic"},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[151, -33.7], [151.5, -33.7], [151.5, -34], [151, -34], [151, -33.7]]],
        },
    }


def feature(name: str) -> Card:
    return {
        "id": name,
        "type": "Feature",
        "properties": {"id": name, "state": "nsw", "alertLevel": "Emergency"},
    }


def mutated(change: Callable[[Card], None]) -> Callable[[], Card]:
    def build() -> Card:
        value = card("bad")
        change(value)
        return value

    return build


def drop(key: str) -> Callable[[Card], None]:
    return lambda value: value.pop(key)


def put(key: str, replacement: object) -> Callable[[Card], None]:
    return lambda value: value.__setitem__(key, replacement)


def nested(key: str, inner: str, replacement: object) -> Callable[[Card], None]:
    return lambda value: value[key].__setitem__(inner, replacement)


MALFORMED: dict[str, Callable[[], object]] = {
    "null": lambda: None,
    "string": lambda: "bad",
    "number": lambda: 7,
    "list": lambda: [],
    "id-null": mutated(put("id", None)),
    "id-list": mutated(put("id", ["x"])),
    "id-dict": mutated(put("id", {"x": 1})),
    "id-number": mutated(put("id", 5)),
    "headline-missing": mutated(drop("headline")),
    "headline-number": mutated(put("headline", 3)),
    "geometry-null": mutated(put("geometry", None)),
    "geometry-string": mutated(put("geometry", "x")),
    "geometry-missing": mutated(drop("geometry")),
    "geometry-type-null": mutated(nested("geometry", "type", None)),
    "geometry-coords-null": mutated(nested("geometry", "coordinates", None)),
    "geometry-coords-string": mutated(nested("geometry", "coordinates", "x")),
    "geometry-ring-null": mutated(nested("geometry", "coordinates", [None])),
    "geometry-point-short": mutated(put("geometry", {"type": "Point", "coordinates": [1]})),
    "geometry-point-null": mutated(put("geometry", {"type": "Point", "coordinates": None})),
    "geometry-collection-null": mutated(
        put("geometry", {"type": "GeometryCollection", "geometries": None})
    ),
    "geometry-collection-member": mutated(
        put("geometry", {"type": "GeometryCollection", "geometries": [None]})
    ),
    "level-info-null": mutated(put("alertLevelInfoPrepared", None)),
    "level-info-missing": mutated(drop("alertLevelInfoPrepared")),
    "level-info-string": mutated(put("alertLevelInfoPrepared", "x")),
    "level-text-null": mutated(nested("alertLevelInfoPrepared", "text", None)),
    "level-level-missing": mutated(lambda value: value["alertLevelInfoPrepared"].pop("level")),
    "icon-label-null": mutated(put("eventLabelPrepared", None)),
    "icon-label-missing": mutated(drop("eventLabelPrepared")),
    "icon-null": mutated(nested("eventLabelPrepared", "icon", None)),
    "icon-list": mutated(nested("eventLabelPrepared", "icon", [])),
    "label-text-missing": mutated(lambda value: value["eventLabelPrepared"].pop("labelText")),
    "card-body-null": mutated(put("cardBody", None)),
    "card-body-string": mutated(put("cardBody", "x")),
    "card-body-source-list": mutated(nested("cardBody", "source", [])),
    "truncated": lambda: {"id": "cut", "headline": "Synthet"},
    "truncated-empty": lambda: {},
}


# Optional fields: the card is kept with the field unknown (#282), never dropped.
KEPT: dict[str, Callable[[], object]] = {
    "time-null": mutated(put("emergencyTimestampPrepared", None)),
    "time-string": mutated(put("emergencyTimestampPrepared", "x")),
    "time-number": mutated(nested("emergencyTimestampPrepared", "updatedTime", 1)),
    "to-list": mutated(put("to", [])),
}


class Feed:
    request_scope = "issue-298-synthetic"

    def __init__(self) -> None:
        self.emergencies: object = []
        self.features: object = []
        self.failed: set[str] = set()
        self.missing_keys: set[str] = set()

    async def async_get_emergencies_by_state(self, state: str) -> dict[str, object]:
        if state in self.failed:
            raise ABCEmergencyConnectionError("Synthetic failure")
        emergencies = self.emergencies if state == "nsw" else []
        response: dict[str, object] = {
            "stateName": state,
            "emergencies": emergencies,
            "features": self.features if state == "nsw" else [],
            "mapBound": [[149, -36], [153, -32]],
            "incidentsNumber": 0,
            "stateCount": 0,
        }
        for key in self.missing_keys:
            response.pop(key)
        return response


@pytest.fixture
def feed(monkeypatch: pytest.MonkeyPatch) -> Generator[Feed]:
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda *_: ["nsw", "qld"],
    )
    fake = Feed()
    with patch("custom_components.abcemergency.ABCEmergencyClient", return_value=fake):
        yield fake


async def setup(hass, data, unique_id="issue-298"):
    entry = MockConfigEntry(
        domain=DOMAIN, data=data, version=3, title="ABC Emergency (Home)", unique_id=unique_id
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def markers(hass) -> list[str]:
    return sorted(
        state.entity_id.rsplit("_", 1)[-1] for state in hass.states.async_all("geo_location")
    )


async def poll(hass, entry) -> Any:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.last_update_success
    return coordinator


@pytest.mark.parametrize("kind", MALFORMED)
@pytest.mark.parametrize("position", ["before", "after"])
async def test_valid_sibling_survives_zone(
    hass, feed, mock_config_entry_data_zone, kind, position
) -> None:
    events: list[Any] = []
    hass.bus.async_listen("abc_emergency_new_incident", events.append)
    bad = MALFORMED[kind]()
    feed.emergencies = [bad, card()] if position == "before" else [card(), bad]
    entry = await setup(hass, mock_config_entry_data_zone)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.last_update_success
    assert markers(hass) == ["valid"]
    assert hass.states.get(WARNING_SENSOR).state == "on"
    assert coordinator.data.feed_incomplete
    assert not events  # first refresh never announces
    feed.emergencies = [*feed.emergencies, card("later", "Watch and Act")]
    await poll(hass, entry)
    assert [event.data["incident_id"] for event in events] == ["later"]
    assert json.dumps(await async_get_config_entry_diagnostics(hass, entry))


@pytest.mark.parametrize("kind", MALFORMED)
async def test_valid_sibling_survives_state(hass, feed, mock_config_entry_data_state, kind) -> None:
    feed.emergencies = [MALFORMED[kind](), card()]
    entry = await setup(hass, mock_config_entry_data_state)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.last_update_success
    assert markers(hass) == ["valid"]
    assert coordinator.data.feed_incomplete


@pytest.mark.parametrize("kind", ["null", "id-list", "geometry-null", "icon-null", "truncated"])
async def test_valid_sibling_survives_person(
    hass, feed, mock_config_entry_data_person, kind
) -> None:
    hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    feed.emergencies = [card(), MALFORMED[kind]()]
    entry = await setup(hass, mock_config_entry_data_person, "issue-298-person")
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert markers(hass) == ["valid"]
    assert coordinator.data.feed_incomplete


@pytest.mark.parametrize(
    "bad_features",
    [
        None,
        "x",
        [None],
        ["x"],
        [{"id": ["x"], "properties": {}}],
        [{"id": "valid", "properties": {"id": ["x"]}}],
        [{"id": "valid", "properties": None}],
        [{"id": "valid", "properties": "x"}],
        [{"id": "valid", "properties": {"state": ["nsw"]}}],
        [{"id": "valid", "properties": {"alertLevelInfoPrepared": "x"}}],
        [{"id": "valid", "properties": {"alertLevelInfoPrepared": {"text": None}}}],
        [{"id": "valid", "properties": {"affectedAbcRegion": "x", "orgWeb": 3, "areaDesc": []}}],
    ],
)
async def test_malformed_features_never_hide_cards(
    hass, feed, mock_config_entry_data_zone, bad_features
) -> None:
    feed.emergencies = [card()]
    feed.features = bad_features
    entry = await setup(hass, mock_config_entry_data_zone)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert markers(hass) == ["valid"]
    assert hass.states.get(WARNING_SENSOR).state == "on"
    assert coordinator.data.feed_incomplete


@pytest.mark.parametrize("bad", [None, "x", {"id": "valid"}, 5])
async def test_malformed_emergency_container(hass, feed, mock_config_entry_data_zone, bad) -> None:
    feed.emergencies = [card()]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    feed.emergencies = bad
    coordinator = await poll(hass, entry)
    assert coordinator.data.feed_incomplete
    assert markers(hass) == ["valid"]
    assert hass.states.get(WARNING_SENSOR).state == "on"


async def test_missing_container_keys_incomplete(hass, feed, mock_config_entry_data_zone) -> None:
    feed.emergencies = [card()]
    entry = await setup(hass, mock_config_entry_data_zone)
    feed.missing_keys = {"emergencies"}
    coordinator = await poll(hass, entry)
    assert coordinator.data.feed_incomplete
    assert hass.states.get(WARNING_SENSOR).state == "on"
    feed.missing_keys = {"features"}
    await poll(hass, entry)
    assert markers(hass) == ["valid"]


@pytest.mark.parametrize("kind", ["null", "geometry-null", "truncated"])
async def test_known_positive_never_cleared(hass, feed, mock_config_entry_data_zone, kind) -> None:
    exited: list[Any] = []
    hass.bus.async_listen("abc_emergency_exited_polygon", exited.append)
    feed.emergencies = [card()]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    feed.emergencies = [MALFORMED[kind]()]
    coordinator = await poll(hass, entry)
    assert coordinator.data.feed_incomplete
    assert hass.states.get(WARNING_SENSOR).state == "on"
    assert markers(hass) == ["valid"]
    assert not exited
    feed.emergencies = [card(), MALFORMED[kind]()]
    await poll(hass, entry)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    feed.emergencies = []
    coordinator = await poll(hass, entry)
    assert not coordinator.data.feed_incomplete
    assert hass.states.get(WARNING_SENSOR).state == "off"


async def test_first_setup_only_malformed_is_incomplete_not_clear(
    hass, feed, mock_config_entry_data_zone
) -> None:
    feed.emergencies = [None]
    entry = await setup(hass, mock_config_entry_data_zone)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data.feed_incomplete
    assert coordinator.data.alert_unclassified
    assert markers(hass) == []


async def test_partial_outage_plus_malformed_then_recovery_and_reload(
    hass, feed, mock_config_entry_data_zone
) -> None:
    events: list[Any] = []
    hass.bus.async_listen("abc_emergency_new_incident", events.append)
    feed.emergencies = [card()]
    entry = await setup(hass, mock_config_entry_data_zone)
    feed.failed.add("qld")
    feed.emergencies = [None, card(), card("second", "Watch and Act")]
    feed.features = [feature("valid"), None, feature("second")]
    coordinator = await poll(hass, entry)
    assert coordinator.data.feed_incomplete
    assert markers(hass) == ["second", "valid"]
    feed.failed.clear()
    feed.features = [feature("valid"), feature("second")]
    feed.emergencies = [card(), card("second", "Watch and Act")]
    coordinator = await poll(hass, entry)
    assert not coordinator.data.feed_incomplete
    assert markers(hass) == ["second", "valid"]
    feed.emergencies = [card(), "x"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert "valid" in markers(hass)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    assert [event.data["incident_id"] for event in events].count("second") == 1


async def test_input_not_mutated_and_no_payload_in_logs(
    hass, feed, mock_config_entry_data_zone, caplog
) -> None:
    secret = "SYNTHETIC-PRIVATE-TEXT"
    bad = card("bad")
    bad["geometry"] = secret
    feed.emergencies = [bad, card()]
    before = copy.deepcopy(feed.emergencies)
    await setup(hass, mock_config_entry_data_zone)
    assert feed.emergencies == before
    assert secret not in caplog.text


@pytest.mark.parametrize("kind", KEPT)
async def test_optional_field_defects_keep_card(
    hass, feed, mock_config_entry_data_zone, kind
) -> None:
    feed.emergencies = [KEPT[kind](), card()]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert hass.data[DOMAIN][entry.entry_id].last_update_success
    assert markers(hass) == ["bad", "valid"]
    assert hass.states.get(WARNING_SENSOR).state == "on"
