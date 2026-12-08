"""End-to-end warning automations through the real automation component (#154).

Everything runs through ``automation:`` setup, so the tests follow whatever
trigger and condition API the installed Home Assistant Core calls. Actions only
fire a test bus event; no notification service is involved.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
import yaml
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import condition as condition_helper
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import condition as condition_module
from custom_components.abcemergency import trigger as trigger_module
from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

if not (trigger_module.HAS_CLASS_TRIGGER_API and condition_module.HAS_CLASS_CONDITION_API):
    pytest.skip(
        "class-based trigger/condition API unavailable on this Core", allow_module_level=True
    )

INTEGRATION = Path(__file__).parent.parent / "custom_components" / "abcemergency"
HOME = (-33.8688, 151.2093)
PERSON = "person.test_user"
RAN = "test_automation_ran"


def _square(lat: float, lon: float, half: float) -> list[list[list[float]]]:
    return [
        [
            [lon - half, lat - half],
            [lon + half, lat - half],
            [lon + half, lat + half],
            [lon - half, lat + half],
            [lon - half, lat - half],
        ]
    ]


COVERING = _square(*HOME, 0.05)
AWAY = _square(HOME[0] + 0.2, HOME[1], 0.01)


def _warning(
    incident_id: str,
    polygon: list[list[list[float]]] = COVERING,
    *,
    level: str = "moderate",
    text: str = "Advice",
    hazard: str = "Bushfire",
) -> dict[str, Any]:
    return {
        "id": incident_id,
        "headline": f"Headline {incident_id}",
        "to": f"/emergency/warning/{incident_id}",
        "alertLevelInfoPrepared": {"text": text, "level": level, "style": level},
        "emergencyTimestampPrepared": {
            "date": "2026-12-08T01:00:00+00:00",
            "formattedTime": "12:00:00 pm AEDT",
            "prefix": "Effective from",
            "updatedTime": "2026-12-08T01:00:00+00:00",
        },
        "eventLabelPrepared": {"icon": "fire", "labelText": hazard},
        "cardBody": {"type": hazard, "size": None, "status": "Going", "source": "NSW RFS"},
        "geometry": {"type": "Polygon", "coordinates": polygon},
    }


def _feed(*warnings: dict[str, Any]) -> dict[str, Any]:
    return {"emergencies": list(warnings), "features": []}


class Feed:
    """The mocked ABC feed; tests change ``response`` between polls."""

    def __init__(self, response: dict[str, Any]) -> None:
        self.response: dict[str, Any] | Exception = response

    async def fetch(self, state: str) -> dict[str, Any]:
        if isinstance(self.response, Exception):
            raise self.response
        return self.response if state == "nsw" else _feed()


@pytest.fixture
def feed() -> Any:
    source = Feed(_feed())
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = AsyncMock(side_effect=source.fetch)
        yield source


async def _add_entry(hass: HomeAssistant, entry_id: str, data: dict[str, Any]) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, entry_id=entry_id, unique_id=entry_id, data=data, version=3
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _add_zone(hass: HomeAssistant, entry_id: str) -> MockConfigEntry:
    return await _add_entry(
        hass,
        entry_id,
        {
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: entry_id,
            CONF_LATITUDE: HOME[0],
            CONF_LONGITUDE: HOME[1],
        },
    )


async def _add_person(hass: HomeAssistant) -> MockConfigEntry:
    hass.states.async_set(PERSON, "home", {"latitude": HOME[0], "longitude": HOME[1]})
    return await _add_entry(
        hass,
        "person_entry",
        {
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_PERSON,
            CONF_PERSON_ENTITY_ID: PERSON,
            CONF_PERSON_NAME: "Test User",
        },
    )


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()


def _capture(hass: HomeAssistant) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []

    @callback
    def _record(event: Event) -> None:
        runs.append(dict(event.data))

    hass.bus.async_listen(RAN, _record)
    return runs


def _automation(
    alias: str,
    trigger: str,
    options: dict[str, Any],
    condition: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": alias,
        "alias": alias,
        "mode": "queued",
        "triggers": [{"trigger": f"abcemergency.{trigger}", "options": options}],
        "conditions": condition or [],
        "actions": [
            {
                "event": RAN,
                "event_data": {
                    "automation": alias,
                    "incident_id": "{{ trigger.incident_id }}",
                    "headline": "{{ trigger.headline }}",
                },
            }
        ],
    }


async def _setup_automations(hass: HomeAssistant, *automations: dict[str, Any]) -> None:
    assert await async_setup_component(hass, "automation", {"automation": list(automations)})
    await hass.async_block_till_done()
    for item in automations:
        state = hass.states.get(f"automation.{item['alias']}")
        assert state is not None
        assert state.state == "on", f"{item['alias']} did not load: {state}"


async def test_two_entries_and_two_simultaneous_warnings(hass: HomeAssistant, feed: Feed) -> None:
    first = await _add_zone(hass, "entry_a")
    second = await _add_zone(hass, "entry_b")
    runs = _capture(hass)
    await _setup_automations(
        hass, _automation("only_a", "warning_entered", {"config_entry_id": first.entry_id})
    )

    feed.response = _feed(_warning("one"), _warning("two"))
    await _poll(hass, first)
    await _poll(hass, second)

    assert sorted((r["incident_id"], r["headline"]) for r in runs) == [
        ("one", "Headline one"),
        ("two", "Headline two"),
    ]


async def test_expansion_over_stationary_user_fires_while_already_covered(
    hass: HomeAssistant, feed: Feed
) -> None:
    """A second area growing over the user fires although coverage was already on."""
    feed.response = _feed(_warning("one"), _warning("two", AWAY))
    entry = await _add_person(hass)
    runs = _capture(hass)
    await _setup_automations(
        hass, _automation("entered", "warning_entered", {"config_entry_id": entry.entry_id})
    )

    feed.response = _feed(_warning("one"), _warning("two"))
    await _poll(hass, entry)
    await _poll(hass, entry)

    assert [r["incident_id"] for r in runs] == ["two"]


@pytest.mark.parametrize("hazard", [None, "", "Flood"])
async def test_hazard_option(hass: HomeAssistant, feed: Feed, hazard: str | None) -> None:
    entry = await _add_zone(hass, "entry_a")
    runs = _capture(hass)
    options: dict[str, Any] = {"config_entry_id": entry.entry_id}
    if hazard is not None:
        options["event_type"] = hazard
    await _setup_automations(hass, _automation("filtered", "warning_entered", options))

    feed.response = _feed(_warning("fire"), _warning("water", hazard="Flood"))
    await _poll(hass, entry)

    expected = ["water"] if hazard == "Flood" else ["fire", "water"]
    assert sorted(r["incident_id"] for r in runs) == expected


async def test_escalation_fires_once_and_de_escalation_does_not(
    hass: HomeAssistant, feed: Feed
) -> None:
    feed.response = _feed(_warning("one"))
    entry = await _add_zone(hass, "entry_a")
    runs = _capture(hass)
    await _setup_automations(
        hass, _automation("escalated", "warning_escalated", {"config_entry_id": entry.entry_id})
    )

    feed.response = _feed(_warning("one", level="severe", text="Watch and Act"))
    await _poll(hass, entry)
    feed.response = _feed(_warning("one"))
    await _poll(hass, entry)

    assert [r["headline"] for r in runs] == ["Headline one"]


async def test_gps_and_feed_loss_never_refire(hass: HomeAssistant, feed: Feed) -> None:
    feed.response = _feed(_warning("one", AWAY))
    entry = await _add_person(hass)
    runs = _capture(hass)
    await _setup_automations(
        hass, _automation("entered", "warning_entered", {"config_entry_id": entry.entry_id})
    )
    feed.response = _feed(_warning("one"))
    await _poll(hass, entry)
    assert len(runs) == 1

    hass.states.async_set(PERSON, "unknown", {})
    await _poll(hass, entry)
    hass.states.async_set(PERSON, "home", {"latitude": HOME[0], "longitude": HOME[1]})
    feed.response = ABCEmergencyConnectionError("down")
    await _poll(hass, entry)
    feed.response = _feed(_warning("one"))
    await _poll(hass, entry)

    assert len(runs) == 1


async def test_entry_and_automation_reload_leave_one_callback(
    hass: HomeAssistant, feed: Feed
) -> None:
    entry = await _add_zone(hass, "entry_a")
    runs = _capture(hass)
    config = _automation("entered", "warning_entered", {"config_entry_id": entry.entry_id})
    await _setup_automations(hass, config)

    for _ in range(2):
        assert await hass.config_entries.async_reload(entry.entry_id)
        with patch(
            "homeassistant.config.load_yaml_config_file",
            return_value={"automation": [config]},
        ):
            await hass.services.async_call("automation", "reload", blocking=True)
        await hass.async_block_till_done()

    feed.response = _feed(_warning("one"))
    await _poll(hass, entry)

    assert [r["incident_id"] for r in runs] == ["one"]


async def test_turned_off_automation_detaches(hass: HomeAssistant, feed: Feed) -> None:
    entry = await _add_zone(hass, "entry_a")
    runs = _capture(hass)
    await _setup_automations(
        hass, _automation("entered", "warning_entered", {"config_entry_id": entry.entry_id})
    )
    await hass.services.async_call(
        "automation", "turn_off", {"entity_id": "automation.entered"}, blocking=True
    )

    feed.response = _feed(_warning("one"))
    await _poll(hass, entry)

    assert runs == []


@pytest.mark.parametrize("negated", [False, True])
@pytest.mark.parametrize("loss", [None, "gps", "feed", "unload"])
async def test_currently_covered_condition_and_its_negation(
    hass: HomeAssistant, feed: Feed, negated: bool, loss: str | None
) -> None:
    """Unknown coverage passes neither the condition nor its negation."""
    feed.response = _feed(_warning("one"))
    person = await _add_person(hass)
    other = await _add_zone(hass, "entry_b")
    covered: dict[str, Any] = {
        "condition": "abcemergency.currently_covered",
        "options": {"config_entry_id": person.entry_id},
    }
    runs = _capture(hass)
    await _setup_automations(
        hass,
        _automation(
            "gated",
            "warning_entered",
            {"config_entry_id": other.entry_id},
            [{"condition": "not", "conditions": [covered]} if negated else covered],
        ),
    )

    if loss == "gps":
        hass.states.async_set(PERSON, "unknown", {})
        await _poll(hass, person)
    elif loss == "feed":
        feed.response = ABCEmergencyConnectionError("down")
        await _poll(hass, person)
        feed.response = _feed(_warning("one"))
    elif loss == "unload":
        assert await hass.config_entries.async_unload(person.entry_id)

    feed.response = _feed(_warning("one"), _warning("two"))
    await _poll(hass, other)

    expected = 1 if loss is None and not negated else 0
    assert len(runs) == expected


@pytest.mark.parametrize("kind", ["warning_entered", "warning_escalated"])
async def test_state_entry_is_rejected_by_triggers(
    hass: HomeAssistant, feed: Feed, kind: str
) -> None:
    """A state-wide entry has no monitored point, so it could never fire."""
    entry = await _add_entry(
        hass, "state_entry", {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"}
    )
    assert await async_setup_component(
        hass,
        "automation",
        {"automation": [_automation("never", kind, {"config_entry_id": entry.entry_id})]},
    )
    await hass.async_block_till_done()

    state = hass.states.get("automation.never")
    assert state is None or state.state == "unavailable"


def _translations(name: str) -> dict[str, Any]:
    return json.loads((INTEGRATION / name).read_text())


@pytest.mark.parametrize(
    ("kind", "icon_key", "keys"),
    [
        ("triggers", "trigger", ["warning_entered", "warning_escalated"]),
        ("conditions", "condition", ["currently_covered"]),
    ],
)
def test_editor_has_labels_icons_and_no_target(kind: str, icon_key: str, keys: list[str]) -> None:
    described = yaml.safe_load((INTEGRATION / f"{kind}.yaml").read_text())
    strings = _translations("strings.json")[kind]
    assert _translations("translations/en.json")[kind] == strings
    icons = _translations("icons.json")[kind]
    for key in keys:
        assert "target" not in described[key]
        assert icons[key][icon_key].startswith("mdi:")
        assert set(strings[key]["fields"]) == set(described[key]["fields"])
        for field in strings[key]["fields"].values():
            assert field["name"] and field["description"]
        hazard = described[key]["fields"]["event_type"]["selector"]["select"]
        assert hazard["custom_value"] is True
        assert {"Bushfire", "Flood", "Grass Fire"} <= set(hazard["options"])


async def test_covering_area_with_distant_centroid_still_fires(
    hass: HomeAssistant, feed: Feed
) -> None:
    """#127: containment does not depend on the centroid being inside the radius."""
    entry = await _add_zone(hass, "entry_a")
    runs = _capture(hass)
    await _setup_automations(
        hass, _automation("entered", "warning_entered", {"config_entry_id": entry.entry_id})
    )
    huge = [[[151.0, -34.0], [160.0, -34.0], [160.0, -25.0], [151.0, -25.0], [151.0, -34.0]]]

    feed.response = _feed(_warning("huge", huge))
    await _poll(hass, entry)

    assert [r["incident_id"] for r in runs] == ["huge"]


async def test_hazard_severity_alone_is_not_an_escalation(hass: HomeAssistant, feed: Feed) -> None:
    """#145: only a higher explicitly issued warning level escalates."""
    feed.response = _feed(_warning("one", level="moderate", text=""))
    entry = await _add_zone(hass, "entry_a")
    runs = _capture(hass)
    await _setup_automations(
        hass, _automation("escalated", "warning_escalated", {"config_entry_id": entry.entry_id})
    )

    feed.response = _feed(_warning("one", level="extreme", text=""))
    await _poll(hass, entry)

    assert runs == []


async def test_state_entry_is_rejected_by_condition(hass: HomeAssistant, feed: Feed) -> None:
    """A state-wide entry must not read as "not covered"."""
    entry = await _add_entry(
        hass, "state_entry", {CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"}
    )
    with pytest.raises(vol.Invalid, match="no monitored location"):
        await condition_helper.async_validate_condition_config(
            hass,
            {
                "condition": "abcemergency.currently_covered",
                "options": {"config_entry_id": entry.entry_id},
            },
        )
