"""Tests for issue #147: offer the affected ABC local radio station on incidents.

The station name and link come only from data the feed already carries
(``affectedAbcRegion``); the integration never synthesizes a frequency, sends
a user's location, autoplays audio, or polls a radio endpoint per incident.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.warning_levels import abc_local_radio_url


def _emergency(emergency_id: str, headline: str) -> dict:
    """Build a minimal emergency card accepted by ``_create_incident``."""
    return {
        "id": emergency_id,
        "headline": headline,
        "to": f"/emergency/warning/{emergency_id}",
        "alertLevelInfoPrepared": {"text": "Advice", "level": "moderate", "style": "moderate"},
        "emergencyTimestampPrepared": {"updatedTime": "2026-12-04T05:53:02+00:00"},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "cardBody": {"source": "NSW Rural Fire Service"},
        "geometry": {"type": "Point", "coordinates": [151.0, -33.87]},
    }


def _region(region: str, region_name: str, brand_name: str) -> dict:
    """Return a sample ``affectedAbcRegion`` feature property value."""
    return {
        "region": region,
        "regionName": region_name,
        "serviceName": f"local_{region}",
        "serviceNameRadio": f"local_{region}",
        "brandName": brand_name,
    }


def _feature(feature_id: str, region: dict | None) -> dict:
    """Build a minimal GeoJSON feature carrying the given affected region."""
    properties: dict = {"id": feature_id}
    if region is not None:
        properties["affectedAbcRegion"] = region
    return {
        "type": "Feature",
        "id": feature_id,
        "geometry": {"type": "Point", "coordinates": [151.0, -33.87]},
        "properties": properties,
    }


@pytest.fixture
def mock_config_entry_state() -> MockConfigEntry:
    """Create a mock config entry for state mode."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE,
            CONF_STATE: "nsw",
        },
        unique_id="abc_emergency_state_nsw_issue147",
    )


@pytest.fixture
def coordinator(hass: HomeAssistant, mock_config_entry_state: MockConfigEntry):
    """Return a bare state-mode coordinator for direct method calls."""
    return ABCEmergencyCoordinator(
        hass,
        MagicMock(),
        mock_config_entry_state,
        instance_type=INSTANCE_TYPE_STATE,
        state="nsw",
    )


def test_create_incident_carries_station_name_from_sydney_region(coordinator) -> None:
    """Sydney's affectedAbcRegion exposes 'ABC Radio Sydney' as the station name."""
    incident = coordinator._create_incident(
        _emergency("AUREMER-radio-1", "Sydney incident"),
        latitude=None,
        longitude=None,
        feature_affected_abc_region=_region("sydney", "Sydney", "ABC Radio Sydney"),
    )

    assert incident is not None
    assert incident.abc_radio_station == "ABC Radio Sydney"
    assert incident.abc_radio_url == "https://www.abc.net.au/sydney/live"


def test_create_incident_carries_station_name_from_a_different_region(coordinator) -> None:
    """A second, different region shows its own distinct station name and link."""
    incident = coordinator._create_incident(
        _emergency("AUREMER-radio-2", "South East NSW incident"),
        latitude=None,
        longitude=None,
        feature_affected_abc_region=_region("southeastnsw", "South East NSW", "ABC South East NSW"),
    )

    assert incident is not None
    assert incident.abc_radio_station == "ABC South East NSW"
    assert incident.abc_radio_url == "https://www.abc.net.au/southeastnsw/live"


def test_create_incident_without_region_metadata_has_no_station(coordinator) -> None:
    """Absent regional metadata leaves the station unset without failing the incident."""
    incident = coordinator._create_incident(
        _emergency("AUREMER-radio-3", "No region data"),
        latitude=None,
        longitude=None,
    )

    assert incident is not None
    assert incident.abc_radio_station is None
    assert incident.abc_radio_url is None


def test_create_incident_with_unrecognized_region_slug_has_no_link(coordinator) -> None:
    """An unsafe/unrecognized region slug yields no link, but the station name still shows.

    A station lookup failure (no safe link can be built) must not affect the
    rest of the incident or the warning data.
    """
    incident = coordinator._create_incident(
        _emergency("AUREMER-radio-4", "Weird region"),
        latitude=None,
        longitude=None,
        feature_affected_abc_region=_region("not a slug!", "Weird Region", "ABC Weird Region"),
    )

    assert incident is not None
    assert incident.abc_radio_station == "ABC Weird Region"
    assert incident.abc_radio_url is None
    # A station lookup failure never affects the warning tier/instructions.
    assert incident.official_warning_tier == "Advice"


def test_process_state_emergencies_joins_region_by_feature_id(coordinator) -> None:
    """Two incidents in one batch each get their own matched region by feature id."""
    sydney_emergency = _emergency("AUREMER-sydney", "Sydney fire")
    brisbane_emergency = _emergency("AUREMER-brisbane", "Brisbane flood")
    unmatched_emergency = _emergency("AUREMER-unmatched", "No feature at all")

    sydney_feature = _feature("AUREMER-sydney", _region("sydney", "Sydney", "ABC Radio Sydney"))
    brisbane_feature = _feature(
        "AUREMER-brisbane", _region("brisbane", "Brisbane", "ABC Radio Brisbane")
    )

    result = coordinator._process_state_emergencies(
        [sydney_emergency, brisbane_emergency, unmatched_emergency],
        [brisbane_feature, sydney_feature],
    )

    by_id = {incident.id: incident for incident in result.incidents}
    assert len(by_id) == 3
    assert by_id["AUREMER-sydney"].abc_radio_station == "ABC Radio Sydney"
    assert by_id["AUREMER-sydney"].abc_radio_url == "https://www.abc.net.au/sydney/live"
    assert by_id["AUREMER-brisbane"].abc_radio_station == "ABC Radio Brisbane"
    assert by_id["AUREMER-brisbane"].abc_radio_url == "https://www.abc.net.au/brisbane/live"
    assert by_id["AUREMER-unmatched"].abc_radio_station is None
    assert by_id["AUREMER-unmatched"].abc_radio_url is None


@pytest.mark.parametrize(
    ("region", "expected"),
    [
        ("sydney", "https://www.abc.net.au/sydney/live"),
        ("northandwest", "https://www.abc.net.au/northandwest/live"),
        ("SouthEastNSW", "https://www.abc.net.au/southeastnsw/live"),
        ("", None),
        (None, None),
        ("not a slug!", None),
        ("javascript:alert(1)", None),
        ("has space", None),
        ("has/slash", None),
    ],
)
def test_abc_local_radio_url_builds_only_safe_links(
    region: str | None, expected: str | None
) -> None:
    """The radio link is built only from a plain alphanumeric region slug."""
    assert abc_local_radio_url(region) == expected
