# Incident timeline in Activity

Each zone and person entry writes a row to Home Assistant's Activity page when:

- a warning area starts to cover the place or person,
- the level of a covering warning changes, or
- a warning area no longer covers them. The incident may still be active.

Each row starts with the warning level and incident type, then names the place and the incident.
Polls with no change add no row. A state-wide entry has no monitored point, so it has no timeline.

## Anchor entity

Each zone and person entry has a `sensor.abc_emergency_<name>_warning_activity` entity. Its state
is always `Event log`. It exists so that you can filter Activity to one entry, and so that each row
links to that entry. If you rename it, update your dashboard card. New rows are filed under the new
entity id. Older rows link to the new id, but a filter on the new id does not list them. If you
disable it, rows are still recorded, but without an entity link.

## Dashboard card

Add this in a dashboard's YAML editor. It is for a zone named `Home`; change the name and the two
entity ids for another entry. It uses stock cards only.

```yaml
type: vertical-stack
cards:
- type: markdown
  content: |-
    ## Home: warnings covering now
    {% set e = 'binary_sensor.abc_emergency_home_inside_emergency_zone' %}
    {% if is_state(e, 'on') %}
    {% for i in state_attr(e, 'incidents') %}
    - **{{ i.alert_text or 'Information' }} · {{ i.event_type }}**: {{ i.headline | replace('[', '(') | replace(']', ')') }} ({{ i.warning_status }}){% if i.warning_url %}<br>[Open official ABC warning]({{ i.warning_url }}){% endif %}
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
