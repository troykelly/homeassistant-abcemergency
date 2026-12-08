"""Tests for the highest alert level enum sensor contract (issue #149)."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components.sensor import SensorDeviceClass

from custom_components.abcemergency.const import AlertLevel
from custom_components.abcemergency.models import CoordinatorData
from custom_components.abcemergency.sensor import (
    COMMON_SENSOR_DESCRIPTIONS,
    ABCEmergencySensorEntityDescription,
)

COMPONENT_DIR = Path(__file__).parents[1] / "custom_components" / "abcemergency"

# Machine states stay unchanged so existing templates and automations keep working.
EXPECTED_OPTIONS: list[str] = [
    "none",
    AlertLevel.INFORMATION,
    AlertLevel.ADVICE,
    AlertLevel.WATCH_AND_ACT,
    AlertLevel.EMERGENCY,
    AlertLevel.UNKNOWN,
]

EXPECTED_LABELS: dict[str, str] = {
    "none": "No alert",
    AlertLevel.INFORMATION: "Information",
    AlertLevel.ADVICE: "Advice",
    AlertLevel.WATCH_AND_ACT: "Watch and Act",
    AlertLevel.EMERGENCY: "Emergency Warning",
    AlertLevel.UNKNOWN: "Unknown",
}


def _description() -> ABCEmergencySensorEntityDescription:
    """Return the highest alert level sensor description."""
    return next(d for d in COMMON_SENSOR_DESCRIPTIONS if d.key == "highest_alert_level")


def test_highest_alert_level_is_enum_sensor() -> None:
    """The sensor declares the finite set of states as an ENUM."""
    desc = _description()
    assert desc.device_class is SensorDeviceClass.ENUM
    assert desc.options == EXPECTED_OPTIONS


def test_every_supported_value_is_a_declared_option() -> None:
    """Every value the sensor can emit is a declared enum option."""
    desc = _description()
    for level in (
        AlertLevel.EMERGENCY,
        AlertLevel.WATCH_AND_ACT,
        AlertLevel.ADVICE,
        AlertLevel.INFORMATION,
    ):
        assert desc.value_fn(CoordinatorData(highest_alert_level=level)) in EXPECTED_OPTIONS
    assert desc.value_fn(CoordinatorData(highest_alert_level="")) == "none"


def test_english_translations_label_every_option() -> None:
    """strings.json and en.json give a human label for every enum state."""
    for name in ("strings.json", "translations/en.json"):
        payload = json.loads((COMPONENT_DIR / name).read_text(encoding="utf-8"))
        states = payload["entity"]["sensor"]["highest_alert_level"]["state"]
        assert states == EXPECTED_LABELS, name


def test_unknown_upstream_level_is_unknown_not_none() -> None:
    """A non-empty feed whose levels are all unknown must not report No alert."""
    desc = _description()
    assert (
        desc.value_fn(CoordinatorData(highest_alert_level=AlertLevel.UNKNOWN)) == AlertLevel.UNKNOWN
    )
    assert desc.value_fn(CoordinatorData(highest_alert_level="")) == "none"


def test_unknown_is_a_declared_option_and_labelled() -> None:
    """The unknown state is a declared enum option with an English label."""
    desc = _description()
    assert AlertLevel.UNKNOWN in (desc.options or [])
    for name in ("strings.json", "translations/en.json"):
        payload = json.loads((COMPONENT_DIR / name).read_text(encoding="utf-8"))
        states = payload["entity"]["sensor"]["highest_alert_level"]["state"]
        assert states["unknown"] == "Unknown", name


def test_unavailable_location_keeps_sensor_unavailable() -> None:
    """A lost monitored location makes the sensor unavailable, not none or unknown."""
    from dataclasses import replace
    from unittest.mock import MagicMock

    from custom_components.abcemergency.sensor import ABCEmergencySensor

    coordinator = MagicMock()
    coordinator.last_update_success = True
    coordinator.data = replace(CoordinatorData(highest_alert_level=""), location_available=False)
    entry = MagicMock()
    entry.entry_id = "entry"
    entry.data = {}
    sensor = ABCEmergencySensor(coordinator, entry, _description())
    assert sensor.available is False
