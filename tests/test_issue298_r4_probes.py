# ruff: noqa: F811, F401
"""Independent loaded HA probes; only synthetic NSW/QLD records."""

import copy

import pytest

from .test_issue298_malformed_cards import WARNING_SENSOR, card, feature, feed, poll, setup


async def observe(hass, entry, events):
    data = (await poll(hass, entry)).data
    summary = [(i.id, i.official_warning_tier, i.source_name, i.source) for i in data.incidents]
    markers = [
        (m.attributes.get("official_warning_tier"), m.attributes.get("source_name"))
        for m in hass.states.async_all("geo_location")
    ]
    payloads = [
        (
            e.event_type,
            e.data.get("alert_text"),
            e.data.get("official_warning_tier"),
            e.data.get("to_alert_level"),
        )
        for e in events
    ]
    observation = (
        data.feed_incomplete,
        hass.states.get(WARNING_SENSOR).state,
        data.inside_emergency_warning,
        summary,
        markers,
        payloads,
    )
    print("OBSERVED", observation)
    return observation


def watch(hass):
    events = []
    for name in (
        "new_incident",
        "entered_polygon",
        "exited_polygon",
        "containment_severity_changed",
    ):
        hass.bus.async_listen("abc_emergency_" + name, events.append)
    return events


@pytest.mark.parametrize("case", ["bad-first", "bad-last", "only-bad"])
async def test_non_warning_type_must_not_become_emergency(
    hass, feed, mock_config_entry_data_zone, case
):
    entry = await setup(hass, mock_config_entry_data_zone)
    events = watch(hass)
    local = card(tier="")
    local["cardBody"]["source"] = "NSW SES"
    advice = feature("valid")
    advice["properties"].update(alertLevel="Advice", orgName="NSW SES", alertType="warning")
    incompatible = feature("valid")
    incompatible["properties"].update(
        alertLevel="Emergency", orgName="Queensland Police", alertType="other"
    )
    feed.emergencies = [local]
    feed.features = {
        "bad-first": [incompatible, advice],
        "bad-last": [advice, incompatible],
        "only-bad": [incompatible],
    }[case]
    _, sensor, inside, rows, markers, payloads = await observe(hass, entry, events)
    assert sensor != "on" and not inside
    assert all(row[1] != "Emergency Warning" for row in rows)
    assert all(marker[0] != "Emergency Warning" for marker in markers)
    assert all("Emergency Warning" not in payload for payload in payloads)


@pytest.mark.parametrize("bad_first", [True, False])
async def test_nonessential_source_must_not_displace_explicit_warning(
    hass, feed, mock_config_entry_data_zone, bad_first
):
    entry = await setup(hass, mock_config_entry_data_zone)
    events = watch(hass)
    local = card()
    local["cardBody"]["source"] = None
    advice = card(tier="Advice")
    feed.emergencies = [local, advice] if bad_first else [advice, local]
    feed.features = [feature("valid")]
    _, sensor, inside, rows, _markers, _payloads = await observe(hass, entry, events)
    if bad_first:
        assert sensor == "on" and inside and rows[0][1] == "Emergency Warning"


@pytest.mark.parametrize("recover", [False, True])
async def test_repaired_duplicate_advice_must_not_relabel_prior_map(
    hass, feed, mock_config_entry_data_zone, recover
):
    local = card(tier="")
    clean = feature("valid")
    clean["properties"].update(orgName="NSW SES")
    feed.emergencies, feed.features = [local], [clean]
    entry = await setup(hass, mock_config_entry_data_zone)
    events = watch(hass)
    broken = copy.deepcopy(clean)
    broken["properties"].update(
        alertLevel="Advice", orgName=[], orgWeb="https://qld.example.gov.au"
    )
    feed.features = [clean, broken]
    _, sensor, inside, _, markers, _payloads = await observe(hass, entry, events)
    if recover:
        feed.features = [clean]
        _, sensor, inside, _, markers, _payloads = await observe(hass, entry, events)
    assert sensor == "on" and inside and markers == [("Emergency Warning", "NSW SES")]


@pytest.mark.parametrize("damage", ["bad-first", "bad-last", "none"])
async def test_point_update_cannot_upgrade_last_known_containment(
    hass, feed, mock_config_entry_data_zone, damage
):
    advice = card(tier="Advice")
    real = feature("valid")
    real["properties"]["alertLevel"] = "Advice"
    feed.emergencies, feed.features = [advice], [real]
    entry = await setup(hass, mock_config_entry_data_zone)
    events = watch(hass)
    red = card()
    red["geometry"] = {"type": "Point", "coordinates": [151.2093, -33.8688]}
    unrelated = feature("unmatched")
    unrelated["properties"]["orgName"] = []
    feed.emergencies = [red]
    feed.features = {"bad-first": [unrelated, real], "bad-last": [real, unrelated], "none": [real]}[
        damage
    ]
    _, _, inside, _, _, payloads = await observe(hass, entry, events)
    containment_sensor = hass.states.get(
        "binary_sensor.abc_emergency_home_inside_emergency_warning_zone"
    ).state
    assert not inside and containment_sensor != "on"
    assert not any(
        p[0] == "abc_emergency_containment_severity_changed" and p[1] == "Emergency Warning"
        for p in payloads
    )


async def test_real_coverage_gap_keeps_main_promotion_baseline_299(
    hass, feed, mock_config_entry_data_zone
):
    """A genuinely failed state still promotes as on main (baseline, issue #299)."""
    advice = card(tier="Advice")
    real = feature("valid")
    real["properties"]["alertLevel"] = "Advice"
    feed.emergencies, feed.features = [advice], [real]
    entry = await setup(hass, mock_config_entry_data_zone)
    red = card()
    red["geometry"] = {"type": "Point", "coordinates": [151.2093, -33.8688]}
    feed.emergencies, feed.features = [red], [real]
    feed.failed.add("qld")
    data = (await poll(hass, entry)).data
    assert data.feed_incomplete
    assert data.inside_polygon
