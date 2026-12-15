# Containment Detection Safety Guide

**This documentation has no tested way to send you a warning.** The integration shows warning
data in Home Assistant and does not notify anyone by itself. Its blueprints and alert examples
are withdrawn, so do not rely on it to tell you about a warning. Instead,
follow your state or territory emergency service and its official warnings, and check
[ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

<p align="center">
  <a href="https://my.home-assistant.io/redirect/automations/"><img src="https://my.home-assistant.io/badges/automations.svg" alt="View Automations"></a>
</p>

---

## Understanding Containment Detection

### Proximity vs Containment: A Critical Difference

Traditional emergency alerts tell you an incident is "15km away." But what if you're actually **inside** the warning zone, even though the incident's center is far away?

```
┌─────────────────────────────────────────────────────────────────┐
│                                                                 │
│                        Emergency Polygon                        │
│                                                                 │
│                              ★                                  │
│                         (Centroid)                              │
│                         "15km away"                             │
│                                                                 │
│                                              🏠                 │
│                                          (Your Home)            │
│                                       INSIDE the zone           │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

**Containment detection reports whether a point was inside a reported warning boundary at the last check, not only near its center.**

This matters because:
- Large bushfire zones can span 50+ kilometers
- Weather warnings cover entire regions
- Flood zones follow river systems with irregular shapes
- You could be "50km from the center" but still directly affected

---

## Withdrawn Blueprints

**This documentation has no tested way to send you a warning.** The integration shows warning
data in Home Assistant and does not notify anyone by itself. Its blueprints and alert examples
are withdrawn, so do not rely on it to tell you about a warning. Instead,
follow your state or territory emergency service and its official warnings, and check
[ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

The blueprints below are withdrawn. A copy that you already imported keeps running unchanged.

- **Entered Zone Alert**: Withdrawn: do not import. Its title can name a warning level that the incident does not have.
- **Exited Zone Alert**: Withdrawn: do not import. It can announce that a point is no longer contained when the warning was only withdrawn or the location is old.
- **Severity Escalation**: Withdrawn: do not import. It reports level changes only, and it can report a rise in hazard without an official tier as a reduction.
- **Inside Emergency Warning**: Withdrawn: do not import. It can repeat unchecked text from the feed as protective advice, and label a link that it built itself as official.
- **Family Member Inside Zone**: Withdrawn: do not import. Its message can name a less serious incident than the one that applies.
- **Periodic Zone Reminder**: Withdrawn: do not import. It tells you to continue to monitor, including during an Emergency Warning.

---

## Binary Sensors for Containment

The integration creates these binary sensors for Zone and Person mode instances:

| Sensor | ON When |
|--------|---------|
| `binary_sensor.abc_emergency_*_inside_polygon` | Inside **any** emergency polygon |
| `binary_sensor.abc_emergency_*_inside_emergency_warning` | Inside **Emergency Warning** (red) polygon |
| `binary_sensor.abc_emergency_*_inside_watch_and_act` | Inside **Watch and Act** (orange+) polygon |
| `binary_sensor.abc_emergency_*_inside_advice` | Inside **Advice** (yellow+) polygon |

### Sensor Attributes

The `inside_polygon` sensor includes these attributes:

| Attribute | Type | Description |
|-----------|------|-------------|
| `containing_count` | int | Number of emergency polygons you're inside |
| `highest_alert_level` | string | Highest level of containing incidents |
| `incidents` | list | Details of each containing incident |

Each incident in the list contains:
- `id` - Unique incident identifier
- `headline` - Incident description
- `alert_level` - Warning level (extreme, severe, moderate, minor)
- `alert_text` - Human-readable level (Emergency Warning, Watch and Act, Advice)
- `event_type` - Type (Bushfire, Flood, Storm, etc.)

---

## Events for Automations

The integration fires these events for containment state changes:

| Event | When Fired |
|-------|------------|
| `abc_emergency_entered_polygon` | You enter an emergency zone |
| `abc_emergency_exited_polygon` | You leave an emergency zone |
| `abc_emergency_inside_polygon` | Each update while inside (for reminders) |
| `abc_emergency_containment_severity_changed` | Alert level changes while you're inside |

### Event Data Fields

All containment events include:

| Field | Type | Description |
|-------|------|-------------|
| `config_entry_id` | string | Config entry ID |
| `instance_name` | string | Your instance name ("Home Zone", "Troy", etc.) |
| `instance_type` | string | "zone" or "person" |
| `incident_id` | string | Unique incident ID |
| `headline` | string | Incident headline |
| `event_type` | string | "Bushfire", "Flood", "Storm", etc. |
| `alert_level` | string | "extreme", "severe", "moderate", "minor" |
| `alert_text` | string | "Emergency Warning", "Watch and Act", "Advice" |
| `monitored_latitude` | float or none | Zone latitude. Always none for a person entry |
| `monitored_longitude` | float or none | Zone longitude. Always none for a person entry |
| `latitude` | float or none | Incident centroid latitude. None for a person entry |
| `longitude` | float or none | Incident centroid longitude. None for a person entry |

### Severity Changed Event Additional Fields

> **Note:** `alert_level` is a compatibility value, not a measure of danger. `extreme`, `severe` and
> `moderate` are set from an official warning level. `minor` means only that the hazard is minor and no
> level is confirmed, and an empty value can be an extreme hazard with no confirmed level.

| Field | Type | Description |
|-------|------|-------------|
| `previous_alert_level` | string | Previous level (extreme, severe, moderate, minor) |
| `previous_alert_text` | string | Previous text (Emergency Warning, Watch and Act, Advice) |
| `new_alert_level` | string | New alert level |
| `new_alert_text` | string | New alert text |
| `escalated` | boolean | Compares the `alert_level` compatibility value only. It is not proof that danger or a confirmed warning level rose or fell: a change from untiered extreme to minor reports `true`, and the reverse reports `false` ([#296](https://github.com/troykelly/homeassistant-abcemergency/issues/296)) |

---

## How Containment Detection Works

### The Technical Flow

1. **Polygon Geometry**: Emergency incidents from ABC Emergency include polygon boundaries (GeoJSON)
2. **Point-in-Polygon**: The integration uses [Shapely](https://shapely.readthedocs.io/) library for accurate geometric containment testing
3. **Cached Geometries**: Prepared geometries are cached for efficient repeated checks
4. **State Tracking**: The integration tracks previous containment state to detect changes

### What Triggers Enter/Exit Events

**Entered Polygon** fires when:
- A new incident appears that contains your location
- An existing incident's polygon **expands** to include your location
- You move into an incident's polygon (Person mode)

**Exited Polygon** fires when:
- An incident is resolved/removed
- An incident's polygon **shrinks** and no longer contains your location
- You move out of an incident's polygon (Person mode)

**Severity Changed** fires when:
- An incident's alert level changes (e.g., Advice to Watch and Act)
- Only fires while you're inside the incident's polygon

### First Update Behavior

Events are NOT fired on the first data load after startup. This prevents false "entered" events when Home Assistant restarts while you're already inside a zone. Events only fire on actual state transitions.

---

## Earlier Safety Automations

### Maximum Urgency: Inside Emergency Warning Zone

This earlier automation reported an Emergency Warning containment sensor. It did not infer evacuation or shelter instructions.

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_inside_red_zone
    alias: "Emergency Warning - Check Official Alert"
    description: >
      Maximum urgency alert for an Emergency Warning containment sensor.
      Check the official warning for protective actions.
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_inside_emergency_warning
        to: "on"
    action:
      # Flash all lights red
      - service: light.turn_on
        target:
          entity_id: all
        data:
          color_name: red
          brightness: 255
          flash: long

      # Send critical notification
      - service: notify.mobile_app_your_phone
        data:
          title: "Emergency Warning"
          message: >
            {% set incidents = state_attr('binary_sensor.abc_emergency_home_inside_emergency_warning', 'incidents') %}
            {% if incidents %}{{ incidents[0].headline }} ({{ incidents[0].id }}):
            {{ incidents[0].instructions if incidents[0].instructions else 'Check the official ABC Emergency warning for protective actions.' }}{% else %}
            Check the official ABC Emergency warning for protective actions.{% endif %}
          data:
            actions: >-
              {% set incidents = state_attr('binary_sensor.abc_emergency_home_inside_emergency_warning', 'incidents') %}
              {{ [{'action': 'URI', 'title': 'Open official ABC warning',
                   'uri': incidents[0].warning_url}] if incidents and incidents[0].warning_url else [] }}
            priority: critical
            ttl: 0
            channel: alarm_stream
            push:
              sound:
                name: default
                critical: 1
                volume: 1.0

      # Announce that an official warning is available; do not invent a protective action.
      - service: tts.google_translate_say
        target:
          entity_id: media_player.all_speakers
        data:
          message: >
            An Emergency Warning is active. Check the official ABC Emergency warning for protective actions.
```

### Entered Emergency Zone Alert

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_entered_zone
    alias: "Entered Emergency Zone"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_entered_polygon
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: >
            {% if trigger.event.data.alert_level == 'extreme' %}
            ENTERED EMERGENCY ZONE
            {% elif trigger.event.data.alert_level == 'severe' %}
            Entered Watch and Act Zone
            {% else %}
            Entered Emergency Zone
            {% endif %}
          message: >
            You are now inside: {{ trigger.event.data.headline }}
            Alert Level: {{ trigger.event.data.alert_text }}
            Type: {{ trigger.event.data.event_type }}
          data:
            priority: >
              {% if trigger.event.data.alert_level == 'extreme' %}critical
              {% elif trigger.event.data.alert_level == 'severe' %}high
              {% else %}normal{% endif %}
            actions:
              - action: "URI"
                title: "View on ABC Emergency"
                uri: "https://www.abc.net.au/emergency"
```

### Exited Emergency Zone (Relief Alert)

This example announced that a person had left an area:

> **Withdrawn: do not install or copy this.** A “You have left” message can be wrong: the location can be old or records can conflict, and the person may still be inside the area. It stays here so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_exited_zone
    alias: "Exited Emergency Zone"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_exited_polygon
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Left Emergency Zone"
          message: >
            You have left: {{ trigger.event.data.headline }}
            Stay vigilant and monitor conditions.
```

### Severity Escalation Alert

This earlier example reported an escalation of a covering warning:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_severity_escalated
    alias: "Emergency Escalated While Inside"
    description: >
      Critical alert when an emergency escalates (e.g., Advice -> Watch and Act
      or Watch and Act -> Emergency Warning) while you're inside its polygon.
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_containment_severity_changed
    condition:
      - condition: template
        value_template: "{{ trigger.event.data.escalated == true }}"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "ALERT LEVEL INCREASED"
          message: >
            {{ trigger.event.data.headline }} has escalated!
            {{ trigger.event.data.previous_alert_text }} to {{ trigger.event.data.new_alert_text }}
            Take action now!
          data:
            priority: critical
            ttl: 0
            channel: alarm_stream

      # Also announce on speakers
      - service: tts.google_translate_say
        target:
          entity_id: media_player.living_room_speaker
        data:
          message: >
            Warning! {{ trigger.event.data.event_type }} alert has escalated to
            {{ trigger.event.data.new_alert_text }}. Take action now.
```

### Severity De-escalation (Good News)

This earlier example reported a lower warning level:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_severity_deescalated
    alias: "Emergency De-escalated"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_containment_severity_changed
    condition:
      - condition: template
        value_template: "{{ trigger.event.data.escalated == false }}"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Alert Level Reduced"
          message: >
            {{ trigger.event.data.headline }} has de-escalated from
            {{ trigger.event.data.previous_alert_text }} to {{ trigger.event.data.new_alert_text }}.
            Continue to monitor conditions.
```

---

## Earlier Family Automations

### Alert Family When Member Enters Zone

These earlier examples were for Person mode instances:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_dad_entered_zone
    alias: "Dad Entered Emergency Zone"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_entered_polygon
        event_data:
          instance_type: "person"
    condition:
      - condition: template
        value_template: "{{ 'dad' in trigger.event.data.instance_name | lower }}"
    action:
      - service: notify.family_group
        data:
          title: "Dad is in an Emergency Zone"
          message: >
            Dad has entered {{ trigger.event.data.headline }}.
            Alert level: {{ trigger.event.data.alert_text }}
          data:
            priority: high
```

### Family Member Inside Emergency Warning

This earlier example reported a family member inside a red-level area:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_family_emergency_warning
    alias: "Family Member in Emergency Warning Zone"
    trigger:
      - platform: state
        entity_id:
          - binary_sensor.abc_emergency_mum_inside_emergency_warning
          - binary_sensor.abc_emergency_dad_inside_emergency_warning
          - binary_sensor.abc_emergency_child_inside_emergency_warning
        to: "on"
    action:
      - service: notify.family_group
        data:
          title: "FAMILY MEMBER IN DANGER ZONE"
          message: >
            {{ trigger.to_state.name | replace('_inside_emergency_warning', '') }}
            is inside an Emergency Warning zone!
            Contact them immediately!
          data:
            priority: critical
            channel: alarm_stream
```

### Track Multiple Family Members

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It can name a less serious incident than the one that applies, because the list is not ordered by warning level. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_family_containment_any
    alias: "Any Family Member Inside Zone"
    trigger:
      - platform: state
        entity_id:
          - binary_sensor.abc_emergency_mum_inside_polygon
          - binary_sensor.abc_emergency_dad_inside_polygon
          - binary_sensor.abc_emergency_child_inside_polygon
        to: "on"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Family Member Alert"
          message: >
            {% set name = trigger.entity_id | replace('binary_sensor.abc_emergency_', '') | replace('_inside_polygon', '') | title %}
            {{ name }} is now inside an emergency zone.
            {% set incidents = state_attr(trigger.entity_id, 'incidents') %}
            {{ incidents[0].headline if incidents else 'Unknown' }}
```

---

## Earlier Periodic Reminders

The `abc_emergency_inside_polygon` event fires on each data update (every 5 minutes) while you're inside a zone. An earlier example used it for reminders:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_periodic_reminder
    alias: "Periodic Inside Zone Reminder"
    description: "Remind every 15 minutes while inside an Emergency Warning zone"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_inside_polygon
        event_data:
          alert_level: "extreme"
    condition:
      # Only trigger every 3rd event (15 minutes with 5-minute updates)
      - condition: template
        value_template: >
          {{ now().minute | int % 15 < 5 }}
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "STILL INSIDE EMERGENCY ZONE"
          message: >
            Reminder: You are still inside {{ trigger.event.data.headline }}.
            Alert level: {{ trigger.event.data.alert_text }}
```

---

## Comprehensive Handler Automation

This automation handled all containment changes:

> **Withdrawn: do not install or copy this.** A “You have left” message can be wrong: the warning may only have been withdrawn or changed, or the location may be old, and the person may still be at risk. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_containment_handler
    alias: "ABC Emergency - Containment Handler"
    description: "Comprehensive handler for all containment state changes"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_entered_polygon
        id: entered
      - platform: event
        event_type: abc_emergency_exited_polygon
        id: exited
      - platform: event
        event_type: abc_emergency_containment_severity_changed
        id: severity
    action:
      - choose:
          # Handle entering a zone
          - conditions:
              - condition: trigger
                id: entered
            sequence:
              - service: notify.mobile_app_your_phone
                data:
                  title: "Entered {{ trigger.event.data.alert_text }} Zone"
                  message: "{{ trigger.event.data.headline }}"
                  data:
                    priority: >
                      {% if trigger.event.data.alert_level == 'extreme' %}critical
                      {% elif trigger.event.data.alert_level == 'severe' %}high
                      {% else %}normal{% endif %}

          # Handle exiting a zone
          - conditions:
              - condition: trigger
                id: exited
            sequence:
              - service: notify.mobile_app_your_phone
                data:
                  title: "Left Emergency Zone"
                  message: "You have left {{ trigger.event.data.headline }}"

          # Handle severity changes
          - conditions:
              - condition: trigger
                id: severity
            sequence:
              - service: notify.mobile_app_your_phone
                data:
                  title: >
                    {% if trigger.event.data.escalated %}ALERT ESCALATED{% else %}Alert Reduced{% endif %}
                  message: >
                    {{ trigger.event.data.headline }}:
                    {{ trigger.event.data.previous_alert_text }} to {{ trigger.event.data.new_alert_text }}
                  data:
                    priority: "{{ 'critical' if trigger.event.data.escalated else 'normal' }}"
```

---

## Smart Home Integration Examples

### Emergency Lighting

This earlier example changed lights with containment status:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_containment_lights
    alias: "Emergency Zone Lighting"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_inside_polygon
        to: "on"
    action:
      - choose:
          # Emergency Warning - Urgent red flashing
          - conditions:
              - condition: state
                entity_id: binary_sensor.abc_emergency_home_inside_emergency_warning
                state: "on"
            sequence:
              - repeat:
                  count: 10
                  sequence:
                    - service: light.turn_on
                      target:
                        entity_id: light.living_room
                      data:
                        color_name: red
                        brightness: 255
                    - delay: "00:00:00.5"
                    - service: light.turn_off
                      target:
                        entity_id: light.living_room
                    - delay: "00:00:00.5"
              - service: light.turn_on
                target:
                  entity_id: light.living_room
                data:
                  color_name: red
                  brightness: 200

          # Watch and Act - Solid orange
          - conditions:
              - condition: state
                entity_id: binary_sensor.abc_emergency_home_inside_watch_and_act
                state: "on"
            sequence:
              - service: light.turn_on
                target:
                  entity_id: light.status_light
                data:
                  rgb_color: [255, 165, 0]
                  brightness: 255

          # Advice - Solid yellow
          - conditions:
              - condition: state
                entity_id: binary_sensor.abc_emergency_home_inside_advice
                state: "on"
            sequence:
              - service: light.turn_on
                target:
                  entity_id: light.status_light
                data:
                  color_name: yellow
                  brightness: 200
```

### Siren Activation

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_siren_containment
    alias: "Siren for Emergency Warning Containment"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_inside_emergency_warning
        to: "on"
    action:
      - service: switch.turn_on
        target:
          entity_id: switch.emergency_siren
      - delay: "00:00:30"
      - service: switch.turn_off
        target:
          entity_id: switch.emergency_siren
```

### Climate Control

This earlier example turned off air conditioning on a bushfire entry event:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_hvac_shutdown
    alias: "HVAC Shutdown for Bushfire Zone"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_entered_polygon
    condition:
      - condition: template
        value_template: "{{ trigger.event.data.event_type == 'Bushfire' }}"
    action:
      - service: climate.turn_off
        target:
          entity_id: climate.home
      - service: notify.mobile_app_your_phone
        data:
          title: "HVAC Shut Down"
          message: >
            Air conditioning turned off due to bushfire zone entry.
            This prevents smoke being drawn into the home.
```

---

## Testing Your Automations

The events below can be fired from **Developer Tools** to inspect what an existing automation
does. A test does not show that a real warning would reach anyone.

### Developer Tools Events

Test containment events using Developer Tools:

1. Go to **Developer Tools** > **Events**
2. Under "Fire an event", enter:

```yaml
Event type: abc_emergency_entered_polygon
Event data:
  instance_name: "ABC Emergency (Home)"
  instance_type: "zone"
  incident_id: "TEST-123"
  headline: "Test Bushfire at Test Location"
  event_type: "Bushfire"
  alert_level: "extreme"
  alert_text: "Emergency Warning"
  monitored_latitude: -33.8688
  monitored_longitude: 151.2093
```

3. Click "Fire Event"

### Testing Severity Changes

```yaml
Event type: abc_emergency_containment_severity_changed
Event data:
  instance_name: "ABC Emergency (Home)"
  incident_id: "TEST-123"
  headline: "Test Bushfire at Test Location"
  event_type: "Bushfire"
  previous_alert_level: "moderate"
  previous_alert_text: "Advice"
  new_alert_level: "extreme"
  new_alert_text: "Emergency Warning"
  alert_level: "extreme"
  alert_text: "Emergency Warning"
  escalated: true
```

---

## Troubleshooting

### Events Not Firing

1. **Check instance type** - Containment only works for Zone and Person modes, not State mode
2. **Check polygon data** - Not all incidents have polygon boundaries (some are point-only)
3. **Wait for second update** - Events don't fire on first startup to prevent false positives

### Binary Sensors Always Off

1. **Verify location** - Check your configured location is correct
2. **Check for incidents** - There may be no incidents with polygons currently
3. **View diagnostics** - The `data` section of the diagnostics file shows the containing and inside-polygon counts. It holds no polygon data

### Automations Not Triggering

1. **Test with Developer Tools** - Fire manual events to verify automation logic
2. **Check entity IDs** - Ensure sensor names match your configuration
3. **View automation traces** - Check why the automation didn't trigger

---

## Best Practices

### Do not rely on Home Assistant to warn you

**This documentation has no tested way to send you a warning.** The integration shows warning
data in Home Assistant and does not notify anyone by itself. Its blueprints and alert examples
are withdrawn, so do not rely on it to tell you about a warning. Instead,
follow your state or territory emergency service and its official warnings, and check
[ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

A warning can be missed because data is missing or late, a location is old, records conflict,
a check fails, Home Assistant restarts, or a phone or network is unavailable.

### Have a Plan

- Know your evacuation routes
- Have a bushfire survival plan
- Know your flood risk
- Keep emergency kits ready

### Consider Family Members

If using Person mode for family tracking, get their consent before tracking.

---

## Related Documentation

- [Entities Reference](entities.md) - Complete entity documentation
- [Automations Guide](automations.md) - General automation examples
- [Configuration](configuration.md) - Setting up Zone and Person modes
- [Troubleshooting](troubleshooting.md) - Common issues

---

## Emergency Resources

In a life-threatening emergency, **call 000**.

- [ABC Emergency](https://www.abc.net.au/emergency) - Real-time emergency map
- [Australian Warning System](https://www.australianwarningsystem.com.au/) - Official warning levels
- [NSW RFS](https://www.rfs.nsw.gov.au/) - NSW Rural Fire Service
- [CFA Victoria](https://www.cfa.vic.gov.au/) - Country Fire Authority
- [QFES](https://www.qfes.qld.gov.au/) - Queensland Fire and Emergency Services
- [Bureau of Meteorology](http://www.bom.gov.au/australia/warnings/) - Weather warnings
