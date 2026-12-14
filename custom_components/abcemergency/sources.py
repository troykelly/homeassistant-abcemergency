"""Check raw feed records and join each card to its feature (issue #282).

A malformed field is dropped and reported; it never takes another record down.
Cards and features share an incident ID, which alone proves no identity: a
feature supplies a fact only when neither its agency nor its geometry
contradicts the card and one of them matches. Among several candidates a field is used only when they all
agree on it. A join is never guessed from feed order.
"""

from __future__ import annotations

import json
from typing import cast

from shapely import normalize
from shapely.errors import GEOSException
from shapely.geometry import Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .const import STATES, AlertLevelInfo, Emergency, Feature
from .helpers import calculate_distance
from .helpers_geo import crosses_antimeridian
from .warning_levels import resolve_warning_levels

_TEXT_FIELDS = (
    "state",
    "alertLevel",
    "alertType",
    "areaDesc",
    "textSummary",
    "orgName",
    "orgWeb",
)
_TIER_ORDER = {"Advice": 1, "Watch and Act": 2, "Emergency Warning": 3}
# Fields that only mean something together. The first group is the tier evidence.
_TIER_FIELDS = ("alertLevel", "alertType", "alertLevelInfoPrepared")
_FIELD_GROUPS = (
    _TIER_FIELDS,
    ("orgName", "orgWeb"),
    ("areaDesc",),
    ("textSummary",),
    ("affectedAbcRegion",),
)


# Two point labels of one incident without an area are at most this far apart.
_SAME_POINT_KM = 0.2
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
        # IDs whose own map data disagrees, and whether an entry fits no card.
        self.disputed_ids: frozenset[str] = frozenset()
        self.orphaned = False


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
    return (
        isinstance(value, list)
        and bool(value)
        and all(
            isinstance(ring, list) and len(ring) >= 3 and all(_is_position(point) for point in ring)
            for ring in value
        )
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
        if not isinstance(coordinates, list) or not coordinates:
            return None, True
        polygons = [polygon for polygon in coordinates if _is_polygon(polygon)]
        if len(polygons) == len(coordinates):
            return geometry, False
        return ({**geometry, "coordinates": polygons} if polygons else None), True
    if kind == "GeometryCollection":
        members = geometry.get("geometries")
        if not isinstance(members, list) or not members:
            return None, True
        cleaned = [readable_geometry(member) for member in members]
        kept = [member for member, _ in cleaned if isinstance(member, dict)]
        bad = len(kept) != len(members) or any(dropped for _, dropped in cleaned)
        if not bad:
            return geometry, False
        return ({**geometry, "geometries": kept} if kept else None), True
    return None, True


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


def readable_features(
    features: object,
) -> tuple[list[Feature], frozenset[str], bool, bool]:
    """Return usable features and what was wrong with them.

    The other values are the IDs of malformed entries, whether a malformed
    entry has no ID and whether any entry contradicted itself.
    """
    if not isinstance(features, list):
        return [], frozenset(), True, False
    readable: list[Feature] = []
    flawed: set[str] = set()
    unowned = contradicted = False
    for feature in features:
        if not isinstance(feature, dict):
            unowned = True
            continue
        bad = False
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
        # An unknown state or unreadable position leaves the record unresolved.
        state = clean.get("state")
        geometry = feature.get("geometry")
        if (state and str(state).lower() not in STATES) or (
            geometry is not None
            and (not isinstance(geometry, dict) or readable_geometry(geometry)[1])
        ):
            bad = True
        # Two different IDs prove neither a tier nor a state for either one.
        if feature_id and clean.get("id") and feature_id != clean["id"]:
            contradicted = disputed = True
            for name in ("state", *_TIER_FIELDS):
                clean.pop(name, None)
        if bad:
            names = {str(i) for i in (feature.get("id"), properties.get("id")) if i and _is_text(i)}
            flawed |= names
            unowned = unowned or not names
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
    return readable, frozenset(flawed), unowned, contradicted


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
    return json.dumps(
        (_shape(card), record.get("cardBody"), record.get("alertLevelInfoPrepared")),
        sort_keys=True,
        default=str,
    )


def _written_alike(value: object) -> object:
    """Return a JSON value without differences of writing, keeping its types."""
    if isinstance(value, dict):
        return {str(key): _written_alike(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_written_alike(item) for item in value]
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    # 1 and 1.0 are one number; true is not a number.
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def record_key(card: Emergency) -> str:
    """Return what makes a listed card a further record of its search.

    Key order, number form, spacing, case, the start of a ring and the times of
    an update do not. A different fact does.
    """
    record = dict(cast("dict[str, object]", card))
    record.pop("emergencyTimestampPrepared", None)
    geometry = record.get("geometry")
    points, polygons = _parts(card)
    area = _area(polygons) if polygons else None
    # An area that cannot be read in full is compared as written.
    if area is not None and not readable_geometry(geometry)[1]:
        record["geometry"] = [sorted(p[:2] for p in points), normalize(area).wkt]
    elif isinstance(geometry, dict):
        record["geometry"] = _without_crs(geometry)
    # IDs are compared exactly, as they are when records are published.
    written = cast("dict[str, object]", _written_alike(record))
    written["id"] = record.get("id")
    return json.dumps(written, sort_keys=True, default=str)


def agency_name(value: object) -> str | None:
    """Return an agency name in a comparable form."""
    if not isinstance(value, str):
        return None
    name = " ".join(value.split()).casefold()
    return name.removeprefix("australian government ") or None


def _source(card: Emergency) -> str | None:
    body = cast("dict[str, object]", card).get("cardBody")
    return agency_name(body.get("source")) if isinstance(body, dict) else None


def _feature_agency(feature: Feature) -> str | None:
    return agency_name(cast("dict[str, object]", feature.get("properties") or {}).get("orgName"))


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


def _area(polygons: list[list[list[list[float]]]]) -> BaseGeometry | None:
    """Return the area that the polygons cover, or None if one is not valid."""
    if any(crosses_antimeridian(ring) for rings in polygons for ring in rings):
        return None
    try:
        parts = [
            Polygon([p[:2] for p in rings[0]], [[p[:2] for p in ring] for ring in rings[1:]])
            for rings in polygons
        ]
        if not all(part.is_valid for part in parts):
            return None
        return unary_union(parts)
    except (GEOSException, ValueError):
        return None


def has_invalid_area(record: object) -> bool:
    """Return whether a record draws an area that cannot prove containment."""
    polygons = _parts(record)[1]
    return bool(polygons) and _area(polygons) is None


def _same_area(area: BaseGeometry, other: BaseGeometry) -> bool:
    """Return whether two valid areas are one, however their rings are written."""
    return bool(
        area.equals(other) or normalize(area).equals_exact(normalize(other), _SAME_AREA_DEGREES)
    )


def _near(first: list[float], second: list[float]) -> bool:
    return calculate_distance(first[1], first[0], second[1], second[0]) <= _SAME_POINT_KM


def _place(card: Emergency, feature: Feature) -> bool | None:
    """Return whether two geometries describe one place; None without evidence.

    An area is judged by its topology alone: a point must be covered by it and
    another area must equal it. Neither bounds nor nearby centres stand in.
    A map geometry that cannot be read or built never agrees.
    """
    geometry = cast("dict[str, object]", feature).get("geometry")
    if geometry is None:
        return None
    shape = _shape(card)
    if shape is None:
        return None
    # Identical text does not make an invalid area a place.
    if has_invalid_area(card) or has_invalid_area(feature):
        return False
    if shape == _shape(feature):
        return True
    if readable_geometry(geometry)[1]:
        return False
    points, polygons = _parts(card)
    other_points, other_polygons = _parts(feature)
    area = _area(polygons) if polygons else None
    other_area = _area(other_polygons) if other_polygons else None
    if area is not None and other_area is not None:
        return _same_area(area, other_area)
    # Every point must agree: one that lies elsewhere contradicts the rest.
    if area is not None:
        return bool(other_points) and all(area.covers(Point(p[:2])) for p in other_points)
    if other_area is not None:
        return bool(points) and all(other_area.covers(Point(p[:2])) for p in points)
    return bool(points and other_points) and all(
        any(_near(a, b) for a in points) for b in other_points
    )


def _compatible(card: Emergency, feature: Feature) -> bool:
    """Return whether a feature of this ID can describe this record at all."""
    place = _place(card, feature)
    return place is True or (place is None and not _agencies_differ(card, feature))


def _proves(card: Emergency, feature: Feature) -> bool:
    """Return whether more than the ID ties a feature to this record.

    Every fact taken from the map data needs this: tier, state, area and source.
    """
    if cast("dict[str, object]", feature).get("disputed") is True:
        return False
    # Another agency's entry at the same place proves nothing about this record.
    if _agencies_differ(card, feature) or not _compatible(card, feature):
        return False
    agency = _source(card)
    return _place(card, feature) is True or (
        agency is not None and agency == _feature_agency(feature)
    )


def _ambiguous(feature: Feature, cards: list[Emergency]) -> bool:
    """Return whether an entry fits several records and cannot say which.

    Without an agency name it cannot choose between agencies, and without a
    geometry it cannot choose between places.
    """
    provers = [card for card in cards if _proves(card, feature)]
    if _feature_agency(feature) is None and len({_source(card) for card in provers}) > 1:
        return True
    return cast("dict[str, object]", feature).get("geometry") is None and any(
        _shape(first) != _shape(second) and _place(first, cast(Feature, second)) is not True
        for first in provers
        for second in provers
    )


def _comparable(value: object) -> object:
    """Return a map value without differences of case and spacing."""
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    if isinstance(value, dict):
        return {key: _comparable(item) for key, item in value.items()}
    return value


def _holds_fact(feature: Feature) -> bool:
    properties = cast("dict[str, object]", feature.get("properties") or {})
    return _holds_tier(properties) or any(
        properties.get(name) for name in ("areaDesc", "textSummary", "orgWeb")
    )


def _card_tier(card: Emergency) -> int:
    info = cast("dict[str, object]", card).get("alertLevelInfoPrepared")
    text = info.get("text") if isinstance(info, dict) else None
    tier = resolve_warning_levels("", text if isinstance(text, str) else "").official_warning_tier
    return _TIER_ORDER.get(tier or "", 0)


def _feature_tier(feature: Feature) -> int:
    properties = cast("dict[str, object]", feature.get("properties") or {})
    tier = resolve_warning_levels(
        "",
        "",
        cast("str | None", properties.get("alertLevel")),
        None,
        cast("AlertLevelInfo | None", properties.get("alertLevelInfoPrepared")),
    ).official_warning_tier
    return _TIER_ORDER.get(tier or "", 0)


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
    emergencies: list[Emergency],
    features: list[Feature],
    peers: list[Emergency] | None = None,
) -> tuple[JoinedFeatures, bool]:
    """Return each card's feature and whether cards and features disagree.

    ``peers`` are the cards of every response of this poll, so that an entry
    which names no agency is not attributed by which response listed it.
    """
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
    disputed_ids: set[str] = set()
    for card in emergencies:
        card_id = card.get("id")
        same_id = by_id.get(card_id or "", [])
        same_id_cards = [c for c in peers or emergencies if c.get("id") == card_id]
        unattributable = [f for f in same_id if _ambiguous(f, same_id_cards)]
        candidates = [f for f in same_id if _compatible(card, f) and f not in unattributable]
        if candidates and len(cards_by_id[card_id]) > 1:
            candidates = _candidates(card, cards_by_id[card_id], candidates)
        # Any entry of the ID that names the monitored state keeps the card. It
        # is excluded only when all its evidence is verified: each of its
        # entries names a state, and no entry of the ID is left unexplained.
        states.append(
            (
                frozenset(state for f in same_id if (state := _state(f))),
                bool(candidates)
                and all(_state(f) and _proves(card, f) for f in candidates)
                and all(any(_proves(copy, f) for copy in cards_by_id[card_id]) for f in same_id),
            )
        )
        merged: dict[str, object] = {}
        disputed = card_id in contradicted or any(
            cast("dict[str, object]", f).get("disputed") is True for f in same_id
        )
        disputed = disputed or any(_holds_fact(f) for f in unattributable)
        # A higher tier in the map data that is not used here, and that no
        # other record accounts for, leaves this record's tier unsettled.
        stated = _card_tier(card)
        for feature in same_id:
            used = not stated and _proves(card, feature)
            elsewhere = any(
                copy is not card and _claim(copy) != _claim(card) and _proves(copy, feature)
                for copy in cards_by_id[card_id]
            )
            if not used and not elsewhere and _feature_tier(feature) > stated:
                disputed = True
        for group in _FIELD_GROUPS:
            values = []
            for feature in candidates:
                properties = cast("dict[str, object]", feature.get("properties") or {})
                values.append({name: properties[name] for name in group if name in properties})
                if not _proves(card, feature):
                    if group == _TIER_FIELDS:
                        disputed = disputed or (_holds_tier(values[-1]) and not _states_tier(card))
                    values[-1] = {}
            if not values:
                continue
            if all(_comparable(value) == _comparable(values[0]) for value in values):
                # The same spelling in every input order.
                merged |= min(values, key=repr)
            elif group == _TIER_FIELDS and not _states_tier(card):
                disputed = True
        any_disputed = any_disputed or disputed
        if disputed and card_id:
            disputed_ids.add(card_id)
        joined.append(cast(Feature, {"id": card_id, "properties": merged, "disputed": disputed}))
    result = JoinedFeatures(joined, states)
    # An entry with two IDs makes both records uncertain.
    for feature in features:
        if cast("dict[str, object]", feature).get("disputed") is True:
            properties = cast("dict[str, object]", feature.get("properties") or {})
            disputed_ids.update(str(i) for i in (feature.get("id"), properties.get("id")) if i)
    result.disputed_ids = frozenset(disputed_ids)
    # An entry that no card carries may be a warning that the list left out.
    result.orphaned = any(
        (f.get("id") or cast("dict[str, object]", f.get("properties") or {}).get("id"))
        not in cards_by_id
        for f in features
    )
    return result, any_disputed


def _candidates(card: Emergency, copies: list[Emergency], features: list[Feature]) -> list[Feature]:
    """Return the features that can belong to one of several records of an ID."""
    matching = [f for f in features if _place(card, f) is True]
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
