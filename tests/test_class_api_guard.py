"""Import guard for the class-based trigger and condition API (#154).

Home Assistant Core 2024.12.0, the declared minimum, lacks the class-based
Trigger and Condition API. The modules must still import there and register
nothing, so the blueprints remain the fallback.
"""

from __future__ import annotations

import importlib
import sys
import types
from unittest.mock import patch

from homeassistant.core import HomeAssistant

TRIGGER_MODULE = "custom_components.abcemergency.trigger"
CONDITION_MODULE = "custom_components.abcemergency.condition"


def _stub_without_class_api(module_name: str) -> types.ModuleType:
    """Return a stand-in helper module that lacks the class-based API."""
    return types.ModuleType(module_name)


async def test_trigger_module_imports_without_class_api(hass: HomeAssistant) -> None:
    """Without the class-based Trigger API, the module loads and registers no trigger."""
    stub = _stub_without_class_api("homeassistant.helpers.trigger")
    with patch.dict(sys.modules, {"homeassistant.helpers.trigger": stub}):
        sys.modules.pop(TRIGGER_MODULE, None)
        module = importlib.import_module(TRIGGER_MODULE)
        triggers = await module.async_get_triggers(hass)
    assert triggers == {}


async def test_condition_module_imports_without_class_api(hass: HomeAssistant) -> None:
    """Without the class-based Condition API, the module loads and registers no condition."""
    stub = _stub_without_class_api("homeassistant.helpers.condition")
    with patch.dict(sys.modules, {"homeassistant.helpers.condition": stub}):
        sys.modules.pop(CONDITION_MODULE, None)
        module = importlib.import_module(CONDITION_MODULE)
        conditions = await module.async_get_conditions(hass)
    assert conditions == {}
