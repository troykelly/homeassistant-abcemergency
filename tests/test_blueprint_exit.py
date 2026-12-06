"""Exit notification is scoped to the monitored entry and avoids implying movement (issue #138).

The exited-zone blueprint runs against real config entries. Two monitored entries
see the same incident. Only the entry chosen in the blueprint may notify, and the
message must describe a containment change, not a physical departure.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from homeassistant.util import yaml as yaml_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_ZONE,
)

from .test_blueprint_notifications import BLUEPRINTS, _automation_from_blueprint
from .test_notification_incident import (
    _RADII,
    HOME_LAT,
    HOME_LON,
    _emergency,
    _response,
)

type Response = dict[str, object]
TITLE = "No Longer Inside Warning Area"
CONTRACTING = _emergency(
    "AUREMER-CONTRACT",
    "Grass fire Blue Mountains",
    "Bushfire",
    "extreme",
    "Emergency",
    HOME_LAT + 0.6,
    polygon_half_size=0.1,
)
SHRUNK = _emergency(
    "AUREMER-CONTRACT",
    "Grass fire Blue Mountains",
    "Bushfire",
    "extreme",
    "Emergency",
    HOME_LAT + 0.6,
)
FORBIDDEN_IMPLICATIONS = ("left", "moved", "safe", "all clear", "leave", "departure")


def _entry(entry_id: str, title: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=title,
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: title,
            CONF_LATITUDE: HOME_LAT,
            CONF_LONGITUDE: HOME_LON,
            **_RADII,
        },
        unique_id=f"exit_{entry_id}",
        entry_id=entry_id,
        version=3,
    )


async def _start(hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock) -> None:
    entry.add_to_hass(hass)
    client.async_get_emergencies_by_state = AsyncMock(return_value=_response())
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _poll(
    hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock, response: Response
) -> None:
    client.async_get_emergencies_by_state = AsyncMock(return_value=response)
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()


async def _setup_exit(hass: HomeAssistant, monitored_entry_id: str) -> list[ServiceCall]:
    calls = async_mock_service(hass, "test", "notify")
    config = _automation_from_blueprint(
        "abc_emergency_exited_zone.yaml",
        {"monitored_entry": monitored_entry_id, "notify_device": "test-device"},
        None,
    )
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    return calls


def _message(call: ServiceCall) -> str:
    return " ".join(str(call.data["message"]).split())


@pytest.mark.parametrize("scenario", ["contraction", "withdrawal"])
async def test_exit_from_other_entry_does_not_notify_selected_entry(
    hass: HomeAssistant, scenario: str
) -> None:
    """Two entries exit the same incident; only the selected entry's exit notifies."""
    home = _entry("exit_home", "Home")
    office = _entry("exit_office", "Office")
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        client = client_class.return_value
        await _start(hass, home, client)
        await _start(hass, office, client)
        calls = await _setup_exit(hass, home.entry_id)

        await _poll(hass, home, client, _response(CONTRACTING))
        await _poll(hass, office, client, _response(CONTRACTING))
        after: Response = _response(SHRUNK) if scenario == "contraction" else _response()
        await _poll(hass, office, client, after)
        assert calls == []  # Office exit must not notify Home's blueprint.

        await _poll(hass, home, client, after)

    assert len(calls) == 1
    assert calls[0].data["title"] == TITLE
    assert "Home" in _message(calls[0])
    assert "Office" not in _message(calls[0])


@pytest.mark.parametrize("scenario", ["contraction", "withdrawal"])
async def test_exit_message_describes_containment_without_movement(
    hass: HomeAssistant, scenario: str
) -> None:
    """Stationary contraction and withdrawal use the same accurate containment wording."""
    home = _entry("exit_only", "Home")
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        client = client_class.return_value
        await _start(hass, home, client)
        calls = await _setup_exit(hass, home.entry_id)

        await _poll(hass, home, client, _response(CONTRACTING))
        after: Response = _response(SHRUNK) if scenario == "contraction" else _response()
        await _poll(hass, home, client, after)

    assert len(calls) == 1
    message = _message(calls[0]).lower()
    assert "no longer includes home" in message
    assert "grass fire blue mountains" in message
    assert "does not confirm" in message
    for word in FORBIDDEN_IMPLICATIONS:
        assert word not in message, word


async def test_movement_exit_uses_same_non_movement_wording(hass: HomeAssistant) -> None:
    """A real move out also produces the containment event; wording stays neutral."""
    home = _entry("exit_move", "Home")
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client_class:
        await _start(hass, home, client_class.return_value)
        calls = await _setup_exit(hass, home.entry_id)
        hass.bus.async_fire(
            "abc_emergency_exited_polygon",
            {
                "config_entry_id": home.entry_id,
                "instance_name": "Home",
                "headline": "Grass fire Blue Mountains",
            },
        )
        await hass.async_block_till_done()

    assert len(calls) == 1
    message = _message(calls[0]).lower()
    assert "no longer includes home" in message
    for word in FORBIDDEN_IMPLICATIONS:
        assert word not in message, word


def test_exit_blueprint_declares_config_entry_input() -> None:
    """The blueprint exposes a config entry selector for the monitored entry."""
    document = yaml_util.load_yaml_dict(BLUEPRINTS / "abc_emergency_exited_zone.yaml")
    spec = document["blueprint"]["input"]["monitored_entry"]
    assert spec["selector"]["config_entry"]["integration"] == DOMAIN
