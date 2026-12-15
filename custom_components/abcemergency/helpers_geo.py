"""Geospatial helper functions for ABC Emergency.

This module provides point-in-polygon detection for containment checking
of emergency incident zones. Uses Shapely's prepared geometries for
efficient repeated containment checks.
"""

from __future__ import annotations

import logging
from array import array
from typing import TYPE_CHECKING, Any

from shapely.geometry import Point, Polygon
from shapely.prepared import prep

if TYPE_CHECKING:
    from .const import StoredPolygon
    from .models import EmergencyIncident

_LOGGER = logging.getLogger(__name__)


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


def snapshot_polygons(polygons: list[StoredPolygon] | None) -> bytes:
    """Copy ring coordinates into one immutable byte string.

    Only the first two numbers of each point are read, as Shapely does. A polygon
    that cannot be read (a missing ring, a short or non-numeric point) is stored
    as a skipped polygon, so one bad record never hides a valid polygon. The
    result holds no Python container, so the garbage collector never walks it
    (issue #294), and equal rings always give equal bytes.

    Layout, as 8-byte floats: polygon count, then for each polygon its ring
    count (0 means skipped) and, for each ring, its point count and its
    longitude and latitude pairs.
    """
    items = polygons or []
    data = array("d", [float(len(items))])
    for polygon in items:
        try:
            rings = [polygon["outer_ring"], *(polygon.get("inner_rings") or [])]
            chunk = array("d", [float(len(rings))])
            for ring in rings:
                chunk.append(float(len(ring)))
                chunk.extend([float(point[axis]) for point in ring for axis in (0, 1)])
        except Exception:
            chunk = array("d", [0.0])
        data.extend(chunk)
    return data.tobytes()


def snapshot_point_count(snapshot: bytes) -> int:
    """Return the size of a snapshot in coordinate pairs, for bounding work."""
    return len(snapshot) // 16


def _polygons_from_snapshot(snapshot: bytes) -> list[StoredPolygon]:
    """Rebuild the readable polygons of a snapshot, in order."""
    data = array("d")
    data.frombytes(snapshot)
    polygons: list[StoredPolygon] = []
    position = 1
    for _ in range(int(data[0])):
        ring_count = int(data[position])
        position += 1
        rings: list[list[list[float]]] = []
        for _ in range(ring_count):
            size = int(data[position])
            position += 1
            ring = data[position : position + 2 * size]
            position += 2 * size
            rings.append([[ring[index], ring[index + 1]] for index in range(0, 2 * size, 2)])
        if rings:
            polygons.append({"outer_ring": rings[0], "inner_rings": rings[1:] or None})
    return polygons


def prepare_snapshot(snapshot: bytes) -> list[Any]:
    """Build prepared polygons from a snapshot, skipping unreadable polygons."""
    return _build_prepared_polygons(_polygons_from_snapshot(snapshot))


def get_prepared_polygons(incident: EmergencyIncident) -> list[Any]:
    """Get prepared Shapely polygons for an incident, creating cache if needed.

    This function lazily creates and caches prepared polygon geometries on
    the incident object for efficient repeated containment checks.

    Args:
        incident: Emergency incident to get prepared polygons for.

    Returns:
        List of prepared Shapely geometries. Empty list if no valid polygons.
    """
    # A cached result is valid only while the current ring coordinates match,
    # also when the rings were edited in place.
    snapshot = snapshot_polygons(incident.polygons)
    prepared = incident._prepared_polygons
    if prepared is not None and incident._prepared_polygon_source == snapshot:
        return prepared

    prepared = prepare_snapshot(snapshot)
    incident._prepared_polygons = prepared
    incident._prepared_polygon_source = snapshot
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
