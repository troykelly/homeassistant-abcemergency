# Offline refresh and Recorder cost baseline

Issue #245 provides a deterministic synthetic harness. It makes no network requests and does not contact ABC Emergency. Run it from the repository root:

```bash
python -m custom_components.abcemergency.refresh_benchmark
```

The JSON report records the baseline Git revision, Python/platform environment, peak traced memory, refresh duration distributions, and operation counts for 10 and 1,000 incidents. Each run constructs the real `ABCEmergencyCoordinator`, calls `_async_update_data` against an in-memory fake ABC client, and stubs only Home Assistant storage. It instruments the coordinator's incident creation and geometry extraction methods and counts actual fake-client requests and store saves. The feed has shared NSW features, a duplicated boundary feature, polygon outer rings and holes, an unchanged poll, and a changed warning. Attribute byte counts use the coordinator's serialized incident snapshots as an estimate. `recorder_measurement` is always `estimate_only`: the harness does not start Recorder or claim actual database bytes.

The harness compares real coordinator snapshots across identical and changed-warning refreshes. It checks incident order, warning fields, containment values, and state/event parity. The `event_loop_delay_ms` distribution measures the loop's scheduling response immediately after each real coordinator call. Repeat parity must pass in CI alongside deterministic request, geometry extraction, projection and store-save counts. Compare reports only at the same baseline revision and with the same Python version, platform, sizes, and repeat count. Timing and memory are descriptive machine measurements; do not assert machine-specific thresholds.

To capture a comparable delta for a child change, run the command before and after that change in the same environment and retain both JSON reports with their Git revisions. Review operation-count and parity changes first; compare timing distributions only as supporting evidence. Never use live ABC traffic for this baseline.
