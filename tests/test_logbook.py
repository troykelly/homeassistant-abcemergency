"""Tests for native Activity (logbook) descriptions of containment events."""

from __future__ import annotations

from typing import Any

from custom_components.abcemergency import logbook
from custom_components.abcemergency.const import DOMAIN

ENTERED = "abc_emergency_entered_polygon"
EXITED = "abc_emergency_exited_polygon"
SEVERITY = "abc_emergency_containment_severity_changed"
INSIDE = "abc_emergency_inside_polygon"


class _FakeEvent:
    """Stand-in for LazyEventPartialState with a data attribute."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data


def _collect() -> dict[str, Any]:
    """Run async_describe_events and collect the registered describers."""
    registered: dict[str, Any] = {}

    def register(domain: str, event_name: str, describe: Any) -> None:
        registered[event_name] = (domain, describe)

    logbook.async_describe_events(None, register)  # type: ignore[arg-type]
    return registered


def _payload() -> dict[str, Any]:
    return {
        "config_entry_id": "entry-1",
        "instance_name": "Home",
        "instance_type": "zone",
        "incident_id": "inc-1",
        "headline": "Bushfire near Lithgow",
        "event_type": "Bushfire",
        "alert_level": "severe",
        "alert_text": "Watch and Act",
        "latitude": -33.5,
        "longitude": 150.1,
        "monitored_latitude": -33.9,
        "monitored_longitude": 151.2,
    }


def test_entered_exited_and_severity_are_described() -> None:
    """Entry, exit and severity change each get a named, readable entry."""
    registered = _collect()

    assert set(registered) == {ENTERED, EXITED, SEVERITY}
    for event_name in (ENTERED, EXITED, SEVERITY):
        domain, describe = registered[event_name]
        assert domain == DOMAIN
        entry = describe(_FakeEvent(_payload()))
        assert entry["name"] == "Home"
        assert "Bushfire near Lithgow" in entry["message"]


def test_entry_message_names_the_transition() -> None:
    """Each transition word appears so the timeline reads as a change."""
    registered = _collect()
    severity_data = _payload()
    severity_data.update(
        {
            "previous_alert_text": "Advice",
            "new_alert_text": "Watch and Act",
        }
    )
    messages = {
        ENTERED: registered[ENTERED][1](_FakeEvent(_payload()))["message"],
        EXITED: registered[EXITED][1](_FakeEvent(_payload()))["message"],
        SEVERITY: registered[SEVERITY][1](_FakeEvent(severity_data))["message"],
    }

    assert "entered" in messages[ENTERED].lower()
    assert "left" in messages[EXITED].lower()
    assert "Watch and Act" in messages[SEVERITY]


def test_severity_entry_shows_previous_and_new_level() -> None:
    """Severity change names both the previous and the new alert text."""
    registered = _collect()
    data = _payload()
    data.update(
        {
            "previous_alert_text": "Advice",
            "new_alert_text": "Watch and Act",
            "escalated": True,
        }
    )
    message = registered[SEVERITY][1](_FakeEvent(data))["message"]

    assert "Advice" in message
    assert "Watch and Act" in message


def test_entries_never_show_coordinates() -> None:
    """Raw geometry and monitored-person coordinates stay out of the timeline."""
    registered = _collect()
    for event_name in (ENTERED, EXITED, SEVERITY):
        entry = registered[event_name][1](_FakeEvent(_payload()))
        text = f"{entry['name']} {entry['message']}"
        assert "-33" not in text
        assert "151.2" not in text


def test_inside_polygon_is_not_described() -> None:
    """The per-poll inside event never becomes a recurring timeline entry."""
    registered = _collect()

    assert INSIDE not in registered
