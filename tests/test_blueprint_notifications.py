"""Behaviour of the shipped tiered and family notification blueprints (issue #130).

The blueprints are loaded with Home Assistant's own YAML loader, their inputs are
substituted with entities from a real integration setup, and the result runs as a
normal automation. The only change is that the ``mobile_app`` device action
becomes a captured ``test.notify`` call with the same rendered title and message.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import yaml as yaml_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_RADIUS_BUSHFIRE,
    CONF_RADIUS_EARTHQUAKE,
    CONF_RADIUS_FIRE,
    CONF_RADIUS_FLOOD,
    CONF_RADIUS_HEAT,
    CONF_RADIUS_OTHER,
    CONF_RADIUS_STORM,
    CONF_ZONE_NAME,
    DEFAULT_RADIUS_BUSHFIRE,
    DEFAULT_RADIUS_EARTHQUAKE,
    DEFAULT_RADIUS_FIRE,
    DEFAULT_RADIUS_FLOOD,
    DEFAULT_RADIUS_HEAT,
    DEFAULT_RADIUS_OTHER,
    DEFAULT_RADIUS_STORM,
    DOMAIN,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.helpers import calculate_distance

BLUEPRINTS = Path(__file__).parents[1] / "blueprints/automation"
HOME_LAT = -33.8688
HOME_LON = 151.2093

# A minor fire about 1 km north and a flood about 8 km north of home.
FIRE_LAT = HOME_LAT + 0.009
FLOOD_LAT = HOME_LAT + 0.072


def _emergency(
    emergency_id: str,
    headline: str,
    label: str,
    level: str,
    text: str,
    latitude: float,
) -> dict[str, Any]:
    """Build one emergencySearch record at a point north of home."""
    now = datetime.now(UTC).isoformat()
    return {
        "id": emergency_id,
        "headline": headline,
        "to": f"/emergency/warning/{emergency_id}",
        "alertLevelInfoPrepared": {"text": text, "level": level, "style": level},
        "emergencyTimestampPrepared": {
            "date": now,
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": now,
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": label},
        "cardBody": {"type": label, "size": None, "status": "Going", "source": "Test"},
        "geometry": {"type": "Point", "coordinates": [HOME_LON, latitude]},
    }


MINOR_FIRE = _emergency(
    "AUREMER-FIRE", "Minor grass fire Kirribilli", "Bushfire", "minor", "", FIRE_LAT
)
EXTREME_FLOOD = _emergency(
    "AUREMER-FLOOD", "Flash flooding Chatswood", "Flood", "extreme", "Emergency", FLOOD_LAT
)
UNTIERED_EXTREME_FLOOD = _emergency(
    "AUREMER-FLOOD-RAW", "Flood hazard Chatswood", "Flood", "extreme", "", FLOOD_LAT
)
ADVICE_FLOOD = _emergency(
    "AUREMER-ADVICE", "Flood Advice Chatswood", "Flood", "moderate", "Advice", FLOOD_LAT
)


# 3 km north of home, inside the default 30 km flood radius.
NEAR_ADVICE_FLOOD = _emergency(
    "AUREMER-NB", "Flood Advice Neutral Bay", "Flood", "moderate", "Advice", HOME_LAT + 0.027
)


def _containing_emergency_warning() -> dict[str, Any]:
    """Official Emergency Warning whose polygon contains home.

    Its reported point is about 67 km away, beyond the bushfire radius, so it is
    not a nearby incident and only the containment sensors see it.
    """
    record = _emergency(
        "AUREMER-EW",
        "Emergency Warning Blue Mountains fire",
        "Bushfire",
        "extreme",
        "Emergency",
        HOME_LAT + 0.6,
    )
    record["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [HOME_LON, HOME_LAT + 0.6]},
            {
                "type": "Polygon",
                "coordinates": [
                    [
                        [HOME_LON - 0.1, HOME_LAT - 0.1],
                        [HOME_LON + 0.1, HOME_LAT - 0.1],
                        [HOME_LON + 0.1, HOME_LAT + 0.7],
                        [HOME_LON - 0.1, HOME_LAT + 0.7],
                        [HOME_LON - 0.1, HOME_LAT - 0.1],
                    ]
                ],
            },
        ],
    }
    return record


def _containing_untiered_hazard() -> dict[str, Any]:
    """Extreme storm hazard with no official AWS tier whose polygon contains home."""
    record = _emergency(
        "AUREMER-STORM", "Storm hazard Hornsby", "Storm", "extreme", "", HOME_LAT + 0.01
    )
    record["cardBody"]["instructions"] = "Stay indoors away from windows"
    record["geometry"] = {
        "type": "GeometryCollection",
        "geometries": [
            {"type": "Point", "coordinates": [HOME_LON, HOME_LAT + 0.01]},
            {
                "type": "Polygon",
                "coordinates": [
                    [
                        [HOME_LON - 0.05, HOME_LAT - 0.05],
                        [HOME_LON + 0.05, HOME_LAT - 0.05],
                        [HOME_LON + 0.05, HOME_LAT + 0.05],
                        [HOME_LON - 0.05, HOME_LAT + 0.05],
                        [HOME_LON - 0.05, HOME_LAT - 0.05],
                    ]
                ],
            },
        ],
    }
    return record


def _response(*emergencies: dict[str, Any]) -> dict[str, Any]:
    """Wrap records in an emergencySearch response."""
    return {
        "emergencies": list(emergencies),
        "features": [],
        "mapBound": None,
        "stateName": "nsw",
        "incidentsNumber": len(emergencies),
        "stateCount": len(emergencies),
    }


def _flood_distance() -> float:
    """Distance shown by the integration for the flood."""
    return round(calculate_distance(HOME_LAT, HOME_LON, FLOOD_LAT, HOME_LON), 1)


def _capture_device_notify(node: Any) -> Any:
    """Replace the mobile_app device action with a capturable service call."""
    if isinstance(node, list):
        return [_capture_device_notify(item) for item in node]
    if isinstance(node, dict):
        if node.get("domain") == "mobile_app" and node.get("type") == "notify":
            return {
                "action": "test.notify",
                "data": {"title": node.get("title", ""), "message": node["message"]},
            }
        return {key: _capture_device_notify(value) for key, value in node.items()}
    return node


# Tests run queued by default; ``SHIPPED_MODE`` keeps the blueprint's own mode.
SHIPPED_MODE = None


def _automation_from_blueprint(
    name: str, inputs: dict[str, Any], mode: str | None = "queued"
) -> dict[str, Any]:
    """Load a shipped blueprint and substitute inputs, as Home Assistant does."""
    blueprint = yaml_util.load_yaml_dict(BLUEPRINTS / name)
    for key, spec in blueprint["blueprint"]["input"].items():
        if key not in inputs and "default" in spec:
            inputs[key] = spec["default"]
    config = yaml_util.substitute(blueprint, inputs)
    config.pop("blueprint")
    config["id"] = name
    config["alias"] = name
    if mode is not None:
        config["mode"] = mode
    return dict(_capture_device_notify(config))


def _entity(hass: HomeAssistant, entry: MockConfigEntry, platform: str, key: str) -> str:
    """Return the entity id registered for an integration entity key."""
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}")
    assert entity_id is not None
    return entity_id


@pytest.fixture
def zone_entry() -> MockConfigEntry:
    """Zone instance at Sydney with default per-type radii."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Home",
            CONF_LATITUDE: HOME_LAT,
            CONF_LONGITUDE: HOME_LON,
            CONF_RADIUS_BUSHFIRE: DEFAULT_RADIUS_BUSHFIRE,
            CONF_RADIUS_EARTHQUAKE: DEFAULT_RADIUS_EARTHQUAKE,
            CONF_RADIUS_STORM: DEFAULT_RADIUS_STORM,
            CONF_RADIUS_FLOOD: DEFAULT_RADIUS_FLOOD,
            CONF_RADIUS_FIRE: DEFAULT_RADIUS_FIRE,
            CONF_RADIUS_HEAT: DEFAULT_RADIUS_HEAT,
            CONF_RADIUS_OTHER: DEFAULT_RADIUS_OTHER,
        },
        unique_id="blueprint_zone_home",
        entry_id="blueprint_zone",
        version=3,
    )


class _Feed:
    """Drive integration polls with successive API responses."""

    def __init__(self, hass: HomeAssistant, entry: MockConfigEntry, client: Any) -> None:
        self.hass = hass
        self.entry = entry
        self.client = client

    async def poll(self, response: dict[str, Any]) -> None:
        self.client.async_get_emergencies_by_state = AsyncMock(return_value=response)
        await self.hass.data[DOMAIN][self.entry.entry_id].async_refresh()
        await self.hass.async_block_till_done()


async def _start(
    hass: HomeAssistant, entry: MockConfigEntry, client: Any, first: dict[str, Any]
) -> _Feed:
    """Set up the integration with an initial poll."""
    entry.add_to_hass(hass)
    client.async_get_emergencies_by_state = AsyncMock(return_value=first)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return _Feed(hass, entry, client)


async def _setup_tiered(hass: HomeAssistant, entry: MockConfigEntry) -> list[ServiceCall]:
    calls = async_mock_service(hass, "test", "notify")
    config = _automation_from_blueprint(
        "abc_emergency_tiered_notifications.yaml",
        {
            "advice_sensor": _entity(hass, entry, "binary_sensor", "advice"),
            "watch_and_act_sensor": _entity(hass, entry, "binary_sensor", "watch_and_act"),
            "emergency_warning_sensor": _entity(hass, entry, "binary_sensor", "emergency_warning"),
            "nearest_incident_sensor": _entity(hass, entry, "sensor", "nearest_incident"),
            "notify_device": "test-device",
        },
    )
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    return calls


async def _setup_family(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    warning_key: str = "advice",
    mode: str | None = "queued",
) -> list[ServiceCall]:
    calls = async_mock_service(hass, "test", "notify")
    config = _automation_from_blueprint(
        "abc_emergency_family_safety.yaml",
        {
            "family_member_alert_sensor": _entity(hass, entry, "binary_sensor", "active_alert"),
            "family_member_nearest_sensor": _entity(hass, entry, "sensor", "nearest_incident"),
            "family_member_name": "Dad",
            "notify_device": "test-device",
            "only_warn_for_warnings": True,
            "warning_sensor": _entity(hass, entry, "binary_sensor", warning_key),
        },
        mode,
    )
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    return calls


async def test_tiered_red_notification_names_the_emergency_not_the_nearest_minor(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Acceptance 1: minor fire then extreme flood -> red alert names the flood."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response(MINOR_FIRE))
        calls = await _setup_tiered(hass, zone_entry)

        await feed.poll(_response(MINOR_FIRE, EXTREME_FLOOD))

    red = [c for c in calls if c.data["title"] == "EMERGENCY WARNING"]
    assert len(red) == 1, [c.data for c in calls]
    assert len(calls) == 1
    message = red[0].data["message"]
    assert "Flash flooding Chatswood" in message
    assert f"{_flood_distance()}km" in message
    assert "Minor grass fire" not in message


async def test_tiered_untiered_extreme_does_not_send_red_notification(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """An extreme hazard without an official tier is not an Emergency Warning."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response(MINOR_FIRE))
        calls = await _setup_tiered(hass, zone_entry)

        await feed.poll(_response(MINOR_FIRE, UNTIERED_EXTREME_FLOOD))

    assert (
        hass.states.get(_entity(hass, zone_entry, "binary_sensor", "emergency_warning")).state
        == "off"
    )
    assert calls == []


async def test_tiered_advice_names_the_advice_incident(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Advice tier uses the nearest Advice-or-higher incident, not a nearer minor one."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response(MINOR_FIRE))
        calls = await _setup_tiered(hass, zone_entry)

        await feed.poll(_response(MINOR_FIRE, ADVICE_FLOOD))

    assert [c.data["title"] for c in calls] == ["Emergency Advice"]
    message = calls[0].data["message"]
    assert "Flood Advice Chatswood" in message
    assert f"{_flood_distance()}km" in message
    assert "Minor grass fire" not in message


async def test_family_official_only_notifies_once_for_first_advice(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Acceptance 2: minor -> minor + Advice notifies once; unchanged poll is silent."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry)

        await feed.poll(_response(MINOR_FIRE))
        assert calls == []

        await feed.poll(_response(MINOR_FIRE, ADVICE_FLOOD))
        assert len(calls) == 1, [c.data for c in calls]

        await feed.poll(_response(MINOR_FIRE, ADVICE_FLOOD))

    assert len(calls) == 1
    message = calls[0].data["message"]
    assert "Flood Advice Chatswood" in message
    assert f"{_flood_distance()}km" in message
    assert "Minor grass fire" not in message


async def test_family_any_incident_mode_still_notifies_on_first_incident(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """Without official-only mode, any incident becoming active still notifies once."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = async_mock_service(hass, "test", "notify")
        config = _automation_from_blueprint(
            "abc_emergency_family_safety.yaml",
            {
                "family_member_alert_sensor": _entity(
                    hass, zone_entry, "binary_sensor", "active_alert"
                ),
                "family_member_nearest_sensor": _entity(
                    hass, zone_entry, "sensor", "nearest_incident"
                ),
                "family_member_name": "Dad",
                "notify_device": "test-device",
            },
        )
        assert await async_setup_component(hass, "automation", {"automation": [config]})
        await hass.async_block_till_done()

        await feed.poll(_response(MINOR_FIRE))
        await feed.poll(_response(MINOR_FIRE, ADVICE_FLOOD))

    assert len(calls) == 1
    assert "Minor grass fire Kirribilli" in calls[0].data["message"]
    assert "Distance: 1.0km" in calls[0].data["message"]


async def test_family_emergency_warning_sensor_names_official_emergency(
    hass: HomeAssistant, zone_entry: MockConfigEntry
) -> None:
    """With the red sensor selected, only an official Emergency Warning notifies."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response(MINOR_FIRE))
        calls = async_mock_service(hass, "test", "notify")
        config = _automation_from_blueprint(
            "abc_emergency_family_safety.yaml",
            {
                "family_member_alert_sensor": _entity(
                    hass, zone_entry, "binary_sensor", "active_alert"
                ),
                "family_member_nearest_sensor": _entity(
                    hass, zone_entry, "sensor", "nearest_incident"
                ),
                "notify_device": "test-device",
                "only_warn_for_warnings": True,
                "warning_sensor": _entity(hass, zone_entry, "binary_sensor", "emergency_warning"),
            },
        )
        assert await async_setup_component(hass, "automation", {"automation": [config]})
        await hass.async_block_till_done()

        await feed.poll(_response(MINOR_FIRE, UNTIERED_EXTREME_FLOOD, ADVICE_FLOOD))
        assert calls == []

        await feed.poll(_response(MINOR_FIRE, EXTREME_FLOOD))

    assert len(calls) == 1
    message = calls[0].data["message"]
    assert "Flash flooding Chatswood" in message
    assert f"{_flood_distance()}km" in message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
async def test_family_advice_sensor_shipped_mode_matches_queued(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """The shipped default mode notifies exactly as the queued test mode does."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, mode=mode)

        await feed.poll(_response(MINOR_FIRE))
        await feed.poll(_response(MINOR_FIRE, ADVICE_FLOOD))
        await feed.poll(_response(MINOR_FIRE, ADVICE_FLOOD))

    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    assert "Flood Advice Chatswood" in message
    assert "Minor grass fire" not in message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
@pytest.mark.parametrize(
    "warning_key", ["inside_emergency_warning", "inside_watch_and_act", "inside_advice"]
)
async def test_family_inside_level_sensor_never_names_lower_incident(
    hass: HomeAssistant, zone_entry: MockConfigEntry, warning_key: str, mode: str | None
) -> None:
    """Containment sensor selected: the notification names the containing warning.

    An official Emergency Warning polygon and an untiered extreme hazard polygon
    contain home, an Advice flood is 3 km away and a minor fire 1 km away. No
    notification may name an incident that is not a containing warning at or
    above the selected sensor's level.
    """
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, warning_key, mode)

        await feed.poll(
            _response(
                _containing_untiered_hazard(),
                _containing_emergency_warning(),
                NEAR_ADVICE_FLOOD,
                MINOR_FIRE,
            )
        )

    assert hass.states.get(_entity(hass, zone_entry, "binary_sensor", warning_key)).state == "on"
    assert calls, f"{warning_key} turning on must notify"
    for call in calls:
        assert "Neutral Bay" not in call.data["message"], call.data
        assert "Minor grass fire" not in call.data["message"], call.data
        assert "Storm hazard Hornsby" not in call.data["message"], call.data
    assert len(calls) == 1
    message = calls[0].data["message"]
    assert "Emergency Warning Blue Mountains fire" in message
    assert "inside the warning area" in message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
async def test_family_emergency_warning_blank_headline_never_names_other_incident(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """A blank official headline must not fall through to a different incident.

    The official Emergency Warning 8 km away has no headline; an Advice flood
    is 3 km away. The notification names the Emergency Warning by its tier and
    distance, never the Advice flood.
    """
    blank_warning = dict(EXTREME_FLOOD, headline="")
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, "emergency_warning", mode)

        await feed.poll(_response(blank_warning, NEAR_ADVICE_FLOOD))

    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    assert "Neutral Bay" not in message
    assert "Advice" not in message
    assert "Emergency Warning - Flood: Emergency Warning (no headline provided)" in message
    assert "Official warning" not in message
    assert f"Distance: {_flood_distance()}km" in message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
@pytest.mark.parametrize("warning_key", ["active_alert", "inside_polygon"])
async def test_family_untiered_extreme_is_not_called_official_warning(
    hass: HomeAssistant, zone_entry: MockConfigEntry, warning_key: str, mode: str | None
) -> None:
    """An untiered extreme alone is a hazard with no confirmed official level.

    The notification must not claim an official warning, must say no official
    warning level is confirmed, and must point to the source's instructions.
    """
    hazard = _containing_untiered_hazard()
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, warning_key, mode)

        await feed.poll(_response(hazard))

    for key in ("emergency_warning", "inside_emergency_warning"):
        assert hass.states.get(_entity(hass, zone_entry, "binary_sensor", key)).state == "off"
    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    assert "Official warning" not in message
    assert "official warning" not in message.replace("no official warning level", "")
    assert "Emergency Warning" not in message
    assert "no official warning level confirmed" in message
    assert "Storm hazard Hornsby" in message
    # The containing hazard is named with its source instructions on both routes.
    assert "Source instructions: Stay indoors away from windows" in message
    assert "Distance: 0km (inside the hazard area)" in message


TIER_TEXT = {"Emergency Warning": "Emergency", "Watch and Act": "Watch and Act", "Advice": "Advice"}
TIER_LEVEL = {"Emergency Warning": "extreme", "Watch and Act": "severe", "Advice": "moderate"}
SENSOR_MIN_TIER = {
    "emergency_warning": "Emergency Warning",
    "watch_and_act": "Watch and Act",
    "advice": "Advice",
    "inside_emergency_warning": "Emergency Warning",
    "inside_watch_and_act": "Watch and Act",
    "inside_advice": "Advice",
}
TIER_RANK = ["Advice", "Watch and Act", "Emergency Warning"]


def _containing_warning(tier: str, headline: str) -> dict[str, Any]:
    """Official warning of ``tier`` whose polygon contains home, beyond any radius."""
    record = _containing_emergency_warning()
    record["id"] = f"AUREMER-IN-{TIER_LEVEL[tier]}"
    record["to"] = f"/emergency/warning/{record['id']}"
    record["headline"] = headline
    record["alertLevelInfoPrepared"] = {
        "text": TIER_TEXT[tier],
        "level": TIER_LEVEL[tier],
        "style": TIER_LEVEL[tier],
    }
    return record


def _assert_named_tier(message: str, tier: str, event: str) -> None:
    """The message names exactly ``tier`` for ``event`` and no other tier."""
    assert f"{tier} - {event}:" in message, message
    for other in TIER_RANK:
        if other != tier:
            assert other not in message, message
    assert "Official warning" not in message, message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
@pytest.mark.parametrize("warning_key", ["emergency_warning", "watch_and_act"])
async def test_family_same_headline_and_distance_names_highest_tier(
    hass: HomeAssistant, zone_entry: MockConfigEntry, warning_key: str, mode: str | None
) -> None:
    """Advice and Emergency Warning share a headline and rounded distance.

    The tier lookup must prefer the highest official tier, so the notification
    never labels the warning below the selected sensor's level.
    """
    shared = "Hawkesbury River"
    advice = _emergency("AUREMER-HK-A", shared, "Flood", "moderate", "Advice", FLOOD_LAT)
    warning = _emergency("AUREMER-HK-E", shared, "Flood", "extreme", "Emergency", FLOOD_LAT)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, warning_key, mode)

        await feed.poll(_response(advice, warning))

    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    assert f"Emergency Warning - Flood: {shared}" in message, message
    assert "Advice" not in message, message
    assert f"Distance: {_flood_distance()}km" in message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
@pytest.mark.parametrize(
    "warning_key", ["inside_emergency_warning", "inside_watch_and_act", "inside_advice"]
)
async def test_family_inside_sensor_blank_headline_names_tier(
    hass: HomeAssistant, zone_entry: MockConfigEntry, warning_key: str, mode: str | None
) -> None:
    """A blank-headline containing Emergency Warning is named by its tier."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, warning_key, mode)

        await feed.poll(_response(_containing_warning("Emergency Warning", "")))

    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    _assert_named_tier(message, "Emergency Warning", "Bushfire")
    assert "Bushfire: Emergency Warning (no headline provided)" in message, message
    assert "Distance: 0km (inside the warning area)" in message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
@pytest.mark.parametrize(
    ("warning_key", "tier"),
    [
        (key, tier)
        for key in ("inside_emergency_warning", "inside_watch_and_act", "inside_advice")
        for tier in TIER_RANK
        if TIER_RANK.index(tier) >= TIER_RANK.index(SENSOR_MIN_TIER[key])
    ],
)
async def test_family_inside_sensor_neutral_headline_names_correct_tier(
    hass: HomeAssistant, zone_entry: MockConfigEntry, warning_key: str, tier: str, mode: str | None
) -> None:
    """A neutral headline (no tier words) still gets the containing warning's tier."""
    headline = "Fire near Katoomba"
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, warning_key, mode)

        await feed.poll(_response(_containing_warning(tier, headline)))

    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    _assert_named_tier(message, tier, "Bushfire")
    assert f"Bushfire: {headline} Distance: 0km (inside the warning area)" in message, message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
@pytest.mark.parametrize(
    ("warning_key", "tier"),
    [
        (key, tier)
        for key in ("emergency_warning", "watch_and_act", "advice")
        for tier in TIER_RANK
        if TIER_RANK.index(tier) >= TIER_RANK.index(SENSOR_MIN_TIER[key])
    ],
)
async def test_family_tier_sensor_neutral_headline_names_correct_tier(
    hass: HomeAssistant, zone_entry: MockConfigEntry, warning_key: str, tier: str, mode: str | None
) -> None:
    """A neutral headline on a nearby warning is named with its own tier."""
    headline = "Flooding Chatswood"
    record = _emergency(
        "AUREMER-NEUTRAL", headline, "Flood", TIER_LEVEL[tier], TIER_TEXT[tier], FLOOD_LAT
    )
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, warning_key, mode)

        await feed.poll(_response(record))

    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    _assert_named_tier(message, tier, "Flood")
    assert f"Flood: {headline} Distance: {_flood_distance()}km" in message, message


def _disable_inside_polygon(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Register the inside_polygon sensor as user-disabled before setup."""
    er.async_get(hass).async_get_or_create(
        "binary_sensor",
        DOMAIN,
        f"{entry.entry_id}_inside_polygon",
        disabled_by=er.RegistryEntryDisabler.USER,
    )


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
@pytest.mark.parametrize(
    "warning_key", ["inside_emergency_warning", "inside_watch_and_act", "inside_advice"]
)
async def test_family_inside_sensor_blank_headline_without_inside_polygon_names_tier(
    hass: HomeAssistant, zone_entry: MockConfigEntry, warning_key: str, mode: str | None
) -> None:
    """With inside_polygon disabled the tier comes from the sensor's level floor.

    The real entity ids end in ``_zone`` (for example
    ``binary_sensor.abc_emergency_home_inside_emergency_warning_zone``), so the
    floor must match those ids; a blank tier is never acceptable.
    """
    _disable_inside_polygon(hass, zone_entry)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, warning_key, mode)

        await feed.poll(_response(_containing_warning("Emergency Warning", "")))

    sensor = _entity(hass, zone_entry, "binary_sensor", warning_key)
    assert sensor.endswith(f"{warning_key}_zone"), sensor
    assert hass.states.get("binary_sensor.abc_emergency_home_inside_emergency_zone") is None
    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    _assert_named_tier(message, "Emergency Warning", "Bushfire")
    assert "Bushfire: Emergency Warning (no headline provided)" in message, message
    assert "Distance: 0km (inside the warning area)" in message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
@pytest.mark.parametrize(
    ("warning_key", "tier"),
    [
        (key, tier)
        for key in ("inside_emergency_warning", "inside_watch_and_act", "inside_advice")
        for tier in TIER_RANK
        if TIER_RANK.index(tier) >= TIER_RANK.index(SENSOR_MIN_TIER[key])
    ],
)
async def test_family_inside_sensor_floor_fallback_never_below_selected_level(
    hass: HomeAssistant, zone_entry: MockConfigEntry, warning_key: str, tier: str, mode: str | None
) -> None:
    """Floor fallback path: inside_polygon absent, tier from the containment sensors.

    The rendered tier is never blank, never below the incident's actual official
    tier and never above it. Where the exact tier is not known it is stated as a
    floor ("<tier> or higher"); an Emergency Warning is always named exactly.
    """
    _disable_inside_polygon(hass, zone_entry)
    headline = "Fire near Katoomba"
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, warning_key, mode)

        await feed.poll(_response(_containing_warning(tier, headline)))

    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    _assert_tier_not_understated(message, tier, "Bushfire", headline)
    assert "Distance: 0km (inside the warning area)" in message


def _assert_tier_not_understated(message: str, tier: str, event: str, headline: str) -> None:
    """``tier`` is named exactly, or as "<floor> or higher" with floor <= tier.

    An Emergency Warning is always named exactly; no tier above ``tier`` appears.
    """
    assert "Official warning" not in message, message
    exact = [t for t in TIER_RANK if f"{t} - {event}: {headline}" in message]
    floors = [t for t in TIER_RANK if f"{t} or higher - {event}: {headline}" in message]
    assert len(exact) + len(floors) == 1, message
    if tier == "Emergency Warning" or exact:
        assert exact == [tier], message
    else:
        assert TIER_RANK.index(floors[0]) <= TIER_RANK.index(tier), message
    for higher in TIER_RANK[TIER_RANK.index(tier) + 1 :]:
        assert higher not in message, message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
async def test_family_inside_sensor_unproven_tier_is_stated_as_floor(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """inside_polygon and inside_emergency_warning disabled: the tier is a floor.

    Nothing carries the Emergency Warning's real tier, so the notification says
    "Watch and Act or higher" instead of understating it as Watch and Act.
    """
    _disable_inside_polygon(hass, zone_entry)
    er.async_get(hass).async_get_or_create(
        "binary_sensor",
        DOMAIN,
        f"{zone_entry.entry_id}_inside_emergency_warning",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    headline = "Fire near Katoomba"
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, "inside_watch_and_act", mode)

        await feed.poll(_response(_containing_warning("Emergency Warning", headline)))

    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    assert f"Watch and Act or higher - Bushfire: {headline}" in message, message
    assert "Official warning" not in message
    assert "Distance: 0km (inside the warning area)" in message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
@pytest.mark.parametrize("inside_polygon", [True, False])
@pytest.mark.parametrize(
    "warning_key", ["inside_emergency_warning", "inside_watch_and_act", "inside_advice"]
)
async def test_family_inside_sensor_never_names_lower_co_containing_incident(
    hass: HomeAssistant,
    zone_entry: MockConfigEntry,
    warning_key: str,
    inside_polygon: bool,
    mode: str | None,
) -> None:
    """A co-containing Advice never replaces the containing Emergency Warning.

    The Advice polygon is listed first, so a first-match pick would name it.
    """
    if not inside_polygon:
        _disable_inside_polygon(hass, zone_entry)
    advice = _containing_warning("Advice", "Advice Lithgow flood")
    advice["eventLabelPrepared"] = {"icon": "flood", "labelText": "Flood"}
    advice["cardBody"] = dict(advice["cardBody"], type="Flood")
    warning = _containing_warning("Emergency Warning", "Fire near Katoomba")
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, warning_key, mode)

        await feed.poll(_response(advice, warning))

    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    assert "Lithgow" not in message, message
    _assert_named_tier(message, "Emergency Warning", "Bushfire")
    assert "Bushfire: Fire near Katoomba Distance: 0km (inside the warning area)" in message


def _far_containing_untiered_hazard() -> dict[str, Any]:
    """Untiered extreme storm containing home, centroid about 100 km away."""
    record = _containing_untiered_hazard()
    record["id"] = "AUREMER-STORM-FAR"
    record["to"] = "/emergency/warning/AUREMER-STORM-FAR"
    record["headline"] = "Storm hazard Central Coast"
    record["geometry"]["geometries"][0]["coordinates"] = [HOME_LON, HOME_LAT + 0.9]
    record["geometry"]["geometries"][1]["coordinates"] = [
        [
            [HOME_LON - 0.1, HOME_LAT - 0.1],
            [HOME_LON + 0.1, HOME_LAT - 0.1],
            [HOME_LON + 0.1, HOME_LAT + 1.0],
            [HOME_LON - 0.1, HOME_LAT + 1.0],
            [HOME_LON - 0.1, HOME_LAT - 0.1],
        ]
    ]
    return record


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
@pytest.mark.parametrize("inside_polygon", [True, False])
async def test_family_active_alert_names_containing_emergency_warning_beyond_radius(
    hass: HomeAssistant, zone_entry: MockConfigEntry, inside_polygon: bool, mode: str | None
) -> None:
    """active_alert on a containing Emergency Warning names it with its tier."""
    if not inside_polygon:
        _disable_inside_polygon(hass, zone_entry)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, "active_alert", mode)

        await feed.poll(_response(_containing_emergency_warning()))

    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    _assert_named_tier(message, "Emergency Warning", "Bushfire")
    assert (
        "Emergency Warning - Bushfire: Emergency Warning Blue Mountains fire "
        "Distance: 0km (inside the warning area)"
    ) in message, message
    assert "Check ABC Emergency for current details" not in message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
async def test_family_active_alert_names_containing_untiered_hazard_beyond_radius(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """An untiered containing extreme is named with its source instructions."""
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, "active_alert", mode)

        await feed.poll(_response(_far_containing_untiered_hazard()))

    for key in ("emergency_warning", "inside_emergency_warning"):
        assert hass.states.get(_entity(hass, zone_entry, "binary_sensor", key)).state == "off"
    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    assert "Storm hazard (no official warning level confirmed):" in message, message
    assert "Storm hazard Central Coast" in message, message
    assert "Source instructions: Stay indoors away from windows" in message, message
    assert "Official warning" not in message
    assert "Emergency Warning" not in message
    assert "Distance: 0km (inside the hazard area)" in message, message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
async def test_family_active_alert_names_containing_hazard_from_nearest_sensor(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """inside_polygon disabled: the containing hazard is named with the ABC link."""
    _disable_inside_polygon(hass, zone_entry)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, "active_alert", mode)

        await feed.poll(_response(_far_containing_untiered_hazard()))

    assert (
        hass.states.get(_entity(hass, zone_entry, "binary_sensor", "emergency_warning")).state
        == "off"
    )
    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    assert "Storm hazard (no official warning level confirmed):" in message, message
    assert "Storm hazard Central Coast" in message, message
    assert "https://www.abc.net.au/emergency" in message, message
    assert "Official warning" not in message
    assert "Emergency Warning" not in message
    assert "Distance: 0km (inside the hazard area)" in message, message


@pytest.mark.parametrize("mode", ["queued", SHIPPED_MODE])
async def test_family_active_alert_unknown_distance_is_explicit(
    hass: HomeAssistant, zone_entry: MockConfigEntry, mode: str | None
) -> None:
    """Nothing the device lists can be named: the ABC link and an explicit unknown distance.

    inside_polygon is disabled, the containing untiered storm is not the nearest
    incident, and a minor flood 40 km away is outside the flood radius.
    """
    _disable_inside_polygon(hass, zone_entry)
    far_flood = _emergency(
        "AUREMER-FAR", "Minor flood Gosford", "Flood", "minor", "", HOME_LAT + 0.36
    )
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        feed = await _start(hass, zone_entry, client_class.return_value, _response())
        calls = await _setup_family(hass, zone_entry, "active_alert", mode)

        await feed.poll(_response(_far_containing_untiered_hazard(), far_flood))

    assert (
        hass.states.get(_entity(hass, zone_entry, "binary_sensor", "emergency_warning")).state
        == "off"
    )
    assert len(calls) == 1, [c.data for c in calls]
    message = calls[0].data["message"]
    assert "Official warning" not in message
    assert "Emergency Warning" not in message
    assert "Gosford" not in message
    assert "https://www.abc.net.au/emergency" in message, message
    assert "Distance: unknown (not reported)" in message, message
