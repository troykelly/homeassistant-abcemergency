# Recorder history and live attributes

Recorder behavior described here was tested with Home Assistant Core 2026.2.3 and 2026.10.4. Verify version-specific Recorder controls and behavior before applying the deletion guidance to another Core version.

ABC Emergency entities publish their full attributes in the live state, for map cards and automations. Home Assistant Recorder does not copy the bulky or time-varying ones into new history rows.

## What is not recorded

| Entities | Attributes not recorded |
|----------|-------------------------|
| `geo_location` markers | `geojson`, `warning_age_seconds`, `warning_age_text`; person-mode also excludes `direction`, `latitude`, `longitude` |
| Person marker distance rows (additional exclusions) | `friendly_name`, `warning_url`, `agency`, `area_description`, `summary`, `source_name`, `source_url`, `abc_radio_station`, `abc_radio_url` |
| Person marker distance rows (entry and feed details) | `source`, `event_type`, `event_icon`, `status`, `size`, `updated`, `notice_effective`, `notice_sent` |
| Person marker and nearest incident distance rows | `hazard_severity`, `has_polygon`; Person markers also omit `geometry_type` |
| Person sensors and binary sensors, including the `warning_activity` anchor | `friendly_name` |
| Data Check sensor | `reason` (and `friendly_name` for a Person) |
| Sensors | `incidents`, `notification_incident`, `warning_age_seconds`, `warning_age_text`; person-mode also excludes `direction`, `distance_km`, `nearest_distance_km`, `nearest_direction`, `entity_ids` |
| Person nearest incident sensor (additional exclusions) | `headline`, `contains_point`, `event_type`, `area_description`, `summary`, `source_name`, `source_url`, `abc_radio_station`, `abc_radio_url` |
| Binary sensors | `incidents` (including nested `instructions` and `warning_age_text`); person-mode also excludes `nearest_distance_km`, `nearest_direction`, `nearest_headline`, `headline`, `containing_entity_ids` |

New Person `Event log` rows omit the anchor’s display name, including custom
names. The name remains visible live and may remain in registries or older
history. The anchor ID can itself name the person and still links Activity
events to that entry. Keeping Activity does not anonymize those events.

These attributes remain available in live states but are omitted from new rows written by the applicable entities. Historical exports and queries should not rely on a saved `friendly_name`. Home Assistant can still record names on `unavailable` placeholders. Entity IDs, registry entries and earlier rows can still identify the person, even after a rename. The additional position-derived attribute exclusions apply only to person-mode entities; zone Recorder attributes and all entity native states remain unchanged.

Other attributes can remain in Recorder. These include counts, warning levels and tiers. Zone and State entries can also retain marker coordinates, incident headlines and marker references where published. Availability, incident presence and the Home Assistant size limit affect which attributes exist on an individual row. Native entity state values are still recorded normally.

## Person-location privacy limitation

The raw `hazard_severity` attribute can contain arbitrary feed text, not just a known severity. New Person marker and nearest incident history omits it even for familiar values like `extreme`. History tools cannot recover that attribute from the official warning tier: the two can differ. Live attributes and the separate highest hazard severity sensor are unchanged.

**Person nearest incident history still contains the exact distance.** New rows no longer put the incident headline, type, area, summary, source, local radio details or point-in-polygon result next to that distance. History tools that rely on those fields lose that detail. Live values and Zone history are unchanged. Old rows are not rewritten. A history query can include an older state at the start of the selected period. Check the time of the original write when verifying the change.

**Person marker links remain live.** New Person sensor and binary sensor history omits marker lists and incident headlines. Maps and automations can still use the live links. A history tool cannot use those attributes to match a past alert to a marker. The alert state and counts can still show when the person was inside a warning area.

This is not anonymity. The marker's own history, an older binary sensor row or a public warning can still identify the incident. Time, tier and distance can help link the records. A smaller row may now fit under the 16 KiB limit and retain other attributes. Exclude the sensor to stop recording its distance. Check existing statistics separately.

The presence and type of a warning's geometry can also narrow a match to a public report. New Person distance rows omit these attributes. Live attributes and Zone history keep them.

New Person marker history omits the incident's `latitude` and `longitude` attributes. This removes the map point from the row that stores the person's distance to it. Live maps and automations still receive both coordinates. History tools that plot past Person markers from these attributes may no longer show them. Old rows, backups and traces are not changed.

New Person marker **distance rows** also omit the friendly name, warning link, agency, area description, summary, source name and link, and local radio station and link. A history tool cannot recover a past title or open the warning from those attributes on the distance row. The live marker still has these details when supplied. Zone history does not change.

Home Assistant can save the friendly name on an `unavailable` row during a reload. That row has no distance, but the same entity ID connects it to distance history.

History tools can no longer filter new Person marker distance rows by the entry's map source or read the event type, icon, status, size or exact source update time from them. These fields can name a place or help match a public warning. Live map filters still have the source. The warning tier and freshness label remain available in history when recorded. Recorder's own row time is not the source update time.

This does **not** make the distance anonymous. The marker ID can include the incident ID. The registry, an older row, a public report or another entry's history may identify the same point. Removing attributes can also bring a row below Recorder's 16 KiB limit, so other details such as the official warning tier may now be saved. Exclude the whole entity if you do not want its history.

Person-mode live entities include values derived from the tracked person's current location. Recorder stores native entity states even when an entity excludes attributes. In particular, `sensor.*_nearest_incident` stores its numeric distance as its state, and each person-mode `geo_location.*` marker stores a distance state rounded to one decimal place (km). A marker's `latitude` and `longitude` identify the public incident, not the tracked person. Person-only direction and nearest-distance attributes are omitted from Recorder rows, but native marker states and nearest-distance sensor states remain recorded. Excluding a whole entity is required to keep native state values out of future history. Zone attribute and state history is preserved.

Other location-dependent states can persist too, including `warning_state`, containment and alert binary states, incident counts and alert levels. Old `entity_ids` and `containing_entity_ids` lists can still link the person to public incident markers.

To keep these native state values out of future Recorder history, follow the [person-specific Recorder exclusion recipe](activity-timeline.md#keep-a-persons-history-out-of-the-recorder). The first example preserves the `warning_activity` anchor; omit it from Recorder for stronger privacy if you do not need this person's linked Activity. Keep it enabled in Home Assistant so containment events stay linked to an entity that Recorder can filter. Excluding an entity keeps new state history for that entity out of Recorder, including useful alert states; live states, attributes, dashboards and automations remain available. Verify all matching entity IDs, including renamed entities and the tracked `person.*` and location sources, and check new writes after restarting.

After 0.4.70, the generic and type-specific new-incident events for a person also carry the enabled anchor's `entity_id`. Excluding it stops those future records, not the live events. With a missing or disabled anchor, or on older versions, these events are unlinked and can still be recorded. The Activity guide explains how to derive the exact names for `exclude.event_types`. That list applies to every entry, including zones, and does not automatically cover companions for new or changed feed labels.

Recorder exclusions do not erase rows already stored. For ordinary state history, Home Assistant's Recorder `purge_entities` service removes matching state rows; it does not clear long-term statistics. Long-term statistics are not removed by normal retention or Recorder purge operations. For contrast, short-term statistics can be removed by Recorder purge.

**An hourly record can appear after exclusion.** In a synthetic SQLite test on Core 2024.12.0, 2026.2.3 and 2026.10.4, the filter kept a new distance out of state history. Recorder still copied the mean from a single retained five-minute statistic into a new long-term row. A zero count of long-term rows before the hourly summary can therefore be misleading.

To remove long-term statistics, use Home Assistant's Statistics tools to delete the selected statistic IDs (or `recorder/clear_statistics` where supported); back up first and verify the procedure for the deployed Core version. A real Recorder database test confirmed targeted clearing removes matching metadata and linked long- and short-term rows while leaving unrelated statistics intact. Check both counts after cleanup and again after the next hourly summary. Attribute exclusions do not erase old attributes from existing rows.

Geo-location markers have entity IDs that vary with incident identity, and are not device-linked to the person entry. An entity list for `person.*` or an integration device therefore does not reliably include them. To exclude person-mode markers, use the Activity guide's person-specific globs and add any renamed markers that no longer match them. Whether to record the `warning_activity` anchor is a separate choice. If you need to match every ABC Emergency marker, configure Recorder `exclude.entity_globs` as below; this broader example also excludes zone/state markers:

```yaml
recorder:
  exclude:
    entity_globs:
      - geo_location.abc_emergency_*
```
This excludes history for all matching ABC Emergency markers, including state/zone markers, while leaving live marker entities available. Excluding a statistics-capable sensor may stop new statistics only if the installed Recorder version considers excluded entities ineligible; verify separately. Existing statistics require the explicit statistics-clear procedure above, and global Recorder retention purge is not a targeted substitute. If only person-associated markers are to be excluded, use the stable source-name slug in that installation's `geo_location.abc_emergency_<person-slug>_*` IDs; confirm the actual IDs in Developer Tools because renaming/configuration can affect them.

### Data Check history of a Person

The Data Check sensor records its state only when it changes. For a Person, `location_not_checked` in the history shows when the location was not checked. It does not say if the position was lost, had changed, or was outside the area: the `reason` attribute is live only. The name of the person is not recorded either. The existing `warning_state` history already shows more, because it records `location_available` and `feed_complete` separately. The [person exclusion recipe](activity-timeline.md#keep-a-persons-history-out-of-the-recorder) covers both sensors.

## Count remaining SQLite rows without printing locations

Use this check **before and after** a change to Recorder filters or a purge.
It does not delete anything. Work on a trusted, consistent offline copy of
the SQLite database. Do not copy just the main file from a running system:
recent rows can still be in the write-ahead log. Use a supported backup and
restore it in isolation. Keep the copy and results private. Do not upload them.

Use Python 3.12 or later with SQLite JSON support. Download
[the counts query](../scripts/recorder_counts.sql) from the same repository
version. It is not in the HACS ZIP. Put it next to the offline database named
`copy.db`. Save this code as `count_rows.py` there. In a private terminal,
run `python3 -I count_rows.py` from that directory. Enter one exact entity ID
at the prompt, not a glob. The script stops if it cannot hide your input.

```python
import getpass, sqlite3, warnings
from pathlib import Path
from contextlib import closing

sql = Path("recorder_counts.sql").read_text(encoding="utf-8")
warnings.simplefilter("error", getpass.GetPassWarning)
entity = getpass.getpass("Exact entity ID: ")
with closing(sqlite3.connect(Path("copy.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
    db.row_factory = sqlite3.Row
    row = db.execute(sql, {"entity_id": entity}).fetchone()
    print(dict(row) if row else "No result. Check the entity ID.")
```

Repeat for the tracked person, their location sources, the integration's
entities, each marker and the `warning_activity` anchor. Include old and
renamed IDs. A rename may move history. An ID can also have had several owners.

- `state_rows` counts all matching state rows, including `unavailable`.
- `short_term_rows` and `long_term_rows` count statistics under that ID.
- `linked_abc_events` counts `abc_emergency_*` events whose stored `entity_id`
  string equals the ID. Check the anchor, not just the distance sensor.
- `unresolved_abc_events_all_entries` counts events in that group with no
  simple entity ID, including missing data. This total covers **all entries**.
  Do not add it across runs or assume these events belong to the person.
- `linked_registry_events` counts Home Assistant `entity_registry_updated`
  events where `entity_id` or `old_entity_id` matches. This sixth column is
  new. Use column names rather than unpacking five values. A rename can count
  under both IDs in separate runs. Missing or invalid JSON is not counted here.

**A marker rename can link the old and new IDs in one event.** The old ID can
name both the person and a public incident. These are Home Assistant registry
events, not ABC warning events. In synthetic SQLite copies on Core 2024.12.0,
2026.2.3 and 2026.10.4, an entity-filter purge left zero state rows for the
Person activity anchor but one registry event and ten ABC events naming it.
Check registry events separately. Do not purge all registry activity to
remove one person's history: that can affect unrelated integrations.

These are totals for the whole copy. Compare equivalent copies after a known
change. Old rows can expire as new rows arrive. A zero is **not proof of erasure**:
the query checks only the current normalized Recorder tables, not old inline
data, references in other payloads, metadata alone, traces, backups or free
disk space. A typo can also give zeros. Check a known recorded ID as a control.
An error or missing result is not zero. This check is not for MariaDB or PostgreSQL.

## Incident history outside Recorder

ABC Emergency keeps a file for each entry in Home Assistant's `.storage` directory. It uses incident IDs and UTC times to avoid repeat announcements after a restart. Recorder filters and purges do not affect this file.

For a Person entry, the file can link nearby incident IDs to the entry. It does not store GPS coordinates or distances. Someone with access to the file, entry settings and public reports can still infer a location. Each ID has one time, not a list of visits. A partial feed can renew the time of a retained incident. The time does not prove the person was there or that ABC issued an update.

The integration checks for times older than 30 days on load and during refreshes. This is not an erasure deadline. Renewals, an inactive entry or failed writes can keep records longer. Removing the entry requests deletion of this file, not its backups or Recorder history. Do not edit or delete the file to clear history. That can disrupt new-incident alerts.

If a write failed partway through, earlier versions could leave a temporary file with incident IDs and times even after entry removal. New history writes use Home Assistant's atomic writer to discard partial data on a write error. This can take longer on busy storage. It does not clean up older files or guarantee cleanup after a crash or a failed deletion. Protect the whole `.storage` directory and backups. Do not delete files by temporary name: they can belong to other integrations.

New successful writes request private file permissions for all entry types (owner only, `0600` on tested Linux systems). A read alone does not change an older file's permissions. Backup tools that run under a different account may lose access. Check backup coverage and restrict access to the configuration directory and backups. File permissions do not encrypt the contents or restrict Home Assistant itself.

### Check for recovery files without printing names

When Home Assistant cannot decode a history file, it can rename it and start
again. **Removing the entry does not remove that recovery file.** In synthetic
Person tests on Core 2024.12.0, 2026.2.3 and 2026.10.4, the renamed file kept
the original bytes and permissions, including older group and other read bits.
The log and a Home Assistant repair also referenced the path, which includes
the entry ID. Treat those as private too. Keep recovery files available for
restore. Check who can access the directory and any backups with your administrator.

To check a trusted, offline Linux copy that preserves permissions, open a
terminal in the copied configuration directory (the parent of `.storage`).
Use Python 3.12 or later. Download [history_counts.py](../scripts/history_counts.py)
from the repository, not the HACS ZIP. Keep it outside the copy. Substitute
its absolute path below. Do not upload your configuration.

```sh
python3 -I -S /path/to/history_counts.py
```

The script checks filenames and permission bits without opening history files
or changing them. It requires a regular `core.config_entries` file as a check
on the directory. An incomplete check gives no counts. Keep the counts private.

- `matching`: regular files starting with `abcemergency_seen_incidents_`, across
  **all** entry types, including possible recovery files and manual copies.
- `recovery_names`: how many of those names contain `.corrupt.`.
- `group_or_other_read`: how many matching files have a group or other read bit.
  This can overlap with `recovery_names`. It does not measure actual access.

These are filename clues, not proof that a file is unused or safe to remove.
Zero does not prove erasure. The check cannot identify a person, distinguish
an active file from an orphan, or cover renamed copies outside that prefix,
temporary files, traces, logs, Recorder or backups elsewhere.

## Automation traces

Recorder filters do not control automation traces. A trace can include the trigger's live attributes, such as the distance to an incident, and the rendered alert. Home Assistant can save these traces when it stops and restore them after a restart. Treat trace downloads and backups as private.

For example, a synthetic Person alert in an older Tiered Notifications blueprint on Core 2026.10.4 saved the nearest sensor's full distance value, direction and incident ID in the trace even though Recorder excluded the sensor. The trace survived removal of the ABC Emergency entry and a clean restart. These details can help someone infer a person's location. Traces can also include details of other warnings supplied to the automation.

The current Tiered Notifications, Family Safety, Family Member Inside Zone, Distance Escalation and Exited Zone Alert blueprints set `trace.stored_traces: 0` by default for all copies that use the updated files, not just Person copies. Family Safety traces can include the selected incident's distance and the family member's name. Family Member Inside Zone traces can link a person's sensor to incident IDs and headlines in the trigger's `to_state.attributes.incidents`. Distance Escalation traces can include the Person-linked nearest sensor's distance and direction before and after a threshold crossing. Exited Zone Alert traces can link a Person entry to the incident ID and headline in an exit event. An exit does not prove the person moved: the warning area may have changed. The trace setting does not change alert actions or Recorder history. Re-import each blueprint in Home Assistant and reload automations. An integration update does not replace the imported files. Standalone YAML examples and detached automations do not inherit this default; apply the YAML setting below to each automation yourself.

A `trace` setting in your automation YAML overrides the blueprint default. Check existing overrides after re-import. Remove the override or set it to zero if you do not want new traces. A positive value keeps recent traces for troubleshooting, which can expose sensitive details. With zero, you cannot inspect past runs in the trace view. This default does not erase previously saved traces or copies in exports and backups.

To stop keeping new traces for one automation, add this fragment to that automation's YAML at the same level as `id` or `use_blueprint`. If there is already a `trace` section, update it instead of adding a second one. Keep the existing triggers, conditions and actions. Do not put this under `recorder` or inside a blueprint's `input`.

```yaml
trace:
  stored_traces: 0
```

Check the configuration before reloading automations. Reloading can interrupt running actions. Keep independent warning channels active and verify that the automation is enabled afterwards. You lose the trace used to troubleshoot missed alerts. Check other automations and scripts separately. This setting does not erase old copies, change Recorder filters or remove notifications from a phone.

## What you lose

History, the logbook and history queries no longer show the excluded attributes for new rows. For example, you cannot look up a past polygon, a past incident list or past instruction text. Do not use history as a source for these values.

The change does not delete or rewrite existing history, and it does not change any global Recorder setting. Older rows keep their attributes until normal retention purges them.

## Measured effect

`tests/test_recorder_attributes.py` runs the integration against a synthetic feed with a real Recorder and an on-disk SQLite database. The measurement workload has two polygon warnings (360 and 1,200 vertices), five polls five minutes apart with a changing warning age, one warning downgrade, and a restart. The figures are read from the database for the integration's 24 zone entities. Bytes are the total size of the distinct attribute rows in `state_attributes`.

| Entities | State rows (before and after) | Attribute rows before → after | Attribute bytes before → after |
|----------|------------------------------:|------------------------------:|-------------------------------:|
| `geo_location` | 14 | 9 → 5 | 43,038 → 1,949 |
| Sensors | 74 | 59 → 34 | 37,548 → 5,210 |
| Binary sensors | 30 | 23 → 19 | 19,561 → 2,613 |
| Total | 118 | 91 → 58 | 100,147 → 9,772 |

The number of state rows does not change. These are figures for this synthetic workload, not a forecast for your database.

Recorder stores **no attributes at all** for a state whose attributes exceed 16,384 bytes. In this test, that already happened to the 1,200-vertex marker before the change: neither its GeoJSON nor its warning level was in history. Now that GeoJSON is excluded, its other attributes are recorded.

## Read the live values

Read the current values from the live state, in templates, automations and map cards:

```yaml
{{ state_attr('geo_location.abc_emergency_home_<incident_id>', 'geojson') }}
{{ state_attr('sensor.abc_emergency_home_total_incidents', 'incidents') }}
{{ state_attr('binary_sensor.abc_emergency_home_inside_emergency_zone', 'incidents') }}
```

Replace `home` with your instance name.

After a Home Assistant restart, these attributes are not restored from Recorder. The integration fills them again from its first successful ABC poll.
