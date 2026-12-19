# Offline refresh and Recorder cost baseline

A developer harness for issue #245. It measures one poll cycle of the integration on a real Home Assistant instance, with synthetic data. It makes no network requests and does not contact ABC Emergency. It is not part of the released integration.

Run it from the repository root, with the test requirements installed:

```bash
python scripts/refresh_benchmark.py                            # 10 and 1,000 incidents
python scripts/refresh_benchmark.py --sizes 10 --repeats 2     # quick check
python scripts/refresh_benchmark.py --sizes 1000 --repeats 2 --unique-ids
```

The default run takes a few minutes. It prints one JSON report to stdout.

## What runs

For each size, the harness boots Home Assistant in a temporary directory, starts a SQLite Recorder with the default commit interval, and adds three config entries: one NSW state entry and two zones ("Home" and "Cabin"). The integration's own setup, coordinators, sensor, binary sensor and geo location platforms, events and history storage run unchanged. Only the HTTP request method of the API client is replaced, and the integration's clock is fixed: it starts at 2025-01-01T01:00:00Z and advances five minutes before each poll.

The synthetic feed covers:

- Concurrency: every poll refreshes the three entries together, as entries with coinciding poll timers do. Setup adds them one at a time, because the overlap of concurrent setups does not repeat between runs, so `initial` is not a concurrency measurement. `peak_in_flight_requests` is the highest number of requests open at once.
- Shared states: both zones fetch the same NSW and ACT feeds. VIC is inside the radius and is empty.
- Border duplicates: one incident is returned by both the NSW and ACT queries. The NSW response also has an ACT card that the state filter must drop.
- Polygons with holes: "Home" is inside the large warning polygon. "Cabin" is inside its hole.
- Phases: `initial` setup, `unchanged` polls (`--repeats`, default 5), and one `changed` poll where the large warning rises from Watch and Act to Emergency.

## Geometry reuse control (#294)

The report identifies the input in `fixture`. Compare outputs **within the same fixture**, not across fixtures:

- `border_conflict` (default): two observations for the border ID disagree on state. Each zone prepares both on every poll. Four preparations per repeat are intentional. Do not cache one version as authoritative or infer escalation from that conflict.
- `unique_ids` (`--unique-ids`): omit the extra ACT card in NSW and the extra NSW incident in ACT. Keep both zones, the same distinct incidents, the hole and the level change. For 1,000 incidents expect 2,000 initial preparations and zero on both unchanged and level-only refreshes. Home still receives a containment severity change. Run this **as well as** the default, not instead of it.

### Why keep the cold setup cost?

Keep preparation off the event loop, with independent cache copies and batches of eight. Paying the cost on first load avoids rebuilding every unambiguous polygon on every later poll. The loop can run other tasks between batches. Larger batches risk longer stalls, and reusing mutable rings as cache keys risks stale containment. This is a trade-off, not a setup speedup or a latency guarantee.

With the identical historical script on `17909f0` and `b9b5108` (before and after #263), four alternating pairs per series gave these medians of per-run measurements. Each process used Python 3.13, Core 2026.2.3, local SQLite, 1,000 incidents and two unchanged polls (`--sizes 1000 --repeats 2`). These revisions predate the current border-conflict handling.

| Series | Setup (ms) | Unchanged loop delay p50 (ms) | Unchanged loop delay p95 (ms) |
| --- | ---: | ---: | ---: |
| [First](https://github.com/troykelly/homeassistant-abcemergency/issues/294#issuecomment-7820748803) | 1,692 → 2,849 | 43 → 38 | 264 → 172 |
| [Second](https://github.com/troykelly/homeassistant-abcemergency/issues/294#issuecomment-7822444931) | 1,446 → 2,083 | 46 → 38 | 179 → 237 |

All eight pairs took longer to set up, saved 4,000 preparations across the two repeat polls, and kept identical output digests. Median timer delay improved in both series but tail latency did not reliably improve. Six CPUs were selected on a shared 56-CPU host; they were not reserved. Do not use these figures to predict household timing.

A [separate executor profile](https://github.com/troykelly/homeassistant-abcemergency/issues/294#issuecomment-7817481223) on `59ac21a` measured 252 initial batches per run. Across three setups (2,370–2,875 ms), summed submit-to-start time was 77–351 ms, worker wall time 622–813 ms and return to the loop 143–252 ms. These include scheduling and instrumentation overhead. They do not isolate a single cause. Recheck on a quiet host before tuning batch size.

### Repeat the historical comparison on a quiet runner

Run `gh workflow run cold-setup.yml --ref main` from the repository. This manual job uses a fresh Ubuntu VM, Python 3.13 and the same hashed test lock for both historical checkouts. It runs four pairs in AB, BA, AB, BA order. It does not measure today's integration. A green job checks the revisions, clean trees, output digest, parity flags and repeat preparation counts. It does **not** assert that either version is faster.

Choose the pair before measuring:

- Default (`geometry`): isolate #263 (`17909f0` versus `b9b5108`). Both revisions must match the same full output digest. [Two quiet VM series](https://github.com/troykelly/homeassistant-abcemergency/issues/294#issuecomment-7864803518) showed mixed setup and timer results. [Cold profiling](https://github.com/troykelly/homeassistant-abcemergency/issues/294#issuecomment-7865088654) found substantial time outside worker CPU. Do not infer the whole epic's loop-delay change from this pair.
- `gh workflow run cold-setup.yml --ref main -f pair=epic`: reproduce the original #294 endpoints (`d91fe4a` versus `cceff2f`). The baseline predates the script. Both processes run the same hash-checked driver from `cceff2f` against their own integration and Git root. Warning, containment and ordering digests agree, but state and event digests differ across these revisions. Each endpoint must reproduce its own full digest. This is **not** evidence of unchanged outputs across the epic.

Before each process, three consecutive two-second samples must each show at least 88% idle time across the VM. The job stops after one minute without admission. It also checks the non-idle fraction minus child CPU time divided by total virtual CPU capacity over each process. It rejects values outside −2% to 12% (small negative values can result from accounting differences). This includes the separate memory pass. It cannot isolate setup alone or detect all physical host contention.

Download `cold-setup` with `gh run download RUN_ID -n cold-setup` within 14 days. Use only a successful run with all eight reports. Compare `report.cases.1000.timing.setup_ms` and `unchanged_event_loop_delay_ms` for each pair. Report medians of the per-process values, not pooled percentiles. Include timer sample counts and maxima: many on-time samples can hide a long stall. The JSON also includes the CPU samples and the synthetic benchmark outputs.

## Counts

Each phase reports the sum over its polls, except the peak.

| Field | Meaning |
| --- | --- |
| `upstream_requests`, `upstream_requests_by_state` | Calls to the API client |
| `peak_in_flight_requests` | Highest number of concurrent calls in any poll |
| `geometry_preparations` | Shapely prepared polygons built |
| `incident_projections` | Feed cards turned into incidents |
| `store_saves` | Incident history store saves (calls, not disk writes) |
| `state_writes` | State writes, including writes that changed nothing |
| `state_changes` | Writes where state or attributes changed |
| `state_value_changes` | Writes where the state value changed |
| `published_attribute_bytes` | JSON size of the attributes of all `state_changes` |
| `oversized_attribute_writes` | Changes over Recorder's 16 KiB limit. Recorder drops those attributes |
| `recorded_state_rows` | New rows in Recorder's `states` table |
| `recorded_attribute_rows`, `recorded_attribute_bytes` | New deduplicated rows in `state_attributes`, and their size |
| `events` | `abc_emergency_*` events by type |

`published_attribute_bytes` is computed by the harness. The `recorded_*` fields are read back from the local SQLite database (`recorder_measurement: local_sqlite_recorder`). They are real Recorder rows, not database file size, and not a measurement of a household install.

## Timing and memory

`timing` is per size, in milliseconds:

- `setup_ms`: adding the three entries, including the first refresh and the final wait for Home Assistant to become idle.
- `setup_entry_ms`: elapsed time for each serial entry add, keyed by the synthetic entry ID. The State entry runs first and may pay shared startup costs. The Home and Cabin entries prepare geometry. These timings do not isolate geometry CPU time or include the final wait.
- `setup_event_loop_delay_ms`: the 1 ms timer delay during setup, separate from later polls. Compare this with `setup_ms`: a faster setup that blocks the event loop longer can delay other work. Small samples are not stable percentiles.
- `unchanged_refresh_ms`, `changed_refresh_ms`: one refresh of all three entries until Home Assistant is idle.
- `unchanged_update_ms`: from the start of the first coordinator update (fetch, parse, geometry, history) to the end of the last.
- `unchanged_publish_ms`: total time spent notifying coordinator listeners (entity updates and state writes). Entries overlap, so update and publish do not add up to the refresh time.
- `*_event_loop_delay_ms`: how late a 1 ms timer fires, sampled continuously while the refresh runs.

Recorder commits are outside the refresh timings. `peak_traced_memory_bytes` is the Python allocation peak from a second run of the same case under `tracemalloc`, so tracing does not slow the timed run. Asyncio debug mode is off.

## Parity

`outputs` has one digest per refresh for warnings, containment, ordering, events and entity states. Clock-derived attributes and timestamp sensor values are left out. The events digest keeps the order in which each entry fired its events. It ignores only how concurrent entries interleave. The integration iterates a set when it fires entered and severity events, so an entry with two such events of one type can order them differently between processes. The synthetic feed never produces that. `parity` checks:

- `repeat_runs`: the two fresh runs of each case gave the same digests, counts and entry outputs.
- `unchanged_*`: unchanged polls gave the same outputs. Events are compared from the first poll, because setup fires none.
- `changed_warning_observed`: the changed warning altered warnings, states and events.

CI runs `tests/test_refresh_benchmark.py`. It asserts counts and parity, never timing limits.

## Compare a child change

1. On the same machine and interpreter, run the command on the base revision and save the report.
2. Run it on the change and save the report. Commit first, so `working_tree_modified` is `false`.
3. Compare `parity`, `outputs` and `entries`. A performance change must keep the same output digests.
4. Compare `counts` phase by phase.
5. Read timing and memory only as supporting evidence.

If `scripts/refresh_benchmark.py` or a library in `environment` changed between the two revisions, rerun both with the same script and versions.
