"""Prove the Exited Zone blueprint trace default and native override (#276)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import voluptuous as vol
from homeassistant.components.trace.util import async_get_trace, async_list_traces
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import template
from homeassistant.helpers.json import ExtendedJSONEncoder
from homeassistant.setup import async_setup_component

BLUEPRINT = "abc_emergency_exited_zone.yaml"
EVENT = "abc_emergency_exited_polygon"
DEVICE = "synthetic-mobile-device"
ENTRY = "synthetic-selected-entry"


def _exit_event(entry: str, label: str) -> dict[str, object]:
    return {
        "config_entry_id": entry,
        "instance_name": f"Synthetic {label} Person",
        "location_name": f"Synthetic {label} Location Label",
        "instance_type": "person",
        "incident_id": f"synthetic-{label}-incident",
        "headline": f"Synthetic {label} Headline",
        "event_type": "flood",
        "alert_level": "moderate",
        "alert_text": "Advice",
        "monitored_latitude": None,
        "monitored_longitude": None,
        "latitude": None,
        "longitude": None,
    }


async def test_exit_blueprint_default_and_override(hass: HomeAssistant) -> None:
    """Only opt-in traces retain matching exit payloads; actions stay identical."""
    source = Path(__file__).resolve().parents[1] / "blueprints" / "automation" / BLUEPRINT
    relative = f"synthetic/{BLUEPRINT}"
    destination = Path(hass.config.path("blueprints", "automation", relative))
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(source.read_bytes())
    reference = {"path": relative, "input": {"monitored_entry": ENTRY, "notify_device": DEVICE}}
    private = {"id": "exit_private", "alias": "Exit Private", "use_blueprint": reference}
    debug = {
        "id": "exit_debug",
        "alias": "Exit Debug",
        "use_blueprint": reference,
        "trace": {"stored_traces": 1},
    }
    calls: list[ServiceCall] = []

    async def notify(call: ServiceCall) -> None:
        calls.append(call)

    async def fake_mobile(
        core: HomeAssistant,
        action: Mapping[str, object],
        variables: dict[str, object],
        context: Context | None,
    ) -> None:
        assert action["device_id"] == DEVICE
        payload = {
            key: template.render_complex(action[key], variables) for key in ("title", "message")
        }
        await core.services.async_call(
            "notify", "synthetic_exit", payload, blocking=True, context=context
        )

    # Stub only the mobile platform and device lookup, not blueprint loading,
    # validation, event/trace handling, or the device-action dispatcher.
    adapter = SimpleNamespace(
        ACTION_SCHEMA=cv.DEVICE_ACTION_BASE_SCHEMA.extend(
            {
                vol.Required("type"): "notify",
                vol.Required("message"): cv.template,
                vol.Optional("title"): cv.template,
                vol.Optional("data"): cv.template_complex,
            }
        ),
        async_call_action_from_config=fake_mobile,
    )
    registry = dr.async_get(hass)
    lookup = registry.async_get

    def get_device(device_id: str, **filters: bool) -> object:
        # Newer Core versions pass device-kind filters during action validation.
        return object() if device_id == DEVICE else lookup(device_id, **filters)

    hass.services.async_register("notify", "synthetic_exit", notify)
    with (
        patch(
            "homeassistant.components.device_automation.helpers.async_get_device_automation_platform",
            AsyncMock(return_value=adapter),
        ),
        patch(
            "homeassistant.components.device_automation.action.async_get_device_automation_platform",
            AsyncMock(return_value=adapter),
        ),
        patch.object(registry, "async_get", side_effect=get_device),
    ):
        assert await async_setup_component(hass, "automation", {"automation": [private, debug]})
        await hass.async_block_till_done()
        for key in ("automation.exit_private", "automation.exit_debug"):
            state = hass.states.get(key)
            assert state is not None and state.state == "on"

        hass.bus.async_fire(EVENT, _exit_event("synthetic-foreign-entry", "Foreign"))
        await hass.async_block_till_done()
        assert not calls
        assert not await async_list_traces(hass, "automation", "automation.exit_private")
        assert not await async_list_traces(hass, "automation", "automation.exit_debug")

        matching = _exit_event(ENTRY, "Selected")
        hass.bus.async_fire(EVENT, matching)
        await hass.async_block_till_done()

    first, second = calls
    assert {call.context.id for call in calls} == {
        state.context.id for state in hass.states.async_all("automation")
    }
    assert first.context.id != second.context.id
    assert first.data == second.data
    assert first.data["title"] == "No Longer Contained"
    assert (
        "Synthetic Selected Person is no longer contained by: Synthetic Selected Headline"
        in first.data["message"]
    )
    assert "assuming anyone moved" in first.data["message"]
    assert "Synthetic Selected Location Label" not in first.data["message"]
    assert "synthetic-Selected-incident" not in first.data["message"]
    (trace,) = await async_list_traces(hass, "automation", "automation.exit_debug")
    record = await async_get_trace(hass, "automation.exit_debug", trace["run_id"])
    steps = json.loads(json.dumps(record["trace"], cls=ExtendedJSONEncoder))
    trigger = steps["trigger/0"][0]["changed_variables"]["trigger"]
    assert trigger["event"]["event_type"] == EVENT
    assert trigger["event"]["data"] == matching
    assert not await async_list_traces(hass, "automation", "automation.exit_private")
