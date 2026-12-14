"""Check raw feed records and join each card to its feature (issue #282).

A malformed field is dropped and reported; it never takes another record down.
Cards and features share only an incident ID, so a repeated ID is joined by
matching geometry. Without a match, a field is used only when every candidate
agrees on it. A join is never guessed from feed order.
"""

from __future__ import annotations

import json
from typing import cast

from .const import Emergency, Feature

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


class JoinedFeatures(list[Feature]):
    """One verified feature for each card, in card order."""


def _is_text(value: object) -> bool:
    return value is None or isinstance(value, str)


def readable_cards(emergencies: list[Emergency]) -> tuple[list[Emergency], bool]:
    """Return the usable cards and whether any entry had to be dropped."""
    cards = [
        card
        for card in emergencies
        if isinstance(card, dict) and _is_text(cast(object, card.get("id")))
    ]
    return cards, len(cards) != len(emergencies)


def readable_features(features: object) -> tuple[list[Feature], bool]:
    """Return features with only well-formed fields and whether any was bad."""
    if not isinstance(features, list):
        return [], True
    readable: list[Feature] = []
    bad = False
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
        feature_id = feature.get("id")
        if not _is_text(feature_id):
            feature_id, bad = None, True
        readable.append(
            cast(
                Feature,
                {
                    "id": feature_id or clean.get("id") or "",
                    "geometry": feature.get("geometry"),
                    "properties": clean,
                },
            )
        )
    return readable, bad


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


def _agency(card: Emergency) -> str | None:
    body = cast("dict[str, object]", card).get("cardBody")
    source = body.get("source") if isinstance(body, dict) else None
    return source if isinstance(source, str) else None


def _feature_agency(feature: Feature) -> object:
    return cast("dict[str, object]", feature.get("properties") or {}).get("orgName")


def _states_tier(card: Emergency) -> bool:
    info = cast("dict[str, object]", card).get("alertLevelInfoPrepared")
    return isinstance(info, dict) and bool(info.get("text"))


def join_features(
    emergencies: list[Emergency], features: list[Feature]
) -> tuple[JoinedFeatures, bool]:
    """Return each card's feature and whether any tier evidence was ambiguous."""
    by_id: dict[str, list[Feature]] = {}
    for feature in features:
        properties = cast("dict[str, object]", feature.get("properties") or {})
        feature_id = feature.get("id") or properties.get("id")
        if isinstance(feature_id, str) and feature_id:
            by_id.setdefault(feature_id, []).append(feature)
    cards_by_id: dict[str | None, list[Emergency]] = {}
    for card in emergencies:
        cards_by_id.setdefault(card.get("id"), []).append(card)

    joined = JoinedFeatures()
    ambiguous = False
    for card in emergencies:
        card_id = card.get("id")
        candidates = by_id.get(card_id or "", [])
        # One card and one feature need no comparison of geometry.
        if candidates and (len(candidates) > 1 or len(cards_by_id[card_id]) > 1):
            candidates = _candidates(card, cards_by_id[card_id], candidates)
        properties_list = [cast("dict[str, object]", f.get("properties") or {}) for f in candidates]
        merged: dict[str, object] = {}
        for group in _FIELD_GROUPS:
            values = [{name: p[name] for name in group if name in p} for p in properties_list]
            if not values:
                continue
            if all(value == values[0] for value in values):
                merged |= values[0]
            elif group == _TIER_FIELDS and not _states_tier(card):
                ambiguous = True
        joined.append(cast(Feature, {"id": card_id, "properties": merged}))
    return joined, ambiguous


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
    records = {_claim(copy): _agency(copy) for copy in copies}
    agency = _agency(card)
    if agency is not None and list(records.values()).count(agency) == 1:
        own = [
            f for f in features if _feature_agency(f) == agency and (f in matching or not _shape(f))
        ]
        if own:
            return own
    others = set(records.values()) - {agency, None}
    return [f for f in matching if _feature_agency(f) not in others]
