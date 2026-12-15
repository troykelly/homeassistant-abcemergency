"""Tests for separating raw incident severity from official AWS warning tiers."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from custom_components.abcemergency.warning_levels import (
    format_warning_age,
    highest_hazard_severity,
    official_warning_url,
    parse_source_updated,
    resolve_warning_levels,
    warning_freshness,
    warning_status_label,
)

_FIXTURE_DIR = Path(__file__).parent / "fixtures"


def test_observed_source_fixture_does_not_create_emergency_warning() -> None:
    """The real split-field BOM example is raw hazard severity, not AWS tier."""
    fixture = json.loads((_FIXTURE_DIR / "issue145_split_fields.json").read_text())
    info = fixture["alertLevelInfoPrepared"]
    result = resolve_warning_levels(info["level"], info["text"], None)

    assert result.hazard_severity == "extreme"
    assert result.official_warning_tier is None
    assert result.alert_level == ""
    assert result.alert_text == ""


def test_explicit_tier_fixture_values_are_recognized() -> None:
    """Advice, Watch and Act, and Emergency are preserved as official tiers."""
    fixtures = json.loads((_FIXTURE_DIR / "issue145_explicit_tiers.json").read_text())
    for fixture in fixtures.values():
        result = resolve_warning_levels(fixture["severity"], fixture["text"])
        assert result.official_warning_tier == fixture["expected"]
        assert result.alert_text == fixture["expected"]


def test_minor_and_future_source_fixtures_keep_raw_and_tier_separate() -> None:
    """Unknown severity remains visible without changing a separate AWS tier."""
    fixtures = json.loads((_FIXTURE_DIR / "issue145_minor_and_future_values.json").read_text())
    minor = fixtures["minor"]
    minor_result = resolve_warning_levels(minor["severity"], minor["text"], minor["alertLevel"])
    assert minor_result.hazard_severity == "minor"
    assert minor_result.official_warning_tier is None
    assert minor_result.alert_level == "minor"

    unknown = fixtures["unknown_future"]
    unknown_result = resolve_warning_levels(
        unknown["severity"], unknown["text"], unknown["alertLevel"]
    )
    assert unknown_result.hazard_severity == "catastrophic"
    assert unknown_result.official_warning_tier is None

    unknown_with_tier = fixtures["unknown_future_with_explicit_emergency"]
    mixed = resolve_warning_levels(
        unknown_with_tier["severity"],
        "",
        None,
        alert_type="warning",
        feature_alert_info=unknown_with_tier["alertLevelInfoPrepared"],
    )
    assert mixed.hazard_severity == "catastrophic"
    assert mixed.official_warning_tier == "Emergency Warning"


def test_feature_tier_fallback_requires_explicit_recognized_value() -> None:
    """Null or future feature alert levels do not imply AWS tiers."""
    assert resolve_warning_levels("extreme", "", None).official_warning_tier is None
    assert (
        resolve_warning_levels("extreme", "", "Watch and Act").official_warning_tier
        == "Watch and Act"
    )
    assert resolve_warning_levels("extreme", "", "Catastrophic").official_warning_tier is None
    assert (
        resolve_warning_levels("extreme", "", "", alert_type="incident").official_warning_tier
        is None
    )


def test_highest_hazard_severity_is_independent_of_aws_tier() -> None:
    """Raw severity sorting does not call its maximum Emergency Warning."""
    assert highest_hazard_severity(["minor", "extreme", "severe"]) == "extreme"
    assert highest_hazard_severity(["future-catastrophic"]) == "unclassified"
    assert highest_hazard_severity([]) == ""


@pytest.mark.parametrize(
    ("age", "expected_freshness"),
    [
        (timedelta(minutes=5), "current"),
        (timedelta(hours=3), "current"),
        (timedelta(hours=4), "stale"),
        (timedelta(hours=-1), "current"),
    ],
)
def test_warning_freshness_distinguishes_stale_source_age(
    age: timedelta,
    expected_freshness: str,
) -> None:
    """Freshness depends on source updated timestamp, not current poll time alone."""
    now = datetime(2026, 12, 4, tzinfo=UTC)
    assert warning_freshness(now - age, now) == (
        expected_freshness,
        max(0, int(age.total_seconds())),
    )


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "just now"),
        (59, "less than a minute ago"),
        (60, "1 minute ago"),
        (5 * 60, "5 minutes ago"),
        (3600, "1 hour ago"),
        (2 * 3600 + 15 * 60, "2 hours 15 minutes ago"),
        (25 * 3600, "1 day 1 hour ago"),
    ],
)
def test_format_warning_age_is_human_readable(seconds: int, expected: str) -> None:
    """Source age reads naturally for dashboard cards."""
    assert format_warning_age(seconds) == expected


def test_unknown_freshness_is_not_labelled_current() -> None:
    """Only recognised freshness values map to labels; anything else is unknown."""
    assert warning_status_label("bogus") == "unknown"
    assert warning_status_label("") == "unknown"


def test_stale_status_is_last_known_with_unknown_validity() -> None:
    """Old tiers must never imply the warning has ended."""
    assert warning_status_label("current") == "current"
    stale = warning_status_label("stale")
    assert stale == "last known; current validity unknown"
    assert "ended" not in stale
    assert "all clear" not in stale.casefold()


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/emergency/warning/AUREMER-1", "https://www.abc.net.au/emergency/warning/AUREMER-1"),
        (
            "https://www.abc.net.au/emergency/warning/AUREMER-2",
            "https://www.abc.net.au/emergency/warning/AUREMER-2",
        ),
        ("", None),
        (None, None),
        ("javascript:alert(1)", None),
        ("http://www.abc.net.au/emergency/warning/AUREMER-3", None),
        ("https://evil.example/emergency/warning/AUREMER-4", None),
        ("https://www.abc.net.au.evil.example/emergency/warning/AUREMER-5", None),
        ("//evil.example/emergency/warning/AUREMER-6", None),
    ],
)
def test_official_warning_url_accepts_only_official_links(
    path: str | None, expected: str | None
) -> None:
    """Relative source paths are made absolute; unsafe or empty values are dropped."""
    assert official_warning_url(path) == expected


@pytest.mark.parametrize(
    "path",
    [
        "/emergency/../private",
        "/emergency/warning/../private",
        "/emergency/warning/id/extra",
        "/emergency/warning/",
        "/emergency/warning/undefined",
        "/emergency/warning/.",
        "/emergency/warning/..",
        "https://www.abc.net.au/emergency/warning/id?next=https://evil.example",
        "https://www.abc.net.au/emergency/warning/id#fragment",
        "https://www.abc.net.au:443/emergency/warning/id",
        "https://user@www.abc.net.au/emergency/warning/id",
        "/emergency/warning/id\\\\..\\\\private",
        "/emergency/warning/id%2f..%2fprivate",
    ],
)
def test_official_warning_url_rejects_invalid_warning_paths(path: str) -> None:
    """Only one canonical warning identifier path may form a URL."""
    assert official_warning_url(path) is None


def test_official_warning_url_rejects_non_string_payload() -> None:
    """Malformed API payload types never become links."""
    assert official_warning_url(123) is None  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "raw",
    [
        None,
        42,
        [],
        "",
        "not-a-time",
        "2026-12-15",  # date only: no zone, so no honest age
        "2026-12-15T08:30:00",  # naive: depends on host timezone
        "0001-01-01T00:00:00+01:00",  # UTC conversion underflows
        "9999-12-31T23:59:59-01:00",  # UTC conversion overflows
        "2027-12-15T08:30:00+00:00",  # far future is not "current"
        "2026-12-15T08:36:00+00:00",  # beyond the allowed clock skew
        "2026-12-15\x0008:30:00+00:00",  # NUL separator
        "2026-12-15\ud80008:30:00+00:00",  # lone surrogate separator
        "2026-12-15T08:30:00+00:60",  # invalid offset minutes
        "2026-12-15T08:30:00-00:60",
        "2026-12-15T08:30:00+24:00",
        "2026-12-15 08:30:00+00:00",  # not the feed's T separator
        "2026-12-15T08:30:00+0000",  # offset without colon
        "2026-12-15T08:30:00.1234567890+00:00",  # beyond nanoseconds
        "2026-12-15T08:30:60+00:00",  # leap second not representable
        "\uff12\uff10\uff12\uff16-12-15T08:30:00+00:00",  # non-ASCII digits
        "2026-12-15T08:30:00+00:00\n",  # trailing junk
    ],
)
def test_parse_source_updated_rejects_unprovable_times(raw: object) -> None:
    """Anything that cannot prove an age is unknown and never raises."""
    now = datetime(2026, 12, 15, 8, 30, tzinfo=UTC)
    assert parse_source_updated(raw, now) is None


def test_parse_source_updated_accepts_zoned_times_within_skew() -> None:
    """Zoned past times and small future skew are kept as given."""
    now = datetime(2026, 12, 15, 8, 30, tzinfo=UTC)
    parsed = parse_source_updated("2026-12-15T19:30:00+11:00", now)
    assert parsed is not None
    assert parsed.utcoffset() == timedelta(hours=11)
    assert parse_source_updated("2026-12-15T08:34:00+00:00", now) is not None
    assert parse_source_updated("0001-01-01T00:00:00+00:00", now) is not None


def test_parse_source_updated_never_raises_for_naive_now() -> None:
    """An injected naive clock is treated as UTC rather than raising."""
    naive_now = datetime(2026, 12, 15, 8, 30)
    assert parse_source_updated("2026-12-15T08:30:00Z", naive_now) is not None
    assert parse_source_updated("2027-12-15T08:30:00Z", naive_now) is None


@pytest.mark.parametrize(
    "raw",
    [
        "2025-12-06T05:53:02.97994+00:00",
        "2025-12-06T04:30:00.00+00:00",
        "2025-12-06T05:53:02Z",
        "2025-12-06T16:53:02+11:00",
        "2025-12-06T05:53:02.123456789-09:30",
    ],
)
def test_parse_source_updated_accepts_feed_shapes(raw: str) -> None:
    """Real ABC zoned ISO shapes are still accepted."""
    assert parse_source_updated(raw, datetime(2026, 1, 1, tzinfo=UTC)) is not None
