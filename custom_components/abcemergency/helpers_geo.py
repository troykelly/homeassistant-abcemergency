"""Geospatial helper functions for ABC Emergency.

This module provides point-in-polygon detection for containment checking
of emergency incident zones. Uses Shapely's prepared geometries for
efficient repeated containment checks.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

from shapely.geometry import Point, Polygon
from shapely.prepared import prep

if TYPE_CHECKING:
    from .const import StoredPolygon
    from .models import EmergencyIncident

_LOGGER = logging.getLogger(__name__)
_PREPARED_CACHE_MAX_ENTRIES = 256
_PREPARED_CACHE: OrderedDict[str, list[Any]] = OrderedDict()


def _polygon_cache_key(polygons: list[StoredPolygon]) -> str:
    """Return a content key that includes every exterior and interior ring."""
    payload = json.dumps(polygons, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def stored_polygon_to_shapely(poly_data: StoredPolygon) -> Polygon:
    """Convert stored polygon data to Shapely Polygon.

    Args:
        poly_data: Stored polygon data with outer_ring and optional inner_rings.

    Returns:
        Shapely Polygon object.
    """
    # Shapely uses (x, y) which is (longitude, latitude)
    shell = [(coord[0], coord[1]) for coord in poly_data["outer_ring"]]
    holes = None
    inner_rings = poly_data.get("inner_rings")
    if inner_rings is not None:
        holes = [[(coord[0], coord[1]) for coord in ring] for ring in inner_rings]
    return Polygon(shell, holes)


def _build_prepared_polygons(polygons: list[StoredPolygon]) -> list[Any]:
    """Build prepared Shapely polygon objects for efficient containment checks.

    Args:
        polygons: List of stored polygon data.

    Returns:
        List of prepared Shapely geometries (PreparedGeometry objects).
    """
    prepared = []
    for poly_data in polygons:
        try:
            polygon = stored_polygon_to_shapely(poly_data)
            if polygon.is_valid:
                prepared.append(prep(polygon))
        except Exception:
            # Skip malformed polygons
            _LOGGER.debug("Skipping malformed polygon during preparation")
            continue
    return prepared


def get_prepared_polygons(incident: EmergencyIncident) -> list[Any]:
    """Get prepared Shapely polygons for an incident, creating cache if needed.

    This function lazily creates and caches prepared polygon geometries on
    the incident object for efficient repeated containment checks.

    Args:
        incident: Emergency incident to get prepared polygons for.

    Returns:
        List of prepared Shapely geometries. Empty list if no valid polygons.
    """
    # Return cached if available
    if incident._prepared_polygons is not None:
        return incident._prepared_polygons

    # Cache immutable geometry content across newly parsed poll incidents.
    polygons = incident.polygons or []
    cache_key = _polygon_cache_key(polygons)
    cached = _PREPARED_CACHE.get(cache_key)
    if cached is not None:
        _PREPARED_CACHE.move_to_end(cache_key)
        incident._prepared_polygons = cached
        return cached

    prepared = _build_prepared_polygons(polygons)
    _PREPARED_CACHE[cache_key] = prepared
    _PREPARED_CACHE.move_to_end(cache_key)
    if len(_PREPARED_CACHE) > _PREPARED_CACHE_MAX_ENTRIES:
        _PREPARED_CACHE.popitem(last=False)
    incident._prepared_polygons = prepared
    return prepared


def point_in_polygons(
    latitude: float,
    longitude: float,
    polygons: list[StoredPolygon] | None,
) -> bool:
    """Check if a geographic point is inside any of the given polygons.

    Note: For repeated checks on the same incident, prefer using
    point_in_incident() which uses cached prepared geometries.

    Args:
        latitude: Point latitude (y-coordinate).
        longitude: Point longitude (x-coordinate).
        polygons: List of stored polygon data, or None.

    Returns:
        True if point is inside any polygon, False otherwise.
    """
    if not polygons:
        return False

    point = Point(longitude, latitude)  # Shapely: (x, y) = (lon, lat)

    for poly_data in polygons:
        try:
            polygon = stored_polygon_to_shapely(poly_data)
            if polygon.is_valid and polygon.contains(point):
                return True
        except Exception:
            # Skip malformed polygons - log but don't crash
            _LOGGER.debug("Skipping malformed polygon during containment check")
            continue

    return False


def prepare_incident_geometry(incident: EmergencyIncident) -> list[Any]:
    """Build or retrieve prepared geometry for one incident."""
    return get_prepared_polygons(incident)


def point_in_incident(
    latitude: float,
    longitude: float,
    incident: EmergencyIncident,
) -> bool:
    """Check if a geographic point is inside an incident's polygons.

    This function uses cached prepared geometries for efficient repeated
    containment checks on the same incident.

    Args:
        latitude: Point latitude (y-coordinate).
        longitude: Point longitude (x-coordinate).
        incident: Emergency incident to check against.

    Returns:
        True if point is inside any of the incident's polygons, False otherwise.
    """
    if not incident.has_polygon:
        return False

    prepared_polys = get_prepared_polygons(incident)
    if not prepared_polys:
        return False

    point = Point(longitude, latitude)  # Shapely: (x, y) = (lon, lat)

    for prepared in prepared_polys:
        try:
            if prepared.contains(point):
                return True
        except Exception:
            _LOGGER.debug("Error during prepared geometry containment check")
            continue

    return False
