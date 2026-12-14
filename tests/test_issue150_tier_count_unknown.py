"""Official-tier counts distinguish a proven zero from unknown (issue #150)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import (
    CONF_INSTANCE_TYPE,
    CONF_STATE,
    DOMAIN,
    INSTANCE_TYPE_STATE,
    INSTANCE_TYPE_ZONE,
    AlertLevel,
)
from custom_components.abcemergency.models import CoordinatorData, EmergencyIncident
from custom_components.abcemergency.sensor import COMMON_SENSOR_DESCRIPTIONS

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


Poll = Callable[[dict[str, Any]], Awaitable[dict[str, tuple[str, object]]]]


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
            return result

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


@pytest.mark.parametrize(
    ("key", "level"),
    [
        ("advices", AlertLevel.ADVICE),
        ("watch_and_acts", AlertLevel.WATCH_AND_ACT),
        ("emergency_warnings", AlertLevel.EMERGENCY),
    ],
)
def test_containing_warning_outside_the_radius_is_not_counted_as_zero(key: str, level: str) -> None:
    """A warning area around the location forbids a zero for its tier."""
    containing = MagicMock(spec=EmergencyIncident)
    containing.alert_level = level
    data = CoordinatorData(instance_type=INSTANCE_TYPE_ZONE, containing_incidents=[containing])
    values = {d.key: d.value_fn(data) for d in COMMON_SENSOR_DESCRIPTIONS if d.key in _TIER_KEYS}
    assert values == {other: None if other == key else 0 for other in _TIER_KEYS}
