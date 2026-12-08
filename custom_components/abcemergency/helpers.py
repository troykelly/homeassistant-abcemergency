"""Helper functions for ABC Emergency integration.

This module provides utility functions for geographic calculations,
including distance, bearing, and compass direction conversions.
"""

from __future__ import annotations

import html
import itertools
import math
import re

from .const import INCIDENT_TYPE_TO_RADIUS_CATEGORY, RadiusCategoryLiteral

# Earth's radius in kilometers
EARTH_RADIUS_KM = 6371.0

# Matches any HTML/XML tag so source free-text fields render as plain text.
_HTML_TAG_RE = re.compile(r"<[^>]+>")
# Collapses runs of whitespace (including newlines) left by tag removal.
_WHITESPACE_RE = re.compile(r"\s+")


def sanitize_web_url(value: str | None) -> str | None:
    """Return a trusted http(s) link, or None for an empty or unsafe value.

    Source agency links (``orgWeb``) must never surface a non-web scheme such
    as ``javascript:`` into an attribute that a dashboard could render as a
    clickable link (issue #141).

    Args:
        value: Raw URL field from the feed, or None.

    Returns:
        The trimmed URL when it has an http/https scheme, otherwise None.
    """
    if not value:
        return None
    trimmed = value.strip()
    if trimmed.lower().startswith(("http://", "https://")):
        return trimmed
    return None


def sanitize_plain_text(value: str | None) -> str | None:
    """Return a trimmed, HTML-free, single-line version of a source text field.

    Source free-text fields (area description, summary) are rendered as plain
    text attributes. This unescapes HTML entities first, then strips any HTML
    markup (including markup that was only revealed by decoding entities,
    such as ``&lt;b&gt;``), collapses whitespace runs into single spaces, and
    returns None for an empty or missing value so callers can hide the field
    entirely (issue #141).

    Entities must be decoded before tags are stripped: decoding after
    stripping would leave an entity-encoded tag (for example
    ``&lt;b&gt;Evacuate&lt;/b&gt;``) as literal ``<b>Evacuate</b>`` markup in
    the output.

    Args:
        value: Raw text field from the feed, or None.

    Returns:
        A sanitized plain-text string, or None if there is nothing to show.
    """
    if not value:
        return None
    unescaped = html.unescape(value)
    without_tags = _HTML_TAG_RE.sub(" ", unescaped)
    collapsed = _WHITESPACE_RE.sub(" ", without_tags).strip()
    return collapsed or None


def calculate_distance(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Calculate distance between two points in kilometers using Haversine formula.

    The Haversine formula determines the great-circle distance between two points
    on a sphere given their longitudes and latitudes.

    Args:
        lat1: Latitude of first point in degrees.
        lon1: Longitude of first point in degrees.
        lat2: Latitude of second point in degrees.
        lon2: Longitude of second point in degrees.

    Returns:
        Distance between the two points in kilometers.
    """
    # Convert to radians
    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    delta_lat = math.radians(lat2 - lat1)
    delta_lon = math.radians(lon2 - lon1)

    # Haversine formula
    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return EARTH_RADIUS_KM * c


def get_bearing(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Calculate initial bearing from point 1 to point 2 in degrees.

    The bearing is the direction you would need to travel from point 1
    to reach point 2, measured clockwise from north.

    Args:
        lat1: Latitude of first point in degrees.
        lon1: Longitude of first point in degrees.
        lat2: Latitude of second point in degrees.
        lon2: Longitude of second point in degrees.

    Returns:
        Bearing in degrees (0-360), where 0 is north, 90 is east, etc.
    """
    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    delta_lon = math.radians(lon2 - lon1)

    x = math.sin(delta_lon) * math.cos(lat2_rad)
    y = math.cos(lat1_rad) * math.sin(lat2_rad) - math.sin(lat1_rad) * math.cos(
        lat2_rad
    ) * math.cos(delta_lon)

    bearing_rad = math.atan2(x, y)
    bearing_deg = math.degrees(bearing_rad)

    # Normalize to 0-360
    return (bearing_deg + 360) % 360


def bearing_to_direction(bearing: float) -> str:
    """Convert bearing in degrees to compass direction.

    Args:
        bearing: Bearing in degrees (any value, will be normalized).

    Returns:
        One of 8 compass directions: N, NE, E, SE, S, SW, W, NW.
    """
    # Normalize bearing to 0-360
    bearing = bearing % 360

    # Each direction covers 45 degrees, centered on the cardinal/intercardinal points
    # N: 337.5 - 22.5 (includes 0)
    # NE: 22.5 - 67.5
    # E: 67.5 - 112.5
    # SE: 112.5 - 157.5
    # S: 157.5 - 202.5
    # SW: 202.5 - 247.5
    # W: 247.5 - 292.5
    # NW: 292.5 - 337.5

    directions = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

    # Add 22.5 to shift the boundaries (so 0 is center of N, not edge)
    # Then divide by 45 to get the index
    index = int((bearing + 22.5) / 45) % 8

    return directions[index]


def get_radius_category(event_type: str) -> RadiusCategoryLiteral:
    """Get the radius category for an incident event type.

    Maps incident types from the API to radius categories used for
    per-type radius configuration.

    Args:
        event_type: The event type string from the API (e.g., "Bushfire", "Flood").

    Returns:
        The radius category for this event type.
    """
    return INCIDENT_TYPE_TO_RADIUS_CATEGORY.get(event_type, "other")


# Approximate bounding boxes for Australian states/territories
# Format: (min_lat, max_lat, min_lon, max_lon)
STATE_BOUNDING_BOXES: dict[str, tuple[float, float, float, float]] = {
    "act": (-35.92, -35.12, 148.76, 149.40),  # ACT
    "nsw": (-37.50, -28.16, 140.99, 153.64),  # NSW
    "nt": (-26.00, -10.97, 129.00, 138.00),  # NT
    "qld": (-29.18, -10.69, 138.00, 153.55),  # QLD
    "sa": (-38.06, -26.00, 129.00, 141.00),  # SA
    "tas": (-43.65, -39.45, 143.82, 148.48),  # TAS
    "vic": (-39.20, -33.98, 140.96, 149.98),  # VIC
    "wa": (-35.13, -13.69, 112.92, 129.00),  # WA
}


# NSW/VIC boxes overlap far beyond the real border (inland NSW lies inside the VIC box).
# Policy (issue #122, bounding boxes only; no state polygons are available):
# - Every point in the NSW and VIC boxes returns both states, so VIC incidents
#   within a radius of a VIC town (for example Kerang, Swan Hill, Cohuna, Wodonga,
#   Corryong) are fetched. Over-fetching a state is harmless: the state filter (#117)
#   and the distance checks still apply.
# - Inland NSW is the exception: a point more than _INLAND_NSW_MARGIN_DEG (about 111 km)
#   north of the reference border returns NSW only (Yass, Goulburn, Tumut, Wagga).
#   The margin exceeds the largest default radius (100 km) plus the border approximation
#   error, so no VIC incident inside a configured radius is lost for those points.
# The reference border is a polyline (lon, lat) along the Murray and the Snowy River.
# It is an approximation, not a sourced polygon.
_NSW_VIC_REFERENCE_BORDER: tuple[tuple[float, float], ...] = (
    (141.00, -34.05),
    (142.15, -34.20),
    (143.55, -35.34),
    (144.75, -36.13),
    (146.90, -36.08),
    (148.26, -36.46),
    (149.13, -37.00),
    (149.98, -37.50),
)
_INLAND_NSW_MARGIN_DEG = 1.0


def _in_box(latitude: float, longitude: float, state_code: str) -> bool:
    """Return True when a coordinate lies inside a state's bounding box."""
    min_lat, max_lat, min_lon, max_lon = STATE_BOUNDING_BOXES[state_code]
    return min_lat <= latitude <= max_lat and min_lon <= longitude <= max_lon


def _reference_border_latitude(longitude: float) -> float:
    """Return the reference NSW/VIC border latitude at a longitude.

    Linear interpolation along _NSW_VIC_REFERENCE_BORDER. Callers pass only
    longitudes inside the NSW/VIC box overlap, which the polyline covers.
    """
    lon_clamped = min(
        max(longitude, _NSW_VIC_REFERENCE_BORDER[0][0]), _NSW_VIC_REFERENCE_BORDER[-1][0]
    )
    (lon0, lat0), (lon1, lat1) = next(
        segment
        for segment in itertools.pairwise(_NSW_VIC_REFERENCE_BORDER)
        if lon_clamped <= segment[1][0]
    )
    return lat0 + (lat1 - lat0) * (lon_clamped - lon0) / (lon1 - lon0)


def _is_inland_nsw(latitude: float, longitude: float) -> bool:
    """Return True when a point lies inland NSW, well north of the NSW/VIC border."""
    return latitude > _reference_border_latitude(longitude) + _INLAND_NSW_MARGIN_DEG


def get_states_from_coordinates(latitude: float, longitude: float) -> list[str]:
    """Return the states a coordinate belongs to, with a constrained overlap policy.

    Precedence matches get_state_from_coordinates (issue #122): a point inside the
    ACT box returns ``["act"]`` only, because the ACT is enclosed by NSW and VIC boxes.
    Otherwise the first matching state in STATE_BOUNDING_BOXES order is the primary
    state. A second matching state is added for a NSW/VIC overlap inside the
    overlap is kept for every point except inland NSW (see _is_inland_nsw).
    Every other overlap keeps the primary state only.

    Args:
        latitude: Latitude in degrees.
        longitude: Longitude in degrees (will be normalized to -180 to 180).

    Returns:
        State codes in STATE_BOUNDING_BOXES order, or an empty list outside Australia.
    """
    while longitude > 180:
        longitude -= 360
    while longitude < -180:
        longitude += 360

    matches = [code for code in STATE_BOUNDING_BOXES if _in_box(latitude, longitude, code)]
    if not matches:
        return []
    if "act" in matches:
        return ["act"]

    primary = matches[0]
    result = [primary]
    if primary == "nsw" and "vic" in matches and not _is_inland_nsw(latitude, longitude):
        result.append("vic")
    return result


def get_state_from_coordinates(latitude: float, longitude: float) -> str | None:
    """Determine which Australian state/territory contains a coordinate.

    Uses approximate bounding boxes to determine the likely state.
    ACT is checked first as it's enclosed within NSW.

    Args:
        latitude: Latitude in degrees.
        longitude: Longitude in degrees (will be normalized to -180 to 180).

    Returns:
        State code (e.g., 'nsw', 'vic') or None if outside Australia.
    """
    # Normalize longitude to -180 to 180 range (fixes issue #105)
    while longitude > 180:
        longitude -= 360
    while longitude < -180:
        longitude += 360

    # Check ACT first as it's enclosed by NSW
    act_box = STATE_BOUNDING_BOXES["act"]
    if act_box[0] <= latitude <= act_box[1] and act_box[2] <= longitude <= act_box[3]:
        return "act"

    # Check other states
    for state_code, bbox in STATE_BOUNDING_BOXES.items():
        if state_code == "act":
            continue  # Already checked
        if bbox[0] <= latitude <= bbox[1] and bbox[2] <= longitude <= bbox[3]:
            return state_code

    return None
