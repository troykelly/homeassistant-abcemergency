"""Entry-scoped "currently covered" condition for the visual editor (#154).

The condition reads only the latest coordinator snapshot and never fetches
the ABC Emergency feed. The class-based condition API is absent on the minimum
supported Home Assistant Core (2024.12.0). When it is missing this module still
imports, defines no condition class and registers no condition, so the
blueprints remain the fallback. Newer Core keeps the class-based path.
"""

from __future__ import annotations

from typing import Literal

import voluptuous as vol
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CONF_PERSON_ENTITY_ID, DOMAIN, INSTANCE_TYPE_PERSON, INSTANCE_TYPE_STATE
from .coordinator import SAME_LOCATION_KM, ABCEmergencyCoordinator
from .helpers import calculate_distance
from .models import CoordinatorData

CONF_CONFIG_ENTRY_ID = "config_entry_id"
CONF_EVENT_TYPE = "event_type"

OPTIONS_SCHEMA: vol.Schema = vol.Schema(
    {
        vol.Required(CONF_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(CONF_EVENT_TYPE): cv.string,
    }
)

try:
    from typing import Unpack

    from homeassistant.exceptions import ConditionErrorMessage
    from homeassistant.helpers.condition import (
        Condition,
        ConditionChecker,
        ConditionCheckParams,
        ConditionConfig,
    )
except ImportError:  # Core without the class-based condition API (e.g. 2024.12.0).
    HAS_CLASS_CONDITION_API: bool = False
else:
    HAS_CLASS_CONDITION_API = True

if HAS_CLASS_CONDITION_API:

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
            self._event_type: str | None = str(event_type) if event_type else None

        def _async_check(self, **kwargs: Unpack[ConditionCheckParams]) -> bool:
            """Read the latest snapshot only; Core 2026.10 calls this on the condition itself."""
            coordinator = self._coordinator()
            data = coordinator.data
            if data is None:
                raise ConditionErrorMessage("currently_covered", "no data snapshot available")
            if not coordinator.last_update_success:
                raise ConditionErrorMessage(
                    "currently_covered", "latest feed update failed; coverage unknown"
                )
            person = self._person_position(data)
            covered = any(
                self._event_type is None or incident.event_type == self._event_type
                for incident in data.containing_incidents
            )
            if not data.location_available or data.instance_type == INSTANCE_TYPE_STATE:
                raise ConditionErrorMessage("currently_covered", "location unavailable")
            # A reported warning stays reported; only its absence needs a position.
            if not covered and person == "lost":
                raise ConditionErrorMessage("currently_covered", "location unavailable")
            # A partial feed or an old position can prove coverage, never its absence.
            if not covered and (data.feed_incomplete or person == "moved"):
                raise ConditionErrorMessage("currently_covered", "coverage unknown")
            return covered

        def _person_position(self, data: CoordinatorData) -> Literal["current", "moved", "lost"]:
            """Compare the monitored person's position now with the snapshot."""
            if data.instance_type != INSTANCE_TYPE_PERSON:
                return "current"
            entry = self._hass.config_entries.async_get_entry(self._entry_id)
            person_id = entry.data.get(CONF_PERSON_ENTITY_ID) if entry is not None else None
            state = self._hass.states.get(person_id) if person_id else None
            if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
                return "lost"
            latitude = state.attributes.get("latitude")
            longitude = state.attributes.get("longitude")
            if (
                latitude is None
                or longitude is None
                or data.current_latitude is None
                or data.current_longitude is None
            ):
                return "lost"
            distance_km = calculate_distance(
                data.current_latitude, data.current_longitude, latitude, longitude
            )
            return "moved" if distance_km > SAME_LOCATION_KM else "current"

        async def async_get_checker(self) -> ConditionChecker:
            """Return the checker for Core before 2026.10, which has no native checker."""
            return self._async_check  # type: ignore[return-value,unused-ignore]

        def _coordinator(self) -> ABCEmergencyCoordinator:
            """Return the entry's coordinator or raise when the entry is not loaded."""
            entries: dict[str, ABCEmergencyCoordinator] = self._hass.data.get(DOMAIN, {})
            coordinator: ABCEmergencyCoordinator | None = entries.get(self._entry_id)
            if coordinator is None:
                raise ConditionErrorMessage("currently_covered", "config entry is not loaded")
            return coordinator


async def async_get_conditions(hass: HomeAssistant) -> dict[str, type[Condition]]:
    """Return the warning conditions offered in the picker; empty without the class API."""
    if not HAS_CLASS_CONDITION_API:
        return {}
    return {"currently_covered": CurrentlyCoveredCondition}
