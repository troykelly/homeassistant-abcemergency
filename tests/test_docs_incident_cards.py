"""Keep documented incident cards readable and free of unsupported claims."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from homeassistant.util import slugify
from jinja2 import Environment

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_ZONE_NAME,
    INSTANCE_TYPE_ZONE,
)
from custom_components.abcemergency.sensor import (
    LOCATION_SENSOR_DESCRIPTIONS,
    ABCEmergencySensor,
)

from .withdrawn_briefing import historical_briefing

DOCS = Path(__file__).parents[1] / "docs"

_CARD_LINK = (
    "**Official warning:** [Open ABC warning]"
    "({{ incident.attributes.get('warning_url', 'https://www.abc.net.au/emergency') }})"
)


def _containment_card_template() -> str:
    """Return the Jinja body of the documented containment card."""
    text = (DOCS / "advanced.md").read_text()
    section = text.split("### Containment Safety Dashboard", 1)[1]
    section = section.split("### Filter by Alert Level", 1)[0]
    return section.split("content: |", 1)[1].split("style:", 1)[0]


def test_containment_card_shows_authority_age_and_last_known_status() -> None:
    """Containment dashboard shows authority, age, and last-known status.

    ``agency`` is the issuing authority attribute geo_location entities
    expose (``source`` is reserved for HA's own map-filter value), so the
    card must read ``agency``, never ``source``, for "Issued by" (#168).
    """
    template = _containment_card_template()
    for attribute in ("agency", "warning_age_text", "warning_status", "warning_url"):
        assert f"'{attribute}'" in template
    assert "- **Alert Level:**" not in template


def test_containment_card_renders_no_link_fallback_without_warning_url() -> None:
    """An incident with no source link must not render the literal text 'None'."""
    template = _containment_card_template()
    incident = {
        "attributes": {
            "headline": "Koolewong",
            "agency": "NSW RFS",
            "alert_text": "Watch and Act",
            "warning_age_text": "2 hours ago",
            "warning_status": "current",
            "warning_url": None,
        }
    }
    env = Environment(autoescape=False)
    rendered = env.from_string(template).render(
        state_attr=lambda _entity, _name: ["binary_sensor.stub"],
        states={"binary_sensor": {"stub": incident}},
        incident=incident,
    )

    assert "(None)" not in rendered
    assert "No official link available" in rendered
    assert "Open ABC warning" not in rendered
    assert "**Issued by:** NSW RFS" in rendered


def test_containment_card_shows_issuing_agency_not_map_filter_source() -> None:
    """'Issued by' must read the issuing authority, not the map-filter source.

    A real geo_location incident entity's ``source`` attribute is the HA
    map-card filter value (the config entry title, e.g.
    "ABC Emergency (Home)"); the issuing authority (e.g. "NSW Rural Fire
    Service") is exposed separately as ``agency`` (see geo_location.py).
    The documented card must read ``agency`` for "Issued by", never
    ``source``, or every card misattributes the authority to the
    integration's own instance title.
    """
    template = _containment_card_template()
    incident = {
        "attributes": {
            "headline": "Koolewong",
            "source": "ABC Emergency (Home)",
            "agency": "NSW Rural Fire Service",
            "alert_text": "Watch and Act",
            "warning_age_text": "2 hours ago",
            "warning_status": "current",
            "warning_url": None,
        }
    }
    env = Environment(autoescape=False)
    rendered = env.from_string(template).render(
        state_attr=lambda _entity, _name: ["binary_sensor.stub"],
        states={"binary_sensor": {"stub": incident}},
        incident=incident,
    )

    assert "**Issued by:** NSW Rural Fire Service" in rendered
    assert "ABC Emergency (Home)" not in rendered


def test_scripts_default_branch_is_only_reached_without_untiered_extreme() -> None:
    """The 'No active emergencies' fallback must sit after an untiered-extreme guard.

    The default announces 'No active emergencies'. For an untiered extreme
    hazard that line must never be reached, so the guard branch must come
    first and must match active_alert ON with hazard severity 'extreme'.
    """
    text = historical_briefing()
    default_index = text.index("# No active alerts")
    guard_index = text.index("Untiered extreme hazard")
    assert guard_index < default_index
    guard_block = text[guard_index:default_index]
    assert "binary_sensor.abc_emergency_home_active_alert" in guard_block
    assert '"extreme"' in guard_block
    assert "Emergency Warning" not in guard_block
    assert "all clear" not in guard_block.lower()


def _automation_section(heading: str) -> str:
    """Return the markdown body of one automations.md section."""
    text = (DOCS / "automations.md").read_text()
    return text.split(heading, 1)[1].split("\n## ", 1)[0]


def _historical_untiered() -> str:
    """Recover only the withdrawn example for its historical regression tests."""
    path = Path(__file__).parent / "fixtures/withdrawn_untiered.txt"
    return "\n".join(line[2:] for line in path.read_text().splitlines()[1:])


def _yaml_blocks(section: str) -> str:
    """Return the concatenated YAML code blocks of a section (what users copy)."""
    return "\n".join(part.split("```", 1)[0] for part in section.split("```yaml")[1:])


def test_automations_untiered_extreme_automation_has_no_emergency_warning_wording() -> None:
    """The untiered extreme automation gives source instructions, not an official tier."""
    yaml_text = _yaml_blocks(_historical_untiered())
    assert "highest_hazard_severity" in yaml_text
    assert '"extreme"' in yaml_text
    assert "priority: high" in yaml_text
    assert "Emergency Warning" not in yaml_text
    assert "all clear" not in yaml_text.lower()


def test_automations_exit_zone_does_not_imply_all_clear() -> None:
    """Keep an explicit warning even after withdrawing the exit YAML."""
    section = _automation_section("### Entered/Exited Polygon Events").split("\n### ", 1)[0]
    assert "An exit is not an all-clear." in section
    assert "does not prove that anyone moved" in section
    assert "The warning area may have changed" in section
    yaml_text = _yaml_blocks(section)
    assert not yaml_text.strip()
    assert "Left Emergency Zone" not in yaml_text
    assert "all clear" not in yaml_text.lower()


def test_entities_documents_highest_hazard_severity_untiered_extreme() -> None:
    """entities.md documents the hazard severity sensor and the untiered extreme case."""
    text = (DOCS / "entities.md").read_text()
    assert "highest_hazard_severity" in text
    assert "untiered" in text.lower() or "no official tier" in text.lower()
    active_alert = text.split("### active_alert", 1)[1].split("### emergency_warning", 1)[0]
    assert "untiered" in active_alert.lower() or "no official tier" in active_alert.lower()


def test_entities_untiered_extreme_keeps_tier_binary_sensors_off() -> None:
    """entities.md must say an untiered extreme leaves emergency_warning OFF.

    Pins the hazard-sensor contract sentence, the emergency_warning description
    and the hierarchy table row, so rewording any of them to claim
    emergency_warning turns ON for an untiered extreme fails.
    """
    text = (DOCS / "entities.md").read_text()
    hazard = text.split("#### highest_hazard_severity", 1)[1].split("\n#### ", 1)[0]
    assert (
        "`active_alert` stays ON and `emergency_warning`, `watch_and_act` and `advice` stay OFF"
        in hazard
    )
    emergency = text.split("\n### emergency_warning\n", 1)[1].split("\n### ", 1)[0]
    assert "An untiered extreme hazard does not turn this ON" in emergency
    rows = [line for line in text.splitlines() if line.startswith("| Untiered extreme hazard")]
    assert len(rows) == 1
    cells = [cell.strip() for cell in rows[0].strip("|").split("|")]
    assert cells[1:] == ["OFF", "OFF", "OFF", "ON"]


def test_entities_minor_is_not_listed_as_confirmed_tier() -> None:
    """warning_levels.py sets alert_level 'minor' with no official tier: hazard only."""
    text = (DOCS / "entities.md").read_text()
    tier_lines = [
        line for line in text.splitlines() if "Confirmed Australian Warning System tier" in line
    ]
    assert len(tier_lines) >= 2
    for line in tier_lines:
        confirmed = line.split("tier (", 1)[1].split(")", 1)[0]
        assert "minor" not in confirmed
        assert "hazard only" in line.lower()


def test_entities_alert_level_does_not_list_extreme_as_tier() -> None:
    """Alert-level text must not present 'extreme' as an AWS tier in the incident list."""
    text = (DOCS / "entities.md").read_text()
    assert "alert_level` (string): Warning level (extreme, severe, moderate, minor)" not in text


_HAZARD_SENSOR = "sensor.abc_emergency_home_highest_hazard_severity"
_FORBIDDEN_UNTIERED_PHRASES = ("no active emergencies", "no danger", "all clear", "all-clear")


def _assert_urgent_untiered_message(message: str) -> None:
    """Untiered extreme wording must be urgent and must never imply safety."""
    assert "Check the source instructions" in message
    lowered = message.lower()
    for phrase in _FORBIDDEN_UNTIERED_PHRASES:
        assert phrase not in lowered, phrase
    assert "Emergency Warning" not in message


def _briefing_branches() -> list[dict[str, object]]:
    """Return the parsed choose branches of the withdrawn briefing script."""
    section = historical_briefing()
    parsed = yaml.safe_load(_yaml_blocks(section))
    sequence = parsed["script"]["emergency_briefing"]["sequence"]
    branches: list[dict[str, object]] = sequence[0]["choose"]
    return branches


def _condition_entities(branch: dict[str, object]) -> list[str]:
    """Return the entity ids referenced by a branch's conditions."""
    conditions = branch["conditions"]
    assert isinstance(conditions, list)
    return [str(condition["entity_id"]) for condition in conditions if "entity_id" in condition]


def _branch_message(branch: dict[str, object]) -> str:
    """Return the spoken message of a branch."""
    sequence = branch["sequence"]
    assert isinstance(sequence, list)
    return str(sequence[0]["data"]["message"])


def test_scripts_untiered_extreme_guard_reads_hazard_sensor_with_urgent_wording() -> None:
    """The guard reads the hazard severity sensor and speaks urgent source instructions."""
    guards = [
        branch
        for branch in _briefing_branches()
        if any(
            condition.get("state") == "extreme"
            for condition in branch["conditions"]  # type: ignore[union-attr]
        )
    ]
    assert len(guards) == 1
    guard = guards[0]
    extreme_conditions = [
        condition
        for condition in guard["conditions"]  # type: ignore[union-attr]
        if condition.get("state") == "extreme"
    ]
    assert [condition["entity_id"] for condition in extreme_conditions] == [_HAZARD_SENSOR]
    assert "binary_sensor.abc_emergency_home_active_alert" in _condition_entities(guard)
    _assert_urgent_untiered_message(_branch_message(guard))


def test_scripts_untiered_extreme_guard_runs_before_advice_branch() -> None:
    """Advice plus untiered extreme must not announce 'Stay informed'."""
    branches = _briefing_branches()
    guard_index = next(
        index
        for index, branch in enumerate(branches)
        if _HAZARD_SENSOR in _condition_entities(branch)
    )
    advice_index = next(
        index
        for index, branch in enumerate(branches)
        if "binary_sensor.abc_emergency_home_advice" in _condition_entities(branch)
    )
    assert guard_index < advice_index


def test_scripts_cite_issue_171_not_175() -> None:
    """The in-file issue reference must point at the existing issue #171."""
    text = historical_briefing()
    assert "#175" not in text
    assert "#171" in text


def test_automations_untiered_extreme_reads_hazard_sensor_with_urgent_wording() -> None:
    """The untiered automation triggers on the hazard sensor and gives source instructions."""
    yaml_text = _yaml_blocks(_historical_untiered())
    automation = yaml.safe_load(yaml_text)["automation"][0]
    assert [trigger["platform"] for trigger in automation["trigger"]] == ["template"]
    assert [
        (condition["entity_id"], condition["state"])
        for condition in automation["condition"]
        if condition["condition"] == "state"
    ] == [
        (_HAZARD_SENSOR, "extreme"),
        ("binary_sensor.abc_emergency_home_active_alert", "on"),
        ("binary_sensor.abc_emergency_home_emergency_warning", "off"),
        ("binary_sensor.abc_emergency_home_watch_and_act", "off"),
    ]
    message = automation["action"][0]["data"]["message"]
    title = automation["action"][0]["data"]["title"]
    _assert_urgent_untiered_message(message)
    for phrase in _FORBIDDEN_UNTIERED_PHRASES:
        assert phrase not in title.lower(), phrase


def _nearby_incidents_entity_id() -> str:
    """Return the entity id HA generates for the Home zone nearby-incidents sensor.

    Built from the code, not a stub: the device name from entity.py, the
    translated name of the sensor.py description keyed 'incidents_nearby',
    and HA's has_entity_name slug rule.
    """
    description = next(d for d in LOCATION_SENSOR_DESCRIPTIONS if d.key == "incidents_nearby")
    entry = MagicMock()
    entry.entry_id = "entry"
    entry.title = "Home"
    entry.data = {CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE, CONF_ZONE_NAME: "Home"}
    sensor = ABCEmergencySensor(MagicMock(), entry, description)
    assert sensor.has_entity_name
    device_name = sensor.device_info["name"] if sensor.device_info else ""
    translations = json.loads(
        (
            Path(__file__).parents[1] / "custom_components/abcemergency/translations/en.json"
        ).read_text()
    )
    entity_name = translations["entity"]["sensor"][str(description.translation_key)]["name"]
    return f"sensor.{slugify(f'{device_name} {entity_name}')}"


def test_automations_untiered_message_reads_real_nearby_incidents_entity() -> None:
    """The documented entity id must be the one HA actually creates."""
    entity_id = _nearby_incidents_entity_id()
    assert entity_id == "sensor.abc_emergency_home_nearby_incidents"
    yaml_text = _yaml_blocks(_historical_untiered())
    assert f"state_attr('{entity_id}', 'incidents')" in yaml_text
    assert "_incidents_nearby'" not in yaml_text


def _render_untiered_message(incidents: list[dict[str, object]] | None) -> str:
    """Render the untiered automation message with a stub incidents_nearby list."""
    yaml_text = _yaml_blocks(_historical_untiered())
    automation = yaml.safe_load(yaml_text)["automation"][0]
    template = automation["action"][0]["data"]["message"]
    env = Environment(autoescape=False)

    def state_attr(entity_id: str, name: str) -> object:
        if entity_id == _nearby_incidents_entity_id() and name == "incidents":
            return incidents
        return "Nearest Wrong Incident"

    return str(env.from_string(template).render(state_attr=state_attr, states=lambda _e: "1"))


def test_automations_untiered_message_names_the_extreme_incident() -> None:
    """The message names the incident carrying the extreme hazard, not nearest_incident."""
    yaml_text = _yaml_blocks(_historical_untiered())
    assert "nearest_incident" not in yaml_text
    rendered = _render_untiered_message(
        [
            {"headline": "Small Grass Fire", "hazard_severity": "minor", "distance_km": 2.0},
            {"headline": "Milsons Gully", "hazard_severity": "extreme", "distance_km": 12.4},
        ]
    )
    assert "Milsons Gully" in rendered
    assert "12.4 km" in rendered
    assert "Small Grass Fire" not in rendered
    assert "Nearest Wrong Incident" not in rendered
    _assert_urgent_untiered_message(rendered)


def test_automations_untiered_message_without_named_incident() -> None:
    """With no extreme incident in the list, the hazard is described without a name."""
    for incidents in (None, [], [{"headline": "Other", "hazard_severity": "severe"}]):
        rendered = _render_untiered_message(incidents)
        assert "Other" not in rendered
        assert "None" not in rendered
        assert "km away" not in rendered
        _assert_urgent_untiered_message(rendered)


def _entities_sensor_sections() -> tuple[str, str]:
    """Return the all-modes and zone/person-only sensor sections of entities.md."""
    text = (DOCS / "entities.md").read_text()
    sensors = text.split("### All Instance Types", 1)[1].split("### Alert-Level Count Sensors", 1)[
        0
    ]
    all_modes, zone_only = sensors.split("### Zone/Person Mode Only", 1)
    return all_modes, zone_only


def test_entities_hazard_severity_sensor_is_documented_for_all_modes() -> None:
    """sensor.py creates highest_hazard_severity for every mode, including State mode."""
    all_modes, zone_only = _entities_sensor_sections()
    assert "#### highest_hazard_severity" in all_modes
    assert "#### highest_hazard_severity" not in zone_only
    section = all_modes.split("#### highest_hazard_severity", 1)[1].split("\n#### ", 1)[0]
    assert "`unclassified`" in section


def test_entities_alert_level_none_does_not_claim_no_alerts() -> None:
    """highest_alert_level 'none' can coexist with an untiered extreme hazard."""
    all_modes, _ = _entities_sensor_sections()
    section = all_modes.split("#### highest_alert_level", 1)[1].split("\n#### ", 1)[0]
    none_row = next(line for line in section.splitlines() if line.startswith("| `none`"))
    lowered = none_row.lower()
    assert "no active alerts" not in lowered
    assert "no warnings currently active" not in lowered
    assert "all clear" not in lowered
    assert "highest_hazard_severity" in none_row


def test_automations_untiered_message_skips_extreme_incident_with_official_tier() -> None:
    """A nearer Advice-tier extreme incident must not be named as untiered."""
    rendered = _render_untiered_message(
        [
            {
                "headline": "Nearer Advice Fire",
                "hazard_severity": "extreme",
                "official_warning_tier": "Advice",
                "distance_km": 3.0,
            },
            {
                "headline": "Farther Untiered Fire",
                "hazard_severity": "extreme",
                "official_warning_tier": None,
                "distance_km": 18.5,
            },
        ]
    )
    assert "Farther Untiered Fire" in rendered
    assert "18.5 km" in rendered
    assert "Nearer Advice Fire" not in rendered
    _assert_urgent_untiered_message(rendered)


def _untiered_trigger_template() -> str:
    """Return the single template trigger of the untiered automation."""
    yaml_text = _yaml_blocks(_historical_untiered())
    automation = yaml.safe_load(yaml_text)["automation"][0]
    triggers = automation["trigger"]
    assert len(triggers) == 1
    assert triggers[0]["platform"] == "template"
    return str(triggers[0]["value_template"])


_UNTIERED_EXTREME = [
    {"headline": "Untiered Fire", "hazard_severity": "extreme", "official_warning_tier": None}
]
_ADVICE_EXTREME = [
    {"headline": "Advice Fire", "hazard_severity": "extreme", "official_warning_tier": "Advice"}
]


def _render_bool(
    template_text: str, states: dict[str, str], incidents: list[dict[str, object]] | None
) -> bool:
    """Render a boolean template against stub entity states and a nearby incidents list."""

    def state_attr(entity_id: str, name: str) -> object:
        if entity_id == _nearby_incidents_entity_id() and name == "incidents":
            return incidents
        return None

    rendered = (
        Environment(autoescape=False)
        .from_string(template_text)
        .render(is_state=lambda e, s: states.get(e) == s, state_attr=state_attr)
    )
    return rendered.strip() == "True"


def _trigger_rising_edges(
    steps: list[dict[str, str]],
    incidents: list[dict[str, object]] | None = None,
) -> int:
    """Count false -> true transitions of the trigger over successive state changes."""
    template = _untiered_trigger_template()
    nearby = _UNTIERED_EXTREME if incidents is None else incidents
    states: dict[str, str] = dict(steps[0])
    previous = _render_bool(template, states, nearby)
    edges = 0
    for change in steps[1:]:
        states.update(change)
        current = _render_bool(template, states, nearby)
        if current and not previous:
            edges += 1
        previous = current
    return edges


_ACTIVE = "binary_sensor.abc_emergency_home_active_alert"
_EMERGENCY = "binary_sensor.abc_emergency_home_emergency_warning"
_WATCH = "binary_sensor.abc_emergency_home_watch_and_act"


def test_automations_untiered_one_message_when_withdrawal_and_extreme_share_a_poll() -> None:
    """Watch and Act off plus hazard extreme in one poll fires once, in either order."""
    start = {_HAZARD_SENSOR: "severe", _ACTIVE: "on", _EMERGENCY: "off", _WATCH: "on"}
    hazard_first = [start, {_HAZARD_SENSOR: "extreme"}, {_WATCH: "off"}]
    withdrawal_first = [start, {_WATCH: "off"}, {_HAZARD_SENSOR: "extreme"}]
    assert _trigger_rising_edges(hazard_first) == 1
    assert _trigger_rising_edges(withdrawal_first) == 1


def test_automations_untiered_fires_on_arrival_and_on_withdrawal() -> None:
    """The single trigger still covers untiered arrival and tier withdrawal."""
    quiet = {_HAZARD_SENSOR: "severe", _ACTIVE: "on", _EMERGENCY: "off", _WATCH: "off"}
    assert _trigger_rising_edges([quiet, {_HAZARD_SENSOR: "extreme"}]) == 1
    tiered = {_HAZARD_SENSOR: "extreme", _ACTIVE: "on", _EMERGENCY: "on", _WATCH: "on"}
    assert _trigger_rising_edges([tiered, {_EMERGENCY: "off", _WATCH: "off"}]) == 1
    assert _trigger_rising_edges([tiered, {_EMERGENCY: "off"}]) == 0
    assert _trigger_rising_edges([quiet, {_ACTIVE: "off"}, {_HAZARD_SENSOR: "extreme"}]) == 0


def test_automations_untiered_lone_advice_extreme_does_not_fire() -> None:
    """A lone extreme incident with an official Advice tier is not untiered.

    The advice sensor is ON, so 'no official warning level' would be false:
    neither the trigger nor the conditions may let the untiered message fire.
    """
    quiet = {_HAZARD_SENSOR: "severe", _ACTIVE: "on", _EMERGENCY: "off", _WATCH: "off"}
    assert _trigger_rising_edges([quiet, {_HAZARD_SENSOR: "extreme"}], _ADVICE_EXTREME) == 0
    yaml_text = _yaml_blocks(_historical_untiered())
    automation = yaml.safe_load(yaml_text)["automation"][0]
    templates = [
        str(condition["value_template"])
        for condition in automation["condition"]
        if condition["condition"] == "template"
    ]
    assert templates
    states = {_HAZARD_SENSOR: "extreme", _ACTIVE: "on", _EMERGENCY: "off", _WATCH: "off"}
    assert not all(_render_bool(t, states, _ADVICE_EXTREME) for t in templates)
    assert all(_render_bool(t, states, _UNTIERED_EXTREME) for t in templates)


def test_automations_untiered_message_rounds_distance() -> None:
    """distance_km is spoken to one decimal place, not as a raw float."""
    rendered = _render_untiered_message(
        [
            {
                "headline": "Untiered Fire",
                "hazard_severity": "extreme",
                "official_warning_tier": None,
                "distance_km": 7.698284524416595,
            }
        ]
    )
    assert "(7.7 km away)" in rendered
    assert "7.698" not in rendered


def _first_matching_briefing_branch(
    states: dict[str, str], incidents: list[dict[str, object]] | None
) -> int | None:
    """Return the index of the first briefing branch whose conditions all hold."""
    for index, branch in enumerate(_briefing_branches()):
        conditions = branch["conditions"]
        assert isinstance(conditions, list)
        matched = True
        for condition in conditions:
            if condition["condition"] == "state":
                matched = states.get(condition["entity_id"]) == condition["state"]
            else:
                assert condition["condition"] == "template"
                matched = _render_bool(str(condition["value_template"]), states, incidents)
            if not matched:
                break
        if matched:
            return index
    return None


def test_scripts_lone_advice_extreme_keeps_advice_announcement() -> None:
    """An official Advice incident with extreme hazard keeps its Advice announcement."""
    states = {
        _HAZARD_SENSOR: "extreme",
        _ACTIVE: "on",
        _EMERGENCY: "off",
        _WATCH: "off",
        "binary_sensor.abc_emergency_home_advice": "on",
    }
    branches = _briefing_branches()
    chosen = _first_matching_briefing_branch(states, _ADVICE_EXTREME)
    assert chosen is not None
    assert "Emergency Advice in effect" in _branch_message(branches[chosen])
    untiered = _first_matching_briefing_branch(states, _UNTIERED_EXTREME)
    assert untiered is not None
    _assert_urgent_untiered_message(_branch_message(branches[untiered]))


# Issue #174: the alert status card and the AppDaemon example must never
# present an untiered extreme hazard as all clear.

_CARD = Path(__file__).parents[1] / "examples" / "cards" / "alert_status_card.yaml"
_DASHBOARD = Path(__file__).parents[1] / "examples" / "dashboard_emergency_map.yaml"
_TH = "abc_emergency_your_zone"
_TH_INCIDENTS = f"sensor.{_TH}_total_incidents"
_TH_QUIET = {
    f"binary_sensor.{_TH}_emergency_warning": "off",
    f"binary_sensor.{_TH}_watch_and_act": "off",
    f"binary_sensor.{_TH}_advice": "off",
    f"binary_sensor.{_TH}_active_alert": "off",
    f"sensor.{_TH}_highest_hazard_severity": "minor",
    f"sensor.{_TH}_nearest_incident": "unknown",
}
_TH_UNTIERED = {
    **_TH_QUIET,
    f"binary_sensor.{_TH}_active_alert": "on",
    f"sensor.{_TH}_highest_hazard_severity": "extreme",
}


def _render_alert_status_card(
    states: dict[str, str],
    incidents: list[dict[str, object]] | None,
    incidents_entity: str = _TH_INCIDENTS,
) -> str:
    """Render the markdown content of the example alert status card.

    The incidents list is exposed only on incidents_entity; every other
    entity has no incidents attribute.
    """
    card = yaml.safe_load(_CARD.read_text())
    markdown = [c for c in card["cards"] if c["type"] == "markdown"]
    assert len(markdown) == 1

    def state_attr(entity_id: str, name: str) -> object:
        if entity_id == incidents_entity and name == "incidents":
            return incidents
        return None

    return str(
        Environment(autoescape=False)
        .from_string(markdown[0]["content"])
        .render(
            is_state=lambda e, s: states.get(e) == s,
            states=lambda e: states.get(e, "unknown"),
            state_attr=state_attr,
        )
    )


def _dashboard_status_template() -> str:
    """Return the dashboard alert-status Markdown template."""
    dashboard = yaml.safe_load(_DASHBOARD.read_text())
    overview = next(view for view in dashboard["views"] if view.get("path") == "overview")
    stack = next(card for card in overview["cards"] if card["type"] == "vertical-stack")
    markdown = next(card for card in stack["cards"] if card["type"] == "markdown")
    return str(markdown["content"])


def _render_dashboard_status(
    states: dict[str, str], incidents: list[dict[str, object]] | None
) -> str:
    """Render the dashboard status card with the supplied entity states."""

    def state_attr(entity_id: str, name: str) -> object:
        if entity_id == _TH_INCIDENTS and name == "incidents":
            return incidents
        return None

    return str(
        Environment(autoescape=False)
        .from_string(_dashboard_status_template())
        .render(
            is_state=lambda entity_id, value: states.get(entity_id) == value,
            states=lambda entity_id: states.get(entity_id, "unknown"),
            state_attr=state_attr,
        )
    )


_TILE_CONDITIONS = [
    *(
        {"condition": "state", "entity": f"binary_sensor.{_TH}_{name}", "state": "off"}
        for name in ("active_alert", "emergency_warning", "watch_and_act", "advice")
    ),
    {
        "condition": "state",
        "entity": f"sensor.{_TH}_highest_hazard_severity",
        "state_not": "unavailable",
    },
]


def test_alert_tiles_are_hidden_until_alert_status_is_safe_to_show() -> None:
    """Render alert text before tiles and hide tiles while any alert is active."""
    card = yaml.safe_load(_CARD.read_text())
    dashboard = yaml.safe_load(_DASHBOARD.read_text())

    card_status_index = next(
        index for index, item in enumerate(card["cards"]) if item["type"] == "markdown"
    )
    card_tiles_index = next(
        index for index, item in enumerate(card["cards"]) if item["type"] == "conditional"
    )
    assert card_status_index < card_tiles_index
    assert card["cards"][card_tiles_index]["conditions"] == _TILE_CONDITIONS

    overview = next(view for view in dashboard["views"] if view.get("path") == "overview")
    dashboard_cards = overview["cards"]
    status_stack = next(item for item in dashboard_cards if item.get("type") == "vertical-stack")
    status_cards = status_stack["cards"]
    status_index = next(
        index for index, item in enumerate(status_cards) if item["type"] == "markdown"
    )
    tiles_index = next(
        index for index, item in enumerate(status_cards) if item["type"] == "conditional"
    )
    assert status_index < tiles_index
    assert status_cards[tiles_index]["type"] == "conditional"
    assert status_cards[tiles_index]["conditions"] == _TILE_CONDITIONS


def _tile_conditions(path: Path) -> list[dict[str, str]]:
    """Return the conditions of the conditional tile row in an example file."""
    data = yaml.safe_load(path.read_text())
    if path == _DASHBOARD:
        overview = next(view for view in data["views"] if view.get("path") == "overview")
        stack = next(card for card in overview["cards"] if card["type"] == "vertical-stack")
        cards = stack["cards"]
    else:
        cards = data["cards"]
    conditional = next(card for card in cards if card["type"] == "conditional")
    return list(conditional["conditions"])


def _tiles_visible(path: Path, states: dict[str, str]) -> bool:
    """Evaluate state/state_not conditions with Home Assistant AND semantics."""
    for cond in _tile_conditions(path):
        current = states.get(cond["entity"], "unavailable")
        if "state" in cond and current != cond["state"]:
            return False
        if "state_not" in cond and current == cond["state_not"]:
            return False
    return True


_TILE_FILES = (_CARD, _DASHBOARD)
_TH_HAZARD = f"sensor.{_TH}_highest_hazard_severity"


def test_tiles_show_for_quiet_including_hazard_unknown() -> None:
    """Quiet keeps the Safe tiles, also when the hazard sensor reads unknown."""
    for path in _TILE_FILES:
        assert _tiles_visible(path, _TH_QUIET)
        assert _tiles_visible(path, {**_TH_QUIET, _TH_HAZARD: "unknown"})


def test_tiles_hidden_for_untiered_extreme_and_active_alerts() -> None:
    """Untiered extreme and any active tier keep the row hidden."""
    for path in _TILE_FILES:
        assert not _tiles_visible(path, _TH_UNTIERED)
        for tier in ("emergency_warning", "watch_and_act", "advice"):
            assert not _tiles_visible(path, {**_TH_QUIET, f"binary_sensor.{_TH}_{tier}": "on"})


def test_tiles_hidden_when_hazard_unavailable_or_a_tier_is_not_known() -> None:
    """Partial availability failures hide Safe tiles, as the status text does."""
    for path in _TILE_FILES:
        assert not _tiles_visible(path, {**_TH_QUIET, _TH_HAZARD: "unavailable"})
        for tier in ("active_alert", "emergency_warning", "watch_and_act", "advice"):
            for bad in ("unavailable", "unknown"):
                states = {**_TH_QUIET, f"binary_sensor.{_TH}_{tier}": bad}
                assert not _tiles_visible(path, states), (path.name, tier, bad)
                assert "STATUS UNAVAILABLE" in _render_alert_status_card(states, [])


def test_dashboard_status_rendering_matches_card_alert_precedence() -> None:
    """Dashboard shows urgent, tiered, Watch/Act, and unavailable states safely."""
    states = {**_TH_UNTIERED}
    rendered = _render_dashboard_status(states, _UNTIERED_EXTREME)
    assert "## URGENT: EXTREME HAZARD" in rendered
    assert "## NO ACTIVE ALERTS" not in rendered
    assert (
        "Check the source instructions now. Follow official warnings and the issuing authority\N{RIGHT SINGLE QUOTATION MARK}s instructions."
        in rendered
    )
    no_incidents = _render_dashboard_status(states, None)
    assert "## URGENT: EXTREME HAZARD" in no_incidents
    assert "## NO ACTIVE ALERTS" not in no_incidents

    emergency_states = {**states, f"binary_sensor.{_TH}_emergency_warning": "on"}
    assert "## EMERGENCY WARNING" in _render_dashboard_status(emergency_states, _UNTIERED_EXTREME)
    assert "## URGENT: EXTREME HAZARD" not in _render_dashboard_status(
        emergency_states, _UNTIERED_EXTREME
    )

    watch_only = {**_TH_QUIET, f"binary_sensor.{_TH}_watch_and_act": "on"}
    watch_render = _render_dashboard_status(watch_only, [])
    assert "## WATCH AND ACT" in watch_render
    assert (
        "Conditions are changing. Take action now; follow the issuing authority\N{RIGHT SINGLE QUOTATION MARK}s instructions."
        in watch_render
    )
    assert "## URGENT: EXTREME HAZARD" not in watch_render

    advice_only = {**_TH_QUIET, f"binary_sensor.{_TH}_advice": "on"}
    advice_render = _render_dashboard_status(advice_only, [])
    assert "## ADVICE" in advice_render
    assert "## URGENT: EXTREME HAZARD" not in advice_render

    active_fallback = {**_TH_QUIET, f"binary_sensor.{_TH}_active_alert": "on"}
    active_render = _render_dashboard_status(active_fallback, [])
    assert "## ACTIVE INCIDENT" in active_render
    assert "## NO ACTIVE ALERTS" not in active_render

    mixed_advice = {**_TH_UNTIERED, f"binary_sensor.{_TH}_advice": "on"}
    mixed_render = _render_dashboard_status(mixed_advice, [*_UNTIERED_EXTREME, *_ADVICE_EXTREME])
    assert "## URGENT: EXTREME HAZARD" in mixed_render
    assert "## ADVICE" not in mixed_render

    active_unavailable = {
        **_TH_QUIET,
        f"binary_sensor.{_TH}_active_alert": "on",
        f"binary_sensor.{_TH}_watch_and_act": "unavailable",
    }
    active_unavailable_render = _render_dashboard_status(active_unavailable, [])
    assert "## ACTIVE INCIDENT" in active_unavailable_render
    assert "## STATUS UNAVAILABLE" not in active_unavailable_render

    quiet_render = _render_dashboard_status(_TH_QUIET, [])
    assert "## NO ACTIVE ALERTS" in quiet_render
    assert "## STATUS UNAVAILABLE" not in quiet_render

    tiered_extreme = [{"hazard_severity": "extreme", "official_warning_tier": "Advice"}]
    advice_states = {**states, f"binary_sensor.{_TH}_advice": "on"}
    rendered = _render_dashboard_status(advice_states, tiered_extreme)
    assert "## ADVICE" in rendered
    assert "## URGENT: EXTREME HAZARD" not in rendered

    watch_states = {**states, f"binary_sensor.{_TH}_watch_and_act": "on"}
    rendered = _render_dashboard_status(watch_states, _UNTIERED_EXTREME)
    assert "## URGENT: EXTREME HAZARD" in rendered
    assert "## WATCH AND ACT" not in rendered

    for entity in (
        f"binary_sensor.{_TH}_active_alert",
        f"binary_sensor.{_TH}_emergency_warning",
        f"binary_sensor.{_TH}_watch_and_act",
        f"binary_sensor.{_TH}_advice",
        f"sensor.{_TH}_highest_hazard_severity",
    ):
        values = (
            ("unavailable",)
            if entity.endswith("highest_hazard_severity")
            else ("unknown", "unavailable")
        )
        for value in values:
            error_states = {**_TH_QUIET, entity: value}
            rendered = _render_dashboard_status(error_states, None)
            assert "## STATUS UNAVAILABLE" in rendered, (entity, value, rendered)
            assert "## ACTIVE INCIDENT" not in rendered
            assert "## NO ACTIVE ALERTS" not in rendered


def test_alert_status_card_untiered_extreme_is_never_all_clear() -> None:
    """An untiered extreme hazard shows urgent source instructions, not ALL CLEAR."""
    rendered = _render_alert_status_card(_TH_UNTIERED, _UNTIERED_EXTREME)
    _assert_urgent_untiered_message(rendered)
    assert "no official warning level" in rendered.lower()


def test_alert_status_card_extreme_without_incident_list_is_never_all_clear() -> None:
    """Hazard extreme with no incident list still must not fall through to all clear."""
    for incidents in (None, []):
        rendered = _render_alert_status_card(_TH_UNTIERED, incidents)
        _assert_urgent_untiered_message(rendered)


def test_alert_status_card_untiered_extreme_outranks_separate_advice() -> None:
    """A separate Advice incident must not mask an untiered extreme hazard."""
    states = {**_TH_UNTIERED, f"binary_sensor.{_TH}_advice": "on"}
    rendered = _render_alert_status_card(states, [*_UNTIERED_EXTREME, *_ADVICE_EXTREME])
    _assert_urgent_untiered_message(rendered)
    assert "## ADVICE" not in rendered
    advice_only = _render_alert_status_card(states, _ADVICE_EXTREME)
    assert "## ADVICE" in advice_only


@pytest.mark.parametrize("dashboard", [False, True])
@pytest.mark.parametrize("tier", ["Advice", "Watch and Act", None])
def test_status_reads_the_tier_of_a_distant_covering_hazard(
    dashboard: bool, tier: str | None
) -> None:
    """Severity counts covering hazards, so the card must read their tier too (#278)."""
    inside = f"binary_sensor.{_TH}_inside_emergency_zone"
    covering = [{"hazard_severity": "extreme", "official_warning_tier": tier}]
    keys = {"Advice": ("advice",), "Watch and Act": ("watch_and_act", "advice"), None: ()}[tier]
    states = {**_TH_UNTIERED, **{f"binary_sensor.{_TH}_{key}": "on" for key in keys}}
    template = (
        _dashboard_status_template()
        if dashboard
        else yaml.safe_load(_CARD.read_text())["cards"][0]["content"]
    )
    # The nearby list holds a separate incident with a tier, or nothing at all.
    for nearby in ([], _ADVICE_EXTREME):
        lists = {_TH_INCIDENTS: nearby, inside: covering}
        rendered = (
            Environment(autoescape=False)
            .from_string(template)
            .render(
                is_state=lambda entity, value: states.get(entity) == value,
                states=lambda entity: states.get(entity, "unknown"),
                state_attr=lambda entity, name, lists=lists: (
                    lists.get(entity) if name == "incidents" else None
                ),
            )
        )
        heading = f"## {tier.upper()}" if tier else "## URGENT: EXTREME HAZARD"
        assert heading in rendered
        assert ("no official warning level" in rendered) is (tier is None)


def test_alert_status_card_quiet_state_does_not_say_all_clear() -> None:
    """With nothing active the card says there are no active alerts, never all clear."""
    rendered = _render_alert_status_card(_TH_QUIET, [])
    assert "No active alerts" in rendered
    assert "all clear" not in rendered.lower()
    assert "all clear" not in _CARD.read_text().lower()


class _AppDaemonStub:
    """Minimal stand-in for appdaemon's hass.Hass used to run the documented app."""

    def __init__(self, states: dict[str, object]) -> None:
        self.states = states
        self.services: list[tuple[str, dict[str, object]]] = []

    def get_state(self, entity_id: str, attribute: str | None = None) -> object:
        key = f"{entity_id}.{attribute}" if attribute else entity_id
        return self.states.get(key)

    def call_service(self, service: str, **data: object) -> None:
        self.services.append((service, data))

    def turn_on(self, *args: object, **kwargs: object) -> None:
        self.services.append(("light/turn_on", {"args": args, **kwargs}))

    def turn_off(self, *args: object, **kwargs: object) -> None:
        self.services.append(("light/turn_off", {"args": args, **kwargs}))

    def run_in(self, *args: object, **kwargs: object) -> None:
        self.services.append(("timer", {"args": args, **kwargs}))

    def log(self, *_args: object, **_kwargs: object) -> None:
        return None

    def listen_state(self, *_args: object, **_kwargs: object) -> None:
        return None


def _load_appdaemon(states: dict[str, object]) -> _AppDaemonStub:
    """Load the documented app without an AppDaemon installation or real devices."""
    import sys
    import types

    text = (DOCS / "advanced.md").read_text()
    section = text.split("### Emergency Monitor App", 1)[1]
    source = section.split("```python", 1)[1].split("```", 1)[0]
    hassapi = types.ModuleType("appdaemon.plugins.hass.hassapi")
    hassapi.Hass = _AppDaemonStub  # type: ignore[attr-defined]
    names = ("appdaemon", "appdaemon.plugins", "appdaemon.plugins.hass")
    modules = {name: types.ModuleType(name) for name in names}
    modules["appdaemon.plugins.hass.hassapi"] = hassapi
    modules["appdaemon.plugins.hass"].hassapi = hassapi  # type: ignore[attr-defined]
    saved = {name: sys.modules.get(name) for name in modules}
    sys.modules.update(modules)
    try:
        namespace: dict[str, object] = {}
        exec(compile(source, "advanced.md", "exec"), namespace)
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
    app_class = namespace["EmergencyMonitor"]
    assert isinstance(app_class, type)
    return app_class(states)


def _run_appdaemon_withdrawal(states: dict[str, object]) -> list[tuple[str, dict[str, object]]]:
    """Run the documented AppDaemon app through an Emergency Warning withdrawal."""
    app = _load_appdaemon(states)
    app.emergency_warning_changed(_EMERGENCY, "state", "on", "off", {})
    services: list[tuple[str, dict[str, object]]] = app.services
    return services


def test_appdaemon_porch_stays_lit_until_manual_reset() -> None:
    """Neither an interrupted run nor an old timer may turn the warning lamp off."""
    states: dict[str, object] = {_EMERGENCY: "on", _ACTIVE: "on", _HAZARD_SENSOR: "extreme"}
    app = _load_appdaemon(states)
    app.emergency_warning_changed(_EMERGENCY, "state", "off", "on", {})
    for old, new in [("on", "unavailable"), ("unavailable", "on"), ("on", "off")]:
        states[_EMERGENCY] = new
        app.emergency_warning_changed(_EMERGENCY, "state", old, new, {})
    assert not any(service in {"light/turn_off", "timer"} for service, _ in app.services)
    assert [data for service, data in app.services if service == "light/turn_on"] == [
        {"args": (entity,), "brightness": 255, "color_name": "red"}
        for _ in range(2)
        for entity in ("light.living_room", "light.front_porch")
    ]
    assert len(_notifications(app.services)) == 3


def _notifications(services: list[tuple[str, dict[str, object]]]) -> list[dict[str, object]]:
    return [data for service, data in services if service.startswith("notify/")]


def test_appdaemon_withdrawn_tier_with_untiered_extreme_is_never_all_clear() -> None:
    """Withdrawing the Emergency Warning tier while hazard stays extreme is not all clear."""
    states: dict[str, object] = {
        _HAZARD_SENSOR: "extreme",
        _ACTIVE: "on",
        _EMERGENCY: "off",
        _WATCH: "off",
        f"{_nearby_incidents_entity_id()}.incidents": _UNTIERED_EXTREME,
    }
    notes = _notifications(_run_appdaemon_withdrawal(states))
    assert len(notes) == 1
    _assert_urgent_untiered_message(str(notes[0]["message"]))
    title = str(notes[0]["title"]).lower()
    for phrase in _FORBIDDEN_UNTIERED_PHRASES:
        assert phrase not in title, phrase
    assert notes[0]["data"] == {"priority": "critical"}


def test_appdaemon_withdrawn_tier_never_titled_all_clear() -> None:
    """No branch of the withdrawal handler sends an 'All Clear' notification."""
    for active in ("on", "off"):
        states: dict[str, object] = {_HAZARD_SENSOR: "severe", _ACTIVE: active}
        notes = _notifications(_run_appdaemon_withdrawal(states))
        assert len(notes) == 1
        assert "all clear" not in str(notes[0]["title"]).lower()
        assert "all clear" not in str(notes[0]["message"]).lower()


def test_alert_status_card_untiered_extreme_outranks_separate_watch_and_act() -> None:
    """A separate Watch and Act incident must not mask an untiered extreme hazard."""
    states = {
        **_TH_UNTIERED,
        f"binary_sensor.{_TH}_watch_and_act": "on",
        f"binary_sensor.{_TH}_advice": "on",
    }
    watch_and_act = [
        {
            "headline": "W&A Fire",
            "hazard_severity": "severe",
            "official_warning_tier": "Watch and Act",
        }
    ]
    rendered = _render_alert_status_card(states, [*_UNTIERED_EXTREME, *watch_and_act])
    _assert_urgent_untiered_message(rendered)
    assert "Be ready to act" not in rendered
    assert "WATCH AND ACT" not in rendered
    # Control: hazard extreme comes from an incident officially tiered Watch and Act.
    tiered_extreme = [{**watch_and_act[0], "hazard_severity": "extreme"}]
    assert (
        "Take action now; follow the issuing authority\N{RIGHT SINGLE QUOTATION MARK}s instructions."
        in _render_alert_status_card(states, tiered_extreme)
    )


def test_alert_status_card_unavailable_sensors_never_say_no_active_alerts() -> None:
    """Unavailable sensors (API failure, GPS loss) must not render as no active alerts."""
    for value in ("unavailable", "unknown"):
        states = dict.fromkeys(_TH_QUIET, value)
        rendered = _render_alert_status_card(states, None)
        assert "NO ACTIVE ALERTS" not in rendered
        assert "no active alerts" not in rendered.lower()
        assert "STATUS UNAVAILABLE" in rendered
        assert "Check the source instructions" in rendered


def test_appdaemon_extreme_without_incident_data_sends_critical_and_keeps_lights() -> None:
    """Hazard extreme with no incident data is treated as untiered: critical, no relaxing."""
    for incidents in (None, []):
        states: dict[str, object] = {
            _HAZARD_SENSOR: "extreme",
            _ACTIVE: "on",
            _EMERGENCY: "off",
            _WATCH: "off",
        }
        if incidents is not None:
            states[f"{_nearby_incidents_entity_id()}.incidents"] = incidents
        services = _run_appdaemon_withdrawal(states)
        notes = _notifications(services)
        assert len(notes) == 1
        _assert_urgent_untiered_message(str(notes[0]["message"]))
        assert notes[0]["data"] == {"priority": "critical"}
        assert "withdrawn" not in str(notes[0]["title"]).lower()
        assert not [s for s, _ in services if s == "light/turn_on"]


def test_alert_status_card_quiet_hazard_unknown_still_says_no_active_alerts() -> None:
    """The hazard sensor reads 'unknown' with no incidents; that is quiet, not unavailable."""
    states = {**_TH_QUIET, f"sensor.{_TH}_highest_hazard_severity": "unknown"}
    rendered = _render_alert_status_card(states, [])
    assert "NO ACTIVE ALERTS" in rendered
    assert "STATUS UNAVAILABLE" not in rendered
    hazard_down = {**_TH_QUIET, f"sensor.{_TH}_highest_hazard_severity": "unavailable"}
    assert "STATUS UNAVAILABLE" in _render_alert_status_card(hazard_down, None)


# Re-review of PR #176: state-mode instances have no nearby incidents sensor,
# the AppDaemon titles must not claim an official tier, and the card's urgent
# wording is pinned.

_TH_TOTAL_INCIDENTS = _TH_INCIDENTS
_OFFICIAL_TIER_CLAIMS = (
    "emergency warning still active",
    "emergency warning",
    "watch and act",
    "advice",
)


def test_alert_status_card_state_mode_untiered_extreme_with_advice_is_urgent() -> None:
    """State mode has only total incidents; Advice must not mask untiered extreme."""
    for extra in (
        {f"binary_sensor.{_TH}_advice": "on"},
        {f"binary_sensor.{_TH}_advice": "on", f"binary_sensor.{_TH}_watch_and_act": "on"},
    ):
        states = {**_TH_UNTIERED, **extra}
        rendered = _render_alert_status_card(
            states, [*_UNTIERED_EXTREME, *_ADVICE_EXTREME], _TH_TOTAL_INCIDENTS
        )
        _assert_urgent_untiered_message(rendered)
        assert "## ADVICE" not in rendered
        assert "WATCH AND ACT" not in rendered


def test_alert_status_card_extreme_with_advice_and_no_incident_list_is_urgent() -> None:
    """Hazard extreme with Advice on but no incidents list cannot prove a tier: urgent."""
    states = {**_TH_UNTIERED, f"binary_sensor.{_TH}_advice": "on"}
    for incidents in (None, []):
        rendered = _render_alert_status_card(states, incidents, _TH_TOTAL_INCIDENTS)
        _assert_urgent_untiered_message(rendered)
        assert "## ADVICE" not in rendered


def test_alert_status_card_reads_total_incidents_sensor() -> None:
    """The card reads the incidents list from the sensor present in every mode."""
    text = _CARD.read_text()
    assert f"state_attr('{_TH_TOTAL_INCIDENTS}', 'incidents')" in text
    assert "_nearby_incidents'" not in text


def test_alert_status_card_urgent_wording_is_pinned() -> None:
    """The urgent heading and the source-instructions line must not drift."""
    rendered = _render_alert_status_card(_TH_UNTIERED, _UNTIERED_EXTREME, _TH_TOTAL_INCIDENTS)
    lines = [line.strip() for line in rendered.splitlines()]
    assert "## URGENT: EXTREME HAZARD" in lines
    assert (
        "Check the source instructions now. Follow official warnings and the issuing authority\N{RIGHT SINGLE QUOTATION MARK}s instructions.**"
        in lines
    )


def _assert_no_official_tier_claim(note: dict[str, object]) -> None:
    for field in ("title", "message"):
        lowered = str(note[field]).lower()
        for claim in _OFFICIAL_TIER_CLAIMS:
            assert claim not in lowered, (field, claim)


def test_appdaemon_untiered_extreme_title_and_message_claim_no_official_tier() -> None:
    """The untiered notification never claims an official tier in title or message."""
    for incidents in (_UNTIERED_EXTREME, None, []):
        states: dict[str, object] = {
            _HAZARD_SENSOR: "extreme",
            _ACTIVE: "on",
            _EMERGENCY: "off",
            _WATCH: "off",
        }
        if incidents is not None:
            states[f"{_nearby_incidents_entity_id()}.incidents"] = incidents
        notes = _notifications(_run_appdaemon_withdrawal(states))
        assert len(notes) == 1
        _assert_no_official_tier_claim(notes[0])


def test_api_reference_documents_live_variants() -> None:
    """Pin the documented live API variants for issue #146."""
    text = (DOCS / "api-reference.md").read_text(encoding="utf-8")
    assert "## Live API Variants (issue #146)" in text
    assert "Geohash search" in text
    assert "National feed" in text
    assert "38 lacked top-level `id`" in text
    assert "is not an all-clear" in text
    assert "not a geohash list" in text


def test_docs_use_real_nearby_incidents_entity_name() -> None:
    """No doc may name the stale entity 'home_incidents_nearby' (issue #175).

    The entity HA creates is sensor.abc_emergency_home_nearby_incidents.
    """
    stale = "abc_emergency_home_incidents_nearby"
    offenders = [
        path.relative_to(DOCS.parent).as_posix()
        for path in sorted(DOCS.glob("*.md"))
        if stale in path.read_text()
    ]
    assert offenders == []


def test_no_untiered_recipe_that_can_miss_a_covering_polygon() -> None:
    """Keep the warning where users previously copied the example (#278)."""
    section = _automation_section("## Severe Hazard With No Official Tier")
    assert not _yaml_blocks(section)
    assert "abc_emergency_untiered_extreme" in section
    for text in (section, (DOCS.parent / "CHANGELOG.md").read_text().split("### Added", 1)[0]):
        assert "Severe Hazard, No Official Tier" in text
        assert "Disable copies" in text
        assert "Check official warnings" in text
    assert "polygon" in section and "Emergency Warning" in section
    assert "Extreme hazard nearby - check source" not in (DOCS / "automations.md").read_text()


def test_automations_untiered_coverage_is_qualified() -> None:
    """The untiered section must not state coverage as unconditional (issue #175).

    The trigger fires on a rising edge only, so an untiered extreme already
    present does not fire it, and another incident holding Watch and Act or
    Emergency Warning delays it. The text must say so.
    """
    section = _historical_untiered()
    assert "That covers a new untiered extreme hazard" not in section
    assert "already present" in section
    assert "delayed" in section
    assert "Watch and Act" in section


def test_docs_have_no_stale_nearby_incidents_entity_ids() -> None:
    """No doc may name a stale nearby-incidents entity ID (issue #175).

    The entity name is "Nearby Incidents", so HA creates
    sensor.abc_emergency_<zone>_nearby_incidents. The old
    *_incidents_nearby form does not exist.
    """
    stale = (
        "sensor.abc_emergency_office_incidents_nearby",
        "sensor.abc_emergency_beach_house_incidents_nearby",
        "abc_emergency_*_incidents_nearby",
        "abc_emergency_[name]_incidents_nearby",
    )
    scanned = [*sorted(DOCS.glob("*.md")), DOCS.parent / "README.md"]
    offenders = [
        f"{path.relative_to(DOCS.parent).as_posix()}: {needle}"
        for path in scanned
        for needle in stale
        if needle in path.read_text()
    ]
    assert offenders == []


# Issue #192: the Family Location Check script must not render "Clear" for a
# family member whose active_alert sensor is unavailable or unknown.

_FAMILY_SENSORS = {
    "Home": "binary_sensor.abc_emergency_home_active_alert",
    "Dad": "binary_sensor.abc_emergency_dad_active_alert",
    "Mum": "binary_sensor.abc_emergency_mum_active_alert",
}


def _family_location_check_message_template() -> str:
    """Retain #192 coverage on the historical script withdrawn for #278."""
    fixture = Path(__file__).parent / "fixtures/withdrawn_family_check.txt"
    parsed = yaml.safe_load("\n".join(line[2:] for line in fixture.read_text().splitlines()[1:]))
    return str(parsed["script"]["family_location_check"]["sequence"][0]["data"]["message"])


def _render_family_location_check(states: dict[str, str]) -> str:
    """Render the family check message against stub active_alert sensor states."""
    template = _family_location_check_message_template()
    env = Environment(autoescape=False)
    return str(
        env.from_string(template).render(
            is_state=lambda entity_id, state: states.get(entity_id) == state,
            states=lambda entity_id: states.get(entity_id, "unknown"),
        )
    )


def _family_status_line(rendered: str, name: str) -> str:
    """Return the status line for one family member from the rendered message."""
    return next(line for line in rendered.splitlines() if f"{name}:" in line)


def test_family_location_check_unavailable_sensor_is_never_clear() -> None:
    """An unavailable or unknown active_alert sensor must not render as 'Clear'."""
    for name, sensor_entity in _FAMILY_SENSORS.items():
        for value in ("unavailable", "unknown"):
            states = dict.fromkeys(_FAMILY_SENSORS.values(), "off")
            states[sensor_entity] = value
            rendered = _render_family_location_check(states)
            line = _family_status_line(rendered, name)
            assert "Clear" not in line, (name, value, line)
            assert "ALERT" not in line, (name, value, line)
            assert "Unknown" in line, (name, value, line)


def test_family_location_check_off_sensor_still_shows_clear() -> None:
    """A confirmed-off active_alert sensor must keep showing 'Clear'."""
    states = dict.fromkeys(_FAMILY_SENSORS.values(), "off")
    rendered = _render_family_location_check(states)
    for name in _FAMILY_SENSORS:
        line = _family_status_line(rendered, name)
        assert "Clear" in line, (name, line)
        assert "Unknown" not in line, (name, line)


def test_family_location_check_on_sensor_still_shows_alert() -> None:
    """A confirmed-on active_alert sensor must keep showing 'ALERT'."""
    for name, sensor_entity in _FAMILY_SENSORS.items():
        states = dict.fromkeys(_FAMILY_SENSORS.values(), "off")
        states[sensor_entity] = "on"
        rendered = _render_family_location_check(states)
        line = _family_status_line(rendered, name)
        assert "ALERT" in line, (name, line)
        assert "Clear" not in line, (name, line)
        assert "Unknown" not in line, (name, line)
