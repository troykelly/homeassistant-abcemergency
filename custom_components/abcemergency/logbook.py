"""Native Activity (logbook) descriptions for ABC Emergency containment events."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

ENTERED_EVENT = "abc_emergency_entered_polygon"
EXITED_EVENT = "abc_emergency_exited_polygon"
SEVERITY_EVENT = "abc_emergency_containment_severity_changed"


def _describe_entered(event: Any) -> dict[str, str]:
    """Describe a containment entry for the Activity timeline."""
    data: dict[str, Any] = event.data
    return {
        "name": str(data.get("instance_name") or "ABC Emergency"),
        "message": f"entered {data.get('event_type')}: {data.get('headline')} "
        f"({data.get('alert_text') or 'Information'})",
    }


def _describe_exited(event: Any) -> dict[str, str]:
    """Describe a containment exit for the Activity timeline."""
    data: dict[str, Any] = event.data
    return {
        "name": str(data.get("instance_name") or "ABC Emergency"),
        "message": f"left {data.get('event_type')}: {data.get('headline')}",
    }


def _describe_severity(event: Any) -> dict[str, str]:
    """Describe an alert level change for the Activity timeline."""
    data: dict[str, Any] = event.data
    previous = data.get("previous_alert_text") or "Information"
    new = data.get("new_alert_text") or "Information"
    return {
        "name": str(data.get("instance_name") or "ABC Emergency"),
        "message": f"{data.get('headline')}: {previous} to {new}",
    }


def async_describe_events(
    hass: HomeAssistant | None,
    async_describe_event: Callable[[str, str, Callable[[Any], dict[str, str]]], None],
) -> None:
    """Register the containment events with Home Assistant logbook."""
    async_describe_event(DOMAIN, ENTERED_EVENT, _describe_entered)
    async_describe_event(DOMAIN, EXITED_EVENT, _describe_exited)
    async_describe_event(DOMAIN, SEVERITY_EVENT, _describe_severity)
