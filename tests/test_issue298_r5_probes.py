# ruff: noqa
"""Loaded HA regressions for per-state evidence and independent coverage reasons (r5)."""

import pytest

from .test_issue298_malformed_cards import WARNING_SENSOR, card, feature, feed, setup
from .test_issue298_r4_probes import observe, watch


@pytest.mark.parametrize("with_anchor", [False, True])
async def test_defective_optional_feature_must_not_admit_known_foreign_warning(
    hass, feed, mock_config_entry_data_zone, with_anchor
):
    entry = await setup(hass, mock_config_entry_data_zone)
    events = watch(hass)
    foreign = feature("foreign")
    foreign["properties"].update(state="qld", orgName=[])
    feed.emergencies = [card("foreign")]
    feed.features = [foreign] + ([feature("anchor")] if with_anchor else [])
    incomplete, warning, inside, rows, markers, payloads = await observe(hass, entry, events)
    assert warning != "on" and not inside
    assert not rows and not markers
    assert all("Emergency Warning" not in payload for payload in payloads)


@pytest.mark.parametrize("bad_kind", ["unmatched", "matched", "optional-null", "none"])
@pytest.mark.parametrize("http_gap", [False, True])
async def test_defect_and_http_gap_are_independent(
    hass, feed, mock_config_entry_data_zone, bad_kind, http_gap
):
    advice = card(tier="Advice")
    good = feature("valid")
    good["properties"]["alertLevel"] = "Advice"
    feed.emergencies, feed.features = [advice], [good]
    entry = await setup(hass, mock_config_entry_data_zone)
    events = watch(hass)
    red = card()
    red["geometry"] = {"type": "Point", "coordinates": [151.2093, -33.8688]}
    bad = feature("valid" if bad_kind in ("matched", "optional-null") else "unrelated")
    bad["properties"]["orgName"] = None if bad_kind == "optional-null" else []
    feed.emergencies = [red]
    feed.features = [good] + ([] if bad_kind == "none" else [bad])
    if http_gap:
        feed.failed.add("qld")
    incomplete, warning, inside, rows, markers, payloads = await observe(hass, entry, events)
    assert warning == "on" and rows[0][1] == "Emergency Warning"
    assert incomplete is (http_gap or bad_kind in ("unmatched", "matched"))
    assert inside is http_gap
    assert (
        any(
            p[0] == "abc_emergency_containment_severity_changed" and "Emergency Warning" in p
            for p in payloads
        )
        is http_gap
    )


@pytest.mark.parametrize("defect", ["unmatched", "matched"])
async def test_real_containing_escalation_survives_entry_defect(
    hass, feed, mock_config_entry_data_zone, defect
):
    advice = card(tier="Advice")
    feature_advice = feature("valid")
    feature_advice["properties"]["alertLevel"] = "Advice"
    feed.emergencies, feed.features = [advice], [feature_advice]
    entry = await setup(hass, mock_config_entry_data_zone)
    events = watch(hass)
    red = card()  # fully valid containing polygon on this poll, not a point
    bad = feature("valid" if defect == "matched" else "unrelated")
    bad["properties"]["orgName"] = []
    feed.emergencies, feed.features = [red], [feature("valid"), bad]
    incomplete, warning, inside, rows, markers, payloads = await observe(hass, entry, events)
    assert warning == "on" and inside
    assert any(
        p[0] == "abc_emergency_containment_severity_changed" and "Emergency Warning" in p
        for p in payloads
    )


async def test_matched_feature_defect_does_not_act_as_http_gap(
    hass, feed, mock_config_entry_data_zone
):
    advice = card(tier="Advice")
    good = feature("valid")
    good["properties"]["alertLevel"] = "Advice"
    feed.emergencies, feed.features = [advice], [good]
    entry = await setup(hass, mock_config_entry_data_zone)
    events = watch(hass)
    red = card()
    red["geometry"] = {"type": "Point", "coordinates": [151.2093, -33.8688]}
    bad = feature("valid")
    bad["properties"]["orgName"] = []
    feed.emergencies, feed.features = [red], [bad, feature("anchor")]
    incomplete, warning, inside, rows, markers, payloads = await observe(hass, entry, events)
    assert warning == "on" and incomplete
    assert not inside
    assert not any(
        p[0] == "abc_emergency_containment_severity_changed" and "Emergency Warning" in p
        for p in payloads
    )
