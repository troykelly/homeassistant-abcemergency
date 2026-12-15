"""Issue #299: a nearby same-ID record never proves or upgrades containment."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import Event, HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_ZONE,
    AlertLevel,
    ContainmentState,
)
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.models import (
    Coordinate,
    CoordinatorData,
    EmergencyIncident,
)


@pytest.fixture
def mock_client() -> MagicMock:
    """Create a mock API client."""
    return MagicMock()


@pytest.fixture
def mock_config_entry_zone() -> MockConfigEntry:
    """Create a synthetic zone entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Home",
            CONF_LATITUDE: -37.1,
            CONF_LONGITUDE: 144.1,
        },
    )


def _incident(level: str, text: str, distance: float) -> EmergencyIncident:
    return EmergencyIncident(
        id="same-id",
        headline="Synthetic",
        alert_level=level,
        alert_text=text,
        event_type="Bushfire",
        event_icon="fire",
        status="Active",
        size=None,
        source="Synthetic",
        location=Coordinate(-37.1, 144.1),
        updated=datetime.now(UTC),
        distance_km=distance,
        official_warning_tier=text,
    )


def _data(**kw: object) -> CoordinatorData:
    base = CoordinatorData(
        instance_type=INSTANCE_TYPE_ZONE,
        location_available=True,
        current_latitude=-37.1,
        current_longitude=144.1,
    )
    return replace(base, **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize("current_nearby", [True, False])
async def test_point_only_emergency_keeps_prior_advice_containment(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry_zone: MockConfigEntry,
    current_nearby: bool,
) -> None:
    """Prior containing Advice stays Advice; the Emergency is only nearby."""
    prior = _incident(AlertLevel.ADVICE, "Advice", 0)
    point = _incident(AlertLevel.EMERGENCY, "Emergency Warning", 4)
    coordinator = ABCEmergencyCoordinator(
        hass,
        mock_client,
        mock_config_entry_zone,
        instance_type=INSTANCE_TYPE_ZONE,
        latitude=-37.1,
        longitude=144.1,
    )
    coordinator._first_containment_check = False
    coordinator._previous_containment_state = {
        prior.id: ContainmentState(
            was_containing=True, alert_level=prior.alert_level, alert_text="Advice"
        )
    }
    coordinator._previously_containing_incidents = {prior.id: prior}
    previous = _data(
        incidents=[prior],
        containing_incidents=[prior],
        inside_polygon=True,
        inside_advice=True,
        highest_containing_alert_level=AlertLevel.ADVICE,
        highest_containing_official_warning_tier="Advice",
    )
    partial = _data(
        incidents=[point] if current_nearby else [],
        feed_incomplete=True,
        highest_alert_level=point.alert_level,
    )
    retained = ABCEmergencyCoordinator._preserve_incomplete_snapshot(previous, partial)
    events: list[Event] = []
    hass.bus.async_listen("abc_emergency_containment_severity_changed", lambda e: events.append(e))
    coordinator._fire_containment_events(retained)
    await hass.async_block_till_done()
    assert retained.containing_incidents == [prior]
    assert retained.inside_polygon and retained.inside_advice
    assert not retained.inside_emergency_warning
    assert not retained.inside_watch_and_act
    assert retained.highest_containing_alert_level == AlertLevel.ADVICE
    assert retained.highest_containing_official_warning_tier == "Advice"
    if current_nearby:
        # The genuine nearby Emergency stays visible as nearby, separately.
        assert [i.alert_level for i in retained.incidents] == [AlertLevel.EMERGENCY]
        assert retained.highest_alert_level == AlertLevel.EMERGENCY
    assert events == []
    assert coordinator._previous_containment_state[prior.id]["alert_level"] == AlertLevel.ADVICE


def test_polygon_match_still_escalates_and_prior_higher_is_kept() -> None:
    """A proven containing record still wins; lower current never downgrades."""
    prior_advice = _incident(AlertLevel.ADVICE, "Advice", 0)
    proven = _incident(AlertLevel.EMERGENCY, "Emergency Warning", 0)
    previous = _data(incidents=[prior_advice], containing_incidents=[prior_advice])
    up = ABCEmergencyCoordinator._preserve_incomplete_snapshot(
        previous, _data(containing_incidents=[proven], feed_incomplete=True)
    )
    assert up.containing_incidents == [proven]
    assert up.inside_emergency_warning
    previous_high = _data(incidents=[proven], containing_incidents=[proven])
    down = ABCEmergencyCoordinator._preserve_incomplete_snapshot(
        previous_high, _data(containing_incidents=[prior_advice], feed_incomplete=True)
    )
    assert down.containing_incidents == [proven]
    assert down.inside_emergency_warning
