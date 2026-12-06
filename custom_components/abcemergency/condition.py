"""Entry-scoped "currently covered" condition for the visual editor (#154).

The condition reads only the latest coordinator snapshot and never fetches
the ABC Emergency feed. It needs the class-based condition API; on Home
Assistant Core versions that lack it the module cannot import, so no
condition is registered and the blueprints remain the fallback.
"""

from __future__ import annotations

from typing import Unpack

import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConditionErrorMessage
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.condition import (
    Condition,
    ConditionChecker,
    ConditionCheckParams,
    ConditionConfig,
)
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .coordinator import ABCEmergencyCoordinator

CONF_CONFIG_ENTRY_ID = "config_entry_id"
CONF_EVENT_TYPE = "event_type"

OPTIONS_SCHEMA: vol.Schema = vol.Schema(
    {
        vol.Required(CONF_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(CONF_EVENT_TYPE): cv.string,
    }
)


class CurrentlyCoveredCondition(Condition):
    """True while the selected entry's latest snapshot covers the location."""

    @classmethod
    async def async_validate_config(cls, hass: HomeAssistant, config: ConfigType) -> ConfigType:
        """Validate the entry and optional hazard options."""
        return {**config, "options": OPTIONS_SCHEMA(config.get("options") or {})}

    def __init__(self, hass: HomeAssistant, config: ConditionConfig) -> None:
        """Store the selected entry and hazard."""
        super().__init__(hass, config)
        options = config.options or {}
        self._entry_id: str = str(options[CONF_CONFIG_ENTRY_ID])
        event_type = options.get(CONF_EVENT_TYPE)
        self._event_type: str | None = str(event_type) if event_type is not None else None

    async def async_get_checker(self) -> ConditionChecker:
        """Return a checker that reads the latest snapshot only."""

        def _check(**kwargs: Unpack[ConditionCheckParams]) -> bool:
            coordinator = self._coordinator()
            data = coordinator.data
            if data is None:
                raise ConditionErrorMessage("currently_covered", "no data snapshot available")
            if not coordinator.last_update_success:
                raise ConditionErrorMessage(
                    "currently_covered", "latest feed update failed; coverage unknown"
                )
            if not data.location_available:
                raise ConditionErrorMessage("currently_covered", "location unavailable")
            return any(
                self._event_type is None or incident.event_type == self._event_type
                for incident in data.containing_incidents
            )

        return _check

    def _coordinator(self) -> ABCEmergencyCoordinator:
        """Return the entry's coordinator or raise when the entry is not loaded."""
        entries: dict[str, ABCEmergencyCoordinator] = self._hass.data.get(DOMAIN, {})
        coordinator: ABCEmergencyCoordinator | None = entries.get(self._entry_id)
        if coordinator is None:
            raise ConditionErrorMessage("currently_covered", "config entry is not loaded")
        return coordinator


async def async_get_conditions(hass: HomeAssistant) -> dict[str, type[Condition]]:
    """Return the warning conditions offered in the picker."""
    return {"currently_covered": CurrentlyCoveredCondition}
