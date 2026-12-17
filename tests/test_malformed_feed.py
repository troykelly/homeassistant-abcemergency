"""Exercise malformed source data through loaded Home Assistant entities (#298)."""

from __future__ import annotations

from copy import deepcopy
from typing import cast
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import Event, HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import DOMAIN, INSTANCE_TYPE_ZONE, Emergency
from custom_components.abcemergency.coordinator import ABCEmergencyCoordinator
from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

NEARBY = "binary_sensor.abc_emergency_home_emergency_warning"
INSIDE = "binary_sensor.abc_emergency_home_inside_emergency_warning_zone"


def _card(incident_id: str, tier: str = "Emergency", **changes: object) -> dict[str, object]:
    return {
        "id": incident_id,
        "headline": f"Synthetic {incident_id}",
        "alertLevelInfoPrepared": {"text": tier, "level": "extreme"},
        "eventLabelPrepared": {"icon": "fire", "labelText": "Bushfire"},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[151, -33.7], [151.5, -33.7], [151.5, -34], [151, -34], [151, -33.7]]],
        },
        **changes,
    }


def _feature(incident_id: str, **changes: object) -> dict[str, object]:
    return {"id": incident_id, "properties": {"id": incident_id, "state": "nsw", **changes}}


def _point() -> dict[str, object]:
    return {"type": "Point", "coordinates": [151.2093, -33.8688]}


def _feed(*rows: object, features: object = ()) -> dict[str, object]:
    return {"emergencies": list(rows), "features": [] if features == () else features}


@pytest.fixture
def fetch(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """Keep all requests synthetic, including during an outage."""
    fake = AsyncMock()
    monkeypatch.setattr(
        "custom_components.abcemergency.api.ABCEmergencyClient.async_get_emergencies_by_state", fake
    )
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda *_: ["nsw", "qld"],
    )
    return fake


def _respond(fetch: AsyncMock, nsw: object, *, outage: bool = False) -> None:
    async def response(state: str) -> object:
        if state == "nsw":
            return nsw
        if outage:
            raise ABCEmergencyConnectionError("Synthetic outage")
        return _feed()

    fetch.side_effect = response


async def _load(hass: HomeAssistant, data: dict[str, object]) -> ABCEmergencyCoordinator:
    entry = MockConfigEntry(domain=DOMAIN, data=data, version=3, unique_id="malformed-feed")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]


async def _poll(hass: HomeAssistant, coordinator: ABCEmergencyCoordinator) -> None:
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.last_update_success
    assert coordinator.data is not None


def _sensor(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None
    return state.state


def _marker(hass: HomeAssistant, incident_id: str) -> dict[str, object]:
    return dict(
        next(
            s.attributes
            for s in hass.states.async_all("geo_location")
            if s.entity_id.endswith(f"_{incident_id}")
        )
    )


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "PRIVATE-TEST-CONTENT",
        [_card("nested")],
        _card("bad", id=[]),
        _card("bad", id=" "),
        _card("bad", headline=5),
        _card("bad", alertLevelInfoPrepared={"text": [], "level": "extreme"}),
        _card("bad", eventLabelPrepared={"labelText": []}),
        _card("bad", geometry=None),
        _card("bad", geometry={"type": "Point", "coordinates": [True, -33.8]}),
        _card("bad", geometry={"type": "Point", "coordinates": [151, -91]}),
        _card("bad", geometry={"type": "Point", "coordinates": [151]}),
        _card("bad", geometry={"type": "Point", "coordinates": [151, "-33.8"]}),
        _card("bad", geometry={"type": "Polygon", "coordinates": [None]}),
        _card("bad", geometry={"type": "GeometryCollection", "geometries": [{"type": "Circle"}]}),
        _card("bad", cardBody={"status": []}),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
async def test_bad_card_does_not_hide_emergency(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    caplog: pytest.LogCaptureFixture,
    bad: object,
    reverse: bool,
) -> None:
    rows = [bad, _card("valid")]
    response = _feed(*(rows[::-1] if reverse else rows))
    original = deepcopy(response)
    _respond(fetch, response)
    coordinator = await _load(hass, mock_config_entry_data_zone)

    assert coordinator.data.feed_incomplete
    assert coordinator.data.last_successful_feed_check is None
    assert [i.id for i in coordinator.data.incidents] == ["valid"]
    assert _marker(hass, "valid")["official_warning_tier"] == "Emergency Warning"
    assert _sensor(hass, NEARBY) == _sensor(hass, INSIDE) == "on"
    assert response == original
    assert "PRIVATE-TEST-CONTENT" not in caplog.text


@pytest.mark.parametrize(
    "bad",
    [None, [], {}, {"emergencies": None}, {"emergencies": "x"}, _feed(features="x")],
)
async def test_bad_container_retains_positive_until_clean_recovery(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_state: dict[str, object],
    bad: object,
) -> None:
    _respond(fetch, _feed(_card("valid")))
    coordinator = await _load(hass, mock_config_entry_data_state)
    checked = coordinator.data.last_successful_feed_check
    assert checked is not None

    _respond(fetch, bad)
    await _poll(hass, coordinator)
    assert coordinator.data.feed_incomplete
    assert coordinator.data.last_successful_feed_check == checked
    assert [i.id for i in coordinator.data.incidents] == ["valid"]
    assert _marker(hass, "valid")["official_warning_tier"] == "Emergency Warning"

    _respond(fetch, _feed())
    await _poll(hass, coordinator)
    assert not coordinator.data.feed_incomplete
    assert not coordinator.data.incidents
    assert "official_warning_tier" not in _marker(hass, "valid")


@pytest.mark.parametrize("outage", [False, True])
async def test_defective_feed_does_not_borrow_old_polygon_for_higher_tier(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    outage: bool,
) -> None:
    _respond(fetch, _feed(_card("same", "Advice")))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert _sensor(hass, INSIDE) == "off"
    changes: list[Event] = []
    exits: list[Event] = []
    hass.bus.async_listen("abc_emergency_containment_severity_changed", changes.append)
    hass.bus.async_listen("abc_emergency_exited_polygon", exits.append)

    _respond(fetch, _feed(_card("same", geometry=_point()), None), outage=outage)
    await _poll(hass, coordinator)
    assert coordinator.data.feed_incomplete
    assert _sensor(hass, NEARBY) == "on"
    assert _sensor(hass, INSIDE) != "on"
    assert [(i.id, i.official_warning_tier) for i in coordinator.data.containing_incidents] == [
        ("same", "Advice")
    ]
    advice = hass.states.get("binary_sensor.abc_emergency_home_inside_advice_zone")
    assert advice is not None and advice.state == "on"
    assert advice.attributes["containing_entity_ids"] == []
    marker = _marker(hass, "same")
    assert marker["official_warning_tier"] == "Emergency Warning"
    assert "geojson" not in marker
    assert not changes and not exits

    # A further transport-only gap must not turn the retained polygon into fresh
    # proof of containment before a complete response repairs the original gap.
    _respond(fetch, _feed(_card("same", geometry=_point())), outage=True)
    await _poll(hass, coordinator)
    assert _sensor(hass, NEARBY) == "on"
    assert _sensor(hass, INSIDE) != "on"
    assert not changes and not exits

    _respond(fetch, _feed(_card("same")))
    await _poll(hass, coordinator)
    assert not coordinator.data.feed_incomplete
    assert _sensor(hass, INSIDE) == "on"
    assert "geojson" in _marker(hass, "same")
    advice = hass.states.get("binary_sensor.abc_emergency_home_inside_advice_zone")
    assert advice is not None and len(advice.attributes["containing_entity_ids"]) == 1
    assert len(changes) == 1
    assert not exits


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("duplicate", ["feature", "card"])
async def test_duplicate_veto_or_tier_never_wins_by_order(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
    duplicate: str,
) -> None:
    sibling = _card("sibling", "Advice")
    if duplicate == "feature":
        rows = [_card("disputed"), sibling]
        pair = [_feature("disputed", alertType="warning"), _feature("disputed", alertType="other")]
        features = [*(pair[::-1] if reverse else pair), _feature("sibling")]
    else:
        pair = [_card("disputed"), _card("disputed", "Advice")]
        rows = [*(pair[::-1] if reverse else pair), sibling]
        features = [_feature("disputed"), _feature("sibling")]
    _respond(fetch, _feed(*rows, features=features))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert coordinator.data.feed_incomplete
    if duplicate == "feature":
        assert [i.id for i in coordinator.data.incidents] == ["sibling"]
        assert _sensor(hass, INSIDE) != "on"
    else:
        # #282 owns conflicts between two valid records. Keep the first valid card
        # as before, but do not publish the refresh as known complete.
        reported = {i.id: i.official_warning_tier for i in coordinator.data.incidents}
        assert reported == {
            "disputed": "Advice" if reverse else "Emergency Warning",
            "sibling": "Advice",
        }

    _respond(fetch, _feed(_card("disputed"), sibling))
    await _poll(hass, coordinator)
    assert not coordinator.data.feed_incomplete
    assert _sensor(hass, INSIDE) == "on"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("kind", ["card-copy", "feature-copy", "invalid-card"])
async def test_duplicate_warning_does_not_hide_valid_positive(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
    kind: str,
) -> None:
    rows = [_card("valid")]
    features = [_feature("valid")]
    if kind == "card-copy":
        rows.append(_card("valid"))
    elif kind == "invalid-card":
        rows.append({"id": "valid", "geometry": None})
    else:
        features.append(_feature("valid"))
    if reverse:
        rows.reverse()
        features.reverse()
    _respond(fetch, _feed(*rows, features=features))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert coordinator.data.feed_incomplete
    assert [incident.id for incident in coordinator.data.containing_incidents] == ["valid"]
    assert _sensor(hass, NEARBY) == _sensor(hass, INSIDE) == "on"


async def test_neighbor_feature_cannot_override_selected_warning(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
) -> None:
    async def response(state: str) -> object:
        properties = {"alertType": "warning" if state == "nsw" else "other"}
        return _feed(_card("valid"), features=[_feature("valid", **properties)])

    fetch.side_effect = response
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert [incident.id for incident in coordinator.data.containing_incidents] == ["valid"]
    assert _sensor(hass, INSIDE) == "on"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("scope", ["same-response", "neighbor-response"])
@pytest.mark.parametrize("alert_type", ["warning", "other"])
async def test_unreadable_duplicate_feature_cannot_replace_readable_authority(
    hass: HomeAssistant,
    fetch: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
    scope: str,
    alert_type: str,
) -> None:
    good = _feature("valid", alertType=alert_type)
    bad = {"id": "valid", "properties": []}
    if scope == "same-response":
        pair = [good, bad]
        _respond(fetch, _feed(_card("valid"), features=pair[::-1] if reverse else pair))
    else:
        states = ["nsw", "qld"]
        monkeypatch.setattr(
            "custom_components.abcemergency.coordinator.get_states_for_radius",
            lambda *_: states[::-1] if reverse else states,
        )

        async def response(state: str) -> object:
            if state == "nsw":
                return _feed(_card("valid"), features=[good])
            return _feed(features=[bad])

        fetch.side_effect = response

    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert coordinator.data.feed_incomplete
    assert [incident.id for incident in coordinator.data.containing_incidents] == ["valid"]
    if alert_type == "warning":
        assert _sensor(hass, NEARBY) == _sensor(hass, INSIDE) == "on"
        assert _marker(hass, "valid")["official_warning_tier"] == "Emergency Warning"
    else:
        assert _sensor(hass, NEARBY) != "on"
        assert _sensor(hass, INSIDE) != "on"
        assert coordinator.data.containing_incidents[0].official_warning_tier is None


@pytest.mark.parametrize("card_state", ["nsw", "qld"])
@pytest.mark.parametrize("reverse", [False, True])
async def test_unreadable_feature_does_not_quarantine_independent_state_card(
    hass: HomeAssistant,
    fetch: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    mock_config_entry_data_zone: dict[str, object],
    card_state: str,
    reverse: bool,
) -> None:
    states = ["nsw", "qld"]
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda *_: states[::-1] if reverse else states,
    )

    async def response(state: str) -> object:
        if state == card_state:
            return _feed(_card("shared"))
        # Even a readable veto in a different feed cannot decide the local tier.
        features = [
            _feature("shared", state=state, alertType="other"),
            {"id": "shared", "properties": []},
        ]
        return _feed(features=features[::-1] if reverse else features)

    fetch.side_effect = response
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert coordinator.data.feed_incomplete
    assert [incident.id for incident in coordinator.data.containing_incidents] == ["shared"]
    assert _sensor(hass, NEARBY) == _sensor(hass, INSIDE) == "on"
    assert _marker(hass, "shared")["official_warning_tier"] == "Emergency Warning"


@pytest.mark.parametrize(
    "feature",
    [
        {"id": "disputed", "properties": []},
        _feature("disputed", id="unrelated"),
        _feature("disputed", alertType=[]),
        _feature("disputed", alertLevel=[]),
        _feature("disputed", alertLevelInfoPrepared={"text": None}),
        _feature("disputed", state="unknown"),
    ],
)
async def test_unreadable_critical_feature_preserves_other_warning(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    feature: object,
) -> None:
    _respond(
        fetch,
        _feed(_card("disputed"), _card("valid"), features=[feature, _feature("valid")]),
    )
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert coordinator.data.feed_incomplete
    assert [i.id for i in coordinator.data.containing_incidents] == ["valid"]
    assert _sensor(hass, INSIDE) == "on"


@pytest.mark.parametrize("veto", ["warning", "other"])
async def test_bad_optional_properties_do_not_erase_veto_or_state(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    veto: str,
) -> None:
    _respond(
        fetch,
        _feed(
            _card("valid", cardBody=[]),
            _card("foreign"),
            features=[
                None,
                _feature(
                    "valid",
                    alertType=veto,
                    orgName="Valid Agency",
                    orgWeb=[],
                    affectedAbcRegion={"region": []},
                ),
                _feature("foreign", state="vic", areaDesc=[]),
            ],
        ),
    )
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert coordinator.data.feed_incomplete
    assert [i.id for i in coordinator.data.incidents] == ["valid"]
    assert coordinator.data.incidents[0].source_name == "Valid Agency"
    assert coordinator.data.incidents[0].abc_radio_url is None
    assert (_sensor(hass, INSIDE) == "on") == (veto == "warning")


async def test_optional_bad_icon_and_display_fields_cannot_clear_warning(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_state: dict[str, object],
) -> None:
    _respond(
        fetch,
        _feed(
            _card(
                "valid",
                eventLabelPrepared={"labelText": "Bushfire", "icon": []},
                cardBody={"source": [], "instructions": [], "size": {}},
            )
        ),
    )
    coordinator = await _load(hass, mock_config_entry_data_state)
    assert coordinator.data.feed_incomplete
    assert coordinator.data.incidents[0].official_warning_tier == "Emergency Warning"
    assert coordinator.data.incidents[0].event_icon == ""
    assert coordinator.data.incidents[0].source == "Unknown"


async def test_bad_polygon_topology_does_not_clear_previous_containment(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
) -> None:
    _respond(fetch, _feed(_card("valid")))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    exits: list[Event] = []
    hass.bus.async_listen("abc_emergency_exited_polygon", exits.append)
    bow_tie = [[151, -33.7], [151.5, -34], [151.5, -33.7], [151, -34], [151, -33.7]]
    _respond(fetch, _feed(_card("valid", geometry={"type": "Polygon", "coordinates": [bow_tie]})))
    await _poll(hass, coordinator)
    assert coordinator.data.feed_incomplete
    assert _sensor(hass, INSIDE) == "on"
    assert not exits

    _respond(fetch, _feed(_card("valid", geometry=_point())))
    await _poll(hass, coordinator)
    assert _sensor(hass, INSIDE) == "off"
    assert len(exits) == 1


async def test_defective_refresh_retains_previously_proven_nearby_warning(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
) -> None:
    _respond(fetch, _feed(_card("same", geometry=_point())))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert _sensor(hass, NEARBY) == "on"
    assert _sensor(hass, INSIDE) == "off"

    _respond(fetch, _feed(None, _card("same", "Advice", geometry=_point())))
    await _poll(hass, coordinator)
    assert coordinator.data.feed_incomplete
    assert _sensor(hass, NEARBY) == "on"
    assert _sensor(hass, INSIDE) != "on"
    assert _marker(hass, "same")["official_warning_tier"] == "Emergency Warning"

    _respond(fetch, _feed(_card("same", "Advice", geometry=_point())))
    await _poll(hass, coordinator)
    assert _sensor(hass, NEARBY) == "off"
    assert _marker(hass, "same")["official_warning_tier"] == "Advice"


async def test_defensive_internal_processors_report_unusable_cards(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
) -> None:
    _respond(fetch, _feed())
    coordinator = await _load(hass, mock_config_entry_data_zone)
    # The public path rejects these at the feed boundary. Direct processor
    # callers still get an incomplete result, rather than an empty clean feed.
    unidentified = cast(Emergency, _card("", geometry=_point()))
    no_position = cast(Emergency, _card("bad", geometry={"type": "Point", "coordinates": []}))
    state_data = coordinator._process_state_emergencies([unidentified])
    assert state_data.feed_incomplete and not state_data.incidents
    coordinator._last_feed_incomplete = False
    zone_data = coordinator._process_location_emergencies(
        [no_position], -33.86, 151.2, INSTANCE_TYPE_ZONE
    )
    assert zone_data.feed_incomplete and not zone_data.incidents
