# Incident timeline in Activity

Each zone and person entry writes a row to Home Assistant's Activity page when:

- a warning area starts to cover the place or person,
- the level of a covering warning changes, or
- a warning area no longer covers them. The incident may still be active.

Each row starts with the warning level and incident type, then names the place and the incident.
Polls with no change add no row. A state-wide entry has no monitored point, so it has no timeline.

## Location privacy

Home Assistant's Recorder stores integration events. Removing an entry or running
`recorder.purge_entities` does not delete them. So every event of a person entry, new-incident and
containment alike, gives no position. The two kinds of event carry different position fields, and
each is none:

| Events | Fields present and none |
|--------|-------------------------|
| New incident | `latitude`, `longitude`, `distance_km`, `direction`, `bearing` |
| Containment | `latitude`, `longitude`, `monitored_latitude`, `monitored_longitude` |

A field that is not listed for a kind of event is not in its data at all.

None means unknown. It does not mean far away or safe. For automations on a person entry:

- A condition such as `distance_km is not none and distance_km < 25` never passes. To keep alerts,
  let `instance_type == 'person'` pass the condition, as in the
  [automation example](automations.md). A numeric comparison without the none check raises a
  template error.
- For live distance or direction, read the entry's sensors, for example its nearest incident sensor.
- Events for several incidents fire in incident ID order, not nearest first.

Zone entries describe a configured place, so their events keep all these fields.

What person events still show: the warning's ID, headline and type, and the time. A containment event
means that the person was inside that warning's area. A new-incident event means that the warning was
within the alert radius. Anyone with the database and the public warning areas can infer that much.
To stop recording these event types across all entries, list their exact names under
[`recorder: exclude: event_types`](https://www.home-assistant.io/integrations/recorder/#exclude).
That also stops new Activity rows of those types for zone entries.

These settings do not erase earlier events or redact their coordinates. Let normal retention remove
them if you need to preserve other history. A global `recorder.purge` with `keep_days: 0` deletes
other entries' and integrations' states and events too; it is not a selective cleanup and does not
delete [long-term statistics](#long-term-statistics-stay-until-you-delete-them).

**Do not use `recorder.purge` with `apply_filter: true` to erase one person's events.**
It applies all active Recorder filters across Home Assistant. It also deletes old records
according to the age limit, even if you omit `keep_days`. Review every filter and protect a
backup before any purge. You cannot undo a purge in Recorder.

- Excluding the person's Activity sensor can stop new linked events from being stored. Applying
  that entity filter to history removes matching states, but does not look inside old ABC Emergency
  events for the sensor ID. Those events can remain after entry removal and restart.
- Applying an event type exclusion deletes matching events for **all entries**, including zones
  and events without an entity link. A different event type can still contain the same details.
  For example, excluding `abc_emergency_new_incident` does not exclude `abc_emergency_new_bushfire`.
  Event type exclusions alone do not remove recent distance states.

Deleting rows does not securely erase database files or change backups.

**This privacy rule covers events only. State history still records location-related values by default.**
Recorder can store exact coordinates from the tracked `person.*` entity. A person entry's own entities
also record location-derived native states and some attributes:

- the nearest incident sensor's native state is distance; other sensor states can vary with location,
- binary-sensor states and remaining attributes may reveal alert/containment changes and associations,
- `geo_location` marker states are distance rounded to one decimal place; marker coordinates identify
  public incidents.

Person-mode Recorder attribute filtering omits direction and nearest-distance attributes, but native
states remain recorded. Live values are unchanged. These exclusions do not prevent inference of past
location; see [Recorder history details](recorder-history.md). Attribute exclusions and Recorder
statistics deletion were tested with Home Assistant Core 2026.2.3 and 2026.10.4; this does not
establish identical behavior for other Core versions.

### Keep a person's history out of the Recorder

Choose whether to keep this person's linked Activity. Keeping the `warning_activity` anchor stores
its `Event log` state and associated containment and new-incident events, which can reveal where the person was.
For stronger privacy, leave that anchor enabled in Home Assistant but exclude it from Recorder:
remove the `include` exception in the first example if you use the shown globs, or omit the anchor
from an existing allowlist. Do not disable the entity as a substitute: events without an `entity_id`
can still be recorded even with entity filters. If the anchor is renamed, update the filters to match.

On versions after 0.4.70, both the generic and type-specific new-incident events for a person carry
the enabled anchor's `entity_id`. This is the warning activity sensor, not the tracked person.
Recorder checks it just as it does for containment. Existing filters that omit the anchor will now
lose these new records. The live events still fire; check custom consumers that require an exact
set of keys or rely on `entity_id` being absent. Event triggers that filter on that ID can now match.
Both events for one sighting use the ID at first dispatch. The next sighting uses the current ID.
A renamed ID can itself reveal personal information.
This adds no new Activity rows and does not change zone or state events.

This [`recorder`](https://www.home-assistant.io/integrations/recorder/#exclude) example is for a
person entry named `Alex`. It excludes the person, their location source, and the entry's state
history except the anchor. The last two explicit IDs are examples of renamed entities that would
otherwise fall outside the globs. Replace the IDs and globs with those on your installation:

```yaml
recorder:
  exclude:
    entities:
      - person.alex
      - device_tracker.alex_phone
      - sensor.alex_warning_distance
      - geo_location.alex_warning_marker
    entity_globs:
      - sensor.abc_emergency_alex_*
      - binary_sensor.abc_emergency_alex_*
      - geo_location.abc_emergency_alex_*
  include:
    entities:
      - sensor.abc_emergency_alex_warning_activity
```

An entity listed under `include` `entities` is recorded even when an exclude glob matches it. Merge
these lines into your own `recorder` settings. Do not add the `include` part without the
`entity_globs`: on its own, `include` records only what it lists.

An exact, include-only entity allowlist is stronger against future renames: an unlisted ID won't
start recording just because it changes. This separate example keeps only two example entities
from the **zone** entry, including its Activity anchor. It does not keep the **person** anchor.
Use this approach only if you want to maintain a global allowlist: all unlisted entity states and
entity-linked activity across Home Assistant stop recording. Events with no `entity_id` are not
filtered by an entity allowlist. Don't append this example to the earlier exclusion configuration.

```yaml
recorder:
  include:
    entities:
      - sensor.abc_emergency_home_nearest_incident
      - sensor.abc_emergency_home_warning_activity
```

What these filters change and do not change:

- History and linked Activity stop for each excluded entity. Live states, dashboards and
  automations are not affected. Past samples can still become long-term statistics: see below.
- The person entity is not the only record of a position. Also exclude the `device_tracker` entities
  and any other sensor that reports the person's location.
- The globs match entity IDs, not names, devices, or config entries. The marker prefix can differ from
  the sensor prefix. Check actual IDs (including markers) in Developer Tools > States. Add any
  planned renamed ID to the exclusions and restart Home Assistant before renaming, or recording can
  resume. Check each person entry separately and verify History and Activity after generating a new
  sample.
- Back up before changing Recorder settings. An exclusion changes **future writes**, not existing
  rows or backups. The `recorder.purge_entities` action can delete selected past state rows; neither
  it nor normal retention deletes long-term statistics. Verify the old and current IDs before any cleanup.
- The filters do not change live event payloads. Events without an entity link are not filtered by
  these examples. On 0.4.70 and earlier, or if the person anchor is disabled or missing,
  `abc_emergency_new_incident` and its type-specific companions have no `entity_id`.
  Either example can then still record them, revealing
  that a warning was nearby. To stop recording known types, use Recorder `exclude.event_types` with
  the exact generic event name **and** each exact companion name, not a wildcard. A companion name
  is `abc_emergency_new_` plus the feed label (`eventLabelPrepared.labelText`, not `cardBody.type`)
  converted to lowercase with each space replaced by `_`. For example, `Bushfire` produces
  `abc_emergency_new_bushfire`, and `Bush Fire` produces `abc_emergency_new_bush_fire`. If the feed
  adds or changes a label, the new companion can be recorded until its exact name is excluded.
  These exclusions apply to all entries, including zones, and don't remove previously recorded events
  or stop live automations.

### Long-term statistics stay until you delete them

The entry's numeric sensors have long-term statistics. For a person entry that includes the hourly
minimum, mean and maximum **distance to the nearest incident**
(`sensor.abc_emergency_alex_nearest_incident`) and the incident counts. Together with public incident
points, they can show where the person was.

Home Assistant never deletes long-term statistics on its own. Excluding the entity stops new sensor
samples from entering Recorder, but it can still turn earlier five-minute statistics into a new
hourly record. For example, a distance recorded at 10:50 can become long-term data even if the
filter takes effect before the hour ends. `recorder.purge_entities`, `recorder.purge`, normal
retention and removing the entry leave existing long-term statistics in place, with no time limit.

To delete them, first exclude the entities as above, restart and verify that the filters work.
Then, as an administrator:

1. Open **Settings** > **Tools** > **Statistics**. Older versions call this **Developer tools** >
   **Statistics**.
2. Select only the statistics of that person's `sensor.abc_emergency_<name>_*` entities, including
   any older entity IDs from before a rename.
3. Choose **Delete selected statistics** and confirm. Home Assistant describes the
   [steps](https://www.home-assistant.io/docs/tools/dev-tools/#deleting-statistics).

Check both [short-term and long-term counts](recorder-history.md#count-remaining-sqlite-rows-without-printing-locations)
after cleanup and again after the next hourly summary.

**Deleting statistics** cannot be undone. It removes the graphs and statistics cards history of the selected entities,
for every user. Existing backups and any copy that you exported, for example to another database,
still hold the values.

## Anchor entity

Each zone and person entry has a `sensor.abc_emergency_<name>_warning_activity` entity. Its state
is always `Event log`. It exists so that you can filter Activity to one entry, and so that each row
links to that entry. If you disable it, rows are still recorded, but without an entity link.

**Renaming the anchor splits its history.** New rows are filed under the new entity id, so update your
dashboard card. Rows recorded before the rename are not listed by a filter on the old id, the new id
or the device. Only the unfiltered Activity page lists them, with a link to the new id, until the
Recorder removes them. An empty filtered list after a rename does not mean there were no changes.

## Dashboard card

Add this in a dashboard's YAML editor. It is for a zone named `Home`; for another entry, change the
name and the three entity ids. It uses stock cards only. When the feed is incomplete, the first card
says so and marks each listed warning as having unknown current validity.

```yaml
type: vertical-stack
cards:
- type: markdown
  content: |-
    {#- Keep names on one line. Encode punctuation before Markdown parses it, including autolinks. #}
    {%- macro literal(name) -%}
    {%- set punctuation = {
          '!': '&#33;', '"': '&#34;', '#': '&#35;', '$': '&#36;', '%': '&#37;', '&': '&#38;', "'": '&#39;',
          '(': '&#40;', ')': '&#41;', '*': '&#42;', '+': '&#43;', ',': '&#44;', '-': '&#45;', '.': '&#46;', '/': '&#47;',
          ':': '&#58;', ';': '&#59;', '<': '&#60;', '=': '&#61;', '>': '&#62;', '?': '&#63;', '@': '&#64;',
          '[': '&#91;', '\\': '&#92;', ']': '&#93;', '^': '&#94;', '_': '&#95;', '`': '&#96;',
          '{': '&#123;', '|': '&#124;', '}': '&#125;', '~': '&#126;'} -%}
    {%- for ch in (name or '').split() | join(' ') or 'Unnamed incident' -%}
    {{ punctuation.get(ch, ch) }}
    {%- endfor -%}
    {%- endmacro %}
    ## Home: warnings covering now
    {% set e = 'binary_sensor.abc_emergency_home_inside_emergency_zone' %}
    {% set partial = state_attr('sensor.abc_emergency_home_warning_state', 'feed_complete') is not true %}
    {% if is_state(e, 'on') %}
    {% if partial %}
    **Feed incomplete.** A warning below can be a kept, older one, and this list may miss others.
    {% endif %}
    {% for i in state_attr(e, 'incidents') %}
    - **{{ i.alert_text or 'Information' }} · {{ i.event_type }}**: {{ literal((i.headline | default('') or '') | trim or 'Unnamed incident') }} ({{ 'current validity unknown' if partial else i.warning_status }}){% if i.warning_url %}<br>[Open official ABC warning]({{ i.warning_url }}){% endif %}
    {% endfor %}
    {% elif is_state(e, 'off') %}
    No warning area covered Home at the last check. This is not an all-clear.
    {% else %}
    **Coverage of Home is unknown.** This is not an all-clear.
    {% endif %}

    [ABC Emergency](https://www.abc.net.au/emergency) · In danger, call 000.
- type: logbook
  title: 'Home: last 24 hours'
  hours_to_show: 24
  target:
    entity_id:
    - sensor.abc_emergency_home_warning_activity
- type: markdown
  content: '**Changes seen in the last 24 hours, not a full warning history.** A warning that already
    covered this place at the first check after setup or restart has no row. Changes during downtime have
    no row. An empty list does not mean safe.'
```

## Limits

- Activity is not a warning history or an all-clear. An empty list does not mean safe.
- The first check after setup, reload or restart records no row, so a warning that already covers
  the location has none. Changes while Home Assistant is down are not recorded.
- A lost person location or an incomplete feed records no exit.
- Rows are plain text. The link to the official warning is on the "covering now" card only.
- Rows expire with the [recorder history](recorder-history.md).
- To automate on these changes, use the [containment events](containment-safety.md). Their names
  have not changed.
