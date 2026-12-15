# ruff: noqa
"""Offline loaded HA differential checks for lost contradictory tier evidence."""

import pytest

from .test_issue298_malformed_cards import card, feature, feed, poll, setup
from .test_issue298_r4_probes import observe, watch


@pytest.mark.parametrize("type_text", ["other", "incident"])
@pytest.mark.parametrize("field", ["orgName", "orgWeb", "areaDesc"])
async def test_nonwarning_veto_survives_optional_defect(
    hass, feed, mock_config_entry_data_zone, type_text, field
):
    entry = await setup(hass, mock_config_entry_data_zone)
    nonwarning = feature("valid")
    nonwarning["properties"].update(alertType=type_text, **{field: []})
    feed.emergencies = [card()]
    feed.features = [nonwarning]
    _, warning, inside, rows, markers, events = await observe(hass, entry, watch(hass))
    notice = hass.data["abcemergency"][entry.entry_id].data.notification_incident
    print(
        "NOTICE",
        None
        if notice is None
        else (notice.id, notice.official_warning_tier, notice.contains_point, notice.notice_id),
    )
    assert warning != "on" and not inside
    assert notice is None or (notice.official_warning_tier is None and notice.notice_id is None)
    assert all(row[1] != "Emergency Warning" for row in rows)
    assert all(marker[0] != "Emergency Warning" for marker in markers)
    assert all("Emergency Warning" not in event for event in events)


@pytest.mark.parametrize("field", ["orgName", "orgWeb", "areaDesc"])
async def test_explicit_feature_tier_survives_optional_defect(
    hass, feed, mock_config_entry_data_zone, field
):
    entry = await setup(hass, mock_config_entry_data_zone)
    explicit = feature("valid")
    explicit["properties"].update(alertType="warning", **{field: []})
    feed.emergencies = [card(tier="")]
    feed.features = [explicit]
    _, warning, inside, rows, markers, events = await observe(hass, entry, watch(hass))
    notice = hass.data["abcemergency"][entry.entry_id].data.notification_incident
    print(
        "NOTICE",
        None
        if notice is None
        else (notice.id, notice.official_warning_tier, notice.contains_point, notice.notice_id),
    )
    assert warning == "on" and inside
    assert (
        notice
        and (notice.id, notice.official_warning_tier, notice.contains_point)
        == ("valid", "Emergency Warning", True)
        and notice.notice_id is not None
    )
    assert rows[0][1] == "Emergency Warning"
    assert markers[0][0] == "Emergency Warning"
    assert any("Emergency Warning" in event for event in events)
