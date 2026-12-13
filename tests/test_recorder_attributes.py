"""Recorder serialization tests for live ABC Emergency attributes (#251)."""

from __future__ import annotations

import json

from homeassistant.components.recorder.db_schema import StateAttributes
from homeassistant.core import Event, State

from custom_components.abcemergency.geo_location import ABCEmergencyGeolocationEvent
from custom_components.abcemergency.sensor import ABCEmergencySensor


def _stored_attributes(state: State) -> dict[str, object]:
    """Serialize state attributes through the actual HA Recorder serializer."""
    event = Event(
        "state_changed",
        {
            "entity_id": state.entity_id,
            "old_state": None,
            "new_state": state,
        },
    )
    encoded = StateAttributes.shared_attrs_bytes_from_event(event, None)
    return json.loads(encoded)


def test_recorder_serialization_keeps_live_attributes_and_drops_bulky_ones() -> None:
    """HA Recorder stores only the selected fields, without changing live state."""
    polygon = {
        "type": "MultiPolygon",
        "coordinates": [
            [[[-33.0 + index / 10000, 151.0] for index in range(180)]] for _ in range(2)
        ],
    }
    geo_attributes: dict[str, object] = {
        "geojson": polygon,
        "warning_age_seconds": 300,
        "warning_age_text": "5 minutes",
        "alert_level": "extreme",
        "has_polygon": True,
        "geometry_type": "MultiPolygon",
        "status": "Active",
    }
    sensor_attributes: dict[str, object] = {
        "incidents": [
            {"id": f"SYNTHETIC-{index}", "summary": "synthetic " + "x" * 200}
            for index in range(120)
        ],
        "notification_incident": {"id": "SYNTHETIC-0", "summary": "synthetic"},
        "warning_age_seconds": 300,
        "warning_age_text": "5 minutes",
        "alert_level": "extreme",
        "entity_ids": [f"geo_location.synthetic_{index}" for index in range(120)],
    }
    geo = State("geo_location.synthetic", "Fire", geo_attributes)
    sensor = State("sensor.synthetic", "1", sensor_attributes)
    geo.state_info = {"unrecorded_attributes": ABCEmergencyGeolocationEvent._unrecorded_attributes}
    sensor.state_info = {"unrecorded_attributes": ABCEmergencySensor._unrecorded_attributes}

    stored_geo = _stored_attributes(geo)
    stored_sensor = _stored_attributes(sensor)

    assert 5_000 < len(json.dumps(geo_attributes).encode()) < 16_384
    assert len(json.dumps(sensor_attributes).encode()) > 20_000
    old_geo = State("geo_location.synthetic", "Fire", geo_attributes)
    old_geo.state_info = {"unrecorded_attributes": frozenset()}
    old_stored_geo = _stored_attributes(old_geo)
    old_geo_bytes = len(json.dumps(old_stored_geo).encode())
    print(
        "Recorder synthetic repeated incident list measurement: "
        f"before={len(json.dumps(sensor_attributes).encode())} bytes/1 row; "
        f"after={len(json.dumps(stored_sensor).encode())} bytes/1 row"
    )
    assert "geojson" not in stored_geo
    assert "warning_age_seconds" not in stored_geo
    assert "warning_age_text" not in stored_geo
    assert stored_geo["alert_level"] == "extreme"
    assert stored_geo["has_polygon"] is True
    assert stored_geo["geometry_type"] == "MultiPolygon"
    assert "incidents" not in stored_sensor
    assert "notification_incident" not in stored_sensor
    assert "warning_age_seconds" not in stored_sensor
    assert "warning_age_text" not in stored_sensor
    assert stored_sensor["alert_level"] == "extreme"
    assert stored_sensor["entity_ids"] == sensor_attributes["entity_ids"]
    assert stored_sensor["entity_ids"]
    assert len(json.dumps(stored_geo).encode()) < 1000
    new_geo_bytes = len(json.dumps(stored_geo).encode())
    new_geo_rows = 1
    print(
        "Recorder synthetic geometry measurement: "
        f"before={old_geo_bytes} bytes/1 row; "
        f"after={new_geo_bytes} bytes/{new_geo_rows} row"
    )
    assert len(json.dumps(stored_sensor).encode()) < 10_000

    # The state objects remain untouched for map and automation consumers.
    assert geo.attributes["geojson"] == geo_attributes["geojson"]
    assert sensor.attributes["incidents"] == sensor_attributes["incidents"]
    assert sensor.attributes["notification_incident"] == sensor_attributes["notification_incident"]
