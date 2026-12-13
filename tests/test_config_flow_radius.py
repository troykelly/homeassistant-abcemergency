"""Tests for setting all hazard radii together with individual overrides (#254).

Every flow here runs through Home Assistant's real flow managers, so each
submission is validated by the schema backend of the installed Core
(voluptuous or probatio) before the step sees it. No test contacts ABC.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_ENTITY_SOURCE,
    CONF_INSTANCE_TYPE,
    CONF_PERSON_ENTITY_ID,
    CONF_PERSON_NAME,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_PERSON,
    INSTANCE_TYPE_ZONE,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from homeassistant.core import HomeAssistant

TYPES = ("bushfire", "earthquake", "storm", "flood", "fire", "heat", "other")
KEYS = tuple(f"radius_{name}" for name in TYPES)
DEFAULTS = (50, 100, 75, 30, 10, 100, 25)
INTEGRATION = Path(__file__).parents[1] / "custom_components" / "abcemergency"
EMPTY_FEED = {
    "emergencies": [],
    "features": [],
    "mapBound": [[140.0, -38.0], [154.0, -28.0]],
    "stateName": "nsw",
    "incidentsNumber": 0,
    "stateCount": 0,
}


def radii(*values: float) -> dict[str, float]:
    """Return the seven stored radius keys with the given values."""
    return dict(zip(KEYS, values, strict=True))


def km(suffix: str, *values: int | str) -> dict[str, str]:
    """Return review or summary placeholders for the seven types."""
    return {
        name + suffix: value if isinstance(value, str) else f"{value} km"
        for name, value in zip(TYPES, values, strict=True)
    }


def suggested(result: dict[str, Any]) -> dict[str, Any]:
    """Return the values the frontend would prefill into a form."""
    return {
        str(marker): marker.description["suggested_value"]
        for marker in result["data_schema"].schema
        if marker.description and "suggested_value" in marker.description
    }


def act(result: dict[str, Any], action: str) -> dict[str, str]:
    """Answer a review with the field name that this review asks for."""
    (field,) = result["data_schema"].schema
    return {str(field): action}


@pytest.fixture
def api() -> Generator[AsyncMock]:
    """Replace the ABC client so entries really set up and reload offline."""
    feed = AsyncMock(return_value=EMPTY_FEED)
    with patch("custom_components.abcemergency.ABCEmergencyClient") as client:
        client.return_value.async_get_emergencies_by_state = feed
        yield feed


async def start_setup(hass: HomeAssistant, kind: str) -> dict[str, Any]:
    """Drive a setup flow up to the radius mode step."""
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {CONF_INSTANCE_TYPE: kind})
    if kind == INSTANCE_TYPE_ZONE:
        target: dict[str, Any] = {
            CONF_ZONE_NAME: "Test",
            "location": {"latitude": -33.8688, "longitude": 151.2093},
        }
    else:
        hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
        target = {CONF_PERSON_ENTITY_ID: "person.alex"}
    return await flow.async_configure(result["flow_id"], target)


async def add_entry(
    hass: HomeAssistant,
    data: dict[str, float] | None = None,
    options: dict[str, float] | None = None,
) -> MockConfigEntry:
    """Add and really set up a zone entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="ABC Emergency (Test)",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Test",
            CONF_LATITUDE: -33.8688,
            CONF_LONGITUDE: 151.2093,
            CONF_ENTITY_SOURCE: "ABC Emergency (Test)",
            **(data if data is not None else radii(*DEFAULTS)),
        },
        options=options or {},
        unique_id="abc_emergency_zone_test",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.mark.parametrize(
    ("kind", "prefix", "title"),
    [
        (INSTANCE_TYPE_ZONE, "zone_", "ABC Emergency (Test)"),
        (INSTANCE_TYPE_PERSON, "person_", "ABC Emergency (Alex)"),
    ],
)
async def test_setup_apply_all_reviews_before_creating(
    hass: HomeAssistant, api: AsyncMock, kind: str, prefix: str, title: str
) -> None:
    """Setup shows defaults, reviews final values and creates only on confirm."""
    flow = hass.config_entries.flow
    result = await start_setup(hass, kind)
    assert result["step_id"] == f"{prefix}radius_mode"
    assert result["description_placeholders"] == km("", *DEFAULTS)

    result = await flow.async_configure(result["flow_id"], {"radius_mode": "all"})
    assert result["step_id"] == f"{prefix}radius_all"
    assert suggested(result) == {"radius_all": 50, "keep_types": []}

    result = await flow.async_configure(
        result["flow_id"], {"radius_all": 500, "keep_types": ["earthquake"]}
    )
    assert result["step_id"] == f"{prefix}radius_review"
    assert result["description_placeholders"] == {
        "shared": "500 km",
        "count": "1",
        **km("_now", *DEFAULTS),
        **km("_own", "—", 100, "—", "—", "—", "—", "—"),
        **km("_new", 500, 100, 500, 500, 500, 500, 500),
    }
    assert not hass.config_entries.async_entries(DOMAIN)

    result = await flow.async_configure(result["flow_id"], {"radius_action": "confirm"})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == title
    assert result["data"][CONF_ENTITY_SOURCE] == title
    stored = {key: value for key, value in result["data"].items() if key.startswith("radius")}
    assert stored == radii(500, 100, 500, 500, 500, 500, 500)
    if kind == INSTANCE_TYPE_PERSON:
        assert result["data"][CONF_PERSON_NAME] == "Alex"


@pytest.mark.parametrize("kind", [INSTANCE_TYPE_ZONE, INSTANCE_TYPE_PERSON])
async def test_setup_cancel_creates_nothing(hass: HomeAssistant, kind: str) -> None:
    """Cancel on the review aborts setup without an entry."""
    flow = hass.config_entries.flow
    result = await start_setup(hass, kind)
    result = await flow.async_configure(result["flow_id"], {"radius_mode": "all"})
    result = await flow.async_configure(result["flow_id"], {"radius_all": 1})
    result = await flow.async_configure(result["flow_id"], {"radius_action": "cancel"})

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "radius_setup_cancelled"
    assert not hass.config_entries.async_entries(DOMAIN)


@pytest.mark.parametrize("bad", [0, 501, 2.5, -1, float("nan"), float("inf")])
@pytest.mark.parametrize("surface", ["setup", "options"])
async def test_invalid_radius_is_rejected_everywhere(
    hass: HomeAssistant, api: AsyncMock, surface: str, bad: float
) -> None:
    """Shared, separate and review edit forms use the same 1-500 whole km rule."""
    error = "whole_km"
    bad_radii = radii(bad, 100, 75, 30, 10, 100, 25)

    async def start() -> tuple[Any, dict[str, Any]]:
        if surface == "setup":
            return hass.config_entries.flow, await start_setup(hass, INSTANCE_TYPE_ZONE)
        entry = hass.config_entries.async_entries(DOMAIN)
        target = entry[0] if entry else await add_entry(hass)
        manager = hass.config_entries.options
        return manager, await manager.async_init(target.entry_id)

    flow, result = await start()
    result = await flow.async_configure(result["flow_id"], {"radius_mode": "separate"})
    separate = result["step_id"]
    result = await flow.async_configure(result["flow_id"], bad_radii)
    assert result["step_id"] == separate
    assert result["errors"] == {"radius_bushfire": error}
    assert str(suggested(result)["radius_bushfire"]) == str(float(bad))
    flow.async_abort(result["flow_id"])

    flow, result = await start()
    result = await flow.async_configure(result["flow_id"], {"radius_mode": "all"})
    result = await flow.async_configure(
        result["flow_id"], {"radius_all": bad, "keep_types": ["heat"]}
    )
    assert result["step_id"].endswith("radius_all")
    assert result["errors"] == {"radius_all": error}
    assert suggested(result)["keep_types"] == ["heat"]

    result = await flow.async_configure(result["flow_id"], {"radius_all": 40})
    result = await flow.async_configure(result["flow_id"], {"radius_action": "edit"})
    assert result["step_id"].endswith("radius_edit")
    result = await flow.async_configure(result["flow_id"], bad_radii)
    assert result["step_id"].endswith("radius_edit")
    assert result["errors"] == {"radius_bushfire": error}


async def test_options_apply_all_keeps_custom_values_and_reloads_once(
    hass: HomeAssistant, api: AsyncMock
) -> None:
    """Options win over data, customs are preticked, confirm reloads exactly once."""
    entry = await add_entry(hass, options=radii(50, 250, 75, 30, 10, 100, 1))
    registry = er.async_get(hass)
    identities = {
        (item.entity_id, item.unique_id)
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert identities
    data_before = dict(entry.data)
    manager = hass.config_entries.options

    with patch.object(
        hass.config_entries, "async_reload", wraps=hass.config_entries.async_reload
    ) as reload:
        result = await manager.async_init(entry.entry_id)
        assert result["description_placeholders"] == km("", 50, 250, 75, 30, 10, 100, 1)
        result = await manager.async_configure(result["flow_id"], {"radius_mode": "all"})
        assert suggested(result) == {"radius_all": 50, "keep_types": ["earthquake", "other"]}
        result = await manager.async_configure(
            result["flow_id"], {"radius_all": 40, "keep_types": ["earthquake", "other"]}
        )
        assert result["step_id"] == "radius_review"
        assert entry.options == radii(50, 250, 75, 30, 10, 100, 1)
        assert reload.call_count == 0

        result = await manager.async_configure(result["flow_id"], {"radius_action": "confirm"})
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == radii(40, 250, 40, 40, 40, 40, 1)
    assert entry.data == data_before
    assert reload.call_count == 1
    assert identities == {
        (item.entity_id, item.unique_id)
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert hass.data[DOMAIN][entry.entry_id]._radii == dict(
        zip(TYPES, (40, 250, 40, 40, 40, 40, 1), strict=True)
    )

    result = await manager.async_init(entry.entry_id)
    assert result["description_placeholders"] == km("", 40, 250, 40, 40, 40, 40, 1)
    result = await manager.async_configure(result["flow_id"], {"radius_mode": "all"})
    assert suggested(result) == {"radius_all": 40, "keep_types": ["earthquake", "other"]}


async def test_options_cancel_leaves_entry_untouched(hass: HomeAssistant, api: AsyncMock) -> None:
    """Cancel writes nothing and does not reload, and reopening shows old values."""
    entry = await add_entry(hass, data=radii(5, 100, 75, 30, 10, 100, 25))
    data_before = dict(entry.data)
    manager = hass.config_entries.options

    with patch.object(hass.config_entries, "async_reload") as reload:
        result = await manager.async_init(entry.entry_id)
        result = await manager.async_configure(result["flow_id"], {"radius_mode": "all"})
        result = await manager.async_configure(result["flow_id"], {"radius_all": 90})
        result = await manager.async_configure(result["flow_id"], {"radius_action": "cancel"})
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "radius_discarded"
    assert entry.data == data_before
    assert entry.options == {}
    reload.assert_not_called()
    result = await manager.async_init(entry.entry_id)
    assert result["description_placeholders"] == km("", 5, 100, 75, 30, 10, 100, 25)


async def test_edits_return_to_review_and_survive_a_new_shared_value(
    hass: HomeAssistant, api: AsyncMock
) -> None:
    """A ticked type keeps its edited value, even one equal to the shared radius."""
    entry = await add_entry(hass, options=radii(50, 100, 75, 30, 10, 100, 25))
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    flow_id = result["flow_id"]
    await manager.async_configure(flow_id, {"radius_mode": "all"})
    await manager.async_configure(flow_id, {"radius_all": 40})

    result = await manager.async_configure(flow_id, {"radius_action": "edit"})
    assert result["step_id"] == "radius_edit"
    assert {str(key): key.default() for key in result["data_schema"].schema} == radii(
        40, 40, 40, 40, 40, 40, 40
    )
    result = await manager.async_configure(flow_id, radii(1, 500, 40, 40, 40, 40, 40))
    assert result["step_id"] == "radius_review"
    assert result["description_placeholders"]["count"] == "2"
    assert result["description_placeholders"]["bushfire_own"] == "1 km"

    result = await manager.async_configure(flow_id, {"radius_action": "shared"})
    assert suggested(result) == {"radius_all": 40, "keep_types": ["bushfire", "earthquake"]}
    result = await manager.async_configure(
        flow_id, {"radius_all": 1, "keep_types": ["bushfire", "earthquake", "storm"]}
    )
    assert result["description_placeholders"]["bushfire_new"] == "1 km"
    assert result["description_placeholders"]["earthquake_new"] == "500 km"
    # storm was never edited, so ticking it keeps its current radius
    assert result["description_placeholders"]["storm_new"] == "75 km"

    result = await manager.async_configure(flow_id, {"radius_action": "shared"})
    result = await manager.async_configure(flow_id, {"radius_all": 60, "keep_types": ["bushfire"]})
    result = await manager.async_configure(flow_id, {"radius_action": "confirm"})
    await hass.async_block_till_done()
    assert entry.options == radii(1, 60, 60, 60, 60, 60, 60)


async def test_options_separate_saves_without_review(hass: HomeAssistant, api: AsyncMock) -> None:
    """The seven-field form still saves on submit."""
    entry = await add_entry(hass)
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(result["flow_id"], {"radius_mode": "separate"})
    assert result["step_id"] == "radius"
    result = await manager.async_configure(result["flow_id"], radii(1, 500, 3, 4, 5, 6, 7))
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == radii(1, 500, 3, 4, 5, 6, 7)


@pytest.mark.parametrize("surface", ["setup", "options"])
async def test_every_step_is_translated_and_survives_an_empty_submit(
    hass: HomeAssistant, api: AsyncMock, surface: str
) -> None:
    """Each radius form redisplays without input and has complete English copy."""
    if surface == "setup":
        flow: Any = hass.config_entries.flow
        result = await start_setup(hass, INSTANCE_TYPE_ZONE)
        section = "config"
        prefix = "zone_"
    else:
        entry = await add_entry(hass)
        flow = hass.config_entries.options
        result = await flow.async_init(entry.entry_id)
        section = "options"
        prefix = ""
    strings = json.loads((INTEGRATION / "strings.json").read_text())

    async def check(result: dict[str, Any], step: str) -> None:
        assert result["step_id"] == prefix + step
        again = await flow.async_configure(result["flow_id"])
        assert again["step_id"] == result["step_id"]
        copy = strings[section]["step"][result["step_id"]]
        fields = {str(key) for key in result["data_schema"].schema}
        # Later action names are only used by reviews shown after a conflict.
        assert fields == {key for key in copy["data"] if not key.startswith("radius_action_")}
        used = set(re.findall(r"\{(\w+)\}", copy["description"]))
        assert used <= set(result.get("description_placeholders") or {})

    flow_id = result["flow_id"]
    await check(result, "radius_mode")
    await check(await flow.async_configure(flow_id, {"radius_mode": "all"}), "radius_all")
    await check(await flow.async_configure(flow_id, {"radius_all": 40}), "radius_review")
    await check(await flow.async_configure(flow_id, {"radius_action": "edit"}), "radius_edit")
    flow.async_abort(flow_id)
    result = (
        await start_setup(hass, INSTANCE_TYPE_PERSON)
        if surface == "setup"
        else await flow.async_init(entry.entry_id)
    )
    if surface == "setup":
        prefix = "person_"
    await check(
        await flow.async_configure(result["flow_id"], {"radius_mode": "separate"}), "radius"
    )


def test_translations_offer_the_same_labels_for_setup_and_options() -> None:
    """Setup and options share field labels, errors and containment guidance."""
    strings = json.loads((INTEGRATION / "strings.json").read_text())
    assert strings == json.loads((INTEGRATION / "translations" / "en.json").read_text())
    config, options = strings["config"], strings["options"]
    assert config["error"]["whole_km"] == options["error"]["whole_km"]
    assert "radius_setup_cancelled" in config["abort"]
    assert "radius_discarded" in options["abort"]

    labels = options["step"]["radius"]["data"]
    assert set(labels) == set(KEYS)
    for prefix, steps in (
        ("", options["step"]),
        ("zone_", config["step"]),
        ("person_", config["step"]),
    ):
        assert steps[f"{prefix}radius"]["data"] == labels
        assert steps[f"{prefix}radius_edit"]["data"] == labels
        for step in ("radius_mode", "radius"):
            assert "warning area" in steps[prefix + step]["description"]
        assert "suggestion" in steps[f"{prefix}radius_all"]["data_description"]["keep_types"]

    selector = strings["selector"]
    assert set(selector["radius_type"]["options"]) == set(TYPES)
    assert set(selector["radius_mode"]["options"]) == {"all", "separate"}
    for scope in ("review_setup", "review_options"):
        assert set(selector[scope]["options"]) == {"edit", "shared", "confirm", "cancel"}


async def open_options(hass: HomeAssistant, entry: MockConfigEntry, mode: str) -> str:
    """Open an options flow and choose a radius mode."""
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    await manager.async_configure(result["flow_id"], {"radius_mode": mode})
    return str(result["flow_id"])


async def save_separately(hass: HomeAssistant, entry: MockConfigEntry, *values: int) -> None:
    """Save radii through a second, independent options flow."""
    manager = hass.config_entries.options
    flow_id = await open_options(hass, entry, "separate")
    result = await manager.async_configure(flow_id, radii(*values))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("keep", "expected_earthquake"),
    [(["earthquake"], 250), ([], 40)],
)
async def test_stale_bulk_confirm_shows_the_newer_values_first(
    hass: HomeAssistant, api: AsyncMock, keep: list[str], expected_earthquake: int
) -> None:
    """A concurrent save is shown on a refreshed review before A can overwrite it."""
    entry = await add_entry(hass)
    manager = hass.config_entries.options
    first = await open_options(hass, entry, "all")
    await manager.async_configure(first, {"radius_all": 40, "keep_types": keep})
    await save_separately(hass, entry, 50, 250, 75, 30, 10, 100, 25)

    result = await manager.async_configure(first, {"radius_action": "confirm"})

    assert result["step_id"] == "radius_review"
    assert result["errors"] == {"base": "radius_conflict"}
    assert result["description_placeholders"]["earthquake_now"] == "250 km"
    assert result["description_placeholders"]["earthquake_new"] == f"{expected_earthquake} km"
    assert entry.options == radii(50, 250, 75, 30, 10, 100, 25)

    result = await manager.async_configure(first, act(result, "confirm"))
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == radii(40, expected_earthquake, 40, 40, 40, 40, 40)


async def test_save_before_the_review_is_shown_on_that_review(
    hass: HomeAssistant, api: AsyncMock
) -> None:
    """A change made while A enters the shared radius is flagged at once."""
    entry = await add_entry(hass)
    manager = hass.config_entries.options
    first = await open_options(hass, entry, "all")
    await save_separately(hass, entry, 50, 250, 75, 30, 10, 100, 25)

    result = await manager.async_configure(first, {"radius_all": 40, "keep_types": ["earthquake"]})

    assert result["errors"] == {"base": "radius_conflict"}
    assert result["description_placeholders"]["earthquake_new"] == "250 km"
    result = await manager.async_configure(first, act(result, "confirm"))
    await hass.async_block_till_done()
    assert entry.options == radii(40, 250, 40, 40, 40, 40, 40)


async def test_edited_override_survives_a_concurrent_save(
    hass: HomeAssistant, api: AsyncMock
) -> None:
    """A keeps what was typed; kept types that were not typed follow the newer save."""
    entry = await add_entry(hass)
    manager = hass.config_entries.options
    first = await open_options(hass, entry, "all")
    await manager.async_configure(first, {"radius_all": 40, "keep_types": ["storm", "heat"]})
    await manager.async_configure(first, {"radius_action": "edit"})
    await manager.async_configure(first, radii(40, 40, 75, 40, 40, 111, 40))
    await save_separately(hass, entry, 50, 100, 200, 30, 10, 300, 25)

    result = await manager.async_configure(first, {"radius_action": "confirm"})
    assert result["errors"] == {"base": "radius_conflict"}
    result = await manager.async_configure(first, act(result, "shared"))
    assert suggested(result) == {"radius_all": 40, "keep_types": ["storm", "heat"]}
    result = await manager.async_configure(
        first, {"radius_all": 40, "keep_types": ["storm", "heat"]}
    )
    await manager.async_configure(first, act(result, "confirm"))
    await hass.async_block_till_done()

    assert entry.options == radii(40, 40, 200, 40, 40, 111, 40)


async def test_stale_separate_form_merges_only_edited_fields(
    hass: HomeAssistant, api: AsyncMock
) -> None:
    """The seven-field form cannot silently undo a concurrent save."""
    entry = await add_entry(hass)
    manager = hass.config_entries.options
    first = await open_options(hass, entry, "separate")
    await save_separately(hass, entry, 50, 250, 75, 30, 10, 100, 25)

    result = await manager.async_configure(first, radii(60, 100, 75, 30, 10, 100, 25))

    assert result["step_id"] == "radius_review"
    assert result["errors"] == {"base": "radius_conflict"}
    assert result["description_placeholders"] == {
        "shared": "—",
        "count": "7",
        **km("_now", 50, 250, 75, 30, 10, 100, 25),
        **km("_own", 60, 250, 75, 30, 10, 100, 25),
        **km("_new", 60, 250, 75, 30, 10, 100, 25),
    }
    assert entry.options == radii(50, 250, 75, 30, 10, 100, 25)

    # A later save still updates every field this flow did not change.
    await save_separately(hass, entry, 50, 250, 75, 30, 10, 100, 99)
    result = await manager.async_configure(first, act(result, "confirm"))
    assert result["errors"] == {"base": "radius_conflict"}
    result = await manager.async_configure(first, act(result, "confirm"))
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == radii(60, 250, 75, 30, 10, 100, 99)


@pytest.mark.parametrize("path", ["separate", "review"])
async def test_a_repeated_submit_never_confirms_a_conflict(
    hass: HomeAssistant, api: AsyncMock, path: str
) -> None:
    """The frontend can send one Enter press twice; the second must not save.

    Each round saves elsewhere and then sends the same input twice.
    """
    entry = await add_entry(hass)
    manager = hass.config_entries.options
    first = await open_options(hass, entry, "all" if path == "review" else "separate")
    if path == "review":
        result = await manager.async_configure(first, {"radius_all": 40})
        submit: dict[str, Any] = act(result, "confirm")
    else:
        submit = radii(60, 100, 75, 30, 10, 100, 25)
    rounds = 2 if path == "review" else 1

    for other in (31, 32)[:rounds]:
        await save_separately(hass, entry, 50, 100, 75, 30, 10, 100, other)
        stored = dict(entry.options)
        result, repeat = await asyncio.gather(
            manager.async_configure(first, submit),
            manager.async_configure(first, submit),
            return_exceptions=True,
        )
        assert result["errors"] == {"base": "radius_conflict"}
        assert isinstance(repeat, InvalidData)
        await hass.async_block_till_done()
        assert entry.options == stored
        submit = act(result, "confirm")

    result = await manager.async_configure(first, submit)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_typed_values_stay_ticked_after_a_separate_form_conflict(
    hass: HomeAssistant, api: AsyncMock
) -> None:
    """A typed value equal to its default is still offered as one to keep."""
    entry = await add_entry(hass, data=radii(70, 100, 75, 30, 10, 100, 25))
    manager = hass.config_entries.options
    first = await open_options(hass, entry, "separate")
    await save_separately(hass, entry, 70, 100, 75, 30, 10, 100, 99)

    result = await manager.async_configure(first, radii(50, 100, 75, 30, 10, 100, 25))
    result = await manager.async_configure(first, act(result, "shared"))

    assert suggested(result) == {"radius_all": 50, "keep_types": ["bushfire", "other"]}


def test_conflict_error_is_translated() -> None:
    """Options explain why the values were shown again."""
    strings = json.loads((INTEGRATION / "strings.json").read_text())
    assert "changed" in strings["options"]["error"]["radius_conflict"]


@pytest.mark.parametrize("path", ["separate", "review"])
@pytest.mark.parametrize("radius_conflict", [False, True])
async def test_save_keeps_the_latest_non_radius_options(
    hass: HomeAssistant, api: AsyncMock, path: str, radius_conflict: bool
) -> None:
    """Home Assistant replaces all options, so a save must carry the other keys."""
    entry = await add_entry(
        hass, options={"changed": "old", "removed": True, "nested": {"list": [1, 2]}}
    )
    manager = hass.config_entries.options
    flow_id = await open_options(hass, entry, "all" if path == "review" else "separate")
    if path == "review":
        await manager.async_configure(flow_id, {"radius_all": 40})

    latest = {"changed": "new", "added": None, "nested": {"list": [1, 2]}}
    stored = radii(50, 250, 75, 30, 10, 100, 25) if radius_conflict else {}
    hass.config_entries.async_update_entry(entry, options={**latest, **stored})
    await hass.async_block_till_done()

    submit: dict[str, Any] = (
        {"radius_action": "confirm"} if path == "review" else radii(60, 100, 75, 30, 10, 100, 25)
    )
    result = await manager.async_configure(flow_id, submit)
    if radius_conflict:
        assert result["errors"] == {"base": "radius_conflict"}
        assert entry.options == {**latest, **stored}
        result = await manager.async_configure(flow_id, act(result, "confirm"))
    else:
        assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    if path == "review":
        saved = radii(40, 40, 40, 40, 40, 40, 40)
    else:
        saved = radii(60, 250 if radius_conflict else 100, 75, 30, 10, 100, 25)
    assert entry.options == {**latest, **saved}


@pytest.mark.parametrize("path", ["separate", "review"])
async def test_no_earlier_submit_is_ever_accepted_again(
    hass: HomeAssistant, api: AsyncMock, path: str
) -> None:
    """A delayed duplicate of any earlier input cannot save after later conflicts.

    After too many concurrent saves the flow aborts instead of reusing a name.
    """
    entry = await add_entry(hass, options={"other": "kept"})
    manager = hass.config_entries.options
    first = await open_options(hass, entry, "all" if path == "review" else "separate")
    if path == "review":
        result = await manager.async_configure(first, {"radius_all": 40})
        submit: dict[str, Any] = act(result, "confirm")
    else:
        submit = radii(60, 100, 75, 30, 10, 100, 25)

    earlier: list[dict[str, Any]] = []
    for other in range(31, 41):
        await save_separately(hass, entry, 50, 100, 75, 30, 10, 100, other)
        stored = dict(entry.options)
        result = await manager.async_configure(first, submit)
        if result["type"] is FlowResultType.ABORT:
            break
        assert result["errors"] == {"base": "radius_conflict"}
        earlier.append(submit)
        for stale in earlier:
            with pytest.raises(InvalidData):
                await manager.async_configure(first, stale)
        assert entry.options == stored
        submit = act(result, "confirm")

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "radius_changed_too_often"
    assert len(earlier) == 9
    assert entry.options == stored
    assert entry.options["other"] == "kept"


def test_every_review_action_name_is_translated() -> None:
    """Each name a review can ask for has the same label; the abort is explained."""
    strings = json.loads((INTEGRATION / "strings.json").read_text())
    data = strings["options"]["step"]["radius_review"]["data"]
    names = ["radius_action", *(f"radius_action_{number}" for number in range(2, 11))]
    assert data == dict.fromkeys(names, data["radius_action"])
    assert "Nothing was saved" in strings["options"]["abort"]["radius_changed_too_often"]
