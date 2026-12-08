"""Strict canonicalization for the official ABC warning link (issue #140)."""

from __future__ import annotations

import pytest

from custom_components.abcemergency.warning_levels import official_warning_url

_HOST = "https://www.abc.net.au"


@pytest.mark.parametrize(
    "path",
    [
        # Raw dot-segment traversal out of /emergency/.
        "/emergency/../secret",
        "/emergency/warning/../../other",
        "/emergency/./warning/AUREMER-1/..",
        # Percent-encoded dot segments and slashes.
        "/emergency/%2e%2e/secret",
        "/emergency/%2E%2E/secret",
        "/emergency/warning/%2e/AUREMER-1",
        "/emergency/warning%2f..%2fsecret",
        # Backslashes (WHATWG treats them as path separators).
        "/emergency\\..\\secret",
        "/emergency/warning\\AUREMER-1",
        "\\\\evil.example\\emergency",
        # ASCII control characters and whitespace.
        "/emergency/warning/AUREMER-1\n",
        "/emergency/warning/AUREMER-1\t",
        "/emergency/warning/AUREMER\x00-1",
        "/emergency/warning/AUREMER 1",
        " /emergency/warning/AUREMER-1",
        "/emergency/warning/AUREMER-1\x7f",
        # Userinfo, ports and lookalike hosts on absolute links.
        "https://user:dummy@www.abc.net.au/emergency/warning/AUREMER-1",
        "https://www.abc.net.au:443/emergency/warning/AUREMER-1",
        "https://www.abc.net.au:8443/emergency/warning/AUREMER-1",
        "https://www.abc.net.au.evil.example/emergency/warning/AUREMER-1",
        "https://www.abc.net.au@evil.example/emergency/warning/AUREMER-1",
        "https://evil.example/emergency/warning/AUREMER-1",
        "http://www.abc.net.au/emergency/warning/AUREMER-1",
        # Malformed percent escapes.
        "/emergency/warning/AUREMER%ZZ",
        "/emergency/warning/AUREMER%",
        "/emergency/warning/AUREMER%2",
        # Placeholder and non-warning destinations.
        "/undefined",
        "/emergency/undefined",
        "https://www.abc.net.au/undefined",
        "https://www.abc.net.au/",
        "https://www.abc.net.au/news/2026-12-08/story",
        "/emergency",
        "/emergency/",
    ],
)
def test_rejects_unsafe_or_non_warning_paths(path: str) -> None:
    """Unsafe, malformed, or non-warning values never become an action link."""
    assert official_warning_url(path) is None


@pytest.mark.parametrize(
    "value", [None, 1, 0, 1.5, True, [], ["/emergency/warning/x"], {}, b"/emergency/warning/x"]
)
def test_rejects_non_string_values(value: object) -> None:
    """Non-string payload values never become links."""
    assert official_warning_url(value) is None  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (
            "/emergency/warning/AUREMER-331f619065272c291fd9bd8bad52156e",
            f"{_HOST}/emergency/warning/AUREMER-331f619065272c291fd9bd8bad52156e",
        ),
        (
            f"{_HOST}/emergency/warning/AUREMER-1",
            f"{_HOST}/emergency/warning/AUREMER-1",
        ),
    ],
)
def test_accepts_canonical_warning_paths(path: str, expected: str) -> None:
    """Exact canonical relative or absolute warning paths are kept unchanged."""
    assert official_warning_url(path) == expected


@pytest.mark.parametrize(
    "path",
    [
        "/emergency/warning/AUREMER%G0",  # malformed escape, non-hex digits
        "/emergency/warning/AUREMER%2",  # truncated escape
    ],
)
def test_rejects_malformed_percent_escape_branch(path: str) -> None:
    """Malformed percent escapes are rejected before decoding."""
    assert official_warning_url(path) is None


@pytest.mark.parametrize(
    "path",
    [
        "/emergency/warning/",  # empty id segment
        "/emergency/warning/../x",  # dot segment after decode
        "/emergency/%2e/AUREMER-1",  # encoded dot as the warning segment
        "/emergency/warning/AUREMER/extra",  # extra path segment
        "/emergency/other/AUREMER-1",  # wrong kind of segment
        "/emergency/warning/AUREMER!1",  # illegal id character
    ],
)
def test_rejects_invalid_segment_shapes(path: str) -> None:
    """Empty, dot, extra, wrong-kind, and illegal segments are rejected."""
    assert official_warning_url(path) is None


@pytest.mark.parametrize(
    "path",
    [
        "/emergency/%77arning/AUREMER-1",  # encoded literal 'warning' segment
        "/emergency/warning/undefined",  # placeholder id
        "/emergency/warning/%75ndefined",  # encoded placeholder id
        "/emergency/warning/UNDEFINED",  # case-variant placeholder id
    ],
)
def test_rejects_encoded_prefix_and_placeholder_id(path: str) -> None:
    """The literal warning prefix must not be decoded; the undefined id is never a link."""
    assert official_warning_url(path) is None


@pytest.mark.parametrize(
    "path",
    [
        "/emergency/warning/AUREMER%2D1",  # encoded dash is non-canonical
        "/emergency/warning/AUREMER%2d1",  # lowercase encoded dash
        "/emergency/warning/AUREMER-%31",  # encoded digit
    ],
)
def test_rejects_any_percent_escape_in_canonical_path(path: str) -> None:
    """Canonical links carry no percent escapes; any escape is non-canonical."""
    assert official_warning_url(path) is None
