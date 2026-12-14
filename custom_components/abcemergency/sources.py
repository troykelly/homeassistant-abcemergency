"""Check raw feed records and join each card to its feature (issue #282).

A malformed field is dropped and reported; it never takes another record down.
Cards and features share an incident ID, which alone proves no identity: a
feature is joined only when its geometry and agency do not contradict the card.
A tier also needs one of them to match. Among several candidates a field is used only when they all
agree on it. A join is never guessed from feed order.
"""

from __future__ import annotations

import json
from typing import cast

from shapely import normalize
from shapely.errors import GEOSException
from shapely.geometry import MultiPolygon, Point, Polygon

from .const import STATES, Emergency, Feature

_TEXT_FIELDS = (
    "state",
    "alertLevel",
    "alertType",
    "areaDesc",
    "textSummary",
    "orgName",
    "orgWeb",
)
# Fields that only mean something together. The first group is the tier evidence.
_TIER_FIELDS = ("alertLevel", "alertType", "alertLevelInfoPrepared")
_FIELD_GROUPS = (
    _TIER_FIELDS,
    ("orgName", "orgWeb"),
    ("areaDesc",),
    ("textSummary",),
    ("affectedAbcRegion",),
)


# About 200 m: two point labels of one incident without an area.
_SAME_POINT_DEGREES = 0.002
# About 1 m: rounding of one area written twice.
_SAME_AREA_DEGREES = 0.00001


class JoinedFeatures(list[Feature]):
    """One verified feature for each card, in card order.

    ``states`` holds the states that the map data names for each card and
    whether a verified entry names one, so that it may exclude the card.
    """

    def __init__(
        self,
        features: list[Feature] | None = None,
        states: list[tuple[frozenset[str], bool]] | None = None,
    ) -> None:
        super().__init__(features or [])
        self.states = states if states is not None else [(frozenset(), False)] * len(self)


def _is_position(value: object) -> bool:
    """Return whether a value is a usable [longitude, latitude] position."""
    if not isinstance(value, list | tuple) or len(value) < 2:
        return False
    for number, limit in zip(value[:2], (180, 90), strict=True):
        if isinstance(number, bool) or not isinstance(number, int | float):
            return False
        # NaN fails every comparison, so this rejects it too.
        if not -limit <= number <= limit:
            return False
    return True


def _is_polygon(value: object) -> bool:
    return isinstance(value, list) and all(
        isinstance(ring, list) and all(_is_position(point) for point in ring) for ring in value
    )


def readable_geometry(geometry: object) -> tuple[object, bool]:
    """Return a geometry without unreadable parts and whether any was dropped.

    A polygon with one bad position is dropped whole: removing single vertices
    would invent a different area.
    """
    if not isinstance(geometry, dict):
        return geometry, False
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates")
    if kind == "Point":
        return (geometry, False) if _is_position(coordinates) else (None, True)
    if kind == "Polygon":
        return (geometry, False) if _is_polygon(coordinates) else (None, True)
    if kind == "MultiPolygon":
        if not isinstance(coordinates, list):
            return None, True
        polygons = [polygon for polygon in coordinates if _is_polygon(polygon)]
        if len(polygons) == len(coordinates):
            return geometry, False
        return ({**geometry, "coordinates": polygons} if polygons else None), True
    if kind == "GeometryCollection":
        members = geometry.get("geometries")
        if not isinstance(members, list):
            return None, True
        cleaned = [readable_geometry(member) for member in members]
        kept = [member for member, _ in cleaned if isinstance(member, dict)]
        bad = len(kept) != len(members) or any(dropped for _, dropped in cleaned)
        if not bad:
            return geometry, False
        return ({**geometry, "geometries": kept} if kept else None), True
    return geometry, False


def _is_text(value: object) -> bool:
    return value is None or isinstance(value, str)


def readable_cards(emergencies: list[Emergency]) -> tuple[list[Emergency], bool]:
    """Return the usable cards and whether any entry had to be dropped."""
    if not isinstance(emergencies, list):
        return [], True
    cards = [
        card
        for card in emergencies
        if isinstance(card, dict) and _is_text(cast(object, card.get("id")))
    ]
    return cards, len(cards) != len(emergencies)


def readable_features(features: object) -> tuple[list[Feature], bool, bool]:
    """Return usable features, whether any was malformed and any contradicted itself."""
    if not isinstance(features, list):
        return [], True, False
    readable: list[Feature] = []
    bad = contradicted = False
    for feature in features:
        if not isinstance(feature, dict):
            bad = True
            continue
        properties = feature.get("properties", {})
        if not isinstance(properties, dict):
            properties, bad = {}, True
        clean = dict(properties)
        for name in (*_TEXT_FIELDS, "id"):
            if not _is_text(clean.get(name)):
                del clean[name]
                bad = True
        info = clean.get("alertLevelInfoPrepared")
        if info is not None and not (isinstance(info, dict) and isinstance(info.get("text"), str)):
            del clean["alertLevelInfoPrepared"]
            bad = True
        region = clean.get("affectedAbcRegion")
        if region is not None and not (
            isinstance(region, dict)
            and all(_is_text(region.get(key)) for key in ("brandName", "region"))
        ):
            del clean["affectedAbcRegion"]
            bad = True
        disputed = False
        feature_id = feature.get("id")
        if not _is_text(feature_id):
            feature_id, bad = None, True
        # Two different IDs prove neither a tier nor a state for either one.
        if feature_id and clean.get("id") and feature_id != clean["id"]:
            contradicted = disputed = True
            for name in ("state", *_TIER_FIELDS):
                clean.pop(name, None)
        readable.append(
            cast(
                Feature,
                {
                    "id": feature_id or clean.get("id") or "",
                    "geometry": feature.get("geometry"),
                    "properties": clean,
                    "disputed": disputed,
                },
            )
        )
    return readable, bad, contradicted


def _without_crs(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: _without_crs(item) for key, item in value.items() if key not in ("crs", "bbox")
        }
    if isinstance(value, list):
        return [_without_crs(item) for item in value]
    return value


def _shape(record: object) -> str | None:
    """Return a comparable form of a record's geometry, or None without one."""
    geometry = record.get("geometry") if isinstance(record, dict) else None
    if not isinstance(geometry, dict):
        return None
    return json.dumps(_without_crs(geometry), sort_keys=True, default=str)


def _claim(card: Emergency) -> str:
    """Return what tells two copies of one ID apart, ignoring their times."""
    record = cast("dict[str, object]", card)
    return repr((_shape(card), record.get("cardBody"), record.get("alertLevelInfoPrepared")))


def _agency(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    name = " ".join(value.split()).casefold()
    return name.removeprefix("australian government ") or None


def _source(card: Emergency) -> str | None:
    body = cast("dict[str, object]", card).get("cardBody")
    return _agency(body.get("source")) if isinstance(body, dict) else None


def _feature_agency(feature: Feature) -> str | None:
    return _agency(cast("dict[str, object]", feature.get("properties") or {}).get("orgName"))


def _agencies_differ(card: Emergency, feature: Feature) -> bool:
    source, agency = _source(card), _feature_agency(feature)
    return source is not None and agency is not None and source != agency


def _parts(record: object) -> tuple[list[list[float]], list[list[list[list[float]]]]]:
    """Return the readable points and polygons of a record."""
    points: list[list[float]] = []
    polygons: list[list[list[list[float]]]] = []

    def walk(value: object) -> None:
        if not isinstance(value, dict):
            return
        kind, coordinates = value.get("type"), value.get("coordinates")
        if kind == "Point" and _is_position(coordinates):
            points.append(cast("list[float]", coordinates))
        elif kind == "Polygon" and _is_polygon(coordinates) and coordinates:
            polygons.append(cast("list[list[list[float]]]", coordinates))
        elif kind == "MultiPolygon" and isinstance(coordinates, list):
            for polygon in coordinates:
                walk({"type": "Polygon", "coordinates": polygon})
        elif kind == "GeometryCollection" and isinstance(value.get("geometries"), list):
            for member in value["geometries"]:
                walk(member)

    walk(record.get("geometry") if isinstance(record, dict) else None)
    return points, polygons


def _area(polygons: list[list[list[list[float]]]]) -> MultiPolygon | None:
    """Return the exact area of the polygons, holes included, or None."""
    try:
        return MultiPolygon(
            [
                Polygon([p[:2] for p in rings[0]], [[p[:2] for p in ring] for ring in rings[1:]])
                for rings in polygons
            ]
        )
    except (GEOSException, ValueError):
        return None


def _near(first: list[float], second: list[float]) -> bool:
    return all(
        abs(a - b) <= _SAME_POINT_DEGREES for a, b in zip(first[:2], second[:2], strict=True)
    )


def _covers(area: MultiPolygon, points: list[list[float]]) -> bool:
    try:
        return any(area.covers(Point(p[:2])) for p in points)
    except GEOSException:
        return False


def _place(card: Emergency, feature: Feature) -> bool | None:
    """Return whether two geometries describe one place; None without evidence.

    Two areas must be the same area: equal bounds or nearby centres prove
    nothing. A point belongs to an area only when the area covers it.
    """
    shape, other = _shape(card), _shape(feature)
    if shape is None or other is None:
        return None
    if shape == other:
        return True
    points, polygons = _parts(card)
    other_points, other_polygons = _parts(feature)
    area = _area(polygons) if polygons else None
    other_area = _area(other_polygons) if other_polygons else None
    if area is not None and other_area is not None:
        return bool(normalize(area).equals_exact(normalize(other_area), _SAME_AREA_DEGREES))
    if any(_near(a, b) for a in points for b in other_points):
        return True
    if area is not None and other_points:
        return _covers(area, other_points)
    if other_area is not None and points:
        return _covers(other_area, points)
    return False if points and other_points else None


def _compatible(card: Emergency, feature: Feature) -> bool:
    """Return whether a feature of this ID can describe this record at all."""
    place = _place(card, feature)
    return place is True or (place is None and not _agencies_differ(card, feature))


def _proves(card: Emergency, feature: Feature) -> bool:
    """Return whether more than the ID ties a feature's tier to this record."""
    if _agencies_differ(card, feature):
        return False
    agency = _source(card)
    return _place(card, feature) is True or (
        agency is not None and agency == _feature_agency(feature)
    )


def _states_tier(card: Emergency) -> bool:
    info = cast("dict[str, object]", card).get("alertLevelInfoPrepared")
    return isinstance(info, dict) and bool(info.get("text"))


def _holds_tier(values: dict[str, object]) -> bool:
    info = values.get("alertLevelInfoPrepared")
    return bool(values.get("alertLevel")) or (isinstance(info, dict) and bool(info.get("text")))


def _state(feature: Feature) -> str | None:
    state = cast("dict[str, object]", feature.get("properties") or {}).get("state")
    lowered = state.lower() if isinstance(state, str) else None
    return lowered if lowered in STATES else None


def join_features(
    emergencies: list[Emergency], features: list[Feature]
) -> tuple[JoinedFeatures, bool]:
    """Return each card's feature and whether cards and features disagree."""
    by_id: dict[str, list[Feature]] = {}
    for feature in features:
        properties = cast("dict[str, object]", feature.get("properties") or {})
        feature_id = feature.get("id") or properties.get("id")
        if isinstance(feature_id, str) and feature_id:
            by_id.setdefault(feature_id, []).append(feature)
    cards_by_id: dict[str | None, list[Emergency]] = {}
    for card in emergencies:
        cards_by_id.setdefault(card.get("id"), []).append(card)

    # A feature that fits no record of its ID contradicts them.
    contradicted = {
        card_id
        for card_id, group in by_id.items()
        if card_id in cards_by_id
        for feature in group
        if not any(_compatible(card, feature) for card in cards_by_id[card_id])
    }
    any_disputed = bool(contradicted)
    joined: list[Feature] = []
    states: list[tuple[frozenset[str], bool]] = []
    for card in emergencies:
        card_id = card.get("id")
        same_id = by_id.get(card_id or "", [])
        candidates = [f for f in same_id if _compatible(card, f)]
        if candidates and len(cards_by_id[card_id]) > 1:
            candidates = _candidates(card, cards_by_id[card_id], candidates)
        # Any entry of the ID that names the monitored state keeps the card,
        # but only an entry verified as this record may exclude it.
        states.append(
            (
                frozenset(state for f in same_id if (state := _state(f))),
                any(_state(f) and _proves(card, f) for f in candidates),
            )
        )
        merged: dict[str, object] = {}
        disputed = card_id in contradicted or any(
            cast("dict[str, object]", f).get("disputed") is True for f in same_id
        )
        for group in _FIELD_GROUPS:
            values = []
            for feature in candidates:
                properties = cast("dict[str, object]", feature.get("properties") or {})
                values.append({name: properties[name] for name in group if name in properties})
                if group == _TIER_FIELDS and not _proves(card, feature):
                    disputed = disputed or (_holds_tier(values[-1]) and not _states_tier(card))
                    values[-1] = {}
            if not values:
                continue
            if all(value == values[0] for value in values):
                merged |= values[0]
            elif group == _TIER_FIELDS and not _states_tier(card):
                disputed = True
        any_disputed = any_disputed or disputed
        joined.append(cast(Feature, {"id": card_id, "properties": merged, "disputed": disputed}))
    return JoinedFeatures(joined, states), any_disputed


def _candidates(card: Emergency, copies: list[Emergency], features: list[Feature]) -> list[Feature]:
    """Return the features that can belong to one of several records of an ID."""
    shape = _shape(card)
    matching = [f for f in features if shape is not None and _shape(f) == shape]
    if not matching:
        claims = {_claim(copy): _shape(copy) for copy in copies}
        taken = set(claims.values()) - {None}
        shapes = {_shape(f) for f in features} - {None}
        matching = [f for f in features if _shape(f) not in taken]
        # Fewer features than unmatched records: one of them has none.
        unmatched = sum(1 for other in claims.values() if other is None or other not in shapes)
        if matching and len(matching) < unmatched:
            matching.append(cast(Feature, {"properties": {}}))
    # An agency name verifies a join only when one record of the ID carries it.
    records = {_claim(copy): _source(copy) for copy in copies}
    agency = _source(card)
    if agency is not None and list(records.values()).count(agency) == 1:
        own = [
            f for f in features if _feature_agency(f) == agency and (f in matching or not _shape(f))
        ]
        if own:
            return own
    others = set(records.values()) - {agency, None}
    return [f for f in matching if _feature_agency(f) not in others]
