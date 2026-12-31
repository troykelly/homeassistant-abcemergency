"""Tests for entry-scoped warning triggers and the currently-covered condition (#154)."""

from __future__ import annotations

import json
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import voluptuous as vol
import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.typing import ConfigType
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.abcemergency import condition as condition_module
from custom_components.abcemergency import trigger as trigger_module

if not (trigger_module.HAS_CLASS_TRIGGER_API and condition_module.HAS_CLASS_CONDITION_API):
    # Core 2024.12.0 (the declared minimum) lacks the class-based API; the guard test covers it.
    pytest.skip(
        "class-based trigger/condition API unavailable on this Core", allow_module_level=True
    )

from homeassistant.exceptions import ConditionErrorMessage
from homeassistant.helpers.condition import Condition, ConditionConfig
from homeassistant.helpers.trigger import Trigger, TriggerConfig

from custom_components.abcemergency.const import DOMAIN
from custom_components.abcemergency.device import (
    async_get_or_create_entry_device,
    device_info_for_entry,
)
from custom_components.abcemergency.models import CoordinatorData, EmergencyIncident

ENTERED_EVENT = "abc_emergency_entered_polygon"
SEVERITY_EVENT = "abc_emergency_containment_severity_changed"


def _event_payload(
    entry_id: str,
    incident_id: str,
    event_type: str = "Bushfire",
    escalated: bool = True,
) -> dict[str, object]:
    """Build a containment event payload shaped like the coordinator's events."""
    return {
        "config_entry_id": entry_id,
        "incident_id": incident_id,
        "headline": f"Headline {incident_id}",
        "event_type": event_type,
        "alert_level": "severe",
        "alert_text": "Watch and Act",
        "previous_alert_level": "moderate",
        "previous_alert_text": "Advice",
        "new_alert_level": "severe",
        "new_alert_text": "Watch and Act",
        "escalated": escalated,
    }


async def _attach(
    hass: HomeAssistant,
    trigger_key: str,
    options: dict[str, object],
) -> tuple[MagicMock, Callable[[], None]]:
    """Attach a warning trigger and return its run mock and remove callback."""
    triggers = await trigger_module.async_get_triggers(hass)
    trigger_cls = triggers[trigger_key]
    instance = trigger_cls(hass, TriggerConfig(key=trigger_key, options=options))
    run_action = MagicMock()
    remove = await instance.async_attach_runner(run_action, None)
    return run_action, remove


@pytest.fixture
def location_entry(hass: HomeAssistant) -> None:
    """Register the legacy Zone ID used by the validation tests."""
    MockConfigEntry(domain=DOMAIN, entry_id="entry-a", data={"instance_type": "zone"}).add_to_hass(
        hass
    )


@pytest.mark.parametrize("key", ["warning_entered", "warning_escalated", "currently_covered"])
@pytest.mark.parametrize(
    "domain, mode", [(DOMAIN, "state"), ("other", "zone"), (DOMAIN, "unknown")]
)
async def test_reject_non_location(hass: HomeAssistant, key: str, domain: str, mode: str) -> None:
    """A forged location must not validate, even with an ABC device identifier."""
    entry = MockConfigEntry(domain=domain, data={"instance_type": mode})
    entry.add_to_hass(hass)
    device = async_get_or_create_entry_device(hass, entry)
    operations: dict[str, type[Trigger] | type[Condition]] = {
        **await trigger_module.async_get_triggers(hass),
        **await condition_module.async_get_conditions(hass),
    }
    options = {"monitored_location_device_id": device.id}
    with pytest.raises(vol.Invalid, match="Zone or Person"):
        await operations[key].async_validate_config(hass, {"options": options})
    if domain != DOMAIN or mode != "state":
        with pytest.raises(vol.Invalid, match="Zone or Person"):
            await operations[key].async_validate_config(
                hass, {"options": {"config_entry_id": entry.entry_id}}
            )


async def test_reject_stale_or_foreign_device(hass: HomeAssistant) -> None:
    """A deleted device or one with a foreign registry identifier is not eligible."""
    entry = MockConfigEntry(domain=DOMAIN, data={"instance_type": "zone"})
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("other", entry.entry_id)}
    )
    operation = (await trigger_module.async_get_triggers(hass))["warning_entered"]
    for device_id in (device.id, "missing-device"):
        with pytest.raises(vol.Invalid, match="Zone or Person"):
            await operation.async_validate_config(
                hass, {"options": {"monitored_location_device_id": device_id}}
            )


@pytest.mark.parametrize("mode", ["zone", "person"])
async def test_location_round_trip(hass: HomeAssistant, mode: str) -> None:
    """Device and legacy options retain identity on all three operations."""
    entry = MockConfigEntry(domain=DOMAIN, data={"instance_type": mode})
    entry.add_to_hass(hass)
    device = async_get_or_create_entry_device(hass, entry)
    operations: dict[str, type[Trigger] | type[Condition]] = {
        **await trigger_module.async_get_triggers(hass),
        **await condition_module.async_get_conditions(hass),
    }
    for key, operation in operations.items():
        for options in (
            {"config_entry_id": entry.entry_id},
            {"monitored_location_device_id": device.id},
        ):
            config: ConfigType = {"options": options, "target": {"device_id": ["saved-target"]}}
            assert await operation.async_validate_config(hass, config) == config
            if key == "currently_covered":
                config["condition"] = f"{DOMAIN}.{key}"
            else:
                config["platform"] = f"{DOMAIN}.{key}"
            saved = deepcopy(config)
            assert await operation.async_validate_complete_config(hass, config) == saved
            assert config == saved
            instance = (
                operation(hass, ConditionConfig(options=options))
                if issubclass(operation, Condition)
                else operation(hass, TriggerConfig(key=key, options=options))
            )
            assert vars(instance)["_entry_id"] == entry.entry_id
    assert (
        device.model_id
        == device_info_for_entry(entry)["model_id"]
        == "abc_emergency_monitored_point"
    )


@pytest.mark.parametrize("mode", ["deleted", "state"])
@pytest.mark.parametrize("key", ["warning_entered", "warning_escalated", "currently_covered"])
async def test_obsolete_legacy_location_keeps_automation_enabled(
    hass: HomeAssistant, mode: str, key: str
) -> None:
    """Keep saved targets and unrelated triggers; never act on an obsolete location."""
    entry_id = "obsolete-entry"
    if mode == "state":
        MockConfigEntry(
            domain=DOMAIN, entry_id=entry_id, data={"instance_type": "state"}
        ).add_to_hass(hass)
    unrelated_event = "test_unrelated_trigger"
    triggers: list[ConfigType] = [{"trigger": "event", "event_type": unrelated_event}]
    conditions: list[ConfigType] = []
    options = {"config_entry_id": entry_id}
    target = {"device_id": ["saved-target"]}
    if key == "currently_covered":
        # A coordinator left over from before the change is not proof of no coverage.
        hass.data[DOMAIN] = {entry_id: _coordinator(_snapshot([]))}
        conditions.append(
            {
                "condition": "not",
                "conditions": [
                    {"condition": f"{DOMAIN}.{key}", "options": options, "target": target}
                ],
            }
        )
    else:
        triggers.append({"trigger": f"{DOMAIN}.{key}", "options": options, "target": target})
    config = {
        "id": "saved_mixed",
        "alias": "Saved mixed",
        "triggers": triggers,
        "conditions": conditions,
        "actions": [{"action": "test.notify"}],
    }
    saved = deepcopy(config)
    calls = async_mock_service(hass, "test", "notify")
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()

    assert (state := hass.states.get("automation.saved_mixed")) is not None
    assert state.state == "on"
    assert config == saved
    for event in (ENTERED_EVENT, SEVERITY_EVENT):
        hass.bus.async_fire(event, _event_payload(entry_id, "obsolete-warning"))
    await hass.async_block_till_done()
    assert not calls

    hass.bus.async_fire(unrelated_event)
    await hass.async_block_till_done()
    assert len(calls) == (0 if conditions else 1)


def test_selector_metadata() -> None:
    """Use the native point filter and translated field help."""
    root = Path(trigger_module.__file__).parent
    strings = json.loads((root / "translations/en.json").read_text())
    for platform in ("triggers", "conditions"):
        for key, form in yaml.safe_load((root / f"{platform}.yaml").read_text()).items():
            assert "target" not in form  # The option is a location, not an HA target.
            assert "ABC Emergency" in strings[platform][key]["description"]
            fields = form["fields"]
            assert set(fields) == {"monitored_location_device_id", "event_type"}
            assert fields["monitored_location_device_id"]["selector"]["device"]["filter"] == [
                {"integration": DOMAIN, "model_id": "abc_emergency_monitored_point"}
            ]
            for field in fields:
                assert strings[platform][key]["fields"][field]["description"]


@pytest.mark.usefixtures("location_entry")
class TestWarningTriggerRegistration:
    """The picker must offer exactly the two warning triggers."""

    async def test_lists_entered_and_escalated_triggers(self, hass: HomeAssistant) -> None:
        triggers = await trigger_module.async_get_triggers(hass)
        assert set(triggers) == {"warning_entered", "warning_escalated"}

    async def test_options_require_config_entry_id(self, hass: HomeAssistant) -> None:
        trigger_cls = (await trigger_module.async_get_triggers(hass))["warning_entered"]
        with pytest.raises(vol.Invalid):
            await trigger_cls.async_validate_config(hass, {"options": {}})

    @pytest.mark.parametrize("key", ["warning_entered", "warning_escalated"])
    async def test_omitted_options_report_missing_entry(
        self, hass: HomeAssistant, key: str
    ) -> None:
        """Core hands us no options key for a trigger without an entry selection."""
        trigger_cls = (await trigger_module.async_get_triggers(hass))[key]
        config = {"platform": f"abcemergency.{key}", "id": "synthetic"}
        with pytest.raises(vol.Invalid, match="config_entry_id"):
            await trigger_cls.async_validate_complete_config(hass, config)
        options = {"config_entry_id": "entry-a", "event_type": ""}
        valid = await trigger_cls.async_validate_complete_config(
            hass, {**config, "options": options}
        )
        assert valid["options"] == options and valid["id"] == "synthetic"

    async def test_options_accept_entry_and_optional_hazard(self, hass: HomeAssistant) -> None:
        trigger_cls = (await trigger_module.async_get_triggers(hass))["warning_entered"]
        validated = await trigger_cls.async_validate_config(
            hass, {"options": {"config_entry_id": "entry-a", "event_type": "Bushfire"}}
        )
        assert validated["options"] == {"config_entry_id": "entry-a", "event_type": "Bushfire"}


@pytest.mark.usefixtures("location_entry")
class TestCurrentlyCoveredRegistration:
    """The picker must offer the currently-covered condition with validated options."""

    async def test_lists_currently_covered_condition(self, hass: HomeAssistant) -> None:
        conditions = await condition_module.async_get_conditions(hass)
        assert set(conditions) == {"currently_covered"}

    async def test_options_accept_entry_and_optional_hazard(self, hass: HomeAssistant) -> None:
        condition_cls = (await condition_module.async_get_conditions(hass))["currently_covered"]
        validated = await condition_cls.async_validate_config(
            hass, {"options": {"config_entry_id": "entry-a", "event_type": "Bushfire"}}
        )
        assert validated["options"] == {"config_entry_id": "entry-a", "event_type": "Bushfire"}


@pytest.mark.usefixtures("location_entry")
class TestWarningEnteredTrigger:
    """Entered trigger fires only for the selected entry and hazard."""

    async def test_fires_for_selected_entry_with_incident_payload(
        self, hass: HomeAssistant
    ) -> None:
        run_action, remove = await _attach(hass, "warning_entered", {"config_entry_id": "entry-a"})
        hass.bus.async_fire(ENTERED_EVENT, _event_payload("entry-a", "inc-1"))
        await hass.async_block_till_done()
        remove()

        run_action.assert_called_once()
        payload = run_action.call_args.args[0]
        assert payload["incident_id"] == "inc-1"
        assert payload["headline"] == "Headline inc-1"
        assert payload["alert_text"] == "Watch and Act"

    async def test_ignores_other_entry(self, hass: HomeAssistant) -> None:
        run_action, remove = await _attach(hass, "warning_entered", {"config_entry_id": "entry-a"})
        hass.bus.async_fire(ENTERED_EVENT, _event_payload("entry-b", "inc-1"))
        await hass.async_block_till_done()
        remove()

        run_action.assert_not_called()

    async def test_hazard_filter_excludes_other_hazards(self, hass: HomeAssistant) -> None:
        run_action, remove = await _attach(
            hass,
            "warning_entered",
            {"config_entry_id": "entry-a", "event_type": "Flood"},
        )
        hass.bus.async_fire(ENTERED_EVENT, _event_payload("entry-a", "inc-1", "Bushfire"))
        hass.bus.async_fire(ENTERED_EVENT, _event_payload("entry-a", "inc-2", "Flood"))
        await hass.async_block_till_done()
        remove()

        run_action.assert_called_once()
        assert run_action.call_args.args[0]["incident_id"] == "inc-2"

    async def test_two_simultaneous_warnings_each_fire(self, hass: HomeAssistant) -> None:
        run_action, remove = await _attach(hass, "warning_entered", {"config_entry_id": "entry-a"})
        hass.bus.async_fire(ENTERED_EVENT, _event_payload("entry-a", "inc-1"))
        hass.bus.async_fire(ENTERED_EVENT, _event_payload("entry-a", "inc-2"))
        await hass.async_block_till_done()
        remove()

        ids = [call.args[0]["incident_id"] for call in run_action.call_args_list]
        assert ids == ["inc-1", "inc-2"]

    async def test_remove_callback_stops_duplicate_callbacks(self, hass: HomeAssistant) -> None:
        run_action, remove = await _attach(hass, "warning_entered", {"config_entry_id": "entry-a"})
        remove()
        hass.bus.async_fire(ENTERED_EVENT, _event_payload("entry-a", "inc-1"))
        await hass.async_block_till_done()

        run_action.assert_not_called()


@pytest.mark.usefixtures("location_entry")
class TestWarningEscalatedTrigger:
    """Escalated trigger reacts to severity events that are escalations only."""

    async def test_fires_on_escalation(self, hass: HomeAssistant) -> None:
        run_action, remove = await _attach(
            hass, "warning_escalated", {"config_entry_id": "entry-a"}
        )
        hass.bus.async_fire(SEVERITY_EVENT, _event_payload("entry-a", "inc-1", escalated=True))
        await hass.async_block_till_done()
        remove()

        run_action.assert_called_once()
        assert run_action.call_args.args[0]["incident_id"] == "inc-1"

    async def test_ignores_de_escalation(self, hass: HomeAssistant) -> None:
        run_action, remove = await _attach(
            hass, "warning_escalated", {"config_entry_id": "entry-a"}
        )
        hass.bus.async_fire(SEVERITY_EVENT, _event_payload("entry-a", "inc-1", escalated=False))
        await hass.async_block_till_done()
        remove()

        run_action.assert_not_called()


def _coordinator(data: CoordinatorData | None, *, last_update_success: bool = True) -> MagicMock:
    """Build a coordinator stand-in holding the latest snapshot."""
    coordinator = MagicMock()
    coordinator.data = data
    coordinator.last_update_success = last_update_success
    coordinator.location_miss_uncertain.return_value = False
    return coordinator


def _incident(incident_id: str, event_type: str = "Bushfire") -> EmergencyIncident:
    """Build a minimal containing incident for the condition snapshot."""
    incident = MagicMock(spec=EmergencyIncident)
    incident.id = incident_id
    incident.event_type = event_type
    return incident  # type: ignore[return-value]


def _snapshot(
    containing: list[EmergencyIncident], *, location_available: bool = True
) -> CoordinatorData:
    """Build a snapshot with only the fields the condition reads."""
    data = MagicMock(spec=CoordinatorData)
    data.containing_incidents = containing
    data.feed_incomplete = False
    data.location_available = location_available
    return data  # type: ignore[return-value]


async def _checker(hass: HomeAssistant, options: dict[str, object]) -> Callable[..., bool | None]:
    """Create the currently-covered checker through the Core's native condition API."""
    conditions = await condition_module.async_get_conditions(hass)
    cond = conditions["currently_covered"](hass, ConditionConfig(options=options))
    if hasattr(cond, "async_check"):  # Core 2026.10: the condition is its own checker.
        await cond.async_setup()
        return cond.async_check
    return await cond.async_get_checker()  # type: ignore[attr-defined,no-any-return,unused-ignore]


@pytest.mark.usefixtures("location_entry")
class TestCurrentlyCoveredCondition:
    """The condition reads the latest snapshot and never fetches the feed."""

    async def test_true_when_entry_covers_location(self, hass: HomeAssistant) -> None:
        hass.data[DOMAIN] = {
            "entry-a": _coordinator(_snapshot([_incident("inc-1")])),
        }
        checker = await _checker(hass, {"config_entry_id": "entry-a"})
        assert checker(variables=None) is True

    async def test_get_checker_returns_working_checker(self, hass: HomeAssistant) -> None:
        """The pre-2026.10 checker entry point stays usable on every Core."""
        hass.data[DOMAIN] = {"entry-a": _coordinator(_snapshot([_incident("inc-1")]))}
        conditions = await condition_module.async_get_conditions(hass)
        cond = conditions["currently_covered"](
            hass, ConditionConfig(options={"config_entry_id": "entry-a"})
        )
        checker = await cond.async_get_checker()  # type: ignore[attr-defined,unused-ignore]
        assert checker(variables=None) is True

    async def test_false_when_no_warning_covers_location(self, hass: HomeAssistant) -> None:
        hass.data[DOMAIN] = {"entry-a": _coordinator(_snapshot([]))}
        checker = await _checker(hass, {"config_entry_id": "entry-a"})
        assert checker(variables=None) is False

    async def test_hazard_filter_matches_only_that_hazard(self, hass: HomeAssistant) -> None:
        hass.data[DOMAIN] = {
            "entry-a": _coordinator(_snapshot([_incident("inc-1", "Bushfire")])),
        }
        checker = await _checker(hass, {"config_entry_id": "entry-a", "event_type": "Flood"})
        assert checker(variables=None) is False

    async def test_unavailable_location_raises_explicit_error(self, hass: HomeAssistant) -> None:
        hass.data[DOMAIN] = {
            "entry-a": _coordinator(_snapshot([], location_available=False)),
        }
        checker = await _checker(hass, {"config_entry_id": "entry-a"})
        with pytest.raises(ConditionErrorMessage):
            checker(variables=None)

    async def test_failed_feed_raises_explicit_error(self, hass: HomeAssistant) -> None:
        hass.data[DOMAIN] = {
            "entry-a": _coordinator(_snapshot([_incident("inc-1")]), last_update_success=False),
        }
        checker = await _checker(hass, {"config_entry_id": "entry-a"})
        with pytest.raises(ConditionErrorMessage):
            checker(variables=None)

    async def test_no_snapshot_raises_explicit_error(self, hass: HomeAssistant) -> None:
        hass.data[DOMAIN] = {"entry-a": _coordinator(None)}
        checker = await _checker(hass, {"config_entry_id": "entry-a"})
        with pytest.raises(ConditionErrorMessage):
            checker(variables=None)

    async def test_unloaded_entry_raises_explicit_error(self, hass: HomeAssistant) -> None:
        hass.data[DOMAIN] = {}
        checker = await _checker(hass, {"config_entry_id": "entry-a"})
        with pytest.raises(ConditionErrorMessage):
            checker(variables=None)
