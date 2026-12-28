"""Synthetic #285 proof; no ABC Emergency options flow or delivery is enrolled."""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig


@pytest.mark.parametrize("remove_destination", [False, True], ids=["current", "stale"])
async def test_destination_must_still_exist_at_save(
    hass: HomeAssistant, remove_destination: bool
) -> None:
    """A selector snapshot alone accepts a service removed before save."""
    service = "issue285_synthetic_destination"
    handler = Mock()
    hass.services.async_register("notify", service, handler)
    selector = SelectSelector(SelectSelectorConfig(options=[service]))
    if remove_destination:
        hass.services.async_remove("notify", service)

    # The native selector validates against its original list, not the registry.
    selected = selector(service)
    assert selected == service
    save = Mock()
    if hass.services.has_service("notify", selected):
        save(selected)

    if remove_destination:
        save.assert_not_called()
    else:
        save.assert_called_once_with(service)
    handler.assert_not_called()
