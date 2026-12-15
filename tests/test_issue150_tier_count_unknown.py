"""Official-tier counts distinguish a proven zero from unknown (issue #150)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    CONF_ZONE_NAME,
    DOMAIN,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
)

_TIER_KEYS = ("advices", "watch_and_acts", "emergency_warnings")
_TEXT = {"moderate": "Advice", "severe": "Watch and Act", "extreme": "Emergency", "minor": ""}


def _response(*levels: str, unreadable: int = 0) -> dict[str, Any]:
    """Return a synthetic state feed; unreadable cards lack an identity."""
    cards: list[dict[str, Any]] = []
    features: list[dict[str, Any]] = []
    for index, level in enumerate((*levels, *("moderate",) * unreadable)):
        card_id = f"SYNTH-{index}"
        point = {"type": "Point", "coordinates": [151.2, -33.87]}
        card: dict[str, Any] = {
            "id": card_id,
            "headline": f"Synthetic incident {index}",
            "to": f"/emergency/warning/{card_id}",
            "alertLevelInfoPrepared": {"text": _TEXT[level], "level": level, "style": level},
            "emergencyTimestampPrepared": {
                "date": "2025-12-06T05:34:00+00:00",
                "formattedTime": "4:34:00 pm AEDT",
                "prefix": "Effective from",
                "updatedTime": "2025-12-06T05:53:02+00:00",
            },
            "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
            "cardBody": {"type": "Bush Fire", "size": "1 ha", "status": "", "source": ""},
            "geometry": {
                "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                "type": "GeometryCollection",
                "geometries": [point],
            },
        }
        if index >= len(levels):
            del card["id"]
        else:
            features.append(
                {
                    "type": "Feature",
                    "id": card_id,
                    "geometry": point,
                    "properties": {
                        "id": card_id,
                        "state": "nsw",
                        "headline": "Synthetic",
                        "alertLevel": level,
                    },
                }
            )
        cards.append(card)
    return {
        "emergencies": cards,
        "features": features,
        "mapBound": [],
        "stateName": "nsw",
        "incidentsNumber": len(cards),
        "stateCount": len(cards),
    }


Poll = Any


@pytest.fixture
async def poll(hass: HomeAssistant) -> Any:
    """Load a state entry and return a helper that polls a synthetic feed."""
    client = MagicMock()
    client.async_get_emergencies_by_state = AsyncMock(return_value=_response())
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="ABC Emergency (NSW)",
        data={CONF_INSTANCE_TYPE: INSTANCE_TYPE_STATE, CONF_STATE: "nsw"},
        unique_id="abc_emergency_state_nsw",
    )
    entry.add_to_hass(hass)
    with patch("custom_components.abcemergency.ABCEmergencyClient", return_value=client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        flags: dict[str, object] = {}

        async def _poll(response: dict[str, Any]) -> dict[str, tuple[str, object]]:
            client.async_get_emergencies_by_state.return_value = response
            await hass.data[DOMAIN][entry.entry_id].async_refresh()
            await hass.async_block_till_done()
            registry = er.async_get(hass)
            result: dict[str, tuple[str, object]] = {}
            for key in _TIER_KEYS:
                entity_id = registry.async_get_entity_id(
                    "sensor", DOMAIN, f"{entry.entry_id}_{key}"
                )
                assert entity_id is not None
                state = hass.states.get(entity_id)
                assert state is not None
                result[key] = (state.state, state.attributes.get("feed_complete"))
                flags[key] = state.attributes.get("count_may_be_incomplete")
            return result

        _poll.incomplete = lambda: dict(flags)  # type: ignore[attr-defined]
        yield _poll
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_complete_feed_gives_exact_disjoint_counts(poll: Poll) -> None:
    """Informational incidents are excluded and each tier is counted once."""
    result = await poll(
        _response("moderate", "moderate", "severe", "extreme", "minor", "minor", "minor")
    )
    assert result == {
        "advices": ("2", True),
        "watch_and_acts": ("1", True),
        "emergency_warnings": ("1", True),
    }


async def test_complete_empty_feed_gives_zero(poll: Poll) -> None:
    """A complete feed proves that no warning exists."""
    assert await poll(_response()) == dict.fromkeys(_TIER_KEYS, ("0", True))


async def test_incomplete_feed_keeps_known_counts_and_never_claims_zero(poll: Poll) -> None:
    """An unread card could be any tier, so only observed warnings are numbers."""
    assert await poll(_response("moderate", unreadable=1)) == {
        "advices": ("1", False),
        "watch_and_acts": ("unknown", False),
        "emergency_warnings": ("unknown", False),
    }


async def test_zero_returns_after_the_feed_recovers(poll: Poll) -> None:
    """Unknown is not sticky: the next complete feed proves zero again."""
    await poll(_response(unreadable=1))
    assert await poll(_response()) == dict.fromkeys(_TIER_KEYS, ("0", True))


def _unofficial(text: str, severity: str) -> dict[str, Any]:
    """Return a feed with one card whose tier text and severity are given."""
    response = _response("moderate")
    response["emergencies"][0]["alertLevelInfoPrepared"] = {
        "text": text,
        "level": severity,
        "style": severity,
    }
    del response["features"][0]["properties"]["alertLevel"]
    return response


@pytest.mark.parametrize(
    ("text", "severity"),
    [("Warning", "moderate"), ("Prepare now", "minor"), ("", "severe"), ("", "catastrophic")],
)
async def test_unresolved_tier_never_gives_a_zero(poll: Poll, text: str, severity: str) -> None:
    """An incident without a resolved tier could belong to any tier."""
    result = await poll(_unofficial(text, severity))
    assert result == dict.fromkeys(_TIER_KEYS, ("unknown", True))
    assert poll.incomplete() == dict.fromkeys(_TIER_KEYS, True)


async def test_information_incident_with_map_level_does_not_hide_a_zero(poll: Poll) -> None:
    """A map entry that repeats the minor severity states no tier."""
    assert await poll(_response("minor")) == dict.fromkeys(_TIER_KEYS, ("0", True))
    assert poll.incomplete() == dict.fromkeys(_TIER_KEYS, False)


@pytest.mark.parametrize("text", ["", "Information"])
async def test_information_incident_does_not_hide_a_zero(poll: Poll, text: str) -> None:
    """A recognised information record is not a warning."""
    assert await poll(_unofficial(text, "minor")) == dict.fromkeys(_TIER_KEYS, ("0", True))
    assert poll.incomplete() == dict.fromkeys(_TIER_KEYS, False)


async def test_observed_count_beside_an_unresolved_tier_is_flagged(poll: Poll) -> None:
    """An observed number stays, and is marked as possibly incomplete."""
    response = _response("moderate", "severe")
    response["emergencies"][1]["alertLevelInfoPrepared"]["text"] = "Warning"
    del response["features"][1]["properties"]["alertLevel"]
    result = await poll(response)
    assert result["advices"] == ("1", True)
    assert result["watch_and_acts"] == ("unknown", True)
    assert poll.incomplete() == dict.fromkeys(_TIER_KEYS, True)


@asynccontextmanager
async def _zone(
    hass: HomeAssistant, client: MagicMock, feed_states: list[str]
) -> AsyncIterator[Callable[[str], State]]:
    """Load a zone entry over synthetic feeds and yield a state reader."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="ABC Emergency (Home)",
        data={
            CONF_INSTANCE_TYPE: INSTANCE_TYPE_ZONE,
            CONF_ZONE_NAME: "Home",
            CONF_LATITUDE: -33.87,
            CONF_LONGITUDE: 151.2,
        },
        unique_id="abc_emergency_zone_home",
        version=3,
    )
    entry.add_to_hass(hass)
    with (
        patch("custom_components.abcemergency.ABCEmergencyClient", return_value=client),
        patch(
            "custom_components.abcemergency.coordinator.get_states_for_radius",
            return_value=feed_states,
        ),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        def _state(key: str) -> State:
            entity_id = er.async_get(hass).async_get_entity_id(
                "sensor", DOMAIN, f"{entry.entry_id}_{key}"
            )
            assert entity_id is not None
            state = hass.states.get(entity_id)
            assert state is not None
            return state

        yield _state
        assert await hass.config_entries.async_unload(entry.entry_id)


def _zone_response(*, nearby: bool) -> dict[str, Any]:
    """Return an Emergency Warning area over the zone, reported far away."""
    response = _response(*("extreme",) * (2 if nearby else 1))
    ring = [[151.0, -34.0], [151.4, -34.0], [151.4, -33.7], [151.0, -33.7], [151.0, -34.0]]
    area = {"type": "MultiPolygon", "coordinates": [[ring]]}
    far = {"type": "Point", "coordinates": [149.0, -33.87]}
    response["emergencies"][0]["geometry"]["geometries"] = [far, area]
    response["features"][0]["geometry"] = {"type": "GeometryCollection", "geometries": [far, area]}
    return response


@pytest.mark.parametrize(("nearby", "count"), [(False, "1"), (True, "2")])
async def test_covering_warning_outside_the_radius_is_counted(
    hass: HomeAssistant, nearby: bool, count: str
) -> None:
    """A warning area over the zone is never hidden by the radius."""
    client = MagicMock()
    client.async_get_emergencies_by_state = AsyncMock(return_value=_zone_response(nearby=nearby))
    async with _zone(hass, client, ["nsw"]) as states:
        state = states("emergency_warnings")
        assert state.state == count
        assert state.attributes["containing_count"] == 1
        assert len(state.attributes["incidents"]) == int(count)
        assert state.attributes["count_may_be_incomplete"] is False


def _feed(state: str, level: str) -> dict[str, Any]:
    """Return one state's record of the incident that both feeds list."""
    response = _response(level)
    for record in (*response["emergencies"], *response["features"]):
        record["id"] = "SYNTH-DUP"
    properties = response["features"][0]["properties"]
    properties["id"] = "SYNTH-DUP"
    properties["state"] = state
    return response


@pytest.mark.parametrize(
    ("levels", "counts"),
    [
        (("moderate", "extreme"), ("1", "unknown", "unknown")),
        (("extreme", "moderate"), ("unknown", "unknown", "1")),
        (("moderate", "moderate"), ("1", "0", "0")),
    ],
)
async def test_conflicting_feeds_never_give_a_zero(
    hass: HomeAssistant, levels: tuple[str, str], counts: tuple[str, str, str]
) -> None:
    """Feeds that disagree on one incident prove no tier absent, in either order."""
    feeds = dict(zip(("nsw", "vic"), map(_feed, ("nsw", "vic"), levels), strict=True))
    client = MagicMock()
    client.async_get_emergencies_by_state = AsyncMock(side_effect=lambda state: feeds[state])
    conflict = levels[0] != levels[1]
    async with _zone(hass, client, ["nsw", "vic"]) as states:
        assert tuple(states(key).state for key in _TIER_KEYS) == counts
        for key in _TIER_KEYS:
            assert states(key).attributes["count_may_be_incomplete"] is conflict


async def _all_clear_condition(hass: HomeAssistant, entity_id: str) -> bool:
    """Evaluate the numeric all-clear condition a user would write."""
    from homeassistant.exceptions import ConditionError
    from homeassistant.helpers import condition

    check = await condition.async_from_config(
        hass, {"condition": "numeric_state", "entity_id": [entity_id], "below": 1}
    )
    try:
        return bool(check(hass))
    except ConditionError:
        return False  # an unknown state fails the condition, as in an automation


async def test_numeric_all_clear_only_holds_for_a_proven_zero(
    poll: Poll, hass: HomeAssistant
) -> None:
    """An unknown count never satisfies below: 1; a proven zero does."""
    registry = er.async_get(hass)
    entity_id = next(
        e.entity_id
        for e in registry.entities.values()
        if e.unique_id.endswith("_emergency_warnings")
    )
    await poll(_response("moderate", unreadable=1))
    assert hass.states.get(entity_id).state == "unknown"  # type: ignore[union-attr]
    assert await _all_clear_condition(hass, entity_id) is False
    await poll(_response())
    assert await _all_clear_condition(hass, entity_id) is True
