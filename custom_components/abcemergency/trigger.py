"""Entry-scoped warning triggers for the visual automation editor (#154).

The module needs the class-based trigger API. Home Assistant Core versions
that lack it cannot import this module, so Core registers no triggers from
this integration and the blueprints remain the fallback.
"""

from __future__ import annotations

from typing import ClassVar

import voluptuous as vol
from homeassistant.const import CONF_OPTIONS
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.trigger import (
    Trigger,
    TriggerActionRunner,
    TriggerConfig,
)
from homeassistant.helpers.typing import ConfigType

EVENT_ENTERED_POLYGON = "abc_emergency_entered_polygon"
EVENT_CONTAINMENT_SEVERITY_CHANGED = "abc_emergency_containment_severity_changed"

CONF_CONFIG_ENTRY_ID = "config_entry_id"
CONF_EVENT_TYPE = "event_type"

OPTIONS_SCHEMA: vol.Schema = vol.Schema(
    {
        vol.Required(CONF_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(CONF_EVENT_TYPE): cv.string,
    }
)


class _WarningTrigger(Trigger):
    """Fire on one bus event for one ABC Emergency entry."""

    _event_name: ClassVar[str] = ""
    _require_escalation: ClassVar[bool] = False

    @classmethod
    async def async_validate_config(cls, hass: HomeAssistant, config: ConfigType) -> ConfigType:
        """Validate the entry and optional hazard options."""
        return {**config, CONF_OPTIONS: OPTIONS_SCHEMA(config[CONF_OPTIONS])}

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        """Store the selected entry and hazard."""
        super().__init__(hass, config)
        options = config.options or {}
        self._entry_id: str = str(options[CONF_CONFIG_ENTRY_ID])
        event_type = options.get(CONF_EVENT_TYPE)
        self._event_type: str | None = str(event_type) if event_type is not None else None

    async def async_attach_runner(self, run_action: TriggerActionRunner) -> CALLBACK_TYPE:
        """Listen on the bus and run the action for each matching event."""

        @callback
        def _handle(event: Event[dict[str, object]]) -> None:
            data = event.data
            if data.get(CONF_CONFIG_ENTRY_ID) != self._entry_id:
                return
            if self._event_type is not None and data.get(CONF_EVENT_TYPE) != self._event_type:
                return
            if self._require_escalation and data.get("escalated") is not True:
                return
            run_action(dict(data), f"ABC Emergency {self._event_name}")

        remove: CALLBACK_TYPE = self._hass.bus.async_listen(self._event_name, _handle)
        return remove


class WarningEnteredTrigger(_WarningTrigger):
    """Fires when a warning area starts covering the selected location."""

    _event_name: ClassVar[str] = EVENT_ENTERED_POLYGON


class WarningEscalatedTrigger(_WarningTrigger):
    """Fires when a warning covering the selected location escalates."""

    _event_name: ClassVar[str] = EVENT_CONTAINMENT_SEVERITY_CHANGED
    _require_escalation: ClassVar[bool] = True


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """Return the warning triggers offered in the picker."""
    return {
        "warning_entered": WarningEnteredTrigger,
        "warning_escalated": WarningEscalatedTrigger,
    }
