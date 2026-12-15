# ruff: noqa: F811, F401
import math

import pytest

from .test_issue298_malformed_cards import WARNING_SENSOR, card, feature, feed, markers, poll, setup


@pytest.mark.parametrize("reverse", [False, True])
async def test_nested_malformed_hole_cannot_hide_sibling(
    hass, feed, mock_config_entry_data_zone, reverse
):
    bad = card("bad")
    bad["geometry"]["coordinates"].append(None)
    feed.emergencies = [bad, card()]
    if reverse:
        feed.emergencies.reverse()
    await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"


@pytest.mark.parametrize("result", [None, [], "truncated"])
async def test_bad_entire_response_cannot_hide_other_state(
    hass, feed, mock_config_entry_data_zone, result
):
    real = feed.async_get_emergencies_by_state

    async def synthetic(state):
        if state == "qld":
            return result
        return await real(state)

    feed.async_get_emergencies_by_state = synthetic
    feed.emergencies = [card()]
    await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"


async def test_bad_duplicate_cannot_hide_valid_card(hass, feed, mock_config_entry_data_zone):
    bad = card()
    bad["eventLabelPrepared"]["icon"] = None
    feed.emergencies = [bad, card()]
    await setup(hass, mock_config_entry_data_zone)
    assert markers(hass) == ["valid"]
    assert hass.states.get(WARNING_SENSOR).state == "on"


async def test_bad_feature_duplicate_cannot_hide_valid_card(
    hass, feed, mock_config_entry_data_zone
):
    valid = card()
    valid["alertLevelInfoPrepared"]["text"] = ""
    bad = feature("valid")
    bad["properties"]["alertLevel"] = []
    feed.emergencies = [valid]
    feed.features = [feature("valid"), bad]
    await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"


async def test_unknown_state_cannot_clear_warning(hass, feed, mock_config_entry_data_zone):
    feed.emergencies = [card()]
    feed.features = [feature("valid")]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    feed.features[0]["properties"]["state"] = "unknown"
    data = (await poll(hass, entry)).data
    assert data.feed_incomplete
    assert hass.states.get(WARNING_SENSOR).state == "on"


@pytest.mark.parametrize(
    "coordinates",
    [[151.2093, 99], [181, -33.8], [151.2093, math.nan], [math.inf, -33.8], [151.2093, True]],
)
async def test_invalid_point_does_not_clear_existing_warning(
    hass, feed, mock_config_entry_data_zone, coordinates
):
    feed.emergencies = [card()]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    feed.emergencies[0]["geometry"] = {"type": "Point", "coordinates": coordinates}
    data = (await poll(hass, entry)).data
    assert data.feed_incomplete
    assert hass.states.get(WARNING_SENSOR).state == "on"


async def test_geometry_collection_member_isolation(hass, feed, mock_config_entry_data_zone):
    valid = card()
    polygon = valid["geometry"]
    valid["geometry"] = {"type": "GeometryCollection", "geometries": [None, polygon]}
    feed.emergencies = [valid]
    await setup(hass, mock_config_entry_data_zone)
    assert markers(hass) == ["valid"]
    assert hass.states.get(WARNING_SENSOR).state == "on"


async def test_missing_features_does_not_clear_known_feature_only_tier(
    hass, feed, mock_config_entry_data_zone
):
    valid = card()
    valid["alertLevelInfoPrepared"]["text"] = ""
    feed.emergencies = [valid]
    feed.features = [feature("valid")]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    feed.missing_keys = {"features"}
    data = (await poll(hass, entry)).data
    assert data.feed_incomplete
    assert hass.states.get(WARNING_SENSOR).state == "on"


@pytest.mark.parametrize(
    "mode", ["unknown-state", "out-of-range", "missing-feature", "unknown-alert-type"]
)
async def test_no_false_clear_or_exit(hass, feed, mock_config_entry_data_zone, mode):
    exited = []
    hass.bus.async_listen("abc_emergency_exited_polygon", exited.append)
    valid = card()
    if mode == "missing-feature":
        valid["alertLevelInfoPrepared"]["text"] = ""
    feed.emergencies = [valid]
    feed.features = [feature("valid")]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    if mode == "unknown-state":
        feed.features[0]["properties"]["state"] = "unknown"
    elif mode == "out-of-range":
        valid["geometry"] = {"type": "Point", "coordinates": [151.2093, 99]}
    elif mode == "missing-feature":
        feed.missing_keys = {"features"}
    else:
        feed.features[0]["properties"]["alertType"] = "unknown"
    coordinator = await poll(hass, entry)
    state = hass.states.get(WARNING_SENSOR).state
    assert (
        state,
        len(exited),
        coordinator.data.feed_incomplete,
        coordinator.data.inside_polygon,
    ) == ("on", 0, True, True)


async def test_optional_icon_must_not_hide_first_sighting_event(
    hass, feed, mock_config_entry_data_zone
):
    entry = await setup(hass, mock_config_entry_data_zone)
    events = []
    hass.bus.async_listen("abc_emergency_new_incident", events.append)
    warning = card()
    warning["eventLabelPrepared"]["icon"] = None
    feed.emergencies = [warning]
    coordinator = await poll(hass, entry)
    assert coordinator.data.feed_incomplete
    assert (hass.states.get(WARNING_SENSOR).state, len(events)) == ("on", 1)


async def test_normal_matching_tier_and_attribution(hass, feed, mock_config_entry_data_zone):
    card_value = card()
    card_value["alertLevelInfoPrepared"]["text"] = ""
    map_value = feature("valid")
    map_value["properties"].update(
        orgName="Synthetic Authority",
        orgWeb="https://warnings.example.gov.au/",
        alertType="warning",
    )
    feed.emergencies = [None, card_value]
    feed.features = [None, map_value]
    entry = await setup(hass, mock_config_entry_data_zone)
    coordinator = await poll(hass, entry)
    selected = coordinator.data.notification_incident
    marker = hass.states.async_all("geo_location")[0]
    assert selected.id == "valid"
    assert (
        selected.official_warning_tier
        == marker.attributes["official_warning_tier"]
        == "Emergency Warning"
    )
    parsed = coordinator.data.incidents[0]
    assert parsed.source_name == marker.attributes["source_name"] == "Synthetic Authority"
    assert (
        parsed.source_url == marker.attributes["source_url"] == "https://warnings.example.gov.au/"
    )
    assert parsed.source == marker.attributes["agency"] == "Synthetic"


async def test_partial_repair_keeps_prior_tier_across_map_and_selector(
    hass, feed, mock_config_entry_data_zone
):
    valid = card()
    valid["alertLevelInfoPrepared"]["text"] = ""
    feed.emergencies = [valid]
    feed.features = [feature("valid")]
    entry = await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"
    feed.features[0]["properties"]["alertLevel"] = []
    data = (await poll(hass, entry)).data
    assert data.feed_incomplete
    assert hass.states.get(WARNING_SENSOR).state == "on"
    marker = hass.states.async_all("geo_location")[0]
    assert (marker.attributes["official_warning_tier"], data.notification_incident) == (
        "Emergency Warning",
        None,
    ) or (
        marker.attributes["official_warning_tier"] == "Emergency Warning"
        and data.notification_incident.official_warning_tier == "Emergency Warning"
    )


async def test_geometry_worker_failure_is_isolated(hass, feed, mock_config_entry_data_zone):
    from unittest.mock import patch as _patch

    from custom_components.abcemergency import coordinator as module

    real = module.prepare_incident_geometry

    def flaky(incident):
        if incident.id == "bad":
            raise ValueError("synthetic")
        return real(incident)

    feed.emergencies = [card("bad"), card()]
    with _patch.object(module, "prepare_incident_geometry", flaky):
        await setup(hass, mock_config_entry_data_zone)
    assert hass.states.get(WARNING_SENSOR).state == "on"


@pytest.mark.parametrize("reverse", [False, True])
async def test_multipolygon_member_isolation(hass, feed, mock_config_entry_data_zone, reverse):
    good = card()["geometry"]["coordinates"]
    value = card()
    value["geometry"] = {"type": "MultiPolygon", "coordinates": [None, good]}
    feed.emergencies = [value, card("other")]
    if reverse:
        feed.emergencies.reverse()
    entry = await setup(hass, mock_config_entry_data_zone)
    coordinator = hass.data["abcemergency"][entry.entry_id]
    assert coordinator.data.feed_incomplete
    assert hass.states.get(WARNING_SENSOR).state == "on"
    assert {i.id for i in coordinator.data.incidents} == {"valid", "other"}


@pytest.mark.parametrize("field", ["labelText", "icon"])
async def test_unusable_wrapper_card_never_publishes_wrong_type(
    hass, feed, mock_config_entry_data_zone, field
):
    bad = card("bad")
    bad["eventLabelPrepared"][field] = 5
    feed.emergencies = [bad, card()]
    entry = await setup(hass, mock_config_entry_data_zone)
    ids = {i.id for i in hass.data["abcemergency"][entry.entry_id].data.incidents}
    assert "valid" in ids
    assert ("bad" in ids) == (field == "icon")


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "Point", "coordinates": [151.2, True]},
        {"type": "Point", "coordinates": [math.nan, -33.8]},
        {"type": "Point", "coordinates": [181, -33.8]},
        {"type": "Point", "coordinates": [151.2, -91]},
        {"type": "Point", "coordinates": ["151", "-33"]},
        {"type": "Polygon", "coordinates": [[[151, -33], [152, 99], [151, -34], [151, -33]]]},
        {"type": "Polygon", "coordinates": [[[151, -33], [152, -33]]]},
        {"type": "Polygon", "coordinates": []},
        {"type": "Square", "coordinates": []},
        {"type": "GeometryCollection", "geometries": "x"},
    ],
)
async def test_bad_geometry_never_hides_sibling(
    hass, feed, mock_config_entry_data_zone, geometry, reverse
):
    bad = card("bad")
    bad["geometry"] = geometry
    feed.emergencies = [bad, card()]
    if reverse:
        feed.emergencies.reverse()
    entry = await setup(hass, mock_config_entry_data_zone)
    coordinator = hass.data["abcemergency"][entry.entry_id]
    assert coordinator.data.feed_incomplete
    assert "valid" in {i.id for i in coordinator.data.incidents}
    assert hass.states.get(WARNING_SENSOR).state == "on"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("state", ["unknown", "", "NSW-x"])
async def test_unrecognised_state_keeps_card_incomplete(
    hass, feed, mock_config_entry_data_zone, state, reverse
):
    other = feature("other")
    other["properties"]["state"] = state
    feed.emergencies = [card(), card("other")]
    feed.features = [feature("valid"), other]
    if reverse:
        feed.emergencies.reverse()
        feed.features.reverse()
    entry = await setup(hass, mock_config_entry_data_zone)
    coordinator = hass.data["abcemergency"][entry.entry_id]
    assert coordinator.data.feed_incomplete
    assert {i.id for i in coordinator.data.incidents} == {"valid", "other"}
