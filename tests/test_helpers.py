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


class TestGetStatesFromCoordinates:
    """Issue #122: every overlapping state box must be returned."""

    def test_reported_rural_vic_point_returns_nsw_and_vic(self) -> None:
        """The reported rural Victoria point sits in both NSW and VIC boxes."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        result = get_states_from_coordinates(-37.10359805304484, 144.11629199981692)
        assert result == ["nsw", "vic"]

    def test_issue_border_point_returns_nsw_and_vic_boxes(self) -> None:
        """Issue #122 border point (-34.019, 141.003) matches NSW and VIC boxes.

        The SA box east edge is 141.00, so this point is outside SA's box.
        """
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        result = get_states_from_coordinates(-34.01922168756282, 141.00332704867142)
        assert set(result) == {"nsw", "vic"}

    def test_single_state_point_returns_one_state(self) -> None:
        """Sydney returns only NSW."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert get_states_from_coordinates(-33.8688, 151.2093) == ["nsw"]

    def test_outside_australia_returns_empty_list(self) -> None:
        """A point outside every box returns an empty list."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert get_states_from_coordinates(51.5074, -0.1278) == []


class TestGetStatesOverlapPolicy:
    """Issue #122 review: overlapping boxes must not over-fetch enclosed or inland points."""

    def test_canberra_returns_act_only(self) -> None:
        """Canberra sits inside the ACT box, which is enclosed by NSW and VIC boxes."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert get_states_from_coordinates(-35.28, 149.13) == ["act"]

    def test_inland_nsw_towns_return_nsw_only(self) -> None:
        """Inland NSW towns inside the VIC box must not fetch VIC."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        towns = {
            "Yass": (-34.85, 148.91),
            "Goulburn": (-34.75, 149.72),
            "Tumut": (-35.30, 148.22),
        }
        for name, (lat, lon) in towns.items():
            assert get_states_from_coordinates(lat, lon) == ["nsw"], name

    def test_inland_nsw_near_border_keeps_vic_for_radius_coverage(self) -> None:
        """Cooma and Jindabyne lie within a 100 km radius of VIC: both states are kept."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert set(get_states_from_coordinates(-36.23, 149.13)) == {"nsw", "vic"}
        assert set(get_states_from_coordinates(-36.41, 148.63)) == {"nsw", "vic"}

    def test_rural_vic_point_still_returns_nsw_and_vic(self) -> None:
        """The reported rural Victoria point keeps both overlapping states."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert get_states_from_coordinates(-37.10359805304484, 144.11629199981692) == [
            "nsw",
            "vic",
        ]

    def test_north_east_victoria_town_keeps_vic(self) -> None:
        """Corryong (north-east Victoria) stays in VIC despite the NSW exclusion corner."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert "vic" in get_states_from_coordinates(-36.19, 147.89)


class TestGetStatesLongitudeNormalisation:
    """Issue #122 review: out-of-range longitudes normalise before the box match."""

    def test_longitude_above_180_is_wrapped(self) -> None:
        """Sydney longitude plus 360 still resolves to NSW."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert get_states_from_coordinates(-33.8688, 151.2093 + 360) == ["nsw"]

    def test_longitude_below_minus_180_is_wrapped(self) -> None:
        """Sydney longitude minus 360 still resolves to NSW."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert get_states_from_coordinates(-33.8688, 151.2093 - 360) == ["nsw"]


class TestNswVicOverlapPolicy:
    """Issue #122 blocker: every NSW/VIC box overlap point selects both states.

    Policy (bounding boxes only, no state polygons): a NSW/VIC overlap returns
    ["nsw", "vic"] except inside the documented inland NSW exclusion, and the
    ACT box returns ["act"] only.
    """

    def test_northern_vic_wodonga_side_point_returns_nsw_and_vic(self) -> None:
        """Wodonga side point (-36.35, 146.3) lies in both boxes and must keep VIC."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert set(get_states_from_coordinates(-36.35, 146.3)) == {"nsw", "vic"}

    def test_vic_side_points_outside_strips_return_nsw_and_vic(self) -> None:
        """Kerang, Swan Hill and Cohuna are VIC towns inside the NSW box."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        points = {
            "Kerang": (-35.73, 143.92),
            "Swan Hill": (-35.34, 143.55),
            "Cohuna": (-35.80, 144.20),
        }
        for name, (lat, lon) in points.items():
            assert set(get_states_from_coordinates(lat, lon)) == {"nsw", "vic"}, name

    def test_border_towns_keep_their_home_state(self) -> None:
        """Echuca keeps VIC and Moama keeps NSW; both states may be returned."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert "vic" in get_states_from_coordinates(-36.13, 144.75)
        assert "nsw" in get_states_from_coordinates(-35.92, 144.75)

    def test_canberra_act_only_no_vic(self) -> None:
        """Canberra returns ACT only: no false VIC."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert get_states_from_coordinates(-35.28, 149.13) == ["act"]

    def test_inland_nsw_exclusion_towns_return_nsw_only(self) -> None:
        """Yass, Goulburn, Tumut and Wagga are far inland NSW: NSW only."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        towns = {
            "Yass": (-34.85, 148.91),
            "Goulburn": (-34.75, 149.72),
            "Tumut": (-35.30, 148.22),
            "Wagga Wagga": (-35.12, 147.37),
        }
        for name, (lat, lon) in towns.items():
            assert get_states_from_coordinates(lat, lon) == ["nsw"], name

    def test_north_east_vic_high_country_keeps_vic(self) -> None:
        """Mt Beauty and Corryong (north-east VIC) keep VIC."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert "vic" in get_states_from_coordinates(-36.73, 147.25)
        assert "vic" in get_states_from_coordinates(-36.19, 147.89)

    def test_gippsland_vic_only(self) -> None:
        """Genoa (south of the NSW box) is VIC only."""
        from custom_components.abcemergency.helpers import get_states_from_coordinates

        assert get_states_from_coordinates(-37.60, 149.70) == ["vic"]
