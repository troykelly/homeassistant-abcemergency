# Offline refresh and Recorder cost baseline

Issue #245 provides a deterministic synthetic harness. It makes no network requests and does not contact ABC Emergency. Run it from the repository root:

```bash
python -m custom_components.abcemergency.refresh_benchmark
```

The JSON report records the baseline Git revision, Python/platform environment, peak traced memory, refresh serialization timings, event-loop scheduling delay, and deterministic operation counts for 10 and 1,000 incidents. It includes alternating shared states, boundary-duplicate markers, and polygon-hole fixtures. Counts cover upstream requests, geometry preparations, incident projections, store saves, state writes and changes, and serialized attribute-byte estimates. `recorder_measurement` is always `estimate_only`: the harness does not instrument Home Assistant Recorder or claim actual database bytes.

The fixed synthetic scenario records unchanged-poll and changed-warning state changes, plus warning-level, containment, ordering, and event parity flags. Compare reports only at the same baseline revision and with the same Python version, platform, sizes, and repeat count. Timing and memory are descriptive machine measurements; CI must assert deterministic counts and parity, not machine-specific thresholds.

To capture a comparable delta for a child change, run the command before and after that change in the same environment and retain both JSON reports with their Git revisions. Review operation-count and parity changes first; compare timing distributions only as supporting evidence. Never use live ABC traffic for this baseline.
