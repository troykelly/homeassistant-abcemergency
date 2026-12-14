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
To store none of it, list the `abc_emergency_*` event types under
[`recorder: exclude: event_types`](https://www.home-assistant.io/integrations/recorder/#exclude).
That also removes the Activity rows, for all entries.

### Events stored by v0.4.50 and earlier

Those versions stored positions in person events. When a person entry starts, this version looks for
that entry's stored events and sets only those fields to none. It does the same when you remove the
entry. Each event stays, with its time and other fields. Zone events, other integrations' events and
state history are not changed. One exception: Recorder stores identical data once, so a copy of a
person event under another event type changes with it. The warning's ID, headline, type and time remain.

The Recorder does this in the background, after Home Assistant has started. The log says how many
stored records changed.

Limits:

- This is not secure erasure. Old values can remain in unused space in database files and backups,
  including the SQLite `-wal` file, and in any copy that you exported.
- It does not reach events of a person entry that was removed before this version, or of a disabled
  entry until you enable or remove it.
- It keeps the order of stored events. Those versions fired the events of one check nearest first,
  so the order can still show which warning was nearer.
- It does not reach copies that your automations made, for example a notification or a log entry.
- Without the Recorder integration it does nothing. It was tested with SQLite only.

To remove the events that it cannot reach, wait for the normal retention period, or run
`recorder.purge` with `keep_days: 0`. That action deletes all recorder states and events, not only
this integration's. It keeps [long-term statistics](#long-term-statistics-stay-until-you-delete-them).

**This privacy rule covers events only. State history still records location-related values.** The person
entity records exact coordinates. A person entry's own entities also record location-derived native
states and some attributes:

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

**Do not exclude the `warning_activity` entity.** The Recorder drops every event whose `entity_id`
it does not record, so excluding that entity removes the entry's Activity rows and stored events.
Its own state history is only the text `Event log`.

This [`recorder`](https://www.home-assistant.io/integrations/recorder/#exclude) example is for a
person entry named `Alex`. It excludes the person and the entry's entities, and keeps the anchor:

```yaml
recorder:
  exclude:
    entities:
      - person.alex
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

If you record an allowlist, with `include` and no exclusions, list the anchor in it and leave the
person and the other entries' entities out:

```yaml
recorder:
  include:
    entities:
      - sensor.abc_emergency_alex_warning_activity
      - sensor.unrelated  # replace with the entities that you want to keep
```

What these filters change and do not change:

- History and Activity stop for every excluded entity, and no new statistics are made for it. Their
  live state, dashboards and automations are not affected. Statistics already kept stay: see below.
- The person entity is not the only record of a position. Also exclude the `device_tracker` entities
  and any other sensor that reports the person's location.
- The globs match entity IDs. A renamed entity, or a second person entry, needs its own line. Check
  the History page after a restart.
- Past states stay until the normal retention period removes them. The `recorder.purge_entities`
  action deletes them sooner. Neither deletes long-term statistics.
- The filters do not change what events contain.

### Long-term statistics stay until you delete them

The entry's numeric sensors have long-term statistics. For a person entry that includes the hourly
minimum, mean and maximum **distance to the nearest incident**
(`sensor.abc_emergency_alex_nearest_incident`) and the incident counts. Together with public incident
points, they can show where the person was.

Home Assistant never deletes long-term statistics on its own. Excluding the entity stops only new
statistics. `recorder.purge_entities`, `recorder.purge`, normal retention and removing the entry
leave the existing ones in place, with no time limit.

To delete them, first exclude the entities as above, so that no new statistics are made. Then, as an
administrator:

1. Open **Settings** > **Tools** > **Statistics**. Older versions call this **Developer tools** >
   **Statistics**.
2. Select only the statistics of that person's `sensor.abc_emergency_<name>_*` entities, including
   any older entity IDs from before a rename.
3. Choose **Delete selected statistics** and confirm. Home Assistant describes the
   [steps](https://www.home-assistant.io/docs/tools/dev-tools/#deleting-statistics).

This cannot be undone. It removes the graphs and statistics cards history of the selected entities,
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
    ## Home: warnings covering now
    {% set e = 'binary_sensor.abc_emergency_home_inside_emergency_zone' %}
    {% set partial = state_attr('sensor.abc_emergency_home_warning_state', 'feed_complete') is not true %}
    {% if is_state(e, 'on') %}
    {% if partial %}
    **Feed incomplete.** A warning below can be a kept, older one, and this list may miss others.
    {% endif %}
    {% for i in state_attr(e, 'incidents') %}
    - **{{ i.alert_text or 'Information' }} · {{ i.event_type }}**: {{ i.headline | replace('[', '(') | replace(']', ')') }} ({{ 'current validity unknown' if partial else i.warning_status }}){% if i.warning_url %}<br>[Open official ABC warning]({{ i.warning_url }}){% endif %}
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
