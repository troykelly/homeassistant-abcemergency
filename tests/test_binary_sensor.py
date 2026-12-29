"""Tests for ABC Emergency binary sensor platform."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.binary_sensor import (
    BINARY_SENSOR_DESCRIPTIONS,
    CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
    ABCEmergencyBinarySensor,
    ABCEmergencyPersonBinarySensor,
    _binary_incident_groups,
    _get_containment_attributes_for_level,
    _get_emergency_attrs,
    _get_inside_polygon_attributes,
    _get_location_emergency_attrs,
    async_setup_entry,
)
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
    AlertLevel,
)
from custom_components.abcemergency.models import (
    Coordinate,
    CoordinatorData,
    EmergencyIncident,
)

if TYPE_CHECKING:
    pass


class TestBinarySensorDescriptions:
    """Test binary sensor entity descriptions."""

    def test_recorder_excludes_incident_lists_but_keeps_containing_entity_ids(self) -> None:
        """Keep the map links in Recorder and omit detailed live incident payloads."""
        assert ABCEmergencyBinarySensor._unrecorded_attributes == frozenset({"incidents"})
        assert {"nearest_distance_km", "nearest_direction"} <= (
            ABCEmergencyPersonBinarySensor._unrecorded_attributes
        )

    def test_binary_sensor_descriptions_exist(self) -> None:
        """Test that binary sensor descriptions are defined."""
        assert len(BINARY_SENSOR_DESCRIPTIONS) == 4

    def test_binary_sensor_descriptions_have_required_fields(self) -> None:
        """Test that binary sensor descriptions have required fields."""
        for desc in BINARY_SENSOR_DESCRIPTIONS:
            assert desc.key
            assert desc.translation_key
            assert desc.is_on_fn is not None
            assert desc.device_class == BinarySensorDeviceClass.SAFETY

    def test_active_alert_description(self) -> None:
        """Test active_alert binary sensor description."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "active_alert")
        assert desc.translation_key == "active_alert"

    def test_emergency_warning_description(self) -> None:
        """Test emergency_warning binary sensor description."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "emergency_warning")
        assert desc.translation_key == "emergency_warning"
        assert desc.attr_fn is not None

    def test_watch_and_act_description(self) -> None:
        """Test watch_and_act binary sensor description."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "watch_and_act")
        assert desc.translation_key == "watch_and_act"
        assert desc.attr_fn is not None

    def test_advice_description(self) -> None:
        """Test advice binary sensor description."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "advice")
        assert desc.translation_key == "advice"


class TestGetLocationEmergencyAttrs:
    """Test nearby and containing warning attribute aggregation."""

    def test_deduplicates_incidents_present_in_nearby_and_containing(self) -> None:
        """An incident in both sources is represented once in the attributes."""
        incident = MagicMock(
            id="same-incident",
            alert_level=AlertLevel.EMERGENCY,
            distance_km=4.2,
            headline="Contained bushfire",
            direction="N",
        )
        distinct = MagicMock(
            id="other-incident",
            alert_level=AlertLevel.EMERGENCY,
            distance_km=8.1,
            headline="Nearby bushfire",
            direction="NE",
        )
        data = CoordinatorData(
            instance_type=INSTANCE_TYPE_ZONE,
            incidents=[incident, distinct],
            containing_incidents=[incident],
        )

        attrs = _get_location_emergency_attrs(data, AlertLevel.EMERGENCY)

        assert attrs["count"] == 2
        assert attrs["nearest_headline"] == "Contained bushfire"

    def test_same_level_containment_attributes_pair_one_record_per_incident(self) -> None:
        """Same-level containing records are emitted once, in source order."""
        first = MagicMock(
            id="first",
            alert_level=AlertLevel.EMERGENCY,
            headline="First",
            event_type="Bushfire",
            instructions="Leave",
            warning_url=None,
        )
        second = MagicMock(
            id="second",
            alert_level=AlertLevel.EMERGENCY,
            headline="Second",
            event_type="Flood",
            instructions="Prepare",
            warning_url=None,
        )
        data = CoordinatorData(containing_incidents=[first, second])
        attrs = _get_containment_attributes_for_level(data, (AlertLevel.EMERGENCY,))
        assert [entry["id"] for entry in attrs["incidents"]] == ["first", "second"]
        assert attrs["count"] == 2

    def test_multiple_levels_preserve_feed_order_for_nearest_ties(self) -> None:
        """Combined level filters retain original ordering for equal distances."""
        first = MagicMock(
            id="first",
            alert_level=AlertLevel.ADVICE,
            distance_km=2.0,
            headline="Advice first",
            direction="N",
        )
        second = MagicMock(
            id="second",
            alert_level=AlertLevel.EMERGENCY,
            distance_km=2.0,
            headline="Emergency second",
            direction="E",
        )
        data = CoordinatorData(instance_type=INSTANCE_TYPE_ZONE, incidents=[first, second])
        attrs = _get_location_emergency_attrs(data, (AlertLevel.EMERGENCY, AlertLevel.ADVICE))
        assert attrs["nearest_headline"] == "Advice first"

    def test_level_combinations_match_filter_then_dedup_reference(self) -> None:
        """Every level filter matches legacy ordered filtering before dedup."""
        incidents = [
            MagicMock(id="a", alert_level=AlertLevel.ADVICE, distance_km=1.0, headline="A1"),
            MagicMock(id="b", alert_level=AlertLevel.EMERGENCY, distance_km=1.0, headline="B1"),
            MagicMock(id="a", alert_level=AlertLevel.EMERGENCY, distance_km=1.0, headline="A2"),
            MagicMock(id="c", alert_level=AlertLevel.WATCH_AND_ACT, distance_km=1.0, headline="C"),
            MagicMock(id="b", alert_level=AlertLevel.ADVICE, distance_km=1.0, headline="B2"),
        ]
        containing = [
            MagicMock(id="a", alert_level=AlertLevel.ADVICE, distance_km=1.0, headline="A3")
        ]
        data = CoordinatorData(
            instance_type=INSTANCE_TYPE_ZONE,
            incidents=incidents,
            containing_incidents=containing,
        )
        all_levels = (AlertLevel.ADVICE, AlertLevel.WATCH_AND_ACT, AlertLevel.EMERGENCY)
        for mask in range(1 << len(all_levels)):
            levels = tuple(level for index, level in enumerate(all_levels) if mask & (1 << index))
            reference: dict[str, MagicMock] = {}
            for incident in [*incidents, *containing]:
                if incident.alert_level in levels:
                    reference[incident.id] = incident
            expected = list(reference.values())
            attrs = _get_location_emergency_attrs(data, levels)
            if not expected:
                assert attrs == {}
                continue
            assert attrs["count"] == len(expected)
            nearest = min(expected, key=lambda incident: incident.distance_km)
            assert attrs["nearest_headline"] == nearest.headline

    def test_duplicate_ids_keep_last_occurrence_and_its_feed_position(self) -> None:
        """Duplicate incident IDs retain legacy dict overwrite semantics."""
        before = MagicMock(
            id="before", alert_level=AlertLevel.EMERGENCY, distance_km=2.0, headline="Before"
        )
        first = MagicMock(
            id="same", alert_level=AlertLevel.ADVICE, distance_km=8.0, headline="First"
        )
        after = MagicMock(
            id="after", alert_level=AlertLevel.EMERGENCY, distance_km=2.0, headline="After"
        )
        last = MagicMock(
            id="same", alert_level=AlertLevel.EMERGENCY, distance_km=2.0, headline="Last"
        )
        data = CoordinatorData(
            instance_type=INSTANCE_TYPE_ZONE, incidents=[before, first, after, last]
        )
        attrs = _get_location_emergency_attrs(data, (AlertLevel.EMERGENCY, AlertLevel.ADVICE))
        assert attrs["count"] == 3
        assert attrs["nearest_headline"] == "Before"

    def test_multiple_reads_build_index_once_per_snapshot(self) -> None:
        """Binary warning attributes reuse a snapshot-local level index."""
        incident = MagicMock(id="one", alert_level=AlertLevel.EMERGENCY, distance_km=1.0)
        data = CoordinatorData(incidents=[incident])
        first = _binary_incident_groups(data)
        assert _binary_incident_groups(data) is first

        replacement = CoordinatorData(incidents=[incident])
        assert _binary_incident_groups(replacement) is not first

    def test_binary_replacement_snapshot_refreshes_warning_metadata(
        self, mock_incident_bushfire: EmergencyIncident
    ) -> None:
        """Replacement snapshots rebuild cached containment status and source fields."""
        from dataclasses import replace

        old = replace(
            mock_incident_bushfire,
            warning_age_seconds=60,
            warning_freshness="current",
            source="Old agency",
        )
        first = CoordinatorData(containing_incidents=[old])
        initial = _get_inside_polygon_attributes(first)["incidents"][0]
        assert initial["warning_age_text"] == "1 minute ago"
        assert initial["source"] == "Old agency"
        new = replace(
            old,
            headline="Updated warning",
            warning_age_seconds=3600,
            warning_freshness="stale",
            source="New agency",
        )
        second = dataclasses.replace(first, containing_incidents=[new])
        refreshed = _get_inside_polygon_attributes(second)["incidents"][0]
        assert refreshed["headline"] == "Updated warning"
        assert refreshed["warning_age_text"] == "1 hour ago"
        assert refreshed["warning_status"] != initial["warning_status"]
        assert refreshed["source"] == "New agency"

    def test_all_binary_outputs_match_legacy_reference_across_modes(self) -> None:
        """Every binary description retains legacy outputs for all instance modes."""
        from custom_components.abcemergency.binary_sensor import (
            _is_active_alert,
        )

        records = [
            MagicMock(
                id="advice",
                alert_level=AlertLevel.ADVICE,
                distance_km=2.0,
                headline="Advice",
                direction="N",
            ),
            MagicMock(
                id="emergency",
                alert_level=AlertLevel.EMERGENCY,
                distance_km=4.0,
                headline="Emergency",
                direction="S",
            ),
        ]
        expected = {
            INSTANCE_TYPE_STATE: {
                "active_alert": True,
                "emergency_warning": {"count": 1, "headline": "Emergency"},
                "watch_and_act": {"count": 1, "headline": "Emergency"},
                "advice": {"count": 2, "headline": "Advice"},
            },
            INSTANCE_TYPE_ZONE: {
                "active_alert": True,
                "emergency_warning": {
                    "count": 1,
                    "nearest_headline": "Emergency",
                    "nearest_distance_km": 4.0,
                    "nearest_direction": "S",
                },
                "watch_and_act": {
                    "count": 1,
                    "nearest_headline": "Emergency",
                    "nearest_distance_km": 4.0,
                    "nearest_direction": "S",
                },
                "advice": {
                    "count": 2,
                    "nearest_headline": "Advice",
                    "nearest_distance_km": 2.0,
                    "nearest_direction": "N",
                },
            },
            INSTANCE_TYPE_PERSON: {
                "active_alert": True,
                "emergency_warning": {
                    "count": 1,
                    "nearest_headline": "Emergency",
                    "nearest_distance_km": 4.0,
                    "nearest_direction": "S",
                },
                "watch_and_act": {
                    "count": 1,
                    "nearest_headline": "Emergency",
                    "nearest_distance_km": 4.0,
                    "nearest_direction": "S",
                },
                "advice": {
                    "count": 2,
                    "nearest_headline": "Advice",
                    "nearest_distance_km": 2.0,
                    "nearest_direction": "N",
                },
            },
        }
        for mode, expected_values in expected.items():
            data = CoordinatorData(
                instance_type=mode,
                incidents=list(records),
                total_count=2,
                nearby_count=2,
                highest_alert_level=AlertLevel.EMERGENCY,
            )
            actual = {}
            for description in BINARY_SENSOR_DESCRIPTIONS:
                if description.key == "active_alert":
                    actual[description.key] = _is_active_alert(data)
                else:
                    actual[description.key] = (
                        description.attr_fn(data) if description.attr_fn else None
                    )
            assert actual == expected_values

    def test_complete_mode_outputs_include_all_binary_descriptions_and_mutation_isolation(
        self,
    ) -> None:
        """Literal outputs cover every binary description, duplicate levels, ties, zero, and containment."""

        emergency = EmergencyIncident(
            id="emergency-zero",
            headline="Emergency zero",
            alert_level=AlertLevel.EMERGENCY,
            alert_text="Emergency Warning",
            event_type="Bushfire",
            event_icon="fire",
            status="Active",
            size=None,
            source="Agency E",
            location=Coordinate(-33.0, 151.0),
            updated=datetime(2026, 1, 1, tzinfo=UTC),
            distance_km=0.0,
            direction="N",
            official_warning_tier="Emergency Warning",
            instructions="Leave now",
            warning_url="https://www.abc.net.au/emergency/warning/emergency-zero",
        )
        tie_emergency = dataclasses.replace(
            emergency,
            id="emergency-tie",
            headline="Emergency tie",
            distance_km=0.0,
            direction="S",
            instructions="Prepare now",
        )
        watch = dataclasses.replace(
            emergency,
            id="watch",
            headline="Watch",
            alert_level=AlertLevel.WATCH_AND_ACT,
            alert_text="Watch and Act",
            event_type="Flood",
            distance_km=3.0,
            official_warning_tier="Watch and Act",
            instructions="Act now",
        )
        advice = dataclasses.replace(
            emergency,
            id="advice",
            headline="Advice",
            alert_level=AlertLevel.ADVICE,
            alert_text="Advice",
            event_type="Storm",
            distance_km=8.0,
            official_warning_tier="Advice",
            instructions="Stay informed",
        )
        containment_only = dataclasses.replace(
            emergency,
            id="only-contained",
            headline="Containment only",
            distance_km=None,
            alert_level=AlertLevel.ADVICE,
        )
        fractional = dataclasses.replace(
            emergency,
            id="emergency-fractional",
            headline="Emergency fractional",
            distance_km=3.25,
            direction="NE",
        )
        nearby = [emergency, tie_emergency, watch, advice]
        containing = [emergency, watch, advice, containment_only]
        expected_location = {
            "active_alert": (True, None),
            "emergency_warning": (
                True,
                {
                    "count": 2,
                    "nearest_headline": "Emergency zero",
                    "nearest_distance_km": 0.0,
                    "nearest_direction": "N",
                },
            ),
            "watch_and_act": (
                True,
                {
                    "count": 3,
                    "nearest_headline": "Emergency zero",
                    "nearest_distance_km": 0.0,
                    "nearest_direction": "N",
                },
            ),
            "advice": (
                True,
                {
                    "count": 5,
                    "nearest_headline": "Emergency zero",
                    "nearest_distance_km": 0.0,
                    "nearest_direction": "N",
                },
            ),
        }
        expected_containing = {
            "inside_polygon": (
                True,
                {
                    "containing_count": 4,
                    "highest_alert_level": AlertLevel.EMERGENCY,
                    "highest_official_warning_tier": "",
                    "incidents": [
                        {
                            "id": "emergency-zero",
                            "headline": "Emergency zero",
                            "alert_level": "extreme",
                            "alert_text": "Emergency Warning",
                            "hazard_severity": "",
                            "official_warning_tier": "Emergency Warning",
                            "event_type": "Bushfire",
                            "source": "Agency E",
                            "warning_freshness": "current",
                            "warning_age_text": None,
                            "warning_status": "current",
                            "instructions": "Leave now",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        },
                        {
                            "id": "watch",
                            "headline": "Watch",
                            "alert_level": "severe",
                            "alert_text": "Watch and Act",
                            "hazard_severity": "",
                            "official_warning_tier": "Watch and Act",
                            "event_type": "Flood",
                            "source": "Agency E",
                            "warning_freshness": "current",
                            "warning_age_text": None,
                            "warning_status": "current",
                            "instructions": "Act now",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        },
                        {
                            "id": "advice",
                            "headline": "Advice",
                            "alert_level": "moderate",
                            "alert_text": "Advice",
                            "hazard_severity": "",
                            "official_warning_tier": "Advice",
                            "event_type": "Storm",
                            "source": "Agency E",
                            "warning_freshness": "current",
                            "warning_age_text": None,
                            "warning_status": "current",
                            "instructions": "Stay informed",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        },
                        {
                            "id": "only-contained",
                            "headline": "Containment only",
                            "alert_level": "moderate",
                            "alert_text": "Emergency Warning",
                            "hazard_severity": "",
                            "official_warning_tier": "Emergency Warning",
                            "event_type": "Bushfire",
                            "source": "Agency E",
                            "warning_freshness": "current",
                            "warning_age_text": None,
                            "warning_status": "current",
                            "instructions": "Leave now",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        },
                    ],
                },
            ),
            "inside_emergency_warning": (
                True,
                {
                    "count": 1,
                    "incidents": [
                        {
                            "id": "emergency-zero",
                            "headline": "Emergency zero",
                            "event_type": "Bushfire",
                            "instructions": "Leave now",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        }
                    ],
                },
            ),
            "inside_watch_and_act": (
                True,
                {
                    "count": 2,
                    "incidents": [
                        {
                            "id": "emergency-zero",
                            "headline": "Emergency zero",
                            "event_type": "Bushfire",
                            "instructions": "Leave now",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        },
                        {
                            "id": "watch",
                            "headline": "Watch",
                            "event_type": "Flood",
                            "instructions": "Act now",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        },
                    ],
                },
            ),
            "inside_advice": (
                True,
                {
                    "count": 4,
                    "incidents": [
                        {
                            "id": "emergency-zero",
                            "headline": "Emergency zero",
                            "event_type": "Bushfire",
                            "instructions": "Leave now",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        },
                        {
                            "id": "watch",
                            "headline": "Watch",
                            "event_type": "Flood",
                            "instructions": "Act now",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        },
                        {
                            "id": "advice",
                            "headline": "Advice",
                            "event_type": "Storm",
                            "instructions": "Stay informed",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        },
                        {
                            "id": "only-contained",
                            "headline": "Containment only",
                            "event_type": "Bushfire",
                            "instructions": "Leave now",
                            "warning_url": "https://www.abc.net.au/emergency/warning/emergency-zero",
                            "notice_effective": None,
                            "notice_sent": None,
                        },
                    ],
                },
            ),
        }
        # A separate location snapshot makes the fractional incident nearest.
        emergency_description = next(
            description
            for description in BINARY_SENSOR_DESCRIPTIONS
            if description.key == "emergency_warning"
        )
        fractional_data = CoordinatorData(
            instance_type=INSTANCE_TYPE_ZONE,
            incidents=[fractional],
            highest_alert_level=AlertLevel.EMERGENCY,
        )
        assert emergency_description.attr_fn(fractional_data) == {
            "count": 1,
            "nearest_headline": "Emergency fractional",
            "nearest_distance_km": 3.2,
            "nearest_direction": "NE",
        }
        for mode in (INSTANCE_TYPE_STATE, INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON):
            expected_mode = expected_location.copy()
            if mode == INSTANCE_TYPE_STATE:
                expected_mode.update(
                    {
                        "emergency_warning": (True, {"count": 2, "headline": "Emergency zero"}),
                        "watch_and_act": (True, {"count": 3, "headline": "Emergency zero"}),
                        "advice": (True, {"count": 4, "headline": "Emergency zero"}),
                    }
                )
            data = CoordinatorData(
                instance_type=mode,
                incidents=nearby,
                containing_incidents=containing,
                total_count=len(nearby),
                nearby_count=len(nearby),
                inside_polygon=True,
                inside_emergency_warning=True,
                inside_watch_and_act=True,
                inside_advice=True,
                highest_alert_level=AlertLevel.EMERGENCY,
                highest_containing_alert_level=AlertLevel.EMERGENCY,
            )
            for description in BINARY_SENSOR_DESCRIPTIONS:
                state, attrs = expected_mode[description.key]
                assert description.is_on_fn(data) is state
                if attrs is not None:
                    assert description.attr_fn(data) == attrs
            if mode != INSTANCE_TYPE_STATE:
                for description in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS:
                    state, attrs = expected_containing[description.key]
                    assert description.is_on_fn(data) is state
                    returned = description.attr_fn(data)
                    if description.key == "inside_polygon":
                        assert returned == attrs, (mode, description.key)
                    else:
                        assert returned == attrs, (mode, description.key)
                    for item in returned["incidents"]:
                        item.clear()
                    assert description.attr_fn(data) == attrs

    def test_binary_attribute_mutation_is_isolated(self) -> None:
        """Caller mutation cannot change serialized containment attributes."""
        incident = MagicMock(
            id="one",
            alert_level=AlertLevel.EMERGENCY,
            headline="Original",
            event_type="Bushfire",
            instructions="Leave",
            warning_url=None,
            alert_text="Emergency",
            hazard_severity="extreme",
            official_warning_tier="Emergency Warning",
            source="Agency",
            warning_freshness="current",
            warning_age_seconds=30,
        )
        data = CoordinatorData(containing_incidents=[incident])
        first = _get_inside_polygon_attributes(data)
        first["incidents"][0]["headline"] = "Mutated"
        attrs = _get_inside_polygon_attributes(data)
        assert attrs["incidents"][0]["headline"] == "Original"

    def test_binary_attribute_reads_reuse_one_index(self) -> None:
        """Repeated counter and containment reads retain one cached index."""
        from unittest.mock import patch

        class CountedIncidents(list[MagicMock]):
            iterations = 0

            def __iter__(self):
                self.iterations += 1
                return super().__iter__()

        incidents = CountedIncidents(
            [
                MagicMock(id=str(i), alert_level=AlertLevel.EMERGENCY, distance_km=float(i))
                for i in range(20)
            ]
        )
        containing = list(incidents)
        data = CoordinatorData(incidents=incidents, containing_incidents=containing)
        with patch(
            "custom_components.abcemergency.binary_sensor._binary_incident_groups",
            wraps=_binary_incident_groups,
        ) as lookup:
            for _ in range(5):
                _get_emergency_attrs(data, (AlertLevel.ADVICE, AlertLevel.EMERGENCY))
                _get_location_emergency_attrs(data, (AlertLevel.ADVICE, AlertLevel.EMERGENCY))
                _get_containment_attributes_for_level(data, (AlertLevel.EMERGENCY,))
        assert lookup.call_count == 15
        assert incidents.iterations == 6
        assert len(data._binary_projection.by_level[AlertLevel.EMERGENCY]) == 20


class TestGetEmergencyAttrs:
    """Test the _get_emergency_attrs helper function."""

    def test_returns_empty_when_no_matching(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test returns empty dict when no matching incidents."""
        result = _get_emergency_attrs(mock_coordinator_data_empty, AlertLevel.EMERGENCY)
        assert result == {}

    def test_returns_attrs_for_single_level(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test returns attributes for single alert level."""
        result = _get_emergency_attrs(mock_coordinator_data, AlertLevel.EMERGENCY)
        assert result["count"] == 1
        assert result["nearest_headline"] == "Bushfire at Test Location"
        assert result["nearest_distance_km"] == 10.5
        assert result["nearest_direction"] == "S"

    def test_returns_attrs_for_multiple_levels(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test returns attributes for multiple alert levels."""
        result = _get_emergency_attrs(
            mock_coordinator_data,
            (AlertLevel.EMERGENCY, AlertLevel.WATCH_AND_ACT),
        )
        assert result["count"] == 2
        assert result["nearest_headline"] == "Bushfire at Test Location"
        assert result["nearest_distance_km"] == 10.5

    def test_handles_string_level(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test handles single string level (converted to tuple)."""
        result = _get_emergency_attrs(mock_coordinator_data, AlertLevel.WATCH_AND_ACT)
        assert result["count"] == 1
        assert result["nearest_headline"] == "Flood Warning at River Area"

    def test_returns_state_format_for_state_instance(
        self,
        mock_coordinator_data_state: CoordinatorData,
    ) -> None:
        """Test returns state instance format (no distance info)."""
        result = _get_emergency_attrs(mock_coordinator_data_state, AlertLevel.EMERGENCY)
        assert result["count"] == 1
        assert "headline" in result
        # State format uses "headline" not "nearest_headline"
        assert "nearest_distance_km" not in result


class TestBinarySensorIsOnFunctions:
    """Test is_on functions in binary sensor descriptions."""

    def test_active_alert_is_on_when_nearby(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test active_alert is on when nearby_count > 0."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "active_alert")
        assert desc.is_on_fn(mock_coordinator_data) is True

    def test_active_alert_is_off_when_no_nearby(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test active_alert is off when nearby_count == 0."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "active_alert")
        assert desc.is_on_fn(mock_coordinator_data_empty) is False

    def test_active_alert_is_on_for_state_with_incidents(
        self,
        mock_coordinator_data_state: CoordinatorData,
    ) -> None:
        """Test active_alert is on for state instance with incidents."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "active_alert")
        assert desc.is_on_fn(mock_coordinator_data_state) is True

    def test_emergency_warning_is_on_when_extreme(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test emergency_warning is on when alert level is extreme."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "emergency_warning")
        assert desc.is_on_fn(mock_coordinator_data) is True

    def test_containing_emergency_warning_is_on_without_nearby_centroid(self) -> None:
        """A containing extreme warning activates warning binaries in person mode."""
        data = CoordinatorData(
            instance_type="person",
            nearby_count=0,
            inside_polygon=True,
            inside_emergency_warning=True,
            inside_watch_and_act=True,
            inside_advice=True,
            containing_incidents=[MagicMock(alert_level=AlertLevel.EMERGENCY)],
            highest_alert_level=AlertLevel.ADVICE,
            highest_containing_alert_level=AlertLevel.EMERGENCY,
        )
        values = {
            description.key: description.is_on_fn(data)
            for description in BINARY_SENSOR_DESCRIPTIONS
        }
        assert values["active_alert"] is True
        assert values["emergency_warning"]
        assert values["watch_and_act"]
        assert values["advice"]

    def test_containing_level_aggregates_with_nearby_level(self) -> None:
        """Warning binaries use maximum severity across nearby and containment."""
        data = CoordinatorData(
            instance_type="person",
            nearby_count=1,
            highest_alert_level=AlertLevel.EMERGENCY,
            highest_containing_alert_level=AlertLevel.ADVICE,
            inside_polygon=True,
            inside_advice=True,
        )
        values = {
            description.key: description.is_on_fn(data)
            for description in BINARY_SENSOR_DESCRIPTIONS
        }
        assert values["emergency_warning"]
        assert values["watch_and_act"]
        assert values["advice"]

    def test_emergency_warning_is_off_when_not_extreme(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test emergency_warning is off when no extreme alert."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "emergency_warning")
        assert desc.is_on_fn(mock_coordinator_data_empty) is False

    def test_watch_and_act_is_on_when_severe_or_extreme(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test watch_and_act is on when alert level is severe or extreme."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "watch_and_act")
        assert desc.is_on_fn(mock_coordinator_data) is True

    def test_watch_and_act_is_on_for_severe_only(
        self,
        mock_incident_flood: EmergencyIncident,
    ) -> None:
        """Test watch_and_act is on for severe level only."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "watch_and_act")
        data = CoordinatorData(
            incidents=[mock_incident_flood],
            total_count=1,
            nearby_count=1,
            highest_alert_level=AlertLevel.WATCH_AND_ACT,
            instance_type=INSTANCE_TYPE_ZONE,
        )
        assert desc.is_on_fn(data) is True

    def test_advice_is_on_when_any_alert(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test advice is on when any alert level is present."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "advice")
        assert desc.is_on_fn(mock_coordinator_data) is True

    def test_advice_is_on_for_moderate_only(
        self,
        mock_incident_storm: EmergencyIncident,
    ) -> None:
        """Test advice is on for moderate level only."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "advice")
        data = CoordinatorData(
            incidents=[mock_incident_storm],
            total_count=1,
            nearby_count=1,
            highest_alert_level=AlertLevel.ADVICE,
            instance_type=INSTANCE_TYPE_ZONE,
        )
        assert desc.is_on_fn(data) is True

    def test_advice_is_off_when_no_alerts(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test advice is off when no alerts."""
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "advice")
        assert desc.is_on_fn(mock_coordinator_data_empty) is False


class TestABCEmergencyBinarySensor:
    """Test ABCEmergencyBinarySensor entity."""

    def test_sensor_unique_id(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test binary sensor unique ID is correctly generated."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
        )
        desc = BINARY_SENSOR_DESCRIPTIONS[0]

        sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, desc)

        assert sensor.unique_id == f"{entry.entry_id}_{desc.key}"

    def test_sensor_is_on(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test binary sensor returns correct is_on value."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
        )
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "active_alert")

        sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, desc)

        assert sensor.is_on is True

    def test_containment_sensor_unavailable_without_location(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test containment sensor is unavailable when location data is missing."""
        mock_coordinator.data.location_available = False
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_person_john",
        )
        desc = next(
            description
            for description in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS
            if description.key == "inside_polygon"
        )

        sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, desc)
        alert_desc = next(item for item in BINARY_SENSOR_DESCRIPTIONS if item.key == "active_alert")
        alert_sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, alert_desc)

        assert sensor.available is False
        assert alert_sensor.available is False
        assert alert_sensor.is_on is True

    def test_sensor_extra_state_attributes_with_fn(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test binary sensor returns extra state attributes when fn is defined."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
        )
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "emergency_warning")

        sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert attrs["count"] == 1
        assert attrs["nearest_headline"] == "Bushfire at Test Location"

    def test_sensor_extra_state_attributes_without_fn(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test binary sensor returns None for attributes when fn is not defined."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "active_alert")

        sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, desc)

        assert sensor.extra_state_attributes is None


class TestAsyncSetupEntry:
    """Test async_setup_entry for binary sensor platform."""

    async def test_setup_creates_all_binary_sensors(
        self,
        hass: HomeAssistant,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test that setup creates all binary sensor entities."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        hass.data.setdefault(DOMAIN, {})
        hass.data[DOMAIN][entry.entry_id] = mock_coordinator

        entities_added: list = []

        def mock_add_entities(entities: list) -> None:
            entities_added.extend(entities)

        await async_setup_entry(hass, entry, mock_add_entities)

        assert len(entities_added) == 4
        assert all(isinstance(e, ABCEmergencyBinarySensor) for e in entities_added)

    async def test_setup_creates_containment_sensors_for_zone_instance(
        self,
        hass: HomeAssistant,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test that setup creates containment sensors for zone instance."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
        )
        entry.add_to_hass(hass)

        # Update coordinator instance type for zone mode
        mock_coordinator.instance_type = INSTANCE_TYPE_ZONE

        hass.data.setdefault(DOMAIN, {})
        hass.data[DOMAIN][entry.entry_id] = mock_coordinator

        entities_added: list = []

        def mock_add_entities(entities: list) -> None:
            entities_added.extend(entities)

        await async_setup_entry(hass, entry, mock_add_entities)

        # Should have 4 base sensors + 4 containment sensors = 8 total
        assert len(entities_added) == 8

        # Verify containment sensor keys are present
        keys = [e.entity_description.key for e in entities_added]
        assert "inside_polygon" in keys
        assert "inside_emergency_warning" in keys
        assert "inside_watch_and_act" in keys
        assert "inside_advice" in keys

    async def test_setup_does_not_create_containment_sensors_for_state_instance(
        self,
        hass: HomeAssistant,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test that setup does not create containment sensors for state instance."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        entry.add_to_hass(hass)

        # Ensure coordinator is state mode
        mock_coordinator.instance_type = INSTANCE_TYPE_STATE

        hass.data.setdefault(DOMAIN, {})
        hass.data[DOMAIN][entry.entry_id] = mock_coordinator

        entities_added: list = []

        def mock_add_entities(entities: list) -> None:
            entities_added.extend(entities)

        await async_setup_entry(hass, entry, mock_add_entities)

        # Should have only 4 base sensors (no containment sensors)
        assert len(entities_added) == 4

        # Verify NO containment sensor keys
        keys = [e.entity_description.key for e in entities_added]
        assert "inside_polygon" not in keys


class TestContainmentBinarySensorDescriptions:
    """Test containment binary sensor descriptions."""

    def test_containment_descriptions_exist(self) -> None:
        """Test that containment sensor descriptions are defined."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        assert len(CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS) == 4

    def test_containment_descriptions_have_required_fields(self) -> None:
        """Test that containment sensor descriptions have required fields."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        for desc in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS:
            assert desc.key
            assert desc.translation_key
            assert desc.is_on_fn is not None
            assert desc.device_class == BinarySensorDeviceClass.SAFETY
            assert desc.attr_fn is not None  # Containment sensors all have attributes

    def test_inside_polygon_description(self) -> None:
        """Test inside_polygon binary sensor description."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_polygon")
        assert desc.translation_key == "inside_polygon"

    async def test_partial_empty_snapshot_keeps_safety_binary_unknown(
        self,
    ) -> None:
        """An incomplete initial feed must not publish false-off safety entities."""
        from custom_components.abcemergency.binary_sensor import (
            BINARY_SENSOR_DESCRIPTIONS,
            ABCEmergencyBinarySensor,
        )

        coordinator = MagicMock()
        coordinator.data = CoordinatorData(
            feed_incomplete=True, alert_unclassified=True, highest_alert_level=AlertLevel.ADVICE
        )
        coordinator.last_update_success = True
        coordinator.setup_interrupted = False
        mock_config_entry_zone = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
        )
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        coordinator.data = dataclasses.replace(
            coordinator.data, feed_incomplete=True, alert_unclassified=True, highest_alert_level=""
        )
        for desc in (*BINARY_SENSOR_DESCRIPTIONS, *CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS):
            entity = ABCEmergencyBinarySensor(coordinator, mock_config_entry_zone, desc)
            expected = False
            assert entity.available is expected, desc.key

    def test_inside_emergency_warning_description(self) -> None:
        """Test inside_emergency_warning binary sensor description."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        desc = next(
            d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_emergency_warning"
        )
        assert desc.translation_key == "inside_emergency_warning"

    def test_inside_watch_and_act_description(self) -> None:
        """Test inside_watch_and_act binary sensor description."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        desc = next(
            d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_watch_and_act"
        )
        assert desc.translation_key == "inside_watch_and_act"

    def test_inside_advice_description(self) -> None:
        """Test inside_advice binary sensor description."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_advice")
        assert desc.translation_key == "inside_advice"


class TestContainmentBinarySensorIsOnFunctions:
    """Test is_on functions for containment binary sensors."""

    def test_inside_polygon_is_on_when_contained(self) -> None:
        """Test inside_polygon is on when inside any polygon."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=True,
            containing_incidents=[],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_polygon")
        assert desc.is_on_fn(data) is True

    def test_inside_polygon_is_off_when_not_contained(self) -> None:
        """Test inside_polygon is off when not inside any polygon."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=False,
            containing_incidents=[],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_polygon")
        assert desc.is_on_fn(data) is False

    def test_inside_emergency_warning_is_on_when_inside_extreme(
        self,
        mock_incident_bushfire: EmergencyIncident,
    ) -> None:
        """Test inside_emergency_warning is on when inside extreme alert polygon."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=True,
            inside_emergency_warning=True,
            containing_incidents=[mock_incident_bushfire],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(
            d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_emergency_warning"
        )
        assert desc.is_on_fn(data) is True

    def test_inside_emergency_warning_is_off_when_only_severe(
        self,
        mock_incident_flood: EmergencyIncident,
    ) -> None:
        """Test inside_emergency_warning is off when inside severe-only polygon."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=True,
            inside_emergency_warning=False,
            inside_watch_and_act=True,
            containing_incidents=[mock_incident_flood],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(
            d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_emergency_warning"
        )
        assert desc.is_on_fn(data) is False

    def test_inside_watch_and_act_is_on_when_inside_severe(
        self,
        mock_incident_flood: EmergencyIncident,
    ) -> None:
        """Test inside_watch_and_act is on when inside severe or extreme polygon."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=True,
            inside_watch_and_act=True,
            containing_incidents=[mock_incident_flood],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(
            d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_watch_and_act"
        )
        assert desc.is_on_fn(data) is True

    def test_inside_advice_is_on_when_inside_moderate(
        self,
        mock_incident_storm: EmergencyIncident,
    ) -> None:
        """Test inside_advice is on when inside moderate or higher polygon."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=True,
            inside_advice=True,
            containing_incidents=[mock_incident_storm],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_advice")
        assert desc.is_on_fn(data) is True

    def test_inside_advice_is_off_when_not_contained(self) -> None:
        """Test inside_advice is off when not inside any polygon."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=False,
            inside_advice=False,
            containing_incidents=[],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_advice")
        assert desc.is_on_fn(data) is False


class TestContainmentBinarySensorAttributes:
    """Test attribute functions for containment binary sensors."""

    def test_inside_polygon_attributes(
        self,
        mock_incident_bushfire: EmergencyIncident,
        mock_incident_flood: EmergencyIncident,
    ) -> None:
        """Test inside_polygon returns correct attributes."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=True,
            highest_containing_alert_level=AlertLevel.EMERGENCY,
            containing_incidents=[mock_incident_bushfire, mock_incident_flood],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_polygon")
        attrs = desc.attr_fn(data)

        assert attrs["containing_count"] == 2
        assert attrs["highest_alert_level"] == AlertLevel.EMERGENCY
        assert len(attrs["incidents"]) == 2
        # Verify incident structure
        assert attrs["incidents"][0]["id"] == mock_incident_bushfire.id
        assert attrs["incidents"][0]["headline"] == mock_incident_bushfire.headline
        assert attrs["incidents"][0]["alert_level"] == mock_incident_bushfire.alert_level
        assert attrs["incidents"][0]["event_type"] == mock_incident_bushfire.event_type

    def test_inside_emergency_warning_attributes_filters_by_level(
        self,
        mock_incident_bushfire: EmergencyIncident,
        mock_incident_flood: EmergencyIncident,
    ) -> None:
        """Test inside_emergency_warning attributes only include extreme level."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        # Bushfire is extreme, flood is severe
        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=True,
            inside_emergency_warning=True,
            containing_incidents=[mock_incident_bushfire, mock_incident_flood],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(
            d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_emergency_warning"
        )
        attrs = desc.attr_fn(data)

        assert attrs["count"] == 1  # Only the extreme-level incident
        assert len(attrs["incidents"]) == 1
        assert attrs["incidents"][0]["id"] == mock_incident_bushfire.id

    def test_inside_watch_and_act_attributes_filters_severe_and_above(
        self,
        mock_incident_bushfire: EmergencyIncident,
        mock_incident_flood: EmergencyIncident,
        mock_incident_storm: EmergencyIncident,
    ) -> None:
        """Test inside_watch_and_act attributes include severe and extreme."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        # Bushfire is extreme, flood is severe, storm is moderate
        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=True,
            inside_watch_and_act=True,
            containing_incidents=[
                mock_incident_bushfire,
                mock_incident_flood,
                mock_incident_storm,
            ],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(
            d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_watch_and_act"
        )
        attrs = desc.attr_fn(data)

        assert attrs["count"] == 2  # Extreme + severe, not moderate
        assert len(attrs["incidents"]) == 2

    def test_inside_advice_attributes_filters_moderate_and_above(
        self,
        mock_incident_bushfire: EmergencyIncident,
        mock_incident_storm: EmergencyIncident,
    ) -> None:
        """Test inside_advice attributes include moderate, severe, and extreme."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        data = CoordinatorData(
            incidents=[],
            total_count=0,
            nearby_count=0,
            inside_polygon=True,
            inside_advice=True,
            containing_incidents=[mock_incident_bushfire, mock_incident_storm],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_advice")
        attrs = desc.attr_fn(data)

        assert attrs["count"] == 2  # Both extreme and moderate
        assert len(attrs["incidents"]) == 2


class TestContainingEntityIdsAttribute:
    """Test containing_entity_ids attribute for map card integration (Issue #101)."""

    def test_inside_polygon_has_containing_entity_ids(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test inside_polygon sensor includes containing_entity_ids."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
            title="ABC Emergency (Home)",
        )

        # Use coordinator with containment data
        mock_coordinator.data = mock_coordinator_data_with_containment

        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_polygon")

        sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "containing_entity_ids" in attrs
        assert isinstance(attrs["containing_entity_ids"], list)

    def test_containing_entity_ids_format_uses_slugify(
        self,
        mock_incident_bushfire: EmergencyIncident,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test containing_entity_ids are correctly formatted using slugify."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        # Create containment data with known incident
        containment_data = CoordinatorData(
            incidents=[mock_incident_bushfire],
            total_count=1,
            nearby_count=1,
            inside_polygon=True,
            highest_containing_alert_level=AlertLevel.EMERGENCY,
            containing_incidents=[mock_incident_bushfire],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        mock_coordinator.data = containment_data

        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
            title="ABC Emergency (Home)",
        )

        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_polygon")

        sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        entity_ids = attrs["containing_entity_ids"]

        # Entity IDs should be slugified
        assert "geo_location.abc_emergency_home_auremer_12345" in entity_ids

    def test_containing_entity_ids_match_incidents_count(
        self,
        mock_incident_bushfire: EmergencyIncident,
        mock_incident_flood: EmergencyIncident,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test containing_entity_ids count matches incidents count."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        containment_data = CoordinatorData(
            incidents=[mock_incident_bushfire, mock_incident_flood],
            total_count=2,
            nearby_count=2,
            inside_polygon=True,
            highest_containing_alert_level=AlertLevel.EMERGENCY,
            containing_incidents=[mock_incident_bushfire, mock_incident_flood],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        mock_coordinator.data = containment_data

        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
            title="ABC Emergency (Home)",
        )

        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_polygon")

        sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert len(attrs["containing_entity_ids"]) == len(attrs["incidents"])

    def test_inside_emergency_warning_has_containing_entity_ids(
        self,
        mock_incident_bushfire: EmergencyIncident,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test inside_emergency_warning sensor includes containing_entity_ids."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        containment_data = CoordinatorData(
            incidents=[mock_incident_bushfire],
            total_count=1,
            nearby_count=1,
            inside_polygon=True,
            inside_emergency_warning=True,
            highest_containing_alert_level=AlertLevel.EMERGENCY,
            containing_incidents=[mock_incident_bushfire],
            instance_type=INSTANCE_TYPE_ZONE,
        )
        mock_coordinator.data = containment_data

        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
            title="ABC Emergency (Home)",
        )

        desc = next(
            d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_emergency_warning"
        )

        sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "containing_entity_ids" in attrs
        assert len(attrs["containing_entity_ids"]) == 1
        assert "geo_location.abc_emergency_home_auremer_12345" in attrs["containing_entity_ids"]

    def test_containing_entity_ids_empty_when_no_containment(
        self,
        mock_coordinator_empty: MagicMock,
    ) -> None:
        """Test containing_entity_ids is empty when no containment."""
        from custom_components.abcemergency.binary_sensor import (
            CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS,
        )

        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
            title="ABC Emergency (Home)",
        )

        desc = next(d for d in CONTAINMENT_BINARY_SENSOR_DESCRIPTIONS if d.key == "inside_polygon")

        sensor = ABCEmergencyBinarySensor(mock_coordinator_empty, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "containing_entity_ids" in attrs
        assert attrs["containing_entity_ids"] == []

    def test_binary_sensor_stores_instance_source(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test binary sensor stores _instance_source from config entry title."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
            title="ABC Emergency (Home)",
        )
        desc = BINARY_SENSOR_DESCRIPTIONS[0]

        sensor = ABCEmergencyBinarySensor(mock_coordinator, entry, desc)

        assert hasattr(sensor, "_instance_source")
        assert sensor._instance_source == "ABC Emergency (Home)"


def test_inside_polygon_incidents_expose_authority_and_status() -> None:
    """Containment cards show the issuing authority and last-known status."""
    from datetime import UTC, datetime

    from custom_components.abcemergency.binary_sensor import _get_inside_polygon_attributes

    incident = EmergencyIncident(
        id="AUREMER-inside",
        headline="Koolewong",
        alert_level="severe",
        alert_text="Watch and Act",
        event_type="Bushfire",
        event_icon="fire",
        status=None,
        size=None,
        source="NSW RFS",
        location=Coordinate(latitude=-33.5, longitude=151.3),
        updated=datetime(2026, 12, 4, tzinfo=UTC),
        warning_freshness="stale",
        warning_age_seconds=7200,
        warning_url="https://www.abc.net.au/emergency/warning/AUREMER-inside",
    )
    data = CoordinatorData(containing_incidents=[incident])
    (entry,) = _get_inside_polygon_attributes(data)["incidents"]

    assert entry["source"] == "NSW RFS"
    assert entry["warning_age_text"] == "2 hours ago"
    assert entry["warning_status"] == "last known; current validity unknown"


def _issue177_incident(*, contains_point: bool, distance_km: float) -> EmergencyIncident:
    """Build an untiered extreme incident for the issue #177 active_alert tests."""
    return EmergencyIncident(
        id="AUREMER-177",
        headline="Extreme heat across the region",
        alert_level="",
        alert_text="",
        event_type="Extreme Heat",
        event_icon="heat",
        status=None,
        size=None,
        source="Australian Government Bureau of Meteorology",
        location=Coordinate(latitude=-33.8, longitude=155.5),
        updated=datetime(2026, 12, 4, 6, 33, tzinfo=UTC),
        distance_km=distance_km,
        bearing=90.0,
        direction="E",
        has_polygon=True,
        contains_point=contains_point,
        hazard_severity="extreme",
    )


def _issue177_data(
    instance_type: str,
    *,
    containing: bool,
    nearby: bool,
) -> CoordinatorData:
    """Build coordinator data with independent containment and radius results."""
    far = _issue177_incident(contains_point=True, distance_km=400.0)
    near = _issue177_incident(contains_point=False, distance_km=5.0)
    nearby_incidents = [near] if nearby else []
    containing_incidents = [far] if containing else []
    return CoordinatorData(
        incidents=nearby_incidents,
        total_count=len(nearby_incidents) + len(containing_incidents),
        nearby_count=len(nearby_incidents),
        instance_type=instance_type,
        containing_incidents=containing_incidents,
        inside_polygon=containing,
        highest_hazard_severity="extreme" if nearby else "",
    )


def _issue177_states(data: CoordinatorData) -> dict[str, bool]:
    """Evaluate every always-present binary sensor against the data."""
    return {desc.key: desc.is_on_fn(data) for desc in BINARY_SENSOR_DESCRIPTIONS}


class TestActiveAlertContainmentIssue177:
    """Issue #177 ruling C: zone active_alert = containing_count > 0 or nearby_count > 0."""

    def test_zone_far_centroid_containing_untiered_extreme_is_on(self) -> None:
        """Containing polygon with a far centroid turns active_alert ON, tiers stay OFF."""
        data = _issue177_data(INSTANCE_TYPE_ZONE, containing=True, nearby=False)
        assert data.nearby_count == 0
        assert _issue177_states(data) == {
            "active_alert": True,
            "emergency_warning": False,
            "watch_and_act": False,
            "advice": False,
        }

    def test_zone_nearby_only_is_on(self) -> None:
        """A nearby incident without containment keeps active_alert ON."""
        data = _issue177_data(INSTANCE_TYPE_ZONE, containing=False, nearby=True)
        assert _issue177_states(data)["active_alert"] is True

    def test_zone_containing_and_nearby_is_on(self) -> None:
        """Containment plus a nearby incident turns active_alert ON."""
        data = _issue177_data(INSTANCE_TYPE_ZONE, containing=True, nearby=True)
        assert _issue177_states(data)["active_alert"] is True

    def test_zone_neither_is_off(self) -> None:
        """No containment and nothing nearby keeps active_alert OFF."""
        data = _issue177_data(INSTANCE_TYPE_ZONE, containing=False, nearby=False)
        assert _issue177_states(data)["active_alert"] is False

    def test_zone_containing_incidents_none_nothing_nearby_is_off(self) -> None:
        """An explicit containing_incidents=None with nothing nearby is OFF, not an error."""
        data = CoordinatorData(
            total_count=0,
            nearby_count=0,
            instance_type=INSTANCE_TYPE_ZONE,
            containing_incidents=None,  # type: ignore[arg-type]
        )
        assert _issue177_states(data)["active_alert"] is False

    def test_zone_removing_containing_incident_restores_prior_value(self) -> None:
        """Dropping the containing incident returns active_alert to its prior value."""
        for nearby in (False, True):
            before = _issue177_data(INSTANCE_TYPE_ZONE, containing=False, nearby=nearby)
            during = _issue177_data(INSTANCE_TYPE_ZONE, containing=True, nearby=nearby)
            after = _issue177_data(INSTANCE_TYPE_ZONE, containing=False, nearby=nearby)
            prior = _issue177_states(before)["active_alert"]
            assert _issue177_states(during)["active_alert"] is True
            assert _issue177_states(after)["active_alert"] is prior

    def test_state_mode_unchanged(self) -> None:
        """State mode still follows total_count only."""
        on = CoordinatorData(total_count=1, nearby_count=None, instance_type=INSTANCE_TYPE_STATE)
        off = CoordinatorData(total_count=0, nearby_count=None, instance_type=INSTANCE_TYPE_STATE)
        assert _issue177_states(on)["active_alert"] is True
        assert _issue177_states(off)["active_alert"] is False

    def test_person_mode_follows_containment_or_radius(self) -> None:
        """Person mode matches Zone mode: a covering polygon counts at any distance (#278)."""
        cases = {
            (False, False): False,
            (False, True): True,
            (True, True): True,
            (True, False): True,
        }
        for (containing, nearby), expected in cases.items():
            data = _issue177_data(INSTANCE_TYPE_PERSON, containing=containing, nearby=nearby)
            assert _issue177_states(data)["active_alert"] is expected


class TestZeroKilometreDistance:
    """Regression tests for issue #137: a 0 km distance is a valid distance."""

    def test_zero_km_incident_is_nearest_headline(
        self,
        mock_coordinator_data: CoordinatorData,
        mock_incident_bushfire: EmergencyIncident,
        mock_incident_flood: EmergencyIncident,
    ) -> None:
        """A 0 km incident is chosen over a 2 km incident and reports 0.0 km."""
        on_site = dataclasses.replace(
            mock_incident_flood,
            headline="Flood at Your Location",
            alert_level=AlertLevel.EMERGENCY,
            distance_km=0.0,
        )
        two_km = dataclasses.replace(
            mock_incident_bushfire,
            headline="Bushfire 2 km away",
            distance_km=2.0,
        )
        data = dataclasses.replace(mock_coordinator_data, incidents=[two_km, on_site])

        result = _get_emergency_attrs(data, AlertLevel.EMERGENCY)

        assert result["count"] == 2
        assert result["nearest_headline"] == "Flood at Your Location"
        assert result["nearest_distance_km"] == 0.0

    def test_missing_distance_stays_none(
        self,
        mock_coordinator_data: CoordinatorData,
        mock_incident_bushfire: EmergencyIncident,
    ) -> None:
        """An incident with no distance is excluded, not reported as 0 km."""
        data = dataclasses.replace(
            mock_coordinator_data,
            incidents=[dataclasses.replace(mock_incident_bushfire, distance_km=None)],
        )

        assert _get_emergency_attrs(data, AlertLevel.EMERGENCY) == {}
