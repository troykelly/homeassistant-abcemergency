"""Exercise independent source pairs and ambiguous feature joins (#282)."""

from unittest.mock import AsyncMock

import pytest
from homeassistant.core import HomeAssistant

from .test_malformed_feed import (
    INSIDE,
    NEARBY,
    _card,
    _feature,
    _feed,
    _load,
    _marker,
    _point,
    _poll,
    _respond,
    _sensor,
)
from .test_malformed_feed import (
    fetch as fetch,
)


@pytest.mark.parametrize("reverse", [False, True])
async def test_bad_authority_in_sibling_cannot_erase_independent_pair(
    hass: HomeAssistant,
    fetch: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
) -> None:
    states = ["nsw", "qld"]
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda *_: states[::-1] if reverse else states,
    )
    good = _feed(
        _card("shared", ""),
        features=[
            _feature(
                "shared", alertType="warning", alertLevel="Emergency", orgName="Independent issuer"
            )
        ],
    )

    async def respond(state: str) -> object:
        if state == "nsw":
            return good
        return _feed(features=[_feature("shared", state="qld", alertType=[])])

    fetch.side_effect = respond
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert coordinator.data.feed_incomplete
    assert _sensor(hass, NEARBY) == _sensor(hass, INSIDE) == "on"
    assert _marker(hass, "shared")["source_name"] == "Independent issuer"
    assert coordinator.data.ambiguous_ids

    _respond(fetch, good)
    await _poll(hass, coordinator)
    assert not coordinator.data.feed_incomplete and not coordinator.data.ambiguous_ids
    assert _sensor(hass, NEARBY) == _sensor(hass, INSIDE) == "on"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("authority", ["warning", "other"])
async def test_unpaired_feature_cannot_fabricate_tier_or_lose_veto(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
    authority: str,
) -> None:
    active = _card("shared", "Emergency", cardBody={"status": "Active"}, geometry=_point())
    cancelled = _card(
        "shared",
        "",
        cardBody={"status": "Cancelled"},
        emergencyTimestampPrepared={"updatedTime": "2024-02-01T03:04:05Z"},
    )
    rows = [active, cancelled]
    feature = _feature(
        "shared", alertType=authority, alertLevel="Emergency", orgName="Feature issuer"
    )
    fetch.return_value = _feed(*(rows[::-1] if reverse else rows), features=[feature])
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert coordinator.data.feed_incomplete and coordinator.data.ambiguous_ids
    assert _sensor(hass, INSIDE) != "on"
    if authority == "warning":
        assert _sensor(hass, NEARBY) == "on"
        assert _marker(hass, "shared")["status"] == "Active"
        assert _marker(hass, "shared").get("source_name") is None
    else:
        assert _sensor(hass, NEARBY) != "on"

    _respond(fetch, _feed(active, features=[feature]))
    await _poll(hass, coordinator)
    assert not coordinator.data.feed_incomplete and not coordinator.data.ambiguous_ids
    assert (_sensor(hass, NEARBY) == "on") == (authority == "warning")
    assert _marker(hass, "shared")["source_name"] == "Feature issuer"


async def test_disputed_feature_does_not_bypass_state_filter(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
) -> None:
    _respond(
        fetch,
        _feed(
            _card("shared"),
            _card("shared", "Advice"),
            features=[_feature("shared", state="qld", alertType="warning")],
        ),
    )
    snapshot = (await _load(hass, mock_config_entry_data_zone)).data
    assert snapshot.feed_incomplete and snapshot.ambiguous_ids
    assert _sensor(hass, NEARBY) != "on"


@pytest.mark.parametrize("reverse", [False, True])
async def test_unreadable_card_cannot_transfer_feature_tier_to_usable_duplicate(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
) -> None:
    rows = [
        _card("shared", "Emergency", cardBody={"status": "Active"}, geometry=None),
        _card("shared", "", cardBody={"status": "Cancelled"}),
    ]
    feature = _feature(
        "shared", alertType="warning", alertLevel="Emergency", orgName="Point issuer"
    )
    _respond(fetch, _feed(*(rows[::-1] if reverse else rows), features=[feature]))
    snapshot = (await _load(hass, mock_config_entry_data_zone)).data
    assert snapshot.feed_incomplete
    assert _sensor(hass, NEARBY) != "on" and _sensor(hass, INSIDE) != "on"
    assert snapshot.ambiguous_ids
    assert _marker(hass, "shared").get("source_name") is None
