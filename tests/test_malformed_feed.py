"""Exercise malformed source data through loaded Home Assistant entities (#298)."""

from __future__ import annotations

from copy import deepcopy
from typing import cast
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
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


@pytest.mark.parametrize("aba", [False, True])
@pytest.mark.parametrize(
    "boundary",
    ["new_incident", "new_bushfire", "entered_polygon", "exited_polygon", "inside_polygon"],
)
async def test_person_event_dispatch_stops_at_inline_location_change(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_person: dict[str, object],
    boundary: str,
    aba: bool,
) -> None:
    """Preserve delivered events, not the rest of a now-invalid event batch."""
    person = "person.john"
    fix = {"latitude": -33.8688, "longitude": 151.2093}
    hass.states.async_set(person, "home", fix)
    old = [_card("old-a"), _card("old-b")]
    new = [_card("new-a"), _card("new-b")]
    _respond(fetch, _feed(*old))
    coordinator = await _load(hass, mock_config_entry_data_person)
    events: list[tuple[str, str]] = []
    published_notice: int | None = None

    @callback
    def observe(event: Event) -> None:
        nonlocal published_notice
        kind = event.event_type.removeprefix("abc_emergency_")
        events.append((kind, event.data["incident_id"]))
        if kind == boundary and published_notice is None:
            selected = next(
                state
                for state in hass.states.async_all("sensor")
                if state.entity_id.endswith("_nearest_incident")
            )
            published_notice = selected.attributes["notification_incident"]["notice_id"]
            hass.states.async_set(person, "unavailable")
            if aba:
                hass.states.async_set(person, "home", fix)

    for suffix in [
        "new_incident",
        "new_bushfire",
        "entered_polygon",
        "inside_polygon",
        "exited_polygon",
    ]:
        hass.bus.async_listen(f"abc_emergency_{suffix}", observe)
    _respond(fetch, _feed(*new))
    await _poll(hass, coordinator)
    assert published_notice == 2
    expected = [
        ("new_incident", "new-a"),
        ("new_bushfire", "new-a"),
        ("new_incident", "new-b"),
        ("new_bushfire", "new-b"),
        ("entered_polygon", "new-a"),
        ("entered_polygon", "new-b"),
        ("exited_polygon", "old-a"),
        ("exited_polygon", "old-b"),
        ("inside_polygon", "new-a"),
        ("inside_polygon", "new-b"),
    ]
    stop = next(i + 1 for i, (kind, _) in enumerate(expected) if kind == boundary)
    assert events == expected[:stop]
    assert coordinator.data is not None and not coordinator.data.location_available
    delivered_ids = {incident_id for kind, incident_id in events if kind == "new_incident"}
    stored = await coordinator._store.async_load()
    assert stored is not None
    assert set(stored["seen_incidents"]) == {"old-a", "old-b", *delivered_ids}

    events.clear()
    hass.states.async_set(person, "home", fix)
    await _poll(hass, coordinator)
    assert coordinator.data is not None and coordinator.data.notification_incident is not None
    assert coordinator.data.notification_incident.notice_id == 3
    # The first generic event established a sighting. Never replay it (or its
    # invalidated type-specific companion); still report later untouched IDs.
    remaining = [item for item in expected[stop:] if item != ("new_bushfire", "new-a")]
    remaining = [item for item in remaining if item[0] != "inside_polygon"]
    assert events == [*remaining, ("inside_polygon", "new-a"), ("inside_polygon", "new-b")]


async def test_person_severity_dispatch_retains_only_delivered_tier_change(
    hass: HomeAssistant, fetch: AsyncMock, mock_config_entry_data_person: dict[str, object]
) -> None:
    person = "person.john"
    fix = {"latitude": -33.8688, "longitude": 151.2093}
    hass.states.async_set(person, "home", fix)
    _respond(fetch, _feed(_card("a", "Advice"), _card("b", "Advice")))
    coordinator = await _load(hass, mock_config_entry_data_person)
    events: list[str] = []

    @callback
    def observe(event: Event) -> None:
        events.append(event.data["incident_id"])
        if len(events) == 1:
            hass.states.async_set(person, "unavailable")
            hass.states.async_set(person, "home", fix)

    hass.bus.async_listen("abc_emergency_containment_severity_changed", observe)
    _respond(fetch, _feed(_card("a"), _card("b")))
    await _poll(hass, coordinator)
    assert events == ["a"]
    await _poll(hass, coordinator)
    assert events == ["a", "b"]


async def test_person_delivered_exit_is_not_reversed_by_retained_partial_feed(
    hass: HomeAssistant, fetch: AsyncMock, mock_config_entry_data_person: dict[str, object]
) -> None:
    person = "person.john"
    fix = {"latitude": -33.8688, "longitude": 151.2093}
    hass.states.async_set(person, "home", fix)
    _respond(fetch, _feed(_card("a"), _card("b")))
    coordinator = await _load(hass, mock_config_entry_data_person)
    events: list[tuple[str, str]] = []

    @callback
    def observe(event: Event) -> None:
        events.append((event.event_type, event.data["incident_id"]))
        if len(events) == 1:
            hass.states.async_set(person, "unavailable")
            hass.states.async_set(person, "home", fix)

    entered = "abc_emergency_entered_polygon"
    exited = "abc_emergency_exited_polygon"
    hass.bus.async_listen(exited, observe)
    hass.bus.async_listen(entered, observe)
    _respond(fetch, _feed())
    await _poll(hass, coordinator)
    assert events == [(exited, "a")]
    _respond(fetch, _feed(), outage=True)
    await _poll(hass, coordinator)
    assert events == [(exited, "a")]

    # Complete data can report a fresh entry and the earlier unsent exit.
    _respond(fetch, _feed(_card("a")))
    await _poll(hass, coordinator)
    assert events == [(exited, "a"), (entered, "a"), (exited, "b")]


@pytest.mark.parametrize("outage", [False, True])
@pytest.mark.parametrize(("returning", "known_exit"), [("a", True), ("b", True), ("b", False)])
async def test_person_interrupted_exit_releases_only_delivered_coverage_notice(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_person: dict[str, object],
    outage: bool,
    returning: str,
    known_exit: bool,
) -> None:
    person = "person.john"
    fix = {"latitude": -33.8688, "longitude": 151.2093}
    hass.states.async_set(person, "home", fix)
    b_tier = "Advice" if known_exit else "Emergency"
    b = _card("b", b_tier)
    _respond(fetch, _feed(b))
    coordinator = await _load(hass, mock_config_entry_data_person)
    a = _card("a", "Emergency" if known_exit else "Advice")
    _respond(fetch, _feed(a, b))
    await _poll(hass, coordinator)
    assert coordinator.data is not None and coordinator.data.notification_incident is not None
    assert coordinator.data.notification_incident.notice_id == (2 if known_exit else 1)
    events: list[tuple[str, str]] = []

    @callback
    def observe(event: Event) -> None:
        events.append((event.event_type, event.data["incident_id"]))
        if len(events) == 1:
            hass.states.async_set(person, "unavailable")
            hass.states.async_set(person, "home", fix)

    exited = "abc_emergency_exited_polygon"
    entered = "abc_emergency_entered_polygon"
    hass.bus.async_listen(exited, observe)
    hass.bus.async_listen(entered, observe)
    _respond(fetch, _feed())
    await _poll(hass, coordinator)
    assert events == [(exited, "a")]

    _respond(fetch, _feed(a if returning == "a" else b), outage=outage)
    await _poll(hass, coordinator)
    assert coordinator.data is not None and coordinator.data.notification_incident is not None
    selection = coordinator.data.notification_incident
    assert selection.id == returning
    if returning == "a":
        assert events == [(exited, "a"), (entered, "a")] + ([] if outage else [(exited, "b")])
        assert selection.notice_id == 3
    else:
        assert events == [(exited, "a")]
        assert selection.notice_id is None


@pytest.mark.parametrize("is_person", [False, True])
async def test_first_clean_poll_after_conflict_does_not_exit_ambiguous_id(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_person: dict[str, object],
    mock_config_entry_data_zone: dict[str, object],
    is_person: bool,
) -> None:
    hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    area_agency, point_agency = "Synthetic Area Service", "Synthetic Point Service"
    area = _feed(
        _card("same", "Advice", cardBody={"source": area_agency}),
        features=[_feature("same", orgName=area_agency)],
    )
    _respond(fetch, area)
    coordinator = await _load(
        hass, mock_config_entry_data_person if is_person else mock_config_entry_data_zone
    )
    events: list[Event] = []
    for suffix in ("entered_polygon", "exited_polygon", "containment_severity_changed"):
        hass.bus.async_listen(f"abc_emergency_{suffix}", events.append)

    async def conflicting(state: str) -> object:
        if state == "nsw":
            return area
        return _feed(
            _card("same", geometry=_point(), cardBody={"source": point_agency}),
            features=[_feature("same", state="qld", orgName=point_agency)],
        )

    fetch.side_effect = conflicting
    await _poll(hass, coordinator)
    assert coordinator.data is not None and coordinator.data.conflicting_source_ids == {"same"}
    assert not events
    _respond(fetch, _feed())
    await _poll(hass, coordinator)
    assert coordinator.data is not None and not coordinator.data.conflicting_source_ids
    assert not events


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
        reported = {i.id: i.official_warning_tier for i in coordinator.data.incidents}
        assert reported == {"disputed": "Emergency Warning", "sibling": "Advice"}
        assert coordinator.data.ambiguous_ids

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
    assert coordinator.data.feed_incomplete == (kind == "invalid-card")
    if kind != "invalid-card":
        assert not coordinator.data.ambiguous_ids
        assert coordinator.data.total_count == 1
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


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("outage", [False, True])
async def test_conflicting_sources_preserve_geometry_and_registry_without_transition(
    hass: HomeAssistant,
    fetch: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    mock_config_entry_data_zone: dict[str, object],
    caplog: pytest.LogCaptureFixture,
    reverse: bool,
    outage: bool,
) -> None:
    """A nearby red Point and a containing Advice area are separate evidence."""
    states = ["nsw", "qld", "vic"]
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda *_: states[::-1] if reverse else states,
    )
    advice = _card("same", "Advice", cardBody={"source": "Synthetic Area Service"})
    area = _feature("same", orgName="Synthetic Area Service")
    emergency = _card("same", geometry=_point(), cardBody={"source": "Synthetic Point Service"})
    point = _feature("same", state="qld", orgName="Synthetic Point Service")
    _respond(fetch, _feed(advice, features=[area]))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    check = coordinator.data.last_successful_feed_check
    assert check is not None
    registry = er.async_get(hass)
    marker = next(row for row in registry.entities.values() if row.entity_id.endswith("_same"))
    marker_id = "geo_location.custom_warning"
    registry.async_update_entity(marker.entity_id, new_entity_id=marker_id, name="Watched warning")
    await hass.async_block_till_done()

    transitions: list[Event] = []
    inside: list[Event] = []
    for event in (
        "abc_emergency_entered_polygon",
        "abc_emergency_exited_polygon",
        "abc_emergency_containment_severity_changed",
    ):
        hass.bus.async_listen(event, transitions.append)
    hass.bus.async_listen("abc_emergency_inside_polygon", inside.append)

    async def conflicting(state: str) -> object:
        if state == "nsw":
            return _feed(advice, features=[area])
        if state == "qld":
            return _feed(emergency, features=[point])
        if outage:
            raise ABCEmergencyConnectionError("Synthetic outage")
        return _feed()

    fetch.side_effect = conflicting
    await _poll(hass, coordinator)
    snapshot = coordinator.data
    assert snapshot.ambiguous_ids and snapshot.feed_incomplete
    assert snapshot.last_successful_feed_check == check
    assert _sensor(hass, NEARBY) == "on"
    assert _sensor(hass, INSIDE) != "on"
    assert snapshot.highest_containing_official_warning_tier == "Advice"
    assert snapshot.total_count == snapshot.nearby_count == 1
    assert snapshot.notification_incident is not None
    assert snapshot.notification_incident.official_warning_tier == "Emergency Warning"
    assert not snapshot.notification_incident.contains_point
    assert [(i.official_warning_tier, i.source_name) for i in snapshot.containing_incidents] == [
        ("Advice", "Synthetic Area Service")
    ]
    marker_state = hass.states.get(marker_id)
    assert marker_state is not None
    assert marker_state.attributes["source_name"] == "Synthetic Point Service"
    assert marker_state.attributes["friendly_name"] == "Watched warning"
    assert "geojson" not in marker_state.attributes
    assert registry.async_get_entity_id("geo_location", DOMAIN, marker.unique_id) == marker_id
    assert len(hass.states.async_all("geo_location")) == 1
    assert all(
        "Synthetic Point Service" not in record.getMessage()
        for record in caplog.records
        if record.name.startswith("custom_components.abcemergency")
    )
    assert not transitions and len(inside) == 1

    # Do not infer an upgrade from the prior Advice on the first clean reading.
    _respond(fetch, _feed(_card("same"), features=[area]))
    await _poll(hass, coordinator)
    assert not coordinator.data.ambiguous_ids and not coordinator.data.feed_incomplete
    assert _sensor(hass, INSIDE) == "on"
    assert not transitions and len(inside) == 2

    # An unrelated, unambiguous future transition still works after rebasing.
    _respond(fetch, _feed(advice, features=[area]))
    await _poll(hass, coordinator)
    assert len(transitions) == 1


@pytest.mark.parametrize("reverse", [False, True])
async def test_cancellation_cannot_clear_independently_observed_warning(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_state: dict[str, object],
    reverse: bool,
) -> None:
    """State mode also retains positives when a valid same-ID card disagrees."""
    rows = [
        _card("same", cardBody={"status": "Current"}),
        _card("same", "", cardBody={"status": "Cancelled"}),
    ]
    _respond(fetch, _feed(*(rows[::-1] if reverse else rows)))
    coordinator = await _load(hass, mock_config_entry_data_state)
    assert coordinator.data.ambiguous_ids and coordinator.data.feed_incomplete
    assert coordinator.data.total_count == 1
    assert coordinator.data.highest_official_warning_tier == "Emergency Warning"
    assert _marker(hass, "same")["status"] == "Current"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("updated", [{"updatedTime": "2024-02-02T03:04:05Z"}, None, []])
async def test_tied_stale_cancellation_does_not_replace_nearest_positive(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
    updated: object,
) -> None:
    """A tied same-ID cancellation cannot displace the positive on a sensor."""
    cancellation = _card(
        "same",
        "",
        headline="Synthetic cancellation",
        cardBody={"status": "Cancelled"},
        emergencyTimestampPrepared={"updatedTime": "2024-02-01T03:04:05Z"},
    )
    active = _card("same", headline="Synthetic active warning", cardBody={"status": "Active"})
    if updated is not None:
        active["emergencyTimestampPrepared"] = updated
    rows = [cancellation, active]
    _respond(fetch, _feed(*(rows[::-1] if reverse else rows)))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert coordinator.data.feed_incomplete and coordinator.data.ambiguous_ids
    assert _sensor(hass, NEARBY) == _sensor(hass, INSIDE) == "on"
    assert _marker(hass, "same")["status"] == "Active"
    state = hass.states.get("sensor.abc_emergency_home_nearest_incident")
    assert state is not None
    assert state.attributes["headline"] == "Synthetic active warning"
    assert state.attributes["official_warning_tier"] == "Emergency Warning"
    assert state.attributes["warning_freshness"] == (
        "stale" if isinstance(updated, dict) else "unknown"
    )
    assert (state.attributes["warning_age_seconds"] is None) == (not isinstance(updated, dict))


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("separate", [False, True])
async def test_partial_duplicate_reorder_keeps_retained_area_and_its_own_source(
    hass: HomeAssistant,
    fetch: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
    separate: bool,
) -> None:
    """Malformed event metadata and an old cancellation cannot borrow a retained area."""
    area_feature = _feature("same", orgName="Synthetic area agency")
    states = ["nsw", "qld", "vic"]
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda *_: states[::-1] if reverse else states,
    )
    _respond(fetch, _feed(_card("same", "Advice"), features=[area_feature]))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    cancellation = _card(
        "same",
        "",
        geometry=_point(),
        cardBody={"status": "Cancelled"},
        emergencyTimestampPrepared={"updatedTime": "2024-02-01T03:04:05Z"},
    )
    active = _card("same", geometry=_point(), cardBody={"status": "Active"})
    malformed_label = _card("same", eventLabelPrepared={"labelText": []})
    rows = [cancellation, malformed_label]

    async def partial(state: str) -> object:
        if state == "nsw":
            return _feed(active, features=[_feature("same", orgName="Point agency")])
        if state == "qld":
            return _feed(*(rows[::-1] if reverse else rows))
        raise ABCEmergencyConnectionError("Synthetic outage")

    if separate:
        fetch.side_effect = partial
    else:
        rows.append(active)
        _respond(
            fetch,
            _feed(
                *(rows[::-1] if reverse else rows),
                features=[_feature("same", orgName="Point agency")],
            ),
            outage=True,
        )
    await _poll(hass, coordinator)
    assert coordinator.data.feed_incomplete and coordinator.data.ambiguous_ids
    assert _sensor(hass, NEARBY) == "on" and _sensor(hass, INSIDE) != "on"
    advice = hass.states.get("binary_sensor.abc_emergency_home_inside_advice_zone")
    assert advice is not None and advice.state == "on"
    assert not advice.attributes["containing_entity_ids"]
    assert [
        (i.source_name, i.official_warning_tier) for i in coordinator.data.containing_incidents
    ] == [("Synthetic area agency", "Advice")]
    # The original one-response fixture cannot prove which card owns the
    # feature's issuer. Assert its absence, not a guessed Point attribution.
    assert _marker(hass, "same").get("source_name") == ("Point agency" if separate else None)
    assert _marker(hass, "same")["status"] == "Active"
    nearest = hass.states.get("sensor.abc_emergency_home_nearest_incident")
    assert nearest is not None
    assert nearest.attributes.get("source_name") == ("Point agency" if separate else None)
    assert nearest.attributes["official_warning_tier"] == "Emergency Warning"
    assert not nearest.attributes["notification_incident"]["contains_point"]


@pytest.mark.parametrize("other_id", ["same", "other"])
async def test_nearest_projection_preserves_closer_or_distinct_record(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    other_id: str,
) -> None:
    """Do not re-rank distinct IDs or move an actual closest observation."""
    closer = _card("same", "Advice", headline="Synthetic nearest", geometry=_point())
    emergency_geometry = (
        {"type": "Point", "coordinates": [151.21, -33.87]} if other_id == "same" else _point()
    )
    emergency = _card(other_id, geometry=emergency_geometry)
    _respond(fetch, _feed(closer, emergency))
    await _load(hass, mock_config_entry_data_zone)
    nearest = hass.states.get("sensor.abc_emergency_home_nearest_incident")
    assert nearest is not None
    assert nearest.attributes["headline"] == "Synthetic nearest"
    assert nearest.attributes["official_warning_tier"] == "Advice"
    assert (
        nearest.attributes["notification_incident"]["official_warning_tier"] == "Emergency Warning"
    )


@pytest.mark.parametrize("reverse", [False, True])
async def test_feature_veto_stays_with_its_own_card_across_states(
    hass: HomeAssistant,
    fetch: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
) -> None:
    """A veto cannot cancel a separate warning or borrow the other card's tier."""
    states = ["nsw", "qld"]
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda *_: states[::-1] if reverse else states,
    )

    async def respond(state: str) -> object:
        active = state == "nsw"
        return _feed(
            _card("same", "Watch and Act" if active else "Emergency", geometry=_point()),
            features=[_feature("same", state=state, alertType="warning" if active else "other")],
        )

    fetch.side_effect = respond
    snapshot = (await _load(hass, mock_config_entry_data_zone)).data
    assert snapshot.feed_incomplete and snapshot.ambiguous_ids
    assert snapshot.highest_official_warning_tier == "Watch and Act"
    assert _marker(hass, "same")["official_warning_tier"] == "Watch and Act"
    assert _sensor(hass, NEARBY) != "on"


@pytest.mark.parametrize("reverse", [False, True])
async def test_feature_agency_conflict_without_a_pair_is_not_resolved_by_order(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
) -> None:
    """An ID alone cannot assign different features to their own cards."""
    features = [_feature("same", orgName="First"), _feature("same", orgName="Second")]
    _respond(fetch, _feed(_card("same"), features=features[::-1] if reverse else features))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    assert coordinator.data.ambiguous_ids and coordinator.data.feed_incomplete
    assert _sensor(hass, INSIDE) != "on"
    assert not coordinator.data.incidents


@pytest.mark.parametrize("reverse", [False, True])
async def test_neighbor_feature_conflict_does_not_quarantine_a_paired_warning(
    hass: HomeAssistant,
    fetch: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    mock_config_entry_data_zone: dict[str, object],
    reverse: bool,
) -> None:
    """One unpairable response cannot erase a complete pair in another response."""
    states = ["nsw", "qld"]
    monkeypatch.setattr(
        "custom_components.abcemergency.coordinator.get_states_for_radius",
        lambda *_: states[::-1] if reverse else states,
    )

    async def respond(state: str) -> object:
        if state == "nsw":
            return _feed(_card("same"), features=[_feature("same", orgName="Local Agency")])
        return _feed(
            _card("same", "Advice"),
            features=[
                _feature("same", state="qld", alertType="warning"),
                _feature("same", state="qld", alertType="other"),
            ],
        )

    fetch.side_effect = respond
    snapshot = (await _load(hass, mock_config_entry_data_zone)).data
    assert snapshot.feed_incomplete and snapshot.ambiguous_ids
    assert _sensor(hass, NEARBY) == _sensor(hass, INSIDE) == "on"
    assert _marker(hass, "same")["source_name"] == "Local Agency"


async def test_conflict_retains_prior_emergency_point_with_its_own_relation(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
) -> None:
    """Lower-tier conflict does not erase prior positive evidence during partial coverage."""
    _respond(fetch, _feed(_card("same", geometry=_point()), features=[_feature("same")]))
    coordinator = await _load(hass, mock_config_entry_data_zone)
    _respond(
        fetch,
        _feed(_card("same", "Advice"), _card("same", "Watch and Act"), features=[_feature("same")]),
        outage=True,
    )
    await _poll(hass, coordinator)
    snapshot = coordinator.data
    assert snapshot.feed_incomplete and snapshot.ambiguous_ids
    assert snapshot.incidents[0].official_warning_tier == "Emergency Warning"
    assert snapshot.incidents[0].contains_point is False
    assert snapshot.highest_containing_official_warning_tier == "Watch and Act"
    assert _sensor(hass, NEARBY) == "on"
    assert _sensor(hass, INSIDE) != "on"
    assert _marker(hass, "same")["official_warning_tier"] == "Emergency Warning"


@pytest.mark.parametrize("reverse", [False, True])
async def test_person_competing_polygons_never_borrow_containment(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_person: dict[str, object],
    reverse: bool,
) -> None:
    """A separate Emergency polygon stays nearby even if the Advice area contains the person."""
    hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    outer = [[151.4, -33.7], [151.5, -33.7], [151.5, -34], [151.4, -34], [151.4, -33.7]]
    rows = [
        _card("same", geometry={"type": "Polygon", "coordinates": [outer]}),
        _card("same", "Advice"),
    ]
    _respond(fetch, _feed())
    coordinator = await _load(hass, mock_config_entry_data_person)
    events: list[Event] = []
    inside: list[Event] = []
    hass.bus.async_listen("abc_emergency_entered_polygon", events.append)
    hass.bus.async_listen("abc_emergency_new_incident", events.append)
    hass.bus.async_listen("abc_emergency_inside_polygon", inside.append)

    _respond(fetch, _feed(*(rows[::-1] if reverse else rows)))
    await _poll(hass, coordinator)
    snapshot = coordinator.data
    assert snapshot.location_available and snapshot.ambiguous_ids
    assert snapshot.highest_containing_official_warning_tier == "Advice"
    assert snapshot.highest_official_warning_tier == "Emergency Warning"
    assert not events and len(inside) == 1
    assert inside[0].data["latitude"] is None
    assert inside[0].data["longitude"] is None

    # Re-run to ensure the geometry cache never shares polygons by ambiguous ID.
    await _poll(hass, coordinator)
    assert coordinator.data.highest_containing_official_warning_tier == "Advice"
    assert not events


@pytest.mark.parametrize("entry_mode", ["zone", "person"])
@pytest.mark.parametrize("sibling", ["outage", "malformed", "unreadable_same_id"])
async def test_partial_point_upgrade_keeps_nearby_and_containment_independent(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_zone: dict[str, object],
    mock_config_entry_data_person: dict[str, object],
    entry_mode: str,
    sibling: str,
) -> None:
    """Run the real entities and marker manager across downgrade of coverage."""
    is_person = entry_mode == "person"
    prefix = "abc_emergency_john" if is_person else "abc_emergency_home"
    if is_person:
        hass.states.async_set("person.john", "home", {"latitude": -33.8688, "longitude": 151.2093})
    advisory = _card("same", "Advice", headline="Advice area")
    point = _card("same", geometry=_point(), headline="Emergency point")
    _respond(fetch, _feed(advisory, features=[_feature("same", alertType="warning")]))
    coordinator = await _load(
        hass, mock_config_entry_data_person if is_person else mock_config_entry_data_zone
    )
    registry = er.async_get(hass)
    original = next(row for row in registry.entities.values() if row.entity_id.endswith("_same"))
    marker_id = "geo_location.watched_warning"
    registry.async_update_entity(
        original.entity_id, new_entity_id=marker_id, name="Watched warning"
    )
    await hass.async_block_till_done()
    advice_id = f"binary_sensor.{prefix}_inside_advice_zone"
    initial_inside = hass.states.get(advice_id)
    assert initial_inside is not None
    assert initial_inside.attributes["containing_entity_ids"] == [marker_id]
    initial_marker = hass.states.get(marker_id)
    assert initial_marker is not None and "geojson" in initial_marker.attributes
    transitions: list[Event] = []
    inside: list[Event] = []
    for event in (
        "abc_emergency_entered_polygon",
        "abc_emergency_exited_polygon",
        "abc_emergency_containment_severity_changed",
    ):
        hass.bus.async_listen(event, transitions.append)
    hass.bus.async_listen("abc_emergency_inside_polygon", inside.append)

    async def partial(state: str) -> object:
        if state == "nsw":
            return _feed(point, features=[_feature("same", alertType="warning")])
        if sibling == "outage":
            raise ABCEmergencyConnectionError("Synthetic outage")
        invalid_id = "same" if sibling == "unreadable_same_id" else "unmatched"
        return _feed(features=[{"id": invalid_id, "properties": None}])

    fetch.side_effect = partial
    await _poll(hass, coordinator)
    assert coordinator.data.feed_incomplete
    assert _sensor(hass, f"binary_sensor.{prefix}_emergency_warning") == "on"
    assert _sensor(hass, f"binary_sensor.{prefix}_inside_emergency_warning_zone") != "on"
    advice = hass.states.get(advice_id)
    assert advice is not None and advice.state == "on"
    assert not advice.attributes["containing_entity_ids"]
    beacon = hass.states.get(f"sensor.{prefix}_warning_state")
    assert beacon is not None and beacon.state == "inside"
    assert beacon.attributes["inside_official_warning_tier"] == "Advice"
    assert beacon.attributes["nearby_official_warning_tier"] == "Emergency Warning"
    nearest = hass.states.get(f"sensor.{prefix}_nearest_incident")
    assert nearest is not None
    notice = nearest.attributes["notification_incident"]
    assert notice["notice_id"] is not None
    assert notice["official_warning_tier"] == "Emergency Warning"
    assert notice["headline"] == "Emergency point" and not notice["contains_point"]
    assert "direction" not in notice
    marker = hass.states.get(marker_id)
    assert marker is not None and "geojson" not in marker.attributes
    assert marker.attributes["official_warning_tier"] == "Emergency Warning"
    assert marker.attributes["friendly_name"] == "Watched warning"
    assert registry.async_get_entity_id("geo_location", DOMAIN, original.unique_id) == marker_id
    assert len(hass.states.async_all("geo_location")) == 1
    assert not transitions and len(inside) == 1
    assert inside[0].data["alert_text"] == "Advice"

    # Once a covering Emergency area is observed, the real escalation is not suppressed.
    _respond(fetch, _feed(_card("same"), features=[_feature("same", alertType="warning")]))
    await _poll(hass, coordinator)
    assert _sensor(hass, f"binary_sensor.{prefix}_inside_emergency_warning_zone") == "on"
    assert len(transitions) == 1
    assert transitions[0].event_type == "abc_emergency_containment_severity_changed"


async def test_partial_point_does_not_restore_containment_at_new_fix_or_on_reload(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_person: dict[str, object],
) -> None:
    prefix = "abc_emergency_john"
    person = "person.john"
    hass.states.async_set(person, "home", {"latitude": -33.8688, "longitude": 151.2093})
    _respond(fetch, _feed(_card("same", "Advice")))
    coordinator = await _load(hass, mock_config_entry_data_person)
    advice_id = f"binary_sensor.{prefix}_inside_advice_zone"
    assert _sensor(hass, advice_id) == "on"
    _respond(fetch, _feed(_card("same", geometry=_point())), outage=True)
    await _poll(hass, coordinator)
    assert _sensor(hass, advice_id) == "on"
    hass.states.async_set(person, "unknown")
    await _poll(hass, coordinator)
    assert not coordinator.data.location_available
    beacon_id = f"sensor.{prefix}_warning_state"
    assert _sensor(hass, beacon_id) == "unknown"
    hass.states.async_set(person, "away", {"latitude": -33.86, "longitude": 151.21})
    await _poll(hass, coordinator)
    assert coordinator.data.location_available
    assert _sensor(hass, advice_id) != "on" and _sensor(hass, beacon_id) == "unknown"
    assert _sensor(hass, f"binary_sensor.{prefix}_emergency_warning") == "on"
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    registry = er.async_get(hass)
    marker = next(row for row in registry.entities.values() if row.entity_id.endswith("_same"))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _sensor(hass, advice_id) != "on" and _sensor(hass, beacon_id) == "unknown"
    assert _sensor(hass, f"binary_sensor.{prefix}_emergency_warning") == "on"
    assert (
        registry.async_get_entity_id("geo_location", DOMAIN, marker.unique_id) == marker.entity_id
    )


async def test_state_partial_point_projects_warning_without_containment(
    hass: HomeAssistant,
    fetch: AsyncMock,
    mock_config_entry_data_state: dict[str, object],
) -> None:
    _respond(fetch, _feed(_card("same", "Advice")))
    coordinator = await _load(hass, mock_config_entry_data_state)
    _respond(
        fetch,
        _feed(_card("same", geometry=_point()), features=[{"id": "unmatched", "properties": None}]),
    )
    await _poll(hass, coordinator)
    assert coordinator.data.feed_incomplete and not coordinator.data.containing_incidents
    assert _marker(hass, "same")["official_warning_tier"] == "Emergency Warning"
    assert not [
        row for row in hass.states.async_all("binary_sensor") if "_inside_" in row.entity_id
    ]
