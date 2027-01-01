"""Print a minimal, offline ABC Emergency diagnostics summary."""

from __future__ import annotations

import json
import sys

_MAX_BYTES = 1024 * 1024
_ERROR = "Could not summarize ABC Emergency diagnostics."
_FAILURE_REASONS = frozenset(
    {
        "location_source_missing",
        "processing_error",
        "rate_limited",
        "connection_failed",
        "api_error",
        "update_failed",
    }
)
_REASONS = {
    "not_loaded": {"not_loaded"},
    "setup_failed": _FAILURE_REASONS | {"setup_interrupted"},
    "failed": _FAILURE_REASONS,
    "no_data": {"no_data", "configuration_changed"},
    "location_unavailable": {"location_unavailable"},
    "location_unverified": {"location_unverified"},
    "outside_coverage": {"outside_supported_area"},
    "incomplete": {
        "data_incomplete",
        "polygon_rejected",
        "source_conflict",
        "publication_pending",
        "publication_cancelled",
    },
    "completeness_unverified": {"completeness_unverified"},
}


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _reject_constant(_: str) -> object:
    raise ValueError  # JSON does not allow NaN or Infinity.


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError
    return value


def _summarize(raw: bytes) -> dict[str, str | bool]:
    if len(raw) > _MAX_BYTES:
        raise ValueError
    report = _object(
        json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant
        )
    )
    _object(report["home_assistant"])
    if _object(report["integration_manifest"])["domain"] != "abcemergency":
        raise ValueError
    data = _object(report["data"])
    status, reason, loaded = data["coverage_status"], data["coverage_reason"], data["loaded"]
    if (
        not isinstance(status, str)
        or not isinstance(reason, str)
        or reason not in _REASONS.get(status, ())
        or not isinstance(loaded, bool)
    ):
        raise ValueError
    summary: dict[str, str | bool] = {
        "coverage_status": status,
        "coverage_reason": reason,
        "loaded": loaded,
    }
    for key in ("last_refresh_succeeded", "feed_incomplete"):
        flag = data[key]
        if flag is not None:
            if not isinstance(flag, bool):
                raise ValueError
            summary[key] = flag
    return summary


def main() -> int:
    """Read a bounded UTF-8 download from stdin; never echo rejected input."""
    try:
        summary = _summarize(sys.stdin.buffer.read(_MAX_BYTES + 1))
    except (KeyError, OSError, RecursionError, ValueError):
        print(_ERROR, file=sys.stderr)
        return 1
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
