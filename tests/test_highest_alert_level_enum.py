"""Tests for the highest alert level enum sensor contract (issue #149)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
    AlertLevel,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError
from custom_components.abcemergency.models import CoordinatorData
from custom_components.abcemergency.sensor import (
    COMMON_SENSOR_DESCRIPTIONS,
    ABCEmergencySensor,
    ABCEmergencySensorEntityDescription,
)

COMPONENT_DIR = Path(__file__).parents[1] / "custom_components" / "abcemergency"


@pytest.fixture
def mock_client() -> MagicMock:
    """Create a mock API client."""
    return MagicMock()


@pytest.fixture
def mock_config_entry_state() -> MockConfigEntry:
    """Create a mock config entry for state mode."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
    )


# Machine states stay unchanged so existing templates and automations keep working.
EXPECTED_OPTIONS: list[str] = [
    "none",
    AlertLevel.INFORMATION,
    AlertLevel.ADVICE,
    AlertLevel.WATCH_AND_ACT,
    AlertLevel.EMERGENCY,
    "unknown",
]

EXPECTED_LABELS: dict[str, str] = {
    "none": "No alert",
    AlertLevel.INFORMATION: "Information",
    AlertLevel.ADVICE: "Advice",
    AlertLevel.WATCH_AND_ACT: "Watch and Act",
    AlertLevel.EMERGENCY: "Emergency Warning",
    "unknown": "Unknown",
}


def _description() -> ABCEmergencySensorEntityDescription:
    """Return the highest alert level sensor description."""
    return next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "highest_alert_level")


def test_highest_alert_level_is_enum_sensor() -> None:
    """The sensor declares the finite set of states as an ENUM."""
    desc = _description()
    assert desc.device_class is SensorDeviceClass.ENUM
    assert desc.options == EXPECTED_OPTIONS


def test_every_supported_value_is_a_declared_option() -> None:
    """Every recognised level maps to its exact machine state."""
    desc = _description()
    expected = {
        AlertLevel.EMERGENCY: "extreme",
        AlertLevel.WATCH_AND_ACT: "severe",
        AlertLevel.ADVICE: "moderate",
        AlertLevel.INFORMATION: "minor",
    }
    for level, state in expected.items():
        assert desc.value_fn(CoordinatorData(highest_alert_level=level)) == state
        assert state in EXPECTED_OPTIONS
    assert desc.value_fn(CoordinatorData(highest_alert_level="")) == "none"


def test_flagged_unclassified_or_incomplete_data_reports_unknown() -> None:
    """The flags turn unclassified incidents or an incomplete feed into unknown."""
    desc = _description()
    assert desc.value_fn(CoordinatorData(alert_unclassified=True)) == "unknown"
    assert desc.value_fn(CoordinatorData(feed_incomplete=True)) == "unknown"
    # Known severe tiers remain visible, while advice plus incomplete data is unsafe.
    known = CoordinatorData(highest_alert_level=AlertLevel.ADVICE, feed_incomplete=True)
    assert desc.value_fn(known) == "unknown"
    severe = CoordinatorData(highest_alert_level=AlertLevel.WATCH_AND_ACT, feed_incomplete=True)
    assert desc.value_fn(severe) == "severe"
    assert (
        desc.value_fn(CoordinatorData(highest_alert_level=AlertLevel.ADVICE, feed_incomplete=True))
        == "unknown"
    )
    known_with_unclassified = CoordinatorData(
        highest_alert_level=AlertLevel.EMERGENCY, alert_unclassified=True
    )
    assert desc.value_fn(known_with_unclassified) == "extreme"
    assert (
        desc.value_fn(
            CoordinatorData(highest_alert_level=AlertLevel.ADVICE, alert_unclassified=True)
        )
        == "unknown"
    )
    assert (
        desc.value_fn(
            CoordinatorData(highest_alert_level=AlertLevel.INFORMATION, alert_unclassified=True)
        )
        == "unknown"
    )


def test_highest_alert_level_uses_maximum_nearby_or_containing_known_level() -> None:
    """Containing alerts can outrank nearby alerts and vice versa."""
    desc = _description()
    data = CoordinatorData(
        highest_alert_level=AlertLevel.ADVICE,
        highest_containing_alert_level=AlertLevel.EMERGENCY,
        inside_polygon=True,
        nearby_count=0,
        alert_unclassified=True,
    )
    assert desc.value_fn(data) == "extreme"


def test_unclassified_containing_incident_prevents_none_state() -> None:
    """Containment of an unclassified incident remains uncertain."""
    desc = _description()
    data = CoordinatorData(inside_polygon=True, alert_unclassified=True)
    assert desc.value_fn(data) == "unknown"


def test_unknown_upstream_level_is_not_reported_as_no_alert() -> None:
    """A non-empty unrecognised level reads as unknown, never as No alert."""
    desc = _description()
    assert desc.value_fn(CoordinatorData(highest_alert_level="catastrophic")) == "unknown"


def test_bushfire_risk_template_withdrawn() -> None:
    """A covering bushfire can have a distant centre and a zero nearby count (#278)."""
    root = Path(__file__).parents[1]
    guide = (root / "docs/advanced.md").read_text(encoding="utf-8")
    section = guide.split("### Bushfire Risk Level Sensor", 1)[1].split("\n##", 1)[0]
    assert "```" not in section and "unique_id: bushfire_risk_level" not in guide
    assert "Do not use" in section and "official warnings" in section
    assert "Low" in section and "Emergency Warning" in section
    advisory = (
        (root / "CHANGELOG.md").read_text(encoding="utf-8").split("### Safety advisory", 1)[1]
    )
    assert "Bushfire Risk Level" in advisory.split("\n##", 1)[0]


def test_documented_machine_values_match_enum_options() -> None:
    """User examples compare machine states, not translated display labels."""
    docs = Path(__file__).parents[1] / "docs"
    entities = (docs / "entities.md").read_text(encoding="utf-8")
    automations = (docs / "automations.md").read_text(encoding="utf-8")
    # Keep checking the exact historical enum and unknown-icon comparisons.
    advanced = (Path(__file__).parent / "fixtures/withdrawn_bushfire_risk.txt").read_text(
        encoding="utf-8"
    )
    assert "| `extreme` | Emergency Warning |" in entities
    assert "| `unknown` | Unknown |" in entities
    assert 'state: "extreme"' in automations
    assert 'state: "severe"' in automations
    assert 'state: "moderate"' in automations
    assert "level == 'extreme'" in advanced
    assert "level in ['extreme', 'severe']" in advanced
    assert "is_state('sensor.bushfire_risk_level', 'Unknown — check official warnings')" in advanced
    assert "mdi:help-circle-outline" in advanced
    assert "Gate 1" not in entities
    assert "Gate1" not in entities
    assert "trigger.event.data.alert_level == 'Emergency Warning'" not in automations
    assert "trigger.event.data.alert_level == 'Watch and Act'" not in automations
    assert (
        "trigger.event.data.alert_level in ['Emergency Warning', 'Watch and Act']"
        not in automations
    )
    blueprint = (
        Path(__file__).parents[1] / "blueprints/automation/abc_emergency_light_alert.yaml"
    ).read_text(encoding="utf-8")
    assert 'state: "extreme"' in blueprint
    assert 'state: "severe"' in blueprint
    assert 'state: "moderate"' in blueprint
    assert 'state: "none"' in blueprint
    assert "    default:\n      - service: light.turn_off" not in blueprint


def test_alert_level_docs_use_machine_values_not_display_text() -> None:
    """Documented alert_level fields show machine values, never display labels."""
    docs = Path(__file__).parents[1] / "docs"
    automations = (docs / "automations.md").read_text(encoding="utf-8")
    entities = (docs / "entities.md").read_text(encoding="utf-8")
    assert (
        '| `alert_level` | string | `"extreme"`, `"severe"`, `"moderate"`, or `"minor"` |'
        in automations
    )
    assert (
        "| `alert_level` | string | Warning level (`extreme`, `severe`, `moderate`, `minor`) |"
        in entities
    )
    assert 'alert_level: "Emergency"' not in entities
    assert 'alert_level: "extreme"' in entities


def test_english_translations_label_every_option() -> None:
    """strings.json and en.json give a human label for every enum state."""
    for name in ("strings.json", "translations/en.json"):
        payload = json.loads((COMPONENT_DIR / name).read_text(encoding="utf-8"))
        states = payload["entity"]["sensor"]["highest_alert_level"]["state"]
        assert states == EXPECTED_LABELS, name


_OFFICIAL_TEXT: dict[str, str] = {
    "moderate": "Advice",
    "severe": "Watch and Act",
    "extreme": "Emergency Warning",
}


def _state_response(level: str, emergency_id: str) -> dict[str, Any]:
    """Return one state API response with one incident at the given level."""
    return {
        "emergencies": [
            {
                "id": emergency_id,
                "headline": "Test incident",
                "to": f"/emergency/warning/{emergency_id}",
                "alertLevelInfoPrepared": {
                    "text": _OFFICIAL_TEXT.get(level, ""),
                    "level": level,
                    "style": level,
                },
                "emergencyTimestampPrepared": {
                    "date": "2025-12-06T05:34:00+00:00",
                    "formattedTime": "4:34:00 pm AEDT",
                    "prefix": "Effective from",
                    "updatedTime": "2025-12-06T05:53:02.97994+00:00",
                },
                "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
                "cardBody": {"type": "Bush Fire", "size": "1 ha", "status": "", "source": ""},
                "geometry": {
                    "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                    "type": "GeometryCollection",
                    "geometries": [{"type": "Point", "coordinates": [151.2, -33.87]}],
                },
            }
        ],
        "features": [
            {
                "type": "Feature",
                "id": emergency_id,
                "geometry": {"type": "Point", "coordinates": [151.2, -33.87]},
                "properties": {
                    "id": emergency_id,
                    "state": "nsw",
                    "headline": "Test",
                    "alertLevel": level,
                },
            }
        ],
        "mapBound": [],
        "stateName": "nsw",
        "incidentsNumber": 1,
        "stateCount": 1,
    }


async def _state_sensor_value(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
) -> str:
    """Run the real state-mode coordinator and return the sensor state value."""
    coordinator = ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )
    data = await coordinator._async_update_data()
    desc = _description()
    return desc.value_fn(data)


async def test_complete_empty_feed_reports_none(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """A successful, complete empty feed gives the machine value none."""
    empty = _state_response("minor", "AUREMER-empty")
    empty["emergencies"] = []
    empty["features"] = []
    empty.update(incidentsNumber=0, stateCount=0)
    mock_client.async_get_emergencies_by_state = AsyncMock(return_value=empty)
    assert await _state_sensor_value(hass, mock_client, mock_config_entry_state) == "none"


async def test_failed_feed_renders_unavailable_not_a_stale_no_alert(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """A failed refresh makes the real enum entity unavailable, not No alert."""
    from homeassistant.helpers.update_coordinator import UpdateFailed

    mock_client.async_get_emergencies_by_state = AsyncMock(
        # Clear both lists: map data without its card is an incomplete check (#476).
        return_value={
            **_state_response("minor", "AUREMER-empty"),
            "emergencies": [],
            "features": [],
            "incidentsNumber": 0,
            "stateCount": 0,
        }
    )
    coordinator = ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )
    coordinator.async_set_updated_data(await coordinator._async_update_data())
    sensor = ABCEmergencySensor(coordinator, mock_config_entry_state, _description())
    sensor.hass = hass
    assert sensor.available
    assert sensor.native_value == "none"
    coordinator.async_set_update_error(UpdateFailed("feed unavailable"))
    assert not sensor.available
    assert sensor.native_value == "none"  # HA hides stale native value as unavailable.


async def test_card_without_matching_feature_marks_feed_incomplete(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """A feature mapping that omits a card ID cannot establish completeness."""
    response = _state_response("extreme", "AUREMER-card")
    response["features"][0]["id"] = "AUREMER-other"
    response["features"][0]["properties"]["id"] = "AUREMER-other"
    mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)
    coordinator = ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )
    data = await coordinator._async_update_data()
    assert data.feed_incomplete
    assert _description().value_fn(data) == "extreme"


@pytest.mark.parametrize("missing_id", [False, True])
async def test_unmatched_or_unidentified_card_never_reports_none(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
    missing_id: bool,
) -> None:
    """An incomplete source card cannot be interpreted as no warning."""
    response = _state_response("extreme", "AUREMER-card")
    if missing_id:
        response["emergencies"][0].pop("id")
        response["features"] = []
    else:
        response["features"][0]["id"] = "AUREMER-other"
        response["features"][0]["properties"]["id"] = "AUREMER-other"
    mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)
    data = await ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )._async_update_data()
    assert data.feed_incomplete
    assert _description().value_fn(data) == ("unknown" if missing_id else "extreme")


async def test_unclassified_incident_reports_unknown_not_no_alert(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """An incident with an unrecognised level must never produce No alert."""
    mock_client.async_get_emergencies_by_state = AsyncMock(
        return_value=_state_response("catastrophic", "AUREMER-x1")
    )
    assert await _state_sensor_value(hass, mock_client, mock_config_entry_state) == "unknown"


@pytest.mark.parametrize("mode", [INSTANCE_TYPE_STATE, INSTANCE_TYPE_ZONE])
@pytest.mark.parametrize("invalid_card", ["missing_id", "unusable_geometry"])
async def test_dropped_card_never_reports_no_alert(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
    mode: str,
    invalid_card: str,
) -> None:
    """A discarded source warning cannot establish an empty monitored area."""
    response = _state_response("extreme", "AUREMER-dropped")
    card = response["emergencies"][0]
    if invalid_card == "missing_id":
        card.pop("id")
    else:
        card["geometry"] = {"type": "GeometryCollection", "geometries": []}
    mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)
    coordinator = ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry_state,
        instance_type=mode,
        state="nsw" if mode == INSTANCE_TYPE_STATE else None,
        latitude=-33.87 if mode == INSTANCE_TYPE_ZONE else None,
        longitude=151.2 if mode == INSTANCE_TYPE_ZONE else None,
    )
    if mode == INSTANCE_TYPE_ZONE:
        with patch(
            "custom_components.abcemergency.coordinator.get_states_for_radius",
            return_value=["nsw"],
        ):
            data = await coordinator._async_update_data()
    else:
        data = await coordinator._async_update_data()
    assert data.incidents == []
    assert _description().value_fn(data) == "unknown"


async def test_containing_warning_outside_centroid_radius_is_never_none(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """A contained warning remains visible even when its centroid is distant."""
    response = _state_response("extreme", "AUREMER-containing")
    response["emergencies"][0]["lat"] = -35.0
    response["emergencies"][0]["long"] = 151.0
    response["emergencies"][0]["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {
                "type": "Polygon",
                "coordinates": [[[150, -35], [152, -35], [152, -33], [150, -33], [150, -35]]],
            }
        ],
    }
    response["features"][0]["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[150, -35], [152, -35], [152, -33], [150, -33], [150, -35]]],
    }
    mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)
    coordinator = ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=-33.5,
        longitude=151.0,
    )
    with patch(
        "custom_components.abcemergency.coordinator.get_states_for_radius", return_value=["nsw"]
    ):
        data = await coordinator._async_update_data()
    assert data.inside_polygon
    assert data.nearby_count == 0
    assert not data.alert_unclassified
    assert _description().value_fn(data) == "extreme"


async def test_person_outside_supported_states_stays_unknown_after_unknown(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """A person moving out of coverage cannot turn unknown into No alert."""
    hass.states.async_set("person.test", "home", {"latitude": -33.87, "longitude": 151.2})
    response = _state_response("extreme", "AUREMER-dropped")
    response["emergencies"][0].pop("id")
    mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)
    coordinator = ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_PERSON,
        person_entity_id="person.test",
    )
    with patch(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        side_effect=[["nsw"], []],
    ):
        first = await coordinator._async_update_data()
        assert _description().value_fn(first) == "unknown"
        coordinator.async_set_updated_data(first)
        hass.states.async_set("person.test", "not_home", {"latitude": 0, "longitude": 0})
        second = await coordinator._async_update_data()
    assert _description().value_fn(second) == "unknown"
    assert second.feed_incomplete
    assert second.feed_complete is False


@pytest.mark.parametrize(
    "known_level",
    [AlertLevel.INFORMATION, AlertLevel.ADVICE, AlertLevel.WATCH_AND_ACT, AlertLevel.EMERGENCY],
)
async def test_person_losing_location_never_keeps_cached_known_tier(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
    known_level: str,
) -> None:
    """A person who loses GPS must not keep a cached tier as the live enum state.

    A real person refresh first reads a known tier. The next refresh has no
    location, so the cached tier is no longer a current lower bound and the
    enum must read unknown, never the stale tier.
    """
    hass.states.async_set("person.test", "home", {"latitude": -33.87, "longitude": 151.2})
    mock_client.async_get_emergencies_by_state = AsyncMock(
        return_value=_state_response(known_level, f"AUREMER-person-{known_level}")
    )
    coordinator = ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_PERSON,
        person_entity_id="person.test",
    )
    with patch(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        return_value=["nsw"],
    ):
        first = await coordinator._async_update_data()
        coordinator.async_set_updated_data(first)
        assert _description().value_fn(first) != "unknown"
        hass.states.async_set("person.test", "unknown", {})
        second = await coordinator._async_update_data()
    assert second.location_available is False
    assert _description().value_fn(second) == "unknown"


async def test_minor_and_unclassified_incidents_do_not_report_no_alert(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """Information and unclassified warnings never produce an empty snapshot."""
    response = _state_response("minor", "AUREMER-minor")
    response["emergencies"].append(
        _state_response("catastrophic", "AUREMER-other")["emergencies"][0]
    )
    response["features"] = []
    mock_client.async_get_emergencies_by_state = AsyncMock(return_value=response)
    coordinator = ABCEmergencyCoordinator(
        hass, mock_client, mock_config_entry_state, instance_type=INSTANCE_TYPE_STATE, state="nsw"
    )
    data = await coordinator._async_update_data()
    assert len(data.incidents) == 2
    assert _description().value_fn(data) == "unknown"
    # The enum preserves uncertainty when no safe known lower bound is available.
    assert data.alert_unclassified
    assert not data.incidents[1].official_warning_tier


async def test_partial_feed_failure_with_no_incidents_reports_unknown(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
) -> None:
    """A failed state fetch must never let an empty snapshot read as No alert.

    Zone mode fetches several states. One failing and one returning no incidents
    must not publish a complete-looking No alert snapshot.
    """
    empty = _state_response("minor", "AUREMER-x2")
    empty["emergencies"] = []

    async def fake_fetch(state: str) -> dict[str, object]:
        if state == "nsw":
            raise ABCEmergencyConnectionError("boom")
        return empty

    mock_client.async_get_emergencies_by_state = AsyncMock(side_effect=fake_fetch)
    coordinator = ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=-33.87,
        longitude=151.2,
    )
    with patch(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        return_value=["nsw", "vic"],
    ):
        data = await coordinator._async_update_data()
    assert _description().value_fn(data) == "unknown"


@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (AlertLevel.INFORMATION, "minor"),
        (AlertLevel.ADVICE, "moderate"),
        (AlertLevel.WATCH_AND_ACT, "severe"),
        (AlertLevel.EMERGENCY, "extreme"),
    ],
)
async def test_each_known_level_maps_exactly(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_state: MockConfigEntry,
    level: str,
    expected: str,
) -> None:
    """Each recognised level keeps its exact machine state."""
    mock_client.async_get_emergencies_by_state = AsyncMock(
        return_value=_state_response(level, f"AUREMER-{level}")
    )
    assert await _state_sensor_value(hass, mock_client, mock_config_entry_state) == expected
