# ruff: noqa: F811, F401
"""Independent synthetic safety review against real HA surfaces."""

import copy

import pytest

from .test_issue298_malformed_cards import WARNING_SENSOR, card, feature, feed, poll, setup

OUTER = card()["geometry"]["coordinates"][0]
HOLE = [[151.15, -33.80], [151.30, -33.80], [151.30, -33.93], [151.15, -33.93], [151.15, -33.80]]
OVERLAP = [[151.10, -33.76], [151.33, -33.76], [151.33, -33.91], [151.10, -33.91], [151.10, -33.76]]


@pytest.mark.parametrize("damage", ["overlap", "bad-hole", "nan-hole", "bow-tie"])
async def test_prior_containment_survives_unproven_topology(
    hass, feed, mock_config_entry_data_zone, damage
):
    warning = card()
    feed.emergencies = [warning]
    feed.features = [feature("valid")]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    exits = []
    hass.bus.async_listen("abc_emergency_exited_polygon", exits.append)
    if damage == "overlap":
        warning["geometry"]["coordinates"] = [OUTER, HOLE, OVERLAP]
    elif damage == "bad-hole":
        warning["geometry"]["coordinates"] = [OUTER, [*HOLE[:-1], None]]
    elif damage == "nan-hole":
        warning["geometry"]["coordinates"] = [OUTER, [*HOLE[:-1], [float("nan"), -33.8]]]
    else:
        warning["geometry"]["coordinates"] = [[OUTER[i] for i in [0, 2, 1, 3, 4]]]
    data = (await poll(hass, entry)).data
    assert (
        data.feed_incomplete,
        data.inside_emergency_warning,
        hass.states.get(WARNING_SENSOR).state,
        len(exits),
    ) == (True, True, "on", 0)


@pytest.mark.parametrize("nested_first", [True, False])
async def test_nested_collection_preserves_positive(
    hass, feed, mock_config_entry_data_zone, nested_first
):
    warning = card()
    nested = {"type": "GeometryCollection", "geometries": [warning["geometry"]]}
    point = {"type": "Point", "coordinates": [151.2093, -33.8688]}
    warning["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [nested, point] if nested_first else [point, nested],
    }
    feed.emergencies = [warning]
    feed.features = [feature("valid")]
    entry = await setup(hass, mock_config_entry_data_zone)
    data = (await poll(hass, entry)).data
    assert data.inside_emergency_warning


@pytest.mark.parametrize("hole", [[*HOLE[:-1], None], HOLE[:3]])
async def test_damaged_hole_does_not_create_containment(
    hass, feed, mock_config_entry_data_zone, hole
):
    warning = card()
    warning["geometry"]["coordinates"] = [OUTER, HOLE]
    feed.emergencies = [warning]
    feed.features = [feature("valid")]
    entry = await setup(hass, mock_config_entry_data_zone)
    enters = []
    hass.bus.async_listen("abc_emergency_entered_polygon", enters.append)
    complete = (await poll(hass, entry)).data
    assert not complete.inside_polygon and not complete.feed_incomplete
    warning["geometry"]["coordinates"] = [OUTER, hole]
    data = (await poll(hass, entry)).data
    assert (data.inside_polygon, data.feed_incomplete, len(enters)) == (False, True, 0)


async def test_missing_match_does_not_clear_prior_feature_tier(
    hass, feed, mock_config_entry_data_zone
):
    warning = card()
    warning["alertLevelInfoPrepared"]["text"] = ""
    feed.emergencies = [warning]
    feed.features = [feature("valid")]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    feed.features = []
    data = (await poll(hass, entry)).data
    assert (data.feed_incomplete, hass.states.get(WARNING_SENSOR).state) == (True, "on")


async def test_incomplete_geometry_does_not_promote_old_containment(
    hass, feed, mock_config_entry_data_zone
):
    old = card(tier="Advice")
    old["alertLevelInfoPrepared"]["level"] = "moderate"
    old_feature = feature("valid")
    old_feature["properties"]["alertLevel"] = "Advice"
    feed.emergencies = [old]
    feed.features = [old_feature]
    entry = await setup(hass, mock_config_entry_data_zone)
    before = (await poll(hass, entry)).data
    assert before.inside_advice and not before.inside_emergency_warning
    changes = []
    hass.bus.async_listen("abc_emergency_containment_severity_changed", changes.append)
    warning = card()
    warning["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [151.2093, -33.8688]},
            {"type": "Polygon", "coordinates": [OUTER, [None]]},
        ],
    }
    feed.emergencies = [warning]
    feed.features = [feature("valid")]
    data = (await poll(hass, entry)).data
    sensor = hass.states.get("binary_sensor.abc_emergency_home_inside_emergency_warning_zone")
    assert (
        data.feed_incomplete,
        data.inside_advice,
        data.inside_emergency_warning,
        sensor.state,
        len(changes),
    ) == (True, True, False, "unavailable", 0)


# Sensor reads unavailable (not off) while Emergency coverage is unproven (existing contract).
