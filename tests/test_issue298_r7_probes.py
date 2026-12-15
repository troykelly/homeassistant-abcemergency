# ruff: noqa
"""Loaded Home Assistant duplicate warning evidence review, no actual ABC calls."""

import pytest

from .test_issue298_malformed_cards import card, feature, feed, poll, setup
from .test_issue298_r4_probes import observe, watch


@pytest.mark.parametrize("repaired_first", [False, True])
@pytest.mark.parametrize(
    "case", ["raises", "veto_other", "veto_incident", "state_local", "state_foreign"]
)
@pytest.mark.parametrize("gap", [False, True])
async def test_same_id_last_source_safety(
    hass, feed, mock_config_entry_data_zone, repaired_first, case, gap, caplog
):
    entry = await setup(hass, mock_config_entry_data_zone)
    events = watch(hass)
    clean, repaired = feature("valid"), feature("valid")
    clean["properties"].update(
        orgName="Clean Agency",
        orgWeb="https://clean.example.test",
        areaDesc="Clean Area",
        alertType="warning",
    )
    repaired["properties"].update(
        orgName="Repaired Agency",
        orgWeb="https://repaired.example.test",
        areaDesc="Repaired Area",
        alertType="warning",
        affectedAbcRegion={
            "brandName": "Synthetic Radio",
            "region": "sydney",
            "extra": ["PRIVATE-R7-BAD"],
        },
    )
    a_card = card()
    if case == "raises":
        a_card = card(tier="")
        clean["properties"]["alertLevel"] = "Advice"
    elif case.startswith("veto_"):
        repaired["properties"]["alertType"] = case.removeprefix("veto_")
    elif case == "state_local":
        clean["properties"]["state"] = "qld"
    else:
        repaired["properties"]["state"] = "qld"
    feed.emergencies = [a_card]
    feed.features = [repaired, clean] if repaired_first else [clean, repaired]
    if gap:
        feed.failed.add("qld")
    incomplete, warning, containment, rows, markers, event_payloads = await observe(
        hass, entry, events
    )
    notice = hass.data["abcemergency"][entry.entry_id].data.notification_incident
    notice_tier = None if notice is None else notice.official_warning_tier
    print(
        "RESULT",
        case,
        repaired_first,
        gap,
        incomplete,
        warning,
        containment,
        rows,
        markers,
        notice_tier,
        event_payloads,
    )
    assert "PRIVATE-R7-BAD" not in caplog.text
    expected_red = (
        repaired_first
        if case.startswith("veto_") or case == "state_foreign"
        else not repaired_first
    )
    assert (
        warning == "on",
        containment,
        any(r[1] == "Emergency Warning" for r in rows),
        any(m[0] == "Emergency Warning" for m in markers),
        notice_tier == "Emergency Warning",
        any("Emergency Warning" in p for p in event_payloads),
    ) == (expected_red,) * 6
    if expected_red and not repaired_first and case == "raises":
        assert rows[0][2] == "Repaired Agency"


@pytest.mark.parametrize("repaired_first", [False, True])
async def test_same_id_veto_does_not_reuse_clean_agency(
    hass, feed, mock_config_entry_data_zone, repaired_first
):
    feed.emergencies, feed.features = [card()], [feature("valid")]
    entry = await setup(hass, mock_config_entry_data_zone)
    clean, repaired = feature("valid"), feature("valid")
    clean["properties"].update(orgName="Clean Agency", alertType="warning")
    repaired["properties"].update(orgName="Repaired Agency", orgWeb=[], alertType="other")
    feed.features = [repaired, clean] if repaired_first else [clean, repaired]
    result = await observe(hass, entry, watch(hass))
    _, warning, inside, rows, markers, events = result
    print("VETO-TRANSITION", repaired_first, result)
    assert (warning == "on", inside) == (repaired_first,) * 2
    assert rows[0][2] == ("Clean Agency" if repaired_first else "Repaired Agency")


@pytest.mark.parametrize("mode", ["veto", "explicit", "unknown"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("id", []),
        ("state", []),
        ("alertLevel", None),
        ("alertType", None),
        ("areaDesc", ""),
        ("orgWeb", ""),
        ("affectedAbcRegion", {}),
    ],
)
async def test_optional_and_critical_values_do_not_erase_independent_evidence(
    hass, feed, mock_config_entry_data_zone, mode, field, value
):
    if field in ("alertLevel", "alertType") and (mode == "explicit" or field == "alertType"):
        pytest.skip("This variation would remove the evidence the test checks")
    entry = await setup(hass, mock_config_entry_data_zone)
    synthetic = feature("valid")
    synthetic["properties"]["alertType"] = {
        "veto": "other",
        "explicit": "warning",
        "unknown": "not-an-official-warning",
    }[mode]
    synthetic["properties"][field] = value
    feed.emergencies, feed.features = (
        [card(tier="" if mode == "explicit" else "Emergency")],
        [synthetic],
    )
    incomplete, warning, inside, rows, markers, events = await observe(hass, entry, watch(hass))
    print("FIELD", mode, field, value, incomplete, warning, inside, rows, markers, events)
    expected = mode == "explicit"
    assert (warning == "on", inside, rows[0][1] == "Emergency Warning") == (expected,) * 3
