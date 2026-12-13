# Incident timeline in Activity

Each zone and person entry writes a row to Home Assistant's Activity page when:

- a warning area starts to cover the place or person,
- the level of a covering warning changes, or
- a warning area no longer covers them. The incident may still be active.

Each row starts with the warning level and incident type, then names the place and the incident.
Polls with no change add no row. A state-wide entry has no monitored point, so it has no timeline.

## Location privacy

Home Assistant's Recorder stores integration events. Removing an entry or running
`recorder.purge_entities` does not delete them. So for a person entry:

- containment events have no `monitored_latitude` or `monitored_longitude`, and
- new-incident events have no `bearing`. `distance_km` is the lower edge of a 5 km band (5, 10, 15
  and so on), or 1 below 5 km. A condition such as `distance_km < 25` gives the same result as before.
  `direction` stays, so several incidents together still show the general area.

Events that an earlier version stored keep the exact values until the normal retention period
removes them. To remove them sooner, run `recorder.purge` with `keep_days: 0`. This deletes all
recorder history, not only this integration's.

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
