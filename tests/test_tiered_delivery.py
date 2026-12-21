"""Acceptance cases for #286. Run with --runxfail to reproduce the failures.

Only the known handoff sequences are expected failures. Setup errors, changed
failure modes and unexpected passes fail CI. Remove the marks with the fix.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.exceptions import ABCEmergencyConnectionError

from .test_blueprint_notifications import MODES, _messages, _setup_tiered, _start, zone_entry
from .test_issue286_notice_id import (
    A_COVERING,
    A_WATCH,
    B_COVERING,
    A,
    _partial,
    _poll,
    _refresh,
    client,
    wide_entry,
)
from .test_notification_incident import _response

__all__ = ["client", "wide_entry", "zone_entry"]


class KnownDeliveryGap(AssertionError):
    """A documented sequence of missed or repeated handoffs."""


_GAPS = {
    "complete": [1, 1, 1],
    "replace": [1, 1, 1],
    "cover": [1, 1, 1],
    "absent": [1, 2, 2],
    "lower": [2, 3, 3],
    "failed": [1, 2, 2],
}


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    "case",
    [
        "repeat",
        "escalate",
        *[
            pytest.param(
                case,
                marks=pytest.mark.xfail(
                    strict=True, raises=KnownDeliveryGap, reason=f"#286: {case}"
                ),
            )
            for case in _GAPS
        ],
    ],
)
async def test_partial_and_recovery(
    hass: HomeAssistant, wide_entry: MockConfigEntry, client: MagicMock, mode: str | None, case: str
) -> None:
    """Observe every handoff, including partial selection and the first complete recovery."""
    await _start(hass, wide_entry, client, _response())
    calls = await _setup_tiered(hass, wide_entry, mode)
    first = A_WATCH if case == "escalate" else A
    assert await _poll(hass, wide_entry, first) == ("RED-A", 1)
    assert len(calls) == 1
    assert "Fire A" in _messages(calls)[0][1]
    replacement = case in {"complete", "replace"}
    new = B_COVERING if replacement else A_COVERING if case == "cover" else A
    if case == "complete":
        assert await _poll(hass, wide_entry, new) == ("RED-B", 2)
    elif case == "failed":
        await _refresh(hass, wide_entry, AsyncMock(side_effect=ABCEmergencyConnectionError("down")))
    elif case == "absent":
        assert await _partial(hass, wide_entry) is None
    elif case == "lower":
        assert await _partial(hass, wide_entry, A_WATCH) == ("RED-A", None)
    else:
        assert await _partial(hass, wide_entry, new) == (
            "RED-B" if case == "replace" else "RED-A",
            1 if case == "repeat" else 2,
        )
    counts = [len(calls)]
    for _ in range(2):
        await _poll(hass, wide_entry, new)
        counts.append(len(calls))
    messages = _messages(calls)
    expected = 2 if replacement or case in {"cover", "escalate"} else 1
    if counts == _GAPS.get(case):
        titles = ["EMERGENCY WARNING"]
        if case == "lower":
            titles.append("WATCH AND ACT")
        if case in {"absent", "lower", "failed"}:
            titles.append("EMERGENCY WARNING")
        assert [title for title, _ in messages] == titles
        assert all("Fire A" in text for _, text in messages)
        raise KnownDeliveryGap(f"Expected {expected} handoffs, observed {counts}: {messages}")
    assert counts == [expected] * 3, messages
    if expected == 2:
        assert messages[1][0] == "EMERGENCY WARNING"
        assert ("Fire B" if replacement else "Fire A") in messages[1][1]
        if replacement or case == "cover":
            assert "Warning area includes your location" in messages[1][1]
