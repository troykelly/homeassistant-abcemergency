# #244 synthetic close-out evidence

This offline comparison uses Python 3.14.10, Home Assistant Core 2026.2.3 and temporary SQLite databases. The original baseline is `d91fe4a`. Use `fe91952` as a second control to isolate #495 from the epic's intentional behavior changes. The final integration is `2bbeff5` (#495). No live ABC traffic or household data is used.

## Reproduce

From the root of the checkout containing this document and both drivers, run with the existing test environment. Only the integration source changes between runs. Run one process at a time:

```sh
repo=$PWD
for rev in d91fe4a fe91952 2bbeff5; do
    run=$(mktemp -d)
    git archive "$rev" custom_components | tar -x -C "$run"
    mkdir "$run/scripts"
    cp scripts/refresh_benchmark.py scripts/lifecycle_benchmark.py "$run/scripts/"
    (cd "$run" && python -m scripts.refresh_benchmark --sizes 1000 --repeats 2) \
        > "$repo/refresh-$rev.json"
    (cd "$run" && python -m scripts.lifecycle_benchmark) > "$repo/lifecycle-$rev.json"
    printf '%s source and driver archive: %s\n' "$rev" "$run"
done
```

Keep the archive labels: the refresh driver cannot get a Git revision from an archive. Compare `cases.1000.outputs` and `cases.1000.counts` in the refresh reports. In the lifecycle reports compare each phase's `outputs`, `map_links`, `events`, entry counts, listener counts and Recorder totals. Restart can vary the overlap of first requests. Do not require exact startup work counts or use these times as a performance claim.

I repeated the 1,000-incident process independently on both `d91fe4a` and `2bbeff5`. Each endpoint reproduced every phase count and all five output digest sequences exactly, with every internal `parity` flag true. The driver also repeats each workload internally with allocation tracing. To check independent runs, save the original reports outside the checkout, repeat the loop, and compare each revision to itself:

```sh
python - <<'PY'
import json
from pathlib import Path
for rev in ('d91fe4a', '2bbeff5'):
    first, second = [json.loads((folder / f'refresh-{rev}.json').read_text())
                     for folder in (Path('../original-reports'), Path.cwd())]
    assert all(first['parity'].values()) and all(second['parity'].values())
    for key in ('counts', 'outputs'):
        assert first['cases']['1000'][key] == second['cases']['1000'][key], (rev, key)
PY
```

This checks repeatability of counts and outputs, not timing. The figures below use the first run on a shared host. Two processes per endpoint and two unchanged polls per process cannot establish quiet-host latency, memory savings, long-term database growth, or performance on a real household's feed mix.

## Refresh cost and output

The refresh case uses the original shared-border workload, 1,000 incidents, a state and two Zones, and two unchanged polls before escalation. Counts for both unchanged polls together:

| Measure | Epic baseline | Final |
| --- | ---: | ---: |
| Upstream requests | 14 | 8 |
| Polygon preparations | 4,000 | 8 |
| State writes | 5,718 | 5,724 |
| Recorder state rows joined to attributes | 5,640 | 5,636 |
| New deduplicated Recorder attribute rows | 5,612 | 0 |
| New stored attribute bytes | 5,425,704 | 0 |

The eight preparations are for ambiguous border observations, not a failure to reuse the other polygons. Setup was about 2,244 → 3,739 ms; unchanged loop delay p50/p95 was 358/1,022 → 111/509 ms (7 → 17 timer samples). Neither result isolates a cause. The historical comparison and controlled timing guidance are in [the refresh benchmark](refresh-benchmark.md).

Warning, containment and ordering digests agree in every refresh phase. State and event digests do **not** agree across the epic; for example, on the conflicted fixture the final version does not announce a severity transition on conflicting observations. Compared with `fe91952`, all refresh output digests and counts agree, including Recorder. This checks output equivalence for #495, not unchanged behavior across the epic.

## Household lifecycle

The lifecycle driver builds a state, two Zones and a Person, with ten distinct synthetic warnings. It escalates a covering polygon, drops the ACT feed, removes GPS coordinates for two checks, restores them, unloads and reloads the Person, then starts a fresh Core on the same config and database. The source is synthetic, but HA owns config entries, platforms, state dispatch and Recorder. The Person's last containment snapshot does not assert an exit when GPS is lost. The live Person map links are absent during GPS loss and return on recovery. The other entries keep reporting. On partial outage the original baseline exposes 32 map links; the final run preserves all 38. Recovery restores all 38 on both revisions. Neither run emits a new containment entry on reload or restart.

| Phase | Configured / live entries (both) | Coordinator listeners, baseline → final | Entry unload callbacks, baseline → final |
| --- | --- | --- | --- |
| Setup | 4 / 4 | 123 → 127 | 12 → 24 |
| Person unloaded | 4 / 3 | 90 → 93 | 9 → 18 |
| Person reloaded | 4 / 4 | 123 → 127 | 12 → 24 |
| Core restarted | 4 / 4 | 123 → 127 | 12 → 24 |

Counts are live coordinator subscriptions and Core's registered entry unload callbacks, not estimates of work per callback. The retired Person has zero of each on both revisions. The final release has extra Data Check listeners and teardown hooks; the within-revision counts return to their setup values, with no multiplication after reload or restart. Map link dictionaries agree at every lifecycle phase except partial outage. Containment digests agree throughout. Full event payload and state digests differ across the epic. All phase output digests, map links, entry counts and callback counts agree across #495 alone.

The ACT outage marks both Zones and the Person incomplete, but not NSW. After recovery none of the four snapshots is incomplete. A real GPS change while the Person is unloaded dispatches zero integration jobs via Core's `async_run_hass_job`, makes no requests, publishes no integration states or events and adds no benchmark Recorder rows. This checks one event-loop drain, not all possible delayed tasks. The probe restores the fix before reload. The first poll after restart keeps the warning, ordering and containment digests and map links. It fires two normal inside-polygon events, not a duplicate entry or escalation.

After the first poll on the restarted Core, cumulative Recorder state rows joined to attributes are 741 → 794, attribute rows 607 → 187, and stored attribute bytes 944,355 → 52,282. On the final version, the row count increases from 594 at restart to 794 after this poll with no additional stored attribute bytes. This is not database file size. Recorder retains fewer changing attributes and still stores state rows, including coverage transitions. Live warning links and map attributes are not a promise that those details can be reconstructed from history; see [Recorder history](recorder-history.md).
