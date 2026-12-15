"""Tests for ABC Emergency helper functions."""

from __future__ import annotations

import pytest

from custom_components.abcemergency.helpers import (
    bearing_to_direction,
    calculate_distance,
    get_bearing,
    get_radius_category,
    sanitize_plain_text,
    sanitize_web_url,
)


class TestCalculateDistance:
    """Test Haversine distance calculations."""

    def test_sydney_to_melbourne(self) -> None:
        """Test distance between Sydney and Melbourne (~713 km)."""
        # Sydney: -33.8688, 151.2093
        # Melbourne: -37.8136, 144.9631
        distance = calculate_distance(-33.8688, 151.2093, -37.8136, 144.9631)
        # Actual distance is approximately 713 km
        assert 710 < distance < 720

    def test_same_point(self) -> None:
        """Test distance between same point is 0."""
        distance = calculate_distance(-33.8688, 151.2093, -33.8688, 151.2093)
        assert distance == 0.0

    def test_sydney_to_brisbane(self) -> None:
        """Test distance between Sydney and Brisbane (~730 km)."""
        # Sydney: -33.8688, 151.2093
        # Brisbane: -27.4698, 153.0251
        distance = calculate_distance(-33.8688, 151.2093, -27.4698, 153.0251)
        assert 725 < distance < 735

    def test_short_distance(self) -> None:
        """Test short distance (< 1 km)."""
        # Two points in Sydney CBD about 500m apart
        # Sydney Opera House: -33.8568, 151.2153
        # Circular Quay Station: -33.8610, 151.2108
        distance = calculate_distance(-33.8568, 151.2153, -33.8610, 151.2108)
        assert 0.3 < distance < 0.7  # Approximately 0.5 km

    def test_cross_hemisphere(self) -> None:
        """Test distance across equator."""
        # Sydney to Singapore
        # Sydney: -33.8688, 151.2093
        # Singapore: 1.3521, 103.8198
        distance = calculate_distance(-33.8688, 151.2093, 1.3521, 103.8198)
        # Approximately 6300 km
        assert 6200 < distance < 6400


class TestGetBearing:
    """Test bearing calculations."""

    def test_bearing_north(self) -> None:
        """Test bearing due north (0 degrees)."""
        # Point 1 to a point directly north
        bearing = get_bearing(-34.0, 151.0, -33.0, 151.0)
        assert -5 < bearing < 5  # Approximately 0 degrees

    def test_bearing_east(self) -> None:
        """Test bearing due east (~90 degrees)."""
        # Point 1 to a point directly east
        bearing = get_bearing(-33.5, 151.0, -33.5, 152.0)
        assert 85 < bearing < 95

    def test_bearing_south(self) -> None:
        """Test bearing due south (~180 degrees)."""
        bearing = get_bearing(-33.0, 151.0, -34.0, 151.0)
        assert 175 < bearing < 185

    def test_bearing_west(self) -> None:
        """Test bearing due west (~270 degrees)."""
        bearing = get_bearing(-33.5, 152.0, -33.5, 151.0)
        assert 265 < bearing < 275

    def test_bearing_northeast(self) -> None:
        """Test bearing northeast (~45 degrees)."""
        bearing = get_bearing(-34.0, 151.0, -33.0, 152.0)
        assert 30 < bearing < 60

    def test_bearing_southwest(self) -> None:
        """Test bearing southwest (~225 degrees)."""
        bearing = get_bearing(-33.0, 152.0, -34.0, 151.0)
        assert 210 < bearing < 240


class TestBearingToDirection:
    """Test conversion of bearing to compass direction."""

    @pytest.mark.parametrize(
        ("bearing", "expected"),
        [
            (0, "N"),
            (10, "N"),
            (22, "N"),
            (23, "NE"),
            (45, "NE"),
            (67, "NE"),
            (68, "E"),
            (90, "E"),
            (112, "E"),
            (113, "SE"),
            (135, "SE"),
            (157, "SE"),
            (158, "S"),
            (180, "S"),
            (202, "S"),
            (203, "SW"),
            (225, "SW"),
            (247, "SW"),
            (248, "W"),
            (270, "W"),
            (292, "W"),
            (293, "NW"),
            (315, "NW"),
            (337, "NW"),
            (338, "N"),
            (359, "N"),
            (360, "N"),
        ],
    )
    def test_direction_mapping(self, bearing: float, expected: str) -> None:
        """Test bearing to direction mapping for all compass points."""
        assert bearing_to_direction(bearing) == expected

    def test_negative_bearing(self) -> None:
        """Test negative bearing is normalized."""
        # -90 degrees should be 270 degrees (West)
        assert bearing_to_direction(-90) == "W"

    def test_large_bearing(self) -> None:
        """Test bearing > 360 is normalized."""
        # 450 degrees should be 90 degrees (East)
        assert bearing_to_direction(450) == "E"


class TestGetRadiusCategory:
    """Test incident type to radius category mapping."""

    @pytest.mark.parametrize(
        ("event_type", "expected"),
        [
            # Bushfire category
            ("Bushfire", "bushfire"),
            ("Grass Fire", "bushfire"),
            ("Fuel Reduction Burn", "bushfire"),
            ("Planned Burn", "bushfire"),
            ("Burn Off", "bushfire"),
            # Earthquake
            ("Earthquake", "earthquake"),
            # Storm
            ("Storm", "storm"),
            ("Thunderstorm", "storm"),
            ("Wind", "storm"),
            ("Weather", "storm"),
            # Flood
            ("Flood", "flood"),
            # Fire (structure)
            ("Fire", "fire"),
            ("Structure Fire", "fire"),
            ("Vehicle Fire", "fire"),
            # Heat
            ("Extreme Heat", "heat"),
            ("Heatwave", "heat"),
        ],
    )
    def test_known_event_types(self, event_type: str, expected: str) -> None:
        """Test known event types map to correct radius category."""
        assert get_radius_category(event_type) == expected

    def test_unknown_event_type_returns_other(self) -> None:
        """Test unknown event types return 'other' category."""
        assert get_radius_category("Unknown Event") == "other"
        assert get_radius_category("Random Incident") == "other"
        assert get_radius_category("") == "other"


class TestGetStateFromCoordinates:
    """Test state detection from coordinates."""

    def test_act_detection(self) -> None:
        """Test ACT coordinates are detected correctly."""
        from custom_components.abcemergency.helpers import get_state_from_coordinates

        # Canberra City coordinates (within ACT)
        result = get_state_from_coordinates(-35.28, 149.13)
        assert result == "act"

    def test_nsw_detection(self) -> None:
        """Test NSW coordinates are detected correctly."""
        from custom_components.abcemergency.helpers import get_state_from_coordinates

        # Sydney coordinates
        result = get_state_from_coordinates(-33.8688, 151.2093)
        assert result == "nsw"

    def test_vic_detection(self) -> None:
        """Test VIC coordinates are detected correctly."""
        from custom_components.abcemergency.helpers import get_state_from_coordinates

        # Melbourne coordinates
        result = get_state_from_coordinates(-37.8136, 144.9631)
        assert result == "vic"

    def test_qld_detection(self) -> None:
        """Test QLD coordinates are detected correctly."""
        from custom_components.abcemergency.helpers import get_state_from_coordinates

        # Brisbane coordinates
        result = get_state_from_coordinates(-27.4698, 153.0251)
        assert result == "qld"

    def test_outside_australia_returns_none(self) -> None:
        """Test coordinates outside Australia return None."""
        from custom_components.abcemergency.helpers import get_state_from_coordinates

        # New Zealand coordinates
        result = get_state_from_coordinates(-41.2865, 174.7762)
        assert result is None

        # Northern hemisphere
        result = get_state_from_coordinates(51.5074, -0.1278)  # London
        assert result is None

    def test_longitude_normalization_negative(self) -> None:
        """Test longitude < -180 is normalized correctly.

        Regression test for issue #105: -237.115606 should normalize to
        122.884394 which is in Western Australia (Kimberley region).
        """
        from custom_components.abcemergency.helpers import get_state_from_coordinates

        # -237.115606 + 360 = 122.884394 (WA)
        # Latitude -16.704689 is in the Kimberley region of WA
        result = get_state_from_coordinates(-16.704689, -237.115606)
        assert result == "wa"

    def test_longitude_normalization_positive(self) -> None:
        """Test longitude > 180 is normalized correctly."""
        from custom_components.abcemergency.helpers import get_state_from_coordinates

        # 482.884394 - 360 = 122.884394 (WA)
        result = get_state_from_coordinates(-16.704689, 482.884394)
        assert result == "wa"

    def test_longitude_normalization_multiple_wraps(self) -> None:
        """Test longitude that wraps multiple times is normalized."""
        from custom_components.abcemergency.helpers import get_state_from_coordinates

        # -597.115606 + 360 + 360 = 122.884394 (WA)
        result = get_state_from_coordinates(-16.704689, -597.115606)
        assert result == "wa"

        # 842.884394 - 360 - 360 = 122.884394 (WA)
        result = get_state_from_coordinates(-16.704689, 842.884394)
        assert result == "wa"


class TestSanitizePlainText:
    """Test sanitize_plain_text for incident-detail free-text fields (#141)."""

    def test_none_returns_none(self) -> None:
        """A missing value stays None so callers can hide the field."""
        assert sanitize_plain_text(None) is None

    def test_empty_string_returns_none(self) -> None:
        """An empty string is treated as missing."""
        assert sanitize_plain_text("") is None

    def test_plain_text_is_unchanged(self) -> None:
        """Ordinary plain text passes through trimmed."""
        assert sanitize_plain_text("Severe heatwave warning") == "Severe heatwave warning"

    def test_strips_html_tags(self) -> None:
        """HTML markup is removed, never rendered as raw HTML."""
        result = sanitize_plain_text("<p>Flood warning</p> for <b>Bulloo River</b>.")
        assert result == "Flood warning for Bulloo River ."

    def test_unescapes_html_entities(self) -> None:
        """HTML entities decode to their plain-text character."""
        assert sanitize_plain_text("Fire &amp; Rescue NSW") == "Fire & Rescue NSW"

    def test_collapses_whitespace_and_newlines(self) -> None:
        """Whitespace runs collapse to single spaces for a one-line summary."""
        result = sanitize_plain_text("Line one\n\n  Line   two\t\tLine three")
        assert result == "Line one Line two Line three"

    def test_whitespace_only_returns_none(self) -> None:
        """A value that is only whitespace after tag removal is treated as missing."""
        assert sanitize_plain_text("   \n\t  ") is None

    def test_tags_only_returns_none(self) -> None:
        """A value made only of tags has nothing left to show."""
        assert sanitize_plain_text("<br/><hr>") is None

    def test_decodes_entity_encoded_tags_before_stripping(self) -> None:
        """An HTML-entity-encoded tag is decoded, then its tag is still removed.

        Stripping tags before decoding entities would leave the decoded
        ``<b>``/``</b>`` markup as literal text in the output (issue #141
        review finding).
        """
        result = sanitize_plain_text("&lt;b&gt;Evacuate&lt;/b&gt;")
        assert result == "Evacuate"
        assert "<" not in result
        assert ">" not in result

    def test_decodes_entity_encoded_script_tag_leaves_no_script_text(self) -> None:
        """An entity-encoded script tag never reaches the output as literal markup."""
        result = sanitize_plain_text("&lt;script&gt;alert(1)&lt;/script&gt;")
        assert result is not None
        assert "<script" not in result
        assert "</script" not in result

    def test_plain_tag_is_still_removed(self) -> None:
        """A literal (non-encoded) tag continues to be stripped."""
        result = sanitize_plain_text("<b>Evacuate</b>")
        assert result == "Evacuate"


class TestSanitizeWebUrl:
    """Test sanitize_web_url for attributed source links (#141)."""

    def test_none_returns_none(self) -> None:
        """A missing value stays None."""
        assert sanitize_web_url(None) is None

    def test_empty_string_returns_none(self) -> None:
        """An empty string is treated as missing."""
        assert sanitize_web_url("") is None

    def test_https_url_is_kept(self) -> None:
        """A normal https link passes through unchanged."""
        assert sanitize_web_url("https://www.rfs.nsw.gov.au/") == "https://www.rfs.nsw.gov.au/"

    def test_http_url_is_kept(self) -> None:
        """A normal http link passes through unchanged."""
        assert sanitize_web_url("http://www.bom.gov.au/") == "http://www.bom.gov.au/"

    def test_strips_surrounding_whitespace(self) -> None:
        """Surrounding whitespace is trimmed from an otherwise valid link."""
        assert sanitize_web_url("  https://www.ses.sa.gov.au  ") == "https://www.ses.sa.gov.au"

    def test_javascript_scheme_is_rejected(self) -> None:
        """A non-web scheme never becomes a clickable link attribute."""
        assert sanitize_web_url("javascript:alert(1)") is None

    def test_bare_domain_without_scheme_is_rejected(self) -> None:
        """A bogus value with no scheme is rejected rather than guessed at."""
        assert sanitize_web_url("www.rfs.nsw.gov.au") is None


class TestGetStatesForRadius:
    """Issue #122 blocker: state feeds are chosen from the monitored circle.

    A state is returned when its bounding box intersects the circle of the
    given radius. Configured per-type radii range 1-500 km, so the selection
    must honour any radius, not a fixed border margin.
    """

    def test_yass_with_radius_crossing_into_vic_returns_vic(self) -> None:
        """Yass with a 150 km radius reaches VIC; the VIC box must be fetched."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        assert "vic" in get_states_for_radius(-34.85, 148.91, 150)

    def test_goulburn_with_radius_above_100_km_returns_vic(self) -> None:
        """Goulburn with a 200 km radius reaches the VIC box."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        assert "vic" in get_states_for_radius(-34.75, 149.72, 200)

    def test_yass_with_500_km_radius_still_returns_vic(self) -> None:
        """The largest configurable radius (500 km) is honoured."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        assert "vic" in get_states_for_radius(-34.85, 148.91, 500)

    def test_yass_with_narrow_radius_includes_nsw(self) -> None:
        """A 50 km radius around Yass always includes its own state (NSW)."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        assert "nsw" in get_states_for_radius(-34.85, 148.91, 50)

    def test_canberra_with_small_radius_includes_act(self) -> None:
        """A 10 km radius inside the ACT box always includes ACT."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        assert "act" in get_states_for_radius(-35.28, 149.13, 10)

    def test_canberra_with_large_radius_includes_nsw_and_vic(self) -> None:
        """A 100 km radius around Canberra reaches NSW and VIC boxes."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        states = set(get_states_for_radius(-35.28, 149.13, 100))
        assert "nsw" in states
        assert "vic" in states

    def test_sydney_small_radius_returns_nsw_only(self) -> None:
        """Sydney with a 25 km radius stays inside NSW."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        assert get_states_for_radius(-33.8688, 151.2093, 25) == ["nsw"]

    def test_outside_australia_returns_empty_list(self) -> None:
        """A point outside every box returns an empty list even with a radius."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        assert get_states_for_radius(51.5074, -0.1278, 100) == []

    def test_rural_vic_point_returns_nsw_and_vic(self) -> None:
        """Rural Victoria point (-37.10, 144.12) keeps both overlapping boxes."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        assert set(get_states_for_radius(-37.10359805304484, 144.11629199981692, 50)) == {
            "nsw",
            "vic",
        }


class TestGetStatesForRadiusLongitude:
    """Out-of-range longitudes normalise before the radius check."""

    def test_longitude_above_180_is_wrapped(self) -> None:
        """Sydney longitude plus 360 still resolves to NSW."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        assert get_states_for_radius(-33.8688, 151.2093 + 360, 25) == ["nsw"]

    def test_longitude_below_minus_180_is_wrapped(self) -> None:
        """Sydney longitude minus 360 still resolves to NSW."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        assert get_states_for_radius(-33.8688, 151.2093 - 360, 25) == ["nsw"]


def _reference_box_distance_km(
    latitude: float,
    longitude: float,
    bbox: tuple[float, float, float, float],
    samples: int = 2000,
) -> float:
    """Brute-force geodesic distance from a point to a box, for test oracles.

    Samples every box edge densely and takes the minimum haversine distance.
    A point inside the box has distance 0.
    """
    from custom_components.abcemergency.helpers import calculate_distance

    min_lat, max_lat, min_lon, max_lon = bbox
    if min_lat <= latitude <= max_lat and min_lon <= longitude <= max_lon:
        return 0.0
    best = float("inf")
    for i in range(samples + 1):
        t = i / samples
        lat = min_lat + (max_lat - min_lat) * t
        lon = min_lon + (max_lon - min_lon) * t
        # West and east edges: vary latitude over its full range at fixed longitude.
        for edge_lon in (min_lon, max_lon):
            best = min(best, calculate_distance(latitude, longitude, lat, edge_lon))
        # South and north edges: vary longitude over its full range at fixed latitude.
        for edge_lat in (min_lat, max_lat):
            best = min(best, calculate_distance(latitude, longitude, edge_lat, lon))
    return best


class TestBoxDistanceMinimum:
    """Issue #122 review blocker: distance to a state box must be the true minimum.

    Clamping latitude and longitude independently only tests one candidate
    point. The nearest box point can lie along an edge, so the result may
    overstate the distance and omit a state that is within the radius.
    """

    TOLERANCE_KM = 0.5

    def test_edge_near_point_matches_reference(self) -> None:
        """A point beyond the Tasmania west edge (lat inside, lon outside) is exact."""
        from custom_components.abcemergency.helpers import (
            STATE_BOUNDING_BOXES,
            _distance_to_box_km,
        )

        bbox = STATE_BOUNDING_BOXES["tas"]
        got = _distance_to_box_km(-39.5, 112.0, bbox)
        expected = _reference_box_distance_km(-39.5, 112.0, bbox)
        assert got == pytest.approx(expected, abs=self.TOLERANCE_KM)

    def test_point_past_edge_and_corner_quadrant_matches_reference(self) -> None:
        """A point diagonally past a corner still needs the nearest edge point."""
        from custom_components.abcemergency.helpers import (
            STATE_BOUNDING_BOXES,
            _distance_to_box_km,
        )

        bbox = STATE_BOUNDING_BOXES["tas"]
        got = _distance_to_box_km(-38.0, 140.0, bbox)
        expected = _reference_box_distance_km(-38.0, 140.0, bbox)
        assert got == pytest.approx(expected, abs=self.TOLERANCE_KM)

    def test_high_southern_latitude_matches_reference(self) -> None:
        """A high-latitude point (-60 deg) measures the geodesic edge distance."""
        from custom_components.abcemergency.helpers import (
            STATE_BOUNDING_BOXES,
            _distance_to_box_km,
        )

        for state in ("tas", "wa", "sa", "vic"):
            bbox = STATE_BOUNDING_BOXES[state]
            for lon in (100.0, 130.0, 147.0, 170.0):
                got = _distance_to_box_km(-60.0, lon, bbox)
                expected = _reference_box_distance_km(-60.0, lon, bbox)
                assert got == pytest.approx(expected, abs=self.TOLERANCE_KM), (state, lon)

    def test_antimeridian_point_uses_short_way_round(self) -> None:
        """Longitudes 179.9 and -179.9 are 0.2 deg apart; each must match the true box minimum."""
        from custom_components.abcemergency.helpers import (
            STATE_BOUNDING_BOXES,
            _distance_to_box_km,
        )

        bbox = STATE_BOUNDING_BOXES["qld"]
        for lon in (179.9, -179.9):
            got = _distance_to_box_km(-20.0, lon, bbox)
            expected = _reference_box_distance_km(-20.0, lon, bbox)
            assert got == pytest.approx(expected, abs=self.TOLERANCE_KM), lon

    def test_every_state_box_matches_reference_at_edge_offsets(self) -> None:
        """Points just outside each state box on every side match the reference."""
        from custom_components.abcemergency.helpers import (
            STATE_BOUNDING_BOXES,
            _distance_to_box_km,
        )

        for state, bbox in STATE_BOUNDING_BOXES.items():
            min_lat, max_lat, min_lon, max_lon = bbox
            mid_lat = (min_lat + max_lat) / 2
            mid_lon = (min_lon + max_lon) / 2
            probes = (
                (min_lat - 2.0, mid_lon),
                (max_lat + 2.0, mid_lon),
                (mid_lat, min_lon - 2.0),
                (mid_lat, max_lon + 2.0),
                (min_lat - 2.0, min_lon - 2.0),
                (max_lat + 2.0, max_lon + 2.0),
            )
            for lat, lon in probes:
                got = _distance_to_box_km(lat, lon, bbox)
                expected = _reference_box_distance_km(lat, lon, bbox, samples=800)
                assert got == pytest.approx(expected, abs=self.TOLERANCE_KM), (state, lat, lon)

    def test_inside_box_distance_is_zero(self) -> None:
        """A point inside its box has distance zero."""
        from custom_components.abcemergency.helpers import (
            STATE_BOUNDING_BOXES,
            _distance_to_box_km,
        )

        assert _distance_to_box_km(-33.8688, 151.2093, STATE_BOUNDING_BOXES["nsw"]) == 0.0


class TestGetStatesForRadiusBounds:
    """States are included only within the configured radius, up to the 500 km maximum."""

    def test_states_respect_radius_threshold_at_supported_radii(self) -> None:
        """Every tracked state is included when its box is well inside the radius, and excluded when well outside."""
        from custom_components.abcemergency.helpers import (
            STATE_BOUNDING_BOXES,
            get_states_for_radius,
        )

        points = ((-37.5, 144.0), (-20.0, 135.0), (-43.0, 146.0), (-60.0, 147.0))
        for lat, lon in points:
            for radius in (1.0, 50.0, 100.0, 500.0):
                selected = set(get_states_for_radius(lat, lon, radius))
                for state, bbox in STATE_BOUNDING_BOXES.items():
                    dist = _reference_box_distance_km(lat, lon, bbox, samples=800)
                    if dist <= radius - 1.0:
                        assert state in selected, (state, lat, lon, radius)
                    if dist >= radius + 1.0:
                        assert state not in selected, (state, lat, lon, radius)

    def test_at_most_eight_states_are_returned(self) -> None:
        """The state list never exceeds the eight tracked boxes, so requests stay bounded."""
        from custom_components.abcemergency.helpers import get_states_for_radius

        states = get_states_for_radius(-25.0, 135.0, 500.0)
        assert len(states) <= 8
        assert len(states) == len(set(states))
