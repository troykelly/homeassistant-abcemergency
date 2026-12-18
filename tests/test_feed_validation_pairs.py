"""Strict identity and complementary feature shapes in synthetic feeds (#352)."""

from __future__ import annotations

from copy import deepcopy
from itertools import permutations
from typing import cast

import pytest

from custom_components.abcemergency.feed_validation import validate_search_feed

from .test_malformed_feed import _card, _feature, _feed, _point


def _pair() -> tuple[dict[str, object], dict[str, object]]:
    point = _feature(
        "a", alertType="warning", alertLevel="Emergency", orgName="Synthetic Authority"
    )
    point.pop("id")
    point["geometry"] = _point()
    area = deepcopy(point)
    area["geometry"] = {
        "type": "MultiPolygon",
        "coordinates": [[[[150, -34], [151, -34], [151, -33], [150, -34]]]],
    }
    cast(dict[str, object], point["properties"]).update(fillColour="red", lineStyle=None)
    cast(dict[str, object], area["properties"]).update(
        fillColour="orange", fillOpacity=None, categories=["area"]
    )
    return point, area


@pytest.mark.parametrize("nested", [True, False])
def test_single_id_location(nested: bool) -> None:
    feature = _feature("a", alertType="information")
    if nested:
        feature.pop("id")
    else:
        cast(dict[str, object], feature["properties"]).pop("id")
    raw = _feed(_card("a"), features=[feature])
    before = deepcopy(raw)
    validated = validate_search_feed(raw)
    assert not validated.malformed
    assert [card["id"] for card in validated.emergencies] == ["a"]
    assert [row["id"] for row in validated.features] == ["a"]
    assert validated.features[0]["properties"]["alertType"] == "information"
    assert raw == before


@pytest.mark.parametrize("bad", [None, "", False, 3, "a\x00", "b"])
@pytest.mark.parametrize("outer", [True, False])
def test_supplied_id_cannot_use_fallback(bad: object, outer: bool) -> None:
    feature = _feature("a")
    if outer:
        feature["id"] = bad
    else:
        cast(dict[str, object], feature["properties"])["id"] = bad
    validated = validate_search_feed(_feed(_card("a"), _card("b"), features=[feature]))
    assert validated.malformed and "a" in validated.blocked
    assert not validated.features
    assert [card["id"] for card in validated.emergencies] == ([] if bad == "b" else ["b"])


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("duplicates", [False, True])
def test_complementary_pair(reverse: bool, duplicates: bool) -> None:
    point, area = _pair()
    # Mixed ID locations are legal when both agree.
    area["id"] = "a"
    features = [point, area] if not reverse else [area, point]
    if duplicates:
        features += deepcopy(features)
    card = _card("a", geometry=_point())
    raw = _feed(card, features=features)
    before = deepcopy(raw)
    validated = validate_search_feed(raw)
    assert not validated.malformed and not validated.conflicting
    assert len(validated.features) == len(validated.emergencies) == 1
    assert validated.features[0]["id"] == "a"
    assert validated.features[0]["properties"]["orgName"] == "Synthetic Authority"
    assert validated.features[0]["properties"]["alertType"] == "warning"
    assert validated.features[0]["geometry"] == point["geometry"]
    assert "fillColour" not in validated.features[0]["properties"]
    assert "categories" not in validated.features[0]["properties"]
    assert validated.emergencies[0]["geometry"] == card["geometry"]
    assert raw == before
    assert validated == validate_search_feed(_feed(card, features=list(reversed(features))))


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "changes",
    [
        {"state": "qld"},
        {"alertType": "information"},
        {"alertLevel": "Advice"},
        {"orgName": "Another Authority"},
        {"alertLevelInfoPrepared": {"text": "Advice"}},
        {"orgWeb": "https://example.invalid"},
        {"areaDesc": "Different area"},
        {"unknownAuthority": "different"},
        {"categories": {"invalid": True}},
        {"categories": [None]},
        {"categories": [""]},
        {"categories": []},
        {"categories": ["area", "extra"]},
    ],
)
def test_pair_conflicts_are_not_order_dependent(reverse: bool, changes: dict[str, object]) -> None:
    point, area = _pair()
    cast(dict[str, object], area["properties"]).update(changes)
    features = [area, point] if reverse else [point, area]
    validated = validate_search_feed(_feed(_card("a"), features=features))
    assert validated.malformed and "a" in validated.conflicting | validated.blocked
    assert not validated.features and not validated.emergencies


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "geometry",
    [
        None,
        {"type": "MultiPolygon", "coordinates": []},
        _point(),
        {"type": "Polygon", "coordinates": [[[150, -34], [151, -34], [151, -33], [149, -34]]]},
    ],
)
def test_distinct_shapes_outside_exact_pair_quarantined(reverse: bool, geometry: object) -> None:
    point, area = _pair()
    area["geometry"] = geometry
    features = [area, point] if reverse else [point, area]
    validated = validate_search_feed(_feed(_card("a"), features=features))
    assert validated.malformed and "a" in validated.conflicting | validated.blocked
    assert not validated.features and not validated.emergencies


@pytest.mark.parametrize("reverse", [False, True])
def test_polygon_layer_is_not_card_geometry(reverse: bool) -> None:
    point, area = _pair()
    area["geometry"] = _card("a")["geometry"]
    card = _card("a", geometry=_point(), cardBody={})
    rows = [area, point] if reverse else [point, area]
    result = validate_search_feed(_feed(card, features=rows))
    assert not result.malformed
    assert result.emergencies == [card]
    assert result.features[0]["geometry"] == _point()
    cast(dict[str, object], area["properties"])["alertType"] = "other"
    conflict = validate_search_feed(_feed(card, features=rows))
    assert conflict.malformed and not conflict.emergencies and not conflict.features


def test_three_distinct_rows_quarantined() -> None:
    point, area = _pair()
    third = deepcopy(point)
    third["geometry"] = {"type": "Point", "coordinates": [150, -34]}
    for features in ([point, area, third, point], [point, third, area], [third, area, point]):
        validated = validate_search_feed(_feed(_card("a"), features=features))
        assert validated.malformed and "a" in validated.conflicting | validated.blocked
        assert not validated.features and not validated.emergencies


def test_pair_conflicting_top_level_metadata_quarantined() -> None:
    point, area = _pair()
    area["source"] = "unexpected top-level metadata"
    for features in ([point, area], [area, point]):
        validated = validate_search_feed(_feed(_card("a"), features=features))
        assert validated.malformed and validated.conflicting == {"a"}
        assert not validated.features and not validated.emergencies


def test_bool_coordinate_is_not_a_duplicate_of_numeric_coordinate() -> None:
    point, area = _pair()
    point["geometry"] = {"type": "Point", "coordinates": [1, -34]}
    invalid = {**point, "geometry": {"type": "Point", "coordinates": [True, -34]}}
    for features in permutations([point, area, invalid]):
        validated = validate_search_feed(_feed(_card("a"), features=list(features)))
        assert validated.malformed and validated.conflicting == {"a"}
        assert not validated.features and not validated.emergencies


def test_bool_authority_is_not_equal_to_numeric_authority() -> None:
    point, area = _pair()
    cast(dict[str, object], point["properties"])["abcAlertLevel"] = 1
    cast(dict[str, object], area["properties"])["abcAlertLevel"] = True
    for features in ([point, area], [area, point]):
        validated = validate_search_feed(_feed(_card("a"), features=features))
        assert validated.malformed and validated.conflicting == {"a"}
        assert not validated.features and not validated.emergencies


def test_point_with_unexplained_categories_quarantined() -> None:
    point, area = _pair()
    cast(dict[str, object], point["properties"])["categories"] = ["point"]
    validated = validate_search_feed(_feed(_card("a"), features=[point, area]))
    assert validated.malformed and validated.conflicting == {"a"}
    assert not validated.features and not validated.emergencies


def test_pair_without_categories() -> None:
    point, area = _pair()
    cast(dict[str, object], area["properties"]).pop("categories")
    validated = validate_search_feed(_feed(_card("a"), features=[area, point]))
    assert not validated.malformed and len(validated.features) == 1


def test_feature_area_topology_does_not_override_card() -> None:
    point, area = _pair()
    shape = [[150, -34], [151, -34], [151, -33], [150, -34]]
    # Identical members overlap: unusable for containment, but this geometry
    # is never used for safety decisions. Only the card geometry is relevant.
    area["geometry"] = {"type": "MultiPolygon", "coordinates": [[shape], [shape]]}
    card = _card("a", geometry=_point())
    validated = validate_search_feed(_feed(card, features=[area, point]))
    assert not validated.malformed and len(validated.features) == 1
    assert validated.emergencies[0]["geometry"] == card["geometry"]
