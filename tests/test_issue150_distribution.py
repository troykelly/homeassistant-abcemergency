"""Regression checks for the native warning distribution recipe (#150)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import yaml

from custom_components.abcemergency.coordinator import CoordinatorData
from custom_components.abcemergency.models import EmergencyIncident
from custom_components.abcemergency.sensor import COMMON_SENSOR_DESCRIPTIONS

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/cards/warning_distribution_card.yaml"
PREFIX = "sensor.abc_emergency_your_zone_"
TIERS = {
    "emergency_warnings": "Emergency Warning",
    "watch_and_acts": "Watch and Act",
    "advices": "Advice",
}


def test_distribution_uses_guarded_native_warning_counts(
    mock_incident_bushfire: EmergencyIncident,
) -> None:
    """Show 1/1/2, not seven, with persistent readable sensor rows."""
    levels = [
        ("extreme", "Emergency Warning"),
        ("severe", "Watch and Act"),
        ("moderate", "Advice"),
        ("moderate", "Advice"),
        ("minor", ""),
        ("minor", ""),
        ("minor", ""),
    ]
    data = CoordinatorData(
        incidents=[
            replace(
                mock_incident_bushfire, id=str(i), alert_level=level, official_warning_tier=tier
            )
            for i, (level, tier) in enumerate(levels)
        ]
    )
    values = {
        PREFIX + d.key: d.value_fn(data) for d in COMMON_SENSOR_DESCRIPTIONS if d.key in TIERS
    }
    assert [values[PREFIX + key] for key in TIERS] == [1, 1, 2]

    assert EXAMPLE.is_file(), "Publish the guarded native Distribution card example"
    stack = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    assert stack["type"] == "vertical-stack"
    expected_rows = [{"entity": PREFIX + key, "name": name} for key, name in TIERS.items()]
    (rows,) = (card for card in stack["cards"] if card["type"] == "entities")
    assert [{k: row[k] for k in ("entity", "name")} for row in rows["entities"]] == expected_rows
    (guarded,) = (card for card in stack["cards"] if card["type"] == "conditional")
    instructions, chart = guarded["card"]["cards"]
    assert instructions["type"] == "markdown"
    assert "sensor details" in instructions["content"]
    assert "legend" in instructions["content"]
    assert "hides" in instructions["content"]
    assert "reload" in instructions["content"]
    assert chart["type"] == "distribution"
    assert [{k: row[k] for k in ("entity", "name")} for row in chart["entities"]] == expected_rows
    assert [row["color"] for row in chart["entities"]] == ["red", "orange", "yellow"]
    assert [values[row["entity"]] for row in chart["entities"]] == [1, 1, 2]

    checks = guarded["conditions"]
    assert {"condition": "state", "entity": PREFIX + "data_check", "state": "complete"} in checks
    for key in values:
        assert {"condition": "numeric_state", "entity": key, "above": -1} in checks
    assert {
        "condition": "or",
        "conditions": [
            {"condition": "numeric_state", "entity": PREFIX + key, "above": 0} for key in TIERS
        ],
    } in checks
