"""Tests for ABC Emergency sensor platform."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, UnitOfLength
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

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
from custom_components.abcemergency.models import CoordinatorData, EmergencyIncident
from custom_components.abcemergency.sensor import (
    COMMON_SENSOR_DESCRIPTIONS,
    LOCATION_SENSOR_DESCRIPTIONS,
    ABCEmergencyPersonSensor,
    ABCEmergencySensor,
    _get_incidents_list_attrs,
    _get_incidents_list_by_alert_level_attrs,
    _get_incidents_list_by_type_attrs,
    _get_nearest_incident_attrs,
    _incident_to_dict,
    async_setup_entry,
)
from tests.conftest import set_live_markers

if TYPE_CHECKING:
    pass


class TestSensorDescriptions:
    """Test sensor entity descriptions."""

    def test_recorder_excludes_incident_payload_lists_only(self) -> None:
        """Keep bulky attributes live without repeating them in Recorder rows."""
        assert ABCEmergencySensor._unrecorded_attributes == frozenset(
            {"incidents", "notification_incident", "warning_age_seconds", "warning_age_text"}
        )
        assert "direction" in ABCEmergencyPersonSensor._unrecorded_attributes

    def test_common_sensor_descriptions_exist(self) -> None:
        """Test that common sensor descriptions are defined."""
        # 5 original + 3 compatibility buckets + separate official tier/severity sensors.
        assert len(COMMON_SENSOR_DESCRIPTIONS) == 11

    def test_location_sensor_descriptions_exist(self) -> None:
        """Test that location sensor descriptions are defined."""
        assert len(LOCATION_SENSOR_DESCRIPTIONS) == 3

    def test_sensor_descriptions_have_required_fields(self) -> None:
        """Test that sensor descriptions have required fields."""
        all_descriptions = list(COMMON_SENSOR_DESCRIPTIONS) + list(LOCATION_SENSOR_DESCRIPTIONS)
        for desc in all_descriptions:
            assert desc.key
            assert desc.translation_key
            assert desc.value_fn is not None

    def test_incidents_total_description(self) -> None:
        """Test incidents_total sensor description."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "incidents_total")
        assert desc.translation_key == "incidents_total"

    def test_incidents_nearby_description(self) -> None:
        """Test incidents_nearby sensor description."""
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "incidents_nearby")
        assert desc.translation_key == "incidents_nearby"
        assert desc.location_only is True

    def test_nearest_incident_description(self) -> None:
        """Test nearest_incident sensor description."""
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "nearest_incident")
        assert desc.native_unit_of_measurement == UnitOfLength.KILOMETERS
        assert desc.attr_fn is not None
        assert desc.location_only is True

    def test_nearest_incident_suggested_display_precision(self) -> None:
        """Issue #153: display precision comes from suggested_display_precision.

        Home Assistant's own rounding for display must be used instead of
        rounding the native value, so the entity description declares a
        one-decimal suggested display precision.
        """
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "nearest_incident")
        assert desc.suggested_display_precision == 1

    def test_highest_alert_level_description(self) -> None:
        """Test highest_alert_level sensor description."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "highest_alert_level")
        assert desc.translation_key == "highest_alert_level"

    def test_bushfires_description(self) -> None:
        """Test bushfires sensor description."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "bushfires")
        assert desc.translation_key == "bushfires"
        assert desc.attr_fn is not None  # Should have incidents list attr_fn

    def test_floods_description(self) -> None:
        """Test floods sensor description."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "floods")
        assert desc.translation_key == "floods"
        assert desc.attr_fn is not None  # Should have incidents list attr_fn

    def test_storms_description(self) -> None:
        """Test storms sensor description."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "storms")
        assert desc.translation_key == "storms"
        assert desc.attr_fn is not None  # Should have incidents list attr_fn

    def test_incidents_total_has_attr_fn(self) -> None:
        """Test incidents_total sensor has attr_fn for incidents list."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "incidents_total")
        assert desc.attr_fn is not None

    def test_incidents_nearby_has_attr_fn(self) -> None:
        """Test incidents_nearby sensor has attr_fn for incidents list."""
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "incidents_nearby")
        assert desc.attr_fn is not None


class TestGetNearestIncidentAttrs:
    """Test the _get_nearest_incident_attrs helper function."""

    def test_returns_empty_when_no_nearest(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test returns empty dict when no nearest incident."""
        result = _get_nearest_incident_attrs(mock_coordinator_data_empty)
        assert result == {}

    def test_returns_attrs_when_nearest_exists(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test returns attributes when nearest incident exists."""
        result = _get_nearest_incident_attrs(mock_coordinator_data)
        assert result["headline"] == "Bushfire at Test Location"
        assert result["alert_level"] == AlertLevel.EMERGENCY
        assert result["event_type"] == "Bushfire"
        assert result["direction"] == "S"

    def test_exposes_area_description_summary_and_source_when_present(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Affected area, summary and source expose on the nearest-incident sensor (#141)."""
        data = dataclasses.replace(
            mock_coordinator_data,
            nearest_incident=dataclasses.replace(
                mock_coordinator_data.nearest_incident,
                area_description="North East Pastoral",
                summary="The Bureau of Meteorology has issued a Severe heatwave warning.",
                source_name="Bureau of Meteorology",
                source_url="http://www.bom.gov.au/",
            ),
        )

        result = _get_nearest_incident_attrs(data)

        assert result["area_description"] == "North East Pastoral"
        assert result["summary"] == (
            "The Bureau of Meteorology has issued a Severe heatwave warning."
        )
        assert result["source_name"] == "Bureau of Meteorology"
        assert result["source_url"] == "http://www.bom.gov.au/"

    def test_omits_detail_fields_when_missing(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Missing optional detail fields are omitted, not shown blank (#141)."""
        result = _get_nearest_incident_attrs(mock_coordinator_data)

        assert "area_description" not in result
        assert "summary" not in result
        assert "source_name" not in result
        assert "source_url" not in result
        assert "abc_radio_station" not in result
        assert "abc_radio_url" not in result

    def test_exposes_abc_radio_station_and_url_when_present(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """The affected ABC local radio station and its link expose on the nearest-incident sensor (#147)."""
        data = dataclasses.replace(
            mock_coordinator_data,
            nearest_incident=dataclasses.replace(
                mock_coordinator_data.nearest_incident,
                abc_radio_station="ABC Radio Sydney",
                abc_radio_url="https://www.abc.net.au/sydney/live",
            ),
        )

        result = _get_nearest_incident_attrs(data)

        assert result["abc_radio_station"] == "ABC Radio Sydney"
        assert result["abc_radio_url"] == "https://www.abc.net.au/sydney/live"


class TestGetIncidentsListAttrs:
    """Test the _get_incidents_list_attrs helper function."""

    def test_returns_empty_list_when_no_incidents(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test returns empty incidents list when no incidents."""
        result = _get_incidents_list_attrs(mock_coordinator_data_empty)
        assert result["incidents"] == []
        # Zone/person modes have containment summary fields
        assert "containing_count" in result
        assert "inside_polygon" in result
        assert "highest_containing_level" in result
        assert "highest_containing_official_warning_tier" in result
        assert "highest_hazard_severity" in result

    def test_returns_all_incidents_with_standard_fields(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test returns all incidents with standard key fields."""
        result = _get_incidents_list_attrs(mock_coordinator_data)
        assert "incidents" in result
        assert len(result["incidents"]) == 3

        # Check first incident (bushfire - nearest)
        first = result["incidents"][0]
        assert first["headline"] == "Bushfire at Test Location"
        assert first["alert_level"] == AlertLevel.EMERGENCY
        assert first["event_type"] == "Bushfire"
        assert first["distance_km"] == 10.5
        assert first["direction"] == "S"

        # Check second incident (flood)
        second = result["incidents"][1]
        assert second["headline"] == "Flood Warning at River Area"
        assert second["alert_level"] == AlertLevel.WATCH_AND_ACT
        assert second["event_type"] == "Flood"
        assert second["distance_km"] == 25.3
        assert second["direction"] == "NW"

    def test_returns_null_distance_for_state_mode(
        self,
        mock_coordinator_data_state: CoordinatorData,
    ) -> None:
        """Test returns null distance/direction for state mode incidents."""
        result = _get_incidents_list_attrs(mock_coordinator_data_state)
        assert "incidents" in result
        assert len(result["incidents"]) == 3

        # All should have null distance and direction
        for incident in result["incidents"]:
            assert incident["distance_km"] is None
            assert incident["direction"] is None

    def test_returns_incident_id_in_attributes(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test returns incident ID in attributes."""
        result = _get_incidents_list_attrs(mock_coordinator_data)
        assert "incidents" in result

        # Check all incidents have ID field
        for incident in result["incidents"]:
            assert "id" in incident
            assert incident["id"] is not None


class TestGetIncidentsListByTypeAttrs:
    """Test the _get_incidents_list_by_type_attrs helper function."""

    def test_returns_empty_list_for_missing_type(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test returns empty list when event type not present."""
        result = _get_incidents_list_by_type_attrs(mock_coordinator_data, "Cyclone")
        assert result["incidents"] == []
        # Zone/person modes have containing_count field
        assert "containing_count" in result
        assert result["containing_count"] == 0

    def test_returns_only_matching_type(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test returns only incidents matching the specified type."""
        result = _get_incidents_list_by_type_attrs(mock_coordinator_data, "Bushfire")
        assert "incidents" in result
        assert len(result["incidents"]) == 1

        incident = result["incidents"][0]
        assert incident["headline"] == "Bushfire at Test Location"
        assert incident["event_type"] == "Bushfire"
        assert incident["distance_km"] == 10.5

    def test_returns_floods_only(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test filtering for floods."""
        result = _get_incidents_list_by_type_attrs(mock_coordinator_data, "Flood")
        assert len(result["incidents"]) == 1
        assert result["incidents"][0]["event_type"] == "Flood"

    def test_returns_storms_only(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test filtering for storms."""
        result = _get_incidents_list_by_type_attrs(mock_coordinator_data, "Storm")
        assert len(result["incidents"]) == 1
        assert result["incidents"][0]["event_type"] == "Storm"

    def test_returns_empty_when_no_incidents(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test returns empty list when no incidents at all."""
        result = _get_incidents_list_by_type_attrs(mock_coordinator_data_empty, "Bushfire")
        assert result["incidents"] == []
        # Zone/person modes have containing_count field
        assert "containing_count" in result

    def test_state_mode_containing_count_null(
        self,
        mock_coordinator_data_state: CoordinatorData,
    ) -> None:
        """Test state mode has null containing_count for type filter."""
        result = _get_incidents_list_by_type_attrs(mock_coordinator_data_state, "Bushfire")
        assert result["containing_count"] is None


class TestPerSnapshotIncidentProjection:
    """Test per-snapshot grouping and common incident serialization."""

    def test_type_and_level_attributes_reuse_projection(
        self, mock_coordinator_data: CoordinatorData
    ) -> None:
        """Repeated group reads scan and convert each incident only once."""
        from unittest.mock import patch

        with (
            patch(
                "custom_components.abcemergency.sensor._incident_to_dict", wraps=_incident_to_dict
            ) as convert,
        ):
            for _ in range(2):
                _get_incidents_list_by_type_attrs(mock_coordinator_data, "Bushfire")
                _get_incidents_list_by_type_attrs(mock_coordinator_data, "Flood")
                _get_incidents_list_by_alert_level_attrs(mock_coordinator_data, AlertLevel.ADVICE)
                _get_incidents_list_attrs(mock_coordinator_data)

        assert convert.call_count == len(mock_coordinator_data.incidents)

    def test_projection_is_snapshot_local_and_attributes_are_isolated(
        self, mock_coordinator_data: CoordinatorData
    ) -> None:
        """A copied snapshot reprojects and callers cannot mutate cached fields."""
        from dataclasses import replace
        from unittest.mock import patch

        first = _get_incidents_list_attrs(mock_coordinator_data)["incidents"]
        first[0]["headline"] = "caller mutation"
        copied = replace(mock_coordinator_data)
        with patch(
            "custom_components.abcemergency.sensor._incident_to_dict", wraps=_incident_to_dict
        ) as convert:
            second = _get_incidents_list_attrs(copied)["incidents"]
        assert second[0]["headline"] != "caller mutation"
        assert convert.call_count == len(copied.incidents)

    def test_sensor_outputs_match_legacy_reference_across_modes(
        self,
        mock_incident_bushfire: EmergencyIncident,
        mock_incident_flood: EmergencyIncident,
        mock_incident_storm: EmergencyIncident,
    ) -> None:
        """All sensor attributes equal fixed legacy outputs for each mode."""
        from dataclasses import replace

        def literal_record(
            incident: EmergencyIncident, contains_point: bool | None
        ) -> dict[str, object]:
            """Independent expected sensor record mapping."""
            return {
                "id": incident.id,
                "headline": incident.headline,
                "alert_level": incident.alert_level,
                "official_warning_tier": incident.official_warning_tier,
                "hazard_severity": incident.hazard_severity,
                "warning_freshness": incident.warning_freshness,
                "warning_age_seconds": incident.warning_age_seconds,
                "warning_age_text": None,
                "warning_status": "current",
                "source": incident.source,
                "warning_url": incident.warning_url,
                "event_type": incident.event_type,
                "distance_km": incident.distance_km,
                "direction": incident.direction,
                "contains_point": incident.contains_point,
                "has_polygon": incident.has_polygon,
            }

        incidents = [
            replace(
                mock_incident_bushfire,
                id="bushfire-1",
                distance_km=0.0,
                contains_point=True,
                official_warning_tier="Emergency Warning",
                hazard_severity="extreme",
            ),
            replace(
                mock_incident_flood,
                id="flood-1",
                alert_level=AlertLevel.WATCH_AND_ACT,
                distance_km=3.25,
                contains_point=True,
                official_warning_tier="Watch and Act",
                hazard_severity="severe",
            ),
            replace(
                mock_incident_storm,
                id="storm-1",
                alert_level=AlertLevel.EMERGENCY,
                event_type="Storm",
                contains_point=False,
                hazard_severity="moderate",
            ),
            replace(
                mock_incident_bushfire,
                id="bushfire-2",
                headline="Second bushfire",
                alert_level=AlertLevel.EMERGENCY,
                event_type="Bushfire",
                contains_point=True,
                hazard_severity="high",
            ),
            replace(
                mock_incident_flood,
                id="flood-2",
                headline="Second flood",
                alert_level=AlertLevel.ADVICE,
                event_type="Flood",
                contains_point=True,
                hazard_severity="moderate",
            ),
            replace(
                mock_incident_storm,
                id="storm-2",
                headline="Second storm",
                alert_level=AlertLevel.WATCH_AND_ACT,
                event_type="Storm",
                contains_point=True,
                hazard_severity="low",
            ),
        ]
        output_records = [
            literal_record(incidents[0], True),
            literal_record(incidents[1], True),
            literal_record(incidents[2], False),
            literal_record(incidents[3], True),
            literal_record(incidents[4], True),
            literal_record(incidents[5], True),
        ]
        bushfire_records = [output_records[0], output_records[3]]
        flood_records = [output_records[1], output_records[4]]
        storm_records = [output_records[2], output_records[5]]
        emergency_records = [output_records[0], output_records[2], output_records[3]]
        watch_records = [output_records[1], output_records[5]]
        advice_records = [output_records[4]]
        containing_records_by_type = {"Bushfire": 2, "Flood": 1, "Storm": 1}
        expected = {
            INSTANCE_TYPE_STATE: {
                "warning_state": {
                    "location_available": True,
                    "feed_complete": True,
                    "inside_count": 4,
                    "inside_official_warning_tier": "Emergency Warning",
                    "nearby_count": 6,
                    "nearby_official_warning_tier": "Emergency Warning",
                },
                "incidents_total": {
                    "incidents": output_records,
                    "containing_count": None,
                    "inside_polygon": None,
                    "highest_containing_level": None,
                    "highest_containing_official_warning_tier": None,
                    "highest_hazard_severity": None,
                },
                "bushfires": {
                    "incidents": bushfire_records,
                    "containing_count": None,
                },
                "floods": {
                    "incidents": flood_records,
                    "containing_count": None,
                },
                "storms": {
                    "incidents": storm_records,
                    "containing_count": None,
                },
                "emergency_warnings": {
                    "incidents": emergency_records,
                    "containing_count": None,
                },
                "watch_and_acts": {
                    "incidents": watch_records,
                    "containing_count": None,
                },
                "advices": {
                    "incidents": advice_records,
                    "containing_count": None,
                },
            },
            INSTANCE_TYPE_ZONE: {
                "warning_state": {
                    "location_available": True,
                    "feed_complete": True,
                    "inside_count": 4,
                    "inside_official_warning_tier": "Emergency Warning",
                    "nearby_count": 6,
                    "nearby_official_warning_tier": "Emergency Warning",
                },
                "incidents_total": {
                    "incidents": output_records,
                    "containing_count": 4,
                    "inside_polygon": True,
                    "highest_containing_level": AlertLevel.EMERGENCY,
                    "highest_containing_official_warning_tier": "Emergency Warning",
                    "highest_hazard_severity": "extreme",
                },
                "incidents_nearby": {
                    "incidents": output_records,
                    "containing_count": 4,
                    "inside_polygon": True,
                    "highest_containing_level": AlertLevel.EMERGENCY,
                    "highest_containing_official_warning_tier": "Emergency Warning",
                    "highest_hazard_severity": "extreme",
                },
                "bushfires": {
                    "incidents": bushfire_records,
                    "containing_count": 2,
                },
                "floods": {
                    "incidents": flood_records,
                    "containing_count": 2,
                },
                "storms": {
                    "incidents": storm_records,
                    "containing_count": containing_records_by_type["Storm"],
                },
                "emergency_warnings": {
                    "incidents": emergency_records,
                    "containing_count": 2,
                },
                "watch_and_acts": {
                    "incidents": watch_records,
                    "containing_count": 2,
                },
                "advices": {
                    "incidents": advice_records,
                    "containing_count": 1,
                },
            },
            INSTANCE_TYPE_PERSON: {
                "warning_state": {
                    "location_available": True,
                    "feed_complete": True,
                    "inside_count": 4,
                    "inside_official_warning_tier": "Emergency Warning",
                    "nearby_count": 6,
                    "nearby_official_warning_tier": "Emergency Warning",
                },
                "incidents_total": {
                    "incidents": output_records,
                    "containing_count": 4,
                    "inside_polygon": True,
                    "highest_containing_level": AlertLevel.EMERGENCY,
                    "highest_containing_official_warning_tier": "Emergency Warning",
                    "highest_hazard_severity": "extreme",
                },
                "incidents_nearby": {
                    "incidents": output_records,
                    "containing_count": 4,
                    "inside_polygon": True,
                    "highest_containing_level": AlertLevel.EMERGENCY,
                    "highest_containing_official_warning_tier": "Emergency Warning",
                    "highest_hazard_severity": "extreme",
                },
                "bushfires": {
                    "incidents": bushfire_records,
                    "containing_count": 2,
                },
                "floods": {
                    "incidents": flood_records,
                    "containing_count": 2,
                },
                "storms": {
                    "incidents": storm_records,
                    "containing_count": containing_records_by_type["Storm"],
                },
                "emergency_warnings": {
                    "incidents": emergency_records,
                    "containing_count": 2,
                },
                "watch_and_acts": {
                    "incidents": watch_records,
                    "containing_count": 2,
                },
                "advices": {
                    "incidents": advice_records,
                    "containing_count": 1,
                },
            },
        }
        for mode, goldens in expected.items():
            data = CoordinatorData(
                instance_type=mode,
                incidents=incidents,
                nearest_incident=incidents[0],
                total_count=len(incidents),
                nearby_count=len(incidents),
                nearest_distance_km=3.25,
                highest_alert_level=AlertLevel.EMERGENCY,
                highest_official_warning_tier="Emergency Warning",
                highest_hazard_severity="extreme",
                incidents_by_type={"Bushfire": 2, "Flood": 2, "Storm": 2},
                containing_incidents=[
                    incidents[0],
                    incidents[1],
                    incidents[3],
                    incidents[5],
                ],
                highest_containing_official_warning_tier="Emergency Warning",
                inside_polygon=True,
                inside_emergency_warning=True,
                inside_watch_and_act=True,
                inside_advice=True,
                highest_containing_alert_level=AlertLevel.EMERGENCY,
            )
            expected_values: dict[str, int | float | str | None] = {
                "incidents_total": 6,
                "highest_alert_level": AlertLevel.EMERGENCY,
                "highest_official_warning_tier": "Emergency Warning",
                "highest_hazard_severity": "extreme",
                "bushfires": 2,
                "floods": 2,
                "storms": 2,
                "emergency_warnings": 3,
                "watch_and_acts": 2,
                "advices": 1,
                "last_successful_feed_check": None,
            }
            if mode != INSTANCE_TYPE_STATE:
                expected_values.update(
                    {"incidents_nearby": 6, "nearest_incident": 3.25, "warning_state": "inside"}
                )
            if mode != INSTANCE_TYPE_STATE:
                location_data = replace(data, nearest_distance_km=0.0)
                assert LOCATION_SENSOR_DESCRIPTIONS[1].value_fn(location_data) == 0.0
            for description in (*COMMON_SENSOR_DESCRIPTIONS, *LOCATION_SENSOR_DESCRIPTIONS):
                if description.location_only and mode == INSTANCE_TYPE_STATE:
                    continue
                assert description.value_fn(data) == expected_values[description.key], (
                    mode,
                    description.key,
                )
                if description.attr_fn is not None and description.key != "nearest_incident":
                    assert description.attr_fn(data) == goldens[description.key], (
                        mode,
                        description.key,
                    )
            assert LOCATION_SENSOR_DESCRIPTIONS[1].attr_fn(data) == {
                "headline": "Bushfire at Test Location",
                "alert_level": AlertLevel.EMERGENCY,
                "official_warning_tier": "Emergency Warning",
                "hazard_severity": "extreme",
                "warning_freshness": incidents[0].warning_freshness,
                "warning_age_seconds": incidents[0].warning_age_seconds,
                "event_type": "Bushfire",
                "direction": incidents[0].direction,
                "contains_point": True,
                "has_polygon": incidents[0].has_polygon,
                "notification_incident": None,
            }

    def test_two_entry_snapshots_keep_independent_projection_caches(
        self, mock_incident_bushfire: EmergencyIncident
    ) -> None:
        """Snapshots belonging to separate entries never share serialized records."""
        from dataclasses import replace

        first = CoordinatorData(incidents=[mock_incident_bushfire])
        second_incident = replace(
            mock_incident_bushfire, headline="Second entry", source="Agency B"
        )
        second = CoordinatorData(incidents=[second_incident])
        assert (
            _get_incidents_list_attrs(first)["incidents"][0]["headline"]
            == "Bushfire at Test Location"
        )
        assert _get_incidents_list_attrs(second)["incidents"][0]["headline"] == "Second entry"
        assert first._sensor_projection is not second._sensor_projection

    def test_alert_level_values_use_projection_without_rescanning(
        self, mock_coordinator_data: CoordinatorData
    ) -> None:
        """Alert counters share the projection cache across repeated reads."""
        from unittest.mock import patch

        from custom_components.abcemergency.sensor import COMMON_SENSOR_DESCRIPTIONS

        class CountedIncidents(list[EmergencyIncident]):
            iterations = 0

            def __iter__(self):
                self.iterations += 1
                return super().__iter__()

        counted = CountedIncidents(mock_coordinator_data.incidents)
        data = CoordinatorData(incidents=counted)
        descriptions = {
            description.key: description
            for description in COMMON_SENSOR_DESCRIPTIONS
            if description.key in {"emergency_warnings", "watch_and_acts", "advices"}
        }

        with patch(
            "custom_components.abcemergency.sensor._incident_to_dict",
            wraps=_incident_to_dict,
        ) as convert:
            for _ in range(4):
                for description in descriptions.values():
                    description.value_fn(data)
            assert convert.call_count == len(counted)
        assert len(counted) == len(mock_coordinator_data.incidents)
        assert counted.iterations == 2

    def test_replacement_snapshot_recomputes_warning_age_and_metadata(
        self, mock_incident_bushfire: EmergencyIncident
    ) -> None:
        """A new snapshot serializes updated warning age and authority metadata."""
        from dataclasses import replace

        old = replace(
            mock_incident_bushfire,
            warning_age_seconds=60,
            warning_freshness="current",
            source="Old agency",
        )
        data = CoordinatorData(incidents=[old])
        assert _get_incidents_list_attrs(data)["incidents"][0]["warning_age_seconds"] == 60
        new = replace(old, headline="New", warning_age_seconds=3600, source="New agency")
        updated = replace(data, incidents=[new])
        entry = _get_incidents_list_attrs(updated)["incidents"][0]
        assert entry["headline"] == "New"
        assert entry["warning_age_seconds"] == 3600
        assert entry["source"] == "New agency"

    def test_same_snapshot_mutation_does_not_change_group_output(
        self, mock_coordinator_data: CoordinatorData
    ) -> None:
        """Returned attributes remain isolated from the cached dictionaries."""
        original = _get_incidents_list_attrs(mock_coordinator_data)["incidents"]
        original[0]["headline"] = "external mutation"
        grouped = _get_incidents_list_by_type_attrs(mock_coordinator_data, "Bushfire")["incidents"]
        assert grouped[0]["headline"] != "external mutation"
        grouped[0]["headline"] = "group mutation"
        again = _get_incidents_list_attrs(mock_coordinator_data)["incidents"]
        assert again[0]["headline"] != "group mutation"


class TestSensorValueFunctions:
    """Test sensor value functions in descriptions."""

    def test_incidents_total_value(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test incidents_total returns correct value."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "incidents_total")
        assert desc.value_fn(mock_coordinator_data) == 3

    def test_incidents_nearby_value(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test incidents_nearby returns correct value."""
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "incidents_nearby")
        assert desc.value_fn(mock_coordinator_data) == 3

    def test_nearest_incident_value(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test nearest_incident returns distance."""
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "nearest_incident")
        assert desc.value_fn(mock_coordinator_data) == 10.5

    def test_nearest_incident_value_retains_full_precision(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Issue #153: a 1.234 km distance keeps its full native precision.

        The native value must not be rounded to one decimal before Home
        Assistant sees it; display rounding belongs to
        suggested_display_precision instead.
        """
        data = dataclasses.replace(mock_coordinator_data, nearest_distance_km=1.234)
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "nearest_incident")
        assert desc.value_fn(data) == 1.234

    def test_nearest_incident_value_does_not_round_away_40_metres(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Issue #153: 40 metres (0.04 km) must not collapse to 0.0.

        Rounding the native value to one decimal turns a real 40 metre
        distance into 0.0 km, losing the information before unit
        conversion or a numeric automation threshold below 0.1 km.
        """
        data = dataclasses.replace(mock_coordinator_data, nearest_distance_km=0.04)
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "nearest_incident")
        assert desc.value_fn(data) == 0.04

    def test_nearest_incident_value_none(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test nearest_incident returns None when no incidents."""
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "nearest_incident")
        assert desc.value_fn(mock_coordinator_data_empty) is None

    def test_highest_alert_level_value(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test highest_alert_level returns correct value."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "highest_alert_level")
        assert desc.value_fn(mock_coordinator_data) == AlertLevel.EMERGENCY

    def test_highest_official_warning_tier_value_uses_separate_aggregate(self) -> None:
        """The explicit AWS-tier sensor does not alias hazard severity."""
        desc = next(
            d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "highest_official_warning_tier"
        )
        data = CoordinatorData(highest_alert_level="extreme", highest_official_warning_tier="")
        assert desc.value_fn(data) == "unknown"
        data.highest_official_warning_tier = "Emergency Warning"
        assert desc.value_fn(data) == "Emergency Warning"

    def test_highest_alert_level_value_none(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test highest_alert_level returns 'none' when no alerts."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "highest_alert_level")
        assert desc.value_fn(mock_coordinator_data_empty) == "none"

    def test_bushfires_value(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test bushfires returns correct count."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "bushfires")
        assert desc.value_fn(mock_coordinator_data) == 1

    def test_bushfires_value_zero(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test bushfires returns 0 when no bushfires."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "bushfires")
        assert desc.value_fn(mock_coordinator_data_empty) == 0

    def test_floods_value(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test floods returns correct count."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "floods")
        assert desc.value_fn(mock_coordinator_data) == 1

    def test_storms_value(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test storms returns correct count."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "storms")
        assert desc.value_fn(mock_coordinator_data) == 1


class TestABCEmergencySensor:
    """Test ABCEmergencySensor entity."""

    def test_sensor_unique_id(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test sensor unique ID is correctly generated."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        desc = COMMON_SENSOR_DESCRIPTIONS[0]

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        assert sensor.unique_id == f"{entry.entry_id}_{desc.key}"

    def test_sensor_native_value(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test sensor returns correct native value."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "incidents_total")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        assert sensor.native_value == 3

    def test_sensor_extra_state_attributes_with_fn(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test sensor returns extra state attributes when fn is defined."""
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
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "nearest_incident")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert attrs["headline"] == "Bushfire at Test Location"

    def test_sensor_extra_state_attributes_without_fn(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test sensor returns None for attributes when fn is not defined."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
                CONF_STATE: "nsw",
            },
            unique_id="abc_emergency_state_nsw",
        )
        # highest_alert_level is the only sensor without an attr_fn now
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "highest_alert_level")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        assert sensor.extra_state_attributes is None

    def test_sensor_extra_state_attributes_incidents_total(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test incidents_total sensor returns incidents list attribute."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "incidents_total")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "incidents" in attrs
        assert len(attrs["incidents"]) == 3

    def test_sensor_extra_state_attributes_bushfires(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test bushfires sensor returns only bushfire incidents in attributes."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "bushfires")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "incidents" in attrs
        assert len(attrs["incidents"]) == 1
        assert attrs["incidents"][0]["event_type"] == "Bushfire"

    def test_sensor_extra_state_attributes_floods(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test floods sensor returns only flood incidents in attributes."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "floods")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "incidents" in attrs
        assert len(attrs["incidents"]) == 1
        assert attrs["incidents"][0]["event_type"] == "Flood"

    def test_sensor_extra_state_attributes_storms(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test storms sensor returns only storm incidents in attributes."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "storms")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "incidents" in attrs
        assert len(attrs["incidents"]) == 1
        assert attrs["incidents"][0]["event_type"] == "Storm"


class TestAsyncSetupEntry:
    """Test async_setup_entry for sensor platform."""

    async def test_setup_creates_sensors_for_state_instance(
        self,
        hass: HomeAssistant,
        mock_coordinator_state: MagicMock,
    ) -> None:
        """Test that setup creates common sensors for state instance."""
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
        hass.data[DOMAIN][entry.entry_id] = mock_coordinator_state

        entities_added: list = []

        def mock_add_entities(entities: list) -> None:
            entities_added.extend(entities)

        await async_setup_entry(hass, entry, mock_add_entities)

        # State instances get the legacy sensor set plus separated tier/severity.
        assert len(entities_added) == 11
        assert all(isinstance(e, ABCEmergencySensor) for e in entities_added)

    async def test_setup_creates_all_sensors_for_zone_instance(
        self,
        hass: HomeAssistant,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test that setup creates all sensors for zone instance."""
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

        hass.data.setdefault(DOMAIN, {})
        hass.data[DOMAIN][entry.entry_id] = mock_coordinator

        entities_added: list = []

        def mock_add_entities(entities: list) -> None:
            entities_added.extend(entities)

        await async_setup_entry(hass, entry, mock_add_entities)

        # Zone instances get common (11) + location (3, including warning_state) = 14 sensors.
        assert len(entities_added) == 14
        assert all(isinstance(e, ABCEmergencySensor) for e in entities_added)


class TestContainmentAttributes:
    """Test containment attributes in sensor entities."""

    def test_incident_to_dict_includes_contains_point(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test incident dict includes contains_point field."""
        result = _get_incidents_list_attrs(mock_coordinator_data_with_containment)
        assert "incidents" in result
        for incident in result["incidents"]:
            assert "contains_point" in incident

    def test_incident_to_dict_includes_has_polygon(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test incident dict includes has_polygon field."""
        result = _get_incidents_list_attrs(mock_coordinator_data_with_containment)
        assert "incidents" in result
        for incident in result["incidents"]:
            assert "has_polygon" in incident

    def test_contains_point_true_for_containing_incident(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test contains_point is True for incidents containing the point."""
        result = _get_incidents_list_attrs(mock_coordinator_data_with_containment)
        containing_incident = next(i for i in result["incidents"] if i["id"] == "AUREMER-CONTAIN-1")
        assert containing_incident["contains_point"] is True

    def test_contains_point_false_for_non_containing_incident(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test contains_point is False for incidents not containing the point."""
        result = _get_incidents_list_attrs(mock_coordinator_data_with_containment)
        nearby_incident = next(i for i in result["incidents"] if i["id"] == "AUREMER-NEARBY-1")
        assert nearby_incident["contains_point"] is False

    def test_has_polygon_true_for_polygon_incidents(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test has_polygon is True for incidents with polygon data."""
        result = _get_incidents_list_attrs(mock_coordinator_data_with_containment)
        polygon_incident = next(i for i in result["incidents"] if i["id"] == "AUREMER-CONTAIN-1")
        assert polygon_incident["has_polygon"] is True

    def test_has_polygon_false_for_point_only_incidents(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test has_polygon is False for point-only incidents."""
        result = _get_incidents_list_attrs(mock_coordinator_data_with_containment)
        point_incident = next(i for i in result["incidents"] if i["id"] == "AUREMER-POINT-1")
        assert point_incident["has_polygon"] is False

    def test_incidents_list_has_containing_count(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test incidents list has containing_count attribute."""
        result = _get_incidents_list_attrs(mock_coordinator_data_with_containment)
        assert "containing_count" in result
        assert result["containing_count"] == 1

    def test_incidents_list_has_inside_polygon(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test incidents list has inside_polygon attribute."""
        result = _get_incidents_list_attrs(mock_coordinator_data_with_containment)
        assert "inside_polygon" in result
        assert result["inside_polygon"] is True

    def test_incidents_list_has_highest_containing_level(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test incidents list has highest_containing_level attribute."""
        result = _get_incidents_list_attrs(mock_coordinator_data_with_containment)
        assert "highest_containing_level" in result
        assert result["highest_containing_level"] == AlertLevel.EMERGENCY

    def test_state_mode_containment_attributes_null(
        self,
        mock_coordinator_data_state: CoordinatorData,
    ) -> None:
        """Test state mode has null containment summary attributes."""
        result = _get_incidents_list_attrs(mock_coordinator_data_state)
        # State mode should have None for containment summaries
        assert result.get("containing_count") is None
        assert result.get("inside_polygon") is None
        assert result.get("highest_containing_level") is None
        assert result.get("highest_containing_official_warning_tier") is None
        assert result.get("highest_hazard_severity") is None

    def test_nearest_incident_includes_contains_point(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test nearest incident attributes includes contains_point."""
        result = _get_nearest_incident_attrs(mock_coordinator_data_with_containment)
        assert "contains_point" in result

    def test_nearest_incident_includes_has_polygon(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test nearest incident attributes includes has_polygon."""
        result = _get_nearest_incident_attrs(mock_coordinator_data_with_containment)
        assert "has_polygon" in result

    def test_type_filter_includes_containment_info(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test type-filtered incidents list includes containment info."""
        result = _get_incidents_list_by_type_attrs(
            mock_coordinator_data_with_containment, "Bushfire"
        )
        assert len(result["incidents"]) == 1
        bushfire = result["incidents"][0]
        assert "contains_point" in bushfire
        assert "has_polygon" in bushfire
        assert bushfire["contains_point"] is True
        assert bushfire["has_polygon"] is True

    def test_type_filter_includes_containing_count(
        self,
        mock_coordinator_data_with_containment: CoordinatorData,
    ) -> None:
        """Test type-filtered incidents list includes containing_count."""
        result = _get_incidents_list_by_type_attrs(
            mock_coordinator_data_with_containment, "Bushfire"
        )
        assert "containing_count" in result
        assert result["containing_count"] == 1  # One containing bushfire


class TestEntityIdsAttribute:
    """Test entity_ids attribute for map card integration (Issue #101)."""

    def test_incidents_total_has_entity_ids_attribute(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test incidents_total sensor includes entity_ids in attributes."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "incidents_total")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "entity_ids" in attrs
        assert isinstance(attrs["entity_ids"], list)
        assert len(attrs["entity_ids"]) == 3  # 3 incidents in mock data

    def test_entity_ids_format_uses_slugify(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test entity_ids are correctly formatted using slugify."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "incidents_total")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        entity_ids = attrs["entity_ids"]

        # Entity IDs should be slugified: geo_location.abc_emergency_home_auremer_12345
        # Instance source "ABC Emergency (Home)" + incident ID "AUREMER-12345"
        # Slugified: abc_emergency_home_auremer_12345
        assert "geo_location.abc_emergency_home_auremer_12345" in entity_ids

    def test_entity_ids_match_incident_count(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test entity_ids count matches incidents count."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "incidents_total")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert len(attrs["entity_ids"]) == len(attrs["incidents"])

    def test_bushfires_sensor_has_entity_ids(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test bushfires sensor includes entity_ids for matching incidents."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "bushfires")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "entity_ids" in attrs
        assert len(attrs["entity_ids"]) == 1  # Only 1 bushfire in mock data
        assert "geo_location.abc_emergency_home_auremer_12345" in attrs["entity_ids"]

    def test_floods_sensor_has_entity_ids(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test floods sensor includes entity_ids for matching incidents."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "floods")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "entity_ids" in attrs
        assert len(attrs["entity_ids"]) == 1  # Only 1 flood in mock data
        assert "geo_location.abc_emergency_home_auremer_12346" in attrs["entity_ids"]

    def test_storms_sensor_has_entity_ids(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test storms sensor includes entity_ids for matching incidents."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "storms")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "entity_ids" in attrs
        assert len(attrs["entity_ids"]) == 1  # Only 1 storm in mock data
        assert "geo_location.abc_emergency_home_auremer_12347" in attrs["entity_ids"]

    def test_incidents_nearby_has_entity_ids(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test incidents_nearby sensor includes entity_ids."""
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
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "incidents_nearby")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "entity_ids" in attrs
        assert len(attrs["entity_ids"]) == 3  # All incidents are nearby in mock data

    def test_entity_ids_empty_when_no_incidents(
        self,
        mock_coordinator_empty: MagicMock,
    ) -> None:
        """Test entity_ids is empty list when no incidents."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "incidents_total")

        sensor = ABCEmergencySensor(mock_coordinator_empty, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "entity_ids" in attrs
        assert attrs["entity_ids"] == []

    def test_entity_ids_uses_default_source_when_no_title(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test entity_ids uses 'ABC Emergency' when entry has no title."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
                CONF_ZONE_NAME: "Home",
                CONF_LATITUDE: -33.8688,
                CONF_LONGITUDE: 151.2093,
            },
            unique_id="abc_emergency_zone_home",
            title="",  # Empty title
        )
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "bushfires")
        set_live_markers(mock_coordinator, "ABC Emergency")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "entity_ids" in attrs
        # With empty title, uses "ABC Emergency" as source
        assert "geo_location.abc_emergency_auremer_12345" in attrs["entity_ids"]

    def test_sensor_stores_instance_source(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test sensor stores _instance_source from config entry title."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "incidents_total")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        assert hasattr(sensor, "_instance_source")
        assert sensor._instance_source == "ABC Emergency (Home)"


class TestAlertLevelSensors:
    """Test new alert-level sensors for map card integration (Issue #101)."""

    def test_emergency_warnings_sensor_exists(self) -> None:
        """Test emergency_warnings sensor description exists."""
        desc = next(
            (d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "emergency_warnings"),
            None,
        )
        assert desc is not None
        assert desc.translation_key == "emergency_warnings"

    def test_watch_and_acts_sensor_exists(self) -> None:
        """Test watch_and_acts sensor description exists."""
        desc = next(
            (d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "watch_and_acts"),
            None,
        )
        assert desc is not None
        assert desc.translation_key == "watch_and_acts"

    def test_advices_sensor_exists(self) -> None:
        """Test advices sensor description exists."""
        desc = next(
            (d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "advices"),
            None,
        )
        assert desc is not None
        assert desc.translation_key == "advices"

    def test_emergency_warnings_counts_extreme_level(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test emergency_warnings counts only extreme (emergency) level incidents."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "emergency_warnings")
        # Mock data has 1 bushfire with extreme alert level
        assert desc.value_fn(mock_coordinator_data) == 1

    def test_watch_and_acts_counts_severe_level(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test watch_and_acts counts only severe (watch and act) level incidents."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "watch_and_acts")
        # Mock data has 1 flood with severe alert level
        assert desc.value_fn(mock_coordinator_data) == 1

    def test_advices_counts_moderate_level(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """Test advices counts only moderate (advice) level incidents."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "advices")
        # Mock data has 1 storm with moderate alert level
        assert desc.value_fn(mock_coordinator_data) == 1

    def test_emergency_warnings_zero_when_no_extreme(
        self,
        mock_coordinator_data_empty: CoordinatorData,
    ) -> None:
        """Test emergency_warnings returns 0 when no extreme alerts."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "emergency_warnings")
        assert desc.value_fn(mock_coordinator_data_empty) == 0

    def test_emergency_warnings_has_entity_ids(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test emergency_warnings sensor includes entity_ids."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "emergency_warnings")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "entity_ids" in attrs
        assert len(attrs["entity_ids"]) == 1  # Only bushfire is extreme
        assert "geo_location.abc_emergency_home_auremer_12345" in attrs["entity_ids"]

    def test_watch_and_acts_has_entity_ids(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test watch_and_acts sensor includes entity_ids."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "watch_and_acts")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "entity_ids" in attrs
        assert len(attrs["entity_ids"]) == 1  # Only flood is severe
        assert "geo_location.abc_emergency_home_auremer_12346" in attrs["entity_ids"]

    def test_advices_has_entity_ids(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test advices sensor includes entity_ids."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "advices")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "entity_ids" in attrs
        assert len(attrs["entity_ids"]) == 1  # Only storm is moderate
        assert "geo_location.abc_emergency_home_auremer_12347" in attrs["entity_ids"]

    def test_alert_level_sensors_have_incidents_list(
        self,
        mock_coordinator: MagicMock,
    ) -> None:
        """Test alert-level sensors include incidents list in attributes."""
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
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "emergency_warnings")

        sensor = ABCEmergencySensor(mock_coordinator, entry, desc)

        attrs = sensor.extra_state_attributes
        assert attrs is not None
        assert "incidents" in attrs
        assert len(attrs["incidents"]) == 1
        assert attrs["incidents"][0]["alert_level"] == AlertLevel.EMERGENCY


def test_incident_dict_exposes_authority_age_and_status_for_cards() -> None:
    """Cards need issuing authority, readable source age, and last-known status."""
    from datetime import UTC, datetime

    from custom_components.abcemergency.models import Coordinate, EmergencyIncident

    incident = EmergencyIncident(
        id="AUREMER-card",
        headline="Koolewong",
        alert_level="severe",
        alert_text="Watch and Act",
        event_type="Bushfire",
        event_icon="fire",
        status="Going",
        size=None,
        source="NSW RFS",
        location=Coordinate(latitude=-33.5, longitude=151.3),
        updated=datetime(2026, 12, 4, tzinfo=UTC),
        official_warning_tier="Watch and Act",
        warning_freshness="stale",
        warning_age_seconds=7200,
        warning_url="https://www.abc.net.au/emergency/warning/AUREMER-card",
    )
    result = _incident_to_dict(incident)

    assert result["source"] == "NSW RFS"
    assert result["warning_url"] == "https://www.abc.net.au/emergency/warning/AUREMER-card"
    assert result["warning_age_text"] == "2 hours ago"
    assert result["warning_status"] == "last known; current validity unknown"


def test_incident_dict_exposes_abc_radio_station_and_url() -> None:
    """Each incidents-list entry carries the affected ABC local radio station and link (#147)."""
    from datetime import UTC, datetime

    from custom_components.abcemergency.models import Coordinate, EmergencyIncident

    incident = EmergencyIncident(
        id="AUREMER-radio-card",
        headline="Koolewong",
        alert_level="severe",
        alert_text="Watch and Act",
        event_type="Bushfire",
        event_icon="fire",
        status="Going",
        size=None,
        source="NSW RFS",
        location=Coordinate(latitude=-33.5, longitude=151.3),
        updated=datetime(2026, 12, 4, tzinfo=UTC),
        abc_radio_station="ABC Radio Sydney",
        abc_radio_url="https://www.abc.net.au/sydney/live",
    )
    result = _incident_to_dict(incident)

    assert result["abc_radio_station"] == "ABC Radio Sydney"
    assert result["abc_radio_url"] == "https://www.abc.net.au/sydney/live"


def test_incident_dict_omits_abc_radio_fields_when_absent() -> None:
    """No affected region means no station/url keys, not blank placeholders (#147)."""
    from datetime import UTC, datetime

    from custom_components.abcemergency.models import Coordinate, EmergencyIncident

    incident = EmergencyIncident(
        id="AUREMER-no-radio",
        headline="Koolewong",
        alert_level="severe",
        alert_text="Watch and Act",
        event_type="Bushfire",
        event_icon="fire",
        status="Going",
        size=None,
        source="NSW RFS",
        location=Coordinate(latitude=-33.5, longitude=151.3),
        updated=datetime(2026, 12, 4, tzinfo=UTC),
    )
    result = _incident_to_dict(incident)

    assert "abc_radio_station" not in result
    assert "abc_radio_url" not in result


class TestZeroKilometreNearestIncident:
    """Regression tests for issue #137: a 0 km nearest incident reports 0.0."""

    def test_nearest_incident_zero_km_state_is_zero(
        self,
        mock_coordinator_data: CoordinatorData,
    ) -> None:
        """A nearest incident at 0 km yields a numeric 0.0 sensor value."""
        data = dataclasses.replace(mock_coordinator_data, nearest_distance_km=0.0)
        desc = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "nearest_incident")
        assert desc.value_fn(data) == 0.0


class TestLastSuccessfulFeedCheckSensor:
    """Issue #144: sensor exposing the last successful ABC feed check."""

    def _entry(self) -> MockConfigEntry:
        return MockConfigEntry(
            domain=DOMAIN,
            data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
            unique_id="abc_emergency_state_nsw",
        )

    def test_description_is_timestamp_diagnostic_style_sensor(self) -> None:
        """The feed check is a timestamp sensor for every instance type."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "last_successful_feed_check")

        assert desc.device_class == SensorDeviceClass.TIMESTAMP
        assert desc.state_class is None

    def test_native_value_returns_coordinator_timestamp(self) -> None:
        """Value is the stored UTC check time, not an incident update time."""
        checked = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
        data = CoordinatorData(last_successful_feed_check=checked)
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "last_successful_feed_check")

        assert desc.value_fn(data) == checked

    def test_native_value_unknown_before_first_success(self) -> None:
        """Truthful initial state: no successful check yet means unknown (None)."""
        desc = next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "last_successful_feed_check")

        assert desc.value_fn(CoordinatorData()) is None

    def test_feed_check_sensor_is_in_common_descriptions(self) -> None:
        """The feed check sensor is part of the common set for every instance type."""
        keys = [d.key for d in COMMON_SENSOR_DESCRIPTIONS]

        assert "last_successful_feed_check" in keys


@pytest.mark.parametrize(
    ("key", "data", "available"),
    [
        ("nearest_incident", {"nearest_distance_km": 0.0}, True),
        ("incidents_total", {"total_count": 0}, False),
        ("incidents_total", {"total_count": 2}, True),
        ("last_successful_feed_check", {"last_successful_feed_check": datetime.now(UTC)}, False),
    ],
)
def test_an_interrupted_setup_shows_only_incident_values(
    key: str, data: dict[str, object], available: bool
) -> None:
    """A feed time would look healthy; an incident at zero distance is real (#272)."""
    coordinator = MagicMock()
    coordinator.data = CoordinatorData(instance_type="zone", **data)
    coordinator.last_update_success = True
    coordinator.setup_interrupted = True
    entry = MockConfigEntry(domain=DOMAIN, title="ABC Emergency (Home)", data={})
    description = next(
        d for d in (*COMMON_SENSOR_DESCRIPTIONS, *LOCATION_SENSOR_DESCRIPTIONS) if d.key == key
    )

    assert ABCEmergencySensor(coordinator, entry, description).available is available
