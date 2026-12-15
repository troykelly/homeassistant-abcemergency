# Automations Guide

**This documentation has no tested way to send you a warning.** The integration shows warning
data in Home Assistant and does not notify anyone by itself. Its blueprints and alert examples
are withdrawn, so do not rely on it to tell you about a warning. Instead,
follow your state or territory emergency service and its official warnings, and check
[ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

This page describes entities and events. Examples that act on a warning are withdrawn and kept for recognition.

<p align="center">
  <a href="https://my.home-assistant.io/redirect/automations/"><img src="https://my.home-assistant.io/badges/automations.svg" alt="View Automations"></a>
</p>

> **Note:** All examples use placeholder entity names like `abc_emergency_home_*`. Replace `home` with your configured instance name.

---

## Withdrawn Blueprints

**This documentation has no tested way to send you a warning.** The integration shows warning
data in Home Assistant and does not notify anyone by itself. Its blueprints and alert examples
are withdrawn, so do not rely on it to tell you about a warning. Instead,
follow your state or territory emergency service and its official warnings, and check
[ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

The blueprints below are withdrawn. A copy that you already imported keeps running unchanged.

- **Basic Alert**: Withdrawn: do not import. It can put the distance of a different incident beside a warning.
- **Tiered Notifications**: Withdrawn: do not import. It can say nothing about a warning that was already active when it started, or a second warning at the same level ([#286](https://github.com/troykelly/homeassistant-abcemergency/issues/286)).
- **Distance Escalation**: Withdrawn: do not import. It can order evacuation for a minor incident with no official warning.
- **TTS Announcement**: Withdrawn: do not import. It can put the distance of a different incident beside a warning.
- **Light Alert**: Withdrawn: do not import. It can switch a warning light off when data is missing ([#295](https://github.com/troykelly/homeassistant-abcemergency/issues/295)).
- **Family Safety**: Withdrawn: do not import. It can say nothing about a warning that was already present when it started.
- **Entered Zone Alert**: Withdrawn: do not import. Its title can name a warning level that the incident does not have.
- **Exited Zone Alert**: Withdrawn: do not import. It can announce that a point is no longer contained when the warning was only withdrawn or the location is old.
- **Severity Escalation**: Withdrawn: do not import. It reports level changes only, and it can report a rise in hazard without an official tier as a reduction.
- **Inside Emergency Warning**: Withdrawn: do not import. It can repeat unchecked text from the feed as protective advice, and label a link that it built itself as official.
- **Family Member Inside Zone**: Withdrawn: do not import. Its message can name a less serious incident than the one that applies.
- **Periodic Zone Reminder**: Withdrawn: do not import. It tells you to continue to monitor, including during an Emergency Warning.

---

## Basic Alert Notification

This automation sent a notification when a warning became active:

> **Withdrawn: do not install or copy this.** It can put the distance of a different incident beside a warning, or report an unknown distance. The Tiered Notifications example describes the incident that it selects. It stays here so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_basic_alert
    alias: "ABC Emergency - Basic Alert"
    description: "Notify when any emergency warning is active nearby"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_advice
        to: "on"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Emergency Alert"
          message: >
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            ({{ states('sensor.abc_emergency_home_nearest_incident') }}km away)
```

---

## Tiered Notifications by Warning Level

This earlier example sent different priorities by warning level.

The messages render `notification_incident`, the single incident the integration selected for this location (official tier first). They do not use the nearest incident's headline, which may belong to an unrelated, lower-severity incident. The shipped Tiered Notifications blueprint triggers directly on that record's tier.

`notification_incident` also carries `warning_url`: the exact ABC warning link for that incident, already validated (only `/emergency/` paths or `https://www.abc.net.au/` links; see [issue #140](https://github.com/troykelly/homeassistant-abcemergency/issues/140)). The shipped blueprint adds an `Open ABC warning` notification action with that link and omits the action entirely when the source carried no safe link, so a missing link never produces a misleading button:

> **Withdrawn: do not install or copy this.** It can label an incident with a warning level that the incident does not have. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
variables:
  warning_url: "{{ incident.get('warning_url') }}"
  warning_action: >-
    {{ [{'action': 'URI', 'title': 'Open ABC warning', 'uri': warning_url}] if warning_url else [] }}

action:
  - service: notify.mobile_app_your_phone
    data:
      title: "WATCH AND ACT"
      message: "Take action now!"
      data:
        actions: "{{ warning_action }}"
```

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  # Advice level - informational, normal priority
  - id: abc_emergency_advice_notification
    alias: "ABC Emergency - Advice Level"
    description: "Informational notification for Advice level warnings"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_advice
        to: "on"
    condition:
      # Only trigger if this is exactly Advice level (not higher)
      - condition: state
        entity_id: binary_sensor.abc_emergency_home_watch_and_act
        state: "off"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Emergency Advice"
          message: >
            {% set i = state_attr('sensor.abc_emergency_home_nearest_incident', 'notification_incident') or {} %}
            {{ i.get('official_warning_tier') }}:
            {{ i.get('event_type') }} - {{ i.get('headline') or i.get('id') }}
            {% if i.get('distance_km') is not none %}({{ i.get('distance_km') }} km away){% endif %}

  # Watch and Act - urgent, high priority
  - id: abc_emergency_watch_and_act_notification
    alias: "ABC Emergency - Watch and Act"
    description: "High priority notification for Watch and Act warnings"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_watch_and_act
        to: "on"
    condition:
      # Only trigger if this is exactly Watch and Act (not Emergency)
      - condition: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        state: "off"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "WATCH AND ACT"
          message: >
            Take action now!
            {% set i = state_attr('sensor.abc_emergency_home_nearest_incident', 'notification_incident') or {} %}
            {{ i.get('official_warning_tier') }}:
            {{ i.get('event_type') }} - {{ i.get('headline') or i.get('id') }}
            {% if i.get('distance_km') is not none %}({{ i.get('distance_km') }} km away){% endif %}
          data:
            priority: high
            ttl: 0
            channel: alerts

  # Emergency Warning - critical, bypass Do Not Disturb
  - id: abc_emergency_emergency_warning_notification
    alias: "ABC Emergency - Emergency Warning"
    description: "Critical notification for Emergency Warning"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        to: "on"
    action:
      - service: notify.mobile_app_your_phone
        data:
          # notification_incident is the incident selected for this location
          # (official tier first), not the nearest incident of any severity.
          title: "EMERGENCY WARNING"
          message: >
            {% set i = state_attr('sensor.abc_emergency_home_nearest_incident', 'notification_incident') or {} %}
            ACT IMMEDIATELY! {{ i.get('official_warning_tier') }}:
            {{ i.get('event_type') }} - {{ i.get('headline') or i.get('id') }}
            {% if i.get('contains_point') %}(warning area includes your location){% endif %}
            {% if i.get('distance_km') is not none %}{{ i.get('distance_km') }} km away{% endif %}
          data:
            priority: critical
            ttl: 0
            channel: alarm_stream
```

---

## Distance-Based Escalation

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It reads the nearest incident, which can be a different and less serious incident than a warning that applies to you, and its urgency need not come from an official warning. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  # Warning when incident comes within 30km
  - id: abc_emergency_distance_30km
    alias: "ABC Emergency - Incident Within 30km"
    trigger:
      - platform: numeric_state
        entity_id: sensor.abc_emergency_home_nearest_incident
        below: 30
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Emergency Approaching"
          message: >
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            is now {{ states('sensor.abc_emergency_home_nearest_incident') }}km away

  # Urgent when incident comes within 15km
  - id: abc_emergency_distance_15km
    alias: "ABC Emergency - Incident Within 15km"
    trigger:
      - platform: numeric_state
        entity_id: sensor.abc_emergency_home_nearest_incident
        below: 15
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "EMERGENCY CLOSE BY"
          message: >
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            is now only {{ states('sensor.abc_emergency_home_nearest_incident') }}km away!
          data:
            priority: high

  # Critical when incident comes within 5km
  - id: abc_emergency_distance_5km
    alias: "ABC Emergency - Incident Within 5km"
    trigger:
      - platform: numeric_state
        entity_id: sensor.abc_emergency_home_nearest_incident
        below: 5
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "IMMEDIATE DANGER"
          message: >
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            is only {{ states('sensor.abc_emergency_home_nearest_incident') }}km away!
            Consider evacuating!
          data:
            priority: critical
            channel: alarm_stream
```

---

## Family Member Safety Alerts

This example reported incidents near family members.

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  # Alert when Dad enters an emergency zone
  - id: abc_emergency_dad_alert
    alias: "ABC Emergency - Dad Near Emergency"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_dad_active_alert
        to: "on"
    action:
      - service: notify.family_group
        data:
          title: "Emergency Near Dad"
          message: >
            There's an active emergency near Dad's location.
            {{ state_attr('sensor.abc_emergency_dad_nearest_incident', 'event_type') }}:
            {{ state_attr('sensor.abc_emergency_dad_nearest_incident', 'headline') }}
            Distance: {{ states('sensor.abc_emergency_dad_nearest_incident') }}km

  # Alert for any family member with Emergency Warning
  - id: abc_emergency_family_emergency_warning
    alias: "ABC Emergency - Family Member Emergency Warning"
    trigger:
      - platform: state
        entity_id:
          - binary_sensor.abc_emergency_mum_emergency_warning
          - binary_sensor.abc_emergency_dad_emergency_warning
          - binary_sensor.abc_emergency_child_emergency_warning
        to: "on"
    action:
      - service: notify.family_group
        data:
          title: "EMERGENCY WARNING - Family Member"
          message: >
            {{ trigger.to_state.name }} has an Emergency Warning active!
            Check on them immediately.
          data:
            priority: critical
```

---

## Quiet Hours Handling

This example changed notifications during sleep hours.

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_quiet_hours
    alias: "ABC Emergency - Quiet Hours Aware"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_advice
        to: "on"
    action:
      - choose:
          # During quiet hours (10pm - 7am): only notify for Watch and Act or higher
          - conditions:
              - condition: time
                after: "22:00:00"
                before: "07:00:00"
              - condition: state
                entity_id: binary_sensor.abc_emergency_home_watch_and_act
                state: "on"
            sequence:
              - service: notify.mobile_app_your_phone
                data:
                  title: "URGENT: Emergency Alert"
                  message: >
                    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
                    ({{ states('sensor.abc_emergency_home_nearest_incident') }}km)
                  data:
                    priority: critical
          # During quiet hours: ignore Advice-only alerts
          - conditions:
              - condition: time
                after: "22:00:00"
                before: "07:00:00"
            sequence: []  # Do nothing for Advice during quiet hours
        # Normal hours: notify for everything
        default:
          - service: notify.mobile_app_your_phone
            data:
              title: "Emergency Alert"
              message: >
                {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
                ({{ states('sensor.abc_emergency_home_nearest_incident') }}km)
```

---

## TTS Announcements

This example spoke warnings on smart speakers.

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  # Announce on Google Home/Nest speakers
  - id: abc_emergency_tts_google
    alias: "ABC Emergency - TTS Announcement (Google)"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_watch_and_act
        to: "on"
    action:
      - service: tts.google_translate_say
        target:
          entity_id: media_player.living_room_speaker
        data:
          message: >
            Attention! Emergency Alert.
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
            detected {{ states('sensor.abc_emergency_home_nearest_incident') }} kilometres
            to the {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }}.
            Please check ABC Emergency for more information.

  # Announce on Amazon Alexa
  - id: abc_emergency_tts_alexa
    alias: "ABC Emergency - TTS Announcement (Alexa)"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_watch_and_act
        to: "on"
    action:
      - service: notify.alexa_media
        data:
          target: media_player.kitchen_echo
          message: >
            <voice name="Nicole">
            <amazon:emotion name="excited" intensity="high">
            Attention! Emergency Alert!
            </amazon:emotion>
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
            detected {{ states('sensor.abc_emergency_home_nearest_incident') }} kilometres away.
            </voice>
          data:
            type: announce
```

---

## Smart Light Alerts

This example set a light from the alert level.

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  # Flash lights red for Emergency Warning
  - id: abc_emergency_lights_flash
    alias: "ABC Emergency - Flash Lights Red"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        to: "on"
    action:
      - repeat:
          count: 5
          sequence:
            - service: light.turn_on
              target:
                entity_id: light.living_room
              data:
                color_name: red
                brightness: 255
            - delay: "00:00:01"
            - service: light.turn_off
              target:
                entity_id: light.living_room
            - delay: "00:00:01"
      - service: light.turn_on
        target:
          entity_id: light.living_room
        data:
          color_name: red
          brightness: 128

  # Compare the enum's machine states; localized display labels are not state values.
  # A known state on a partial feed is only a lower bound, not proof of no higher warning.
  # Unknown/unavailable must not switch off an existing warning light as an all-clear.
  # Set light color based on warning level
  - id: abc_emergency_lights_color
    alias: "ABC Emergency - Warning Level Light Color"
    trigger:
      - platform: state
        entity_id: sensor.abc_emergency_home_highest_alert_level
    action:
      - choose:
          - conditions:
              - condition: state
                entity_id: sensor.abc_emergency_home_highest_alert_level
                state: "extreme"
            sequence:
              - service: light.turn_on
                target:
                  entity_id: light.status_lamp
                data:
                  color_name: red
                  brightness: 255
          - conditions:
              - condition: state
                entity_id: sensor.abc_emergency_home_highest_alert_level
                state: "severe"
            sequence:
              - service: light.turn_on
                target:
                  entity_id: light.status_lamp
                data:
                  rgb_color: [255, 165, 0]  # Orange
                  brightness: 255
          - conditions:
              - condition: state
                entity_id: sensor.abc_emergency_home_highest_alert_level
                state: "moderate"
            sequence:
              - service: light.turn_on
                target:
                  entity_id: light.status_lamp
                data:
                  color_name: yellow
                  brightness: 200
          - conditions:
              - condition: state
                entity_id: sensor.abc_emergency_home_highest_alert_level
                state: "none"
            sequence:
              - service: light.turn_off
                target:
                  entity_id: light.status_lamp
        # No default: minor/unknown/unavailable never imply all-clear.
```

---

## Bushfire-Specific Alerts

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It reads the nearest incident, which can be a different and less serious incident than a warning that applies to you, and its urgency need not come from an official warning. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_bushfire_alert
    alias: "ABC Emergency - Bushfire Alert"
    trigger:
      - platform: numeric_state
        entity_id: sensor.abc_emergency_home_bushfires
        above: 0
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Bushfire Alert"
          message: >
            {{ states('sensor.abc_emergency_home_bushfires') }} active bushfire(s) in your area.
            Nearest incident: {{ states('sensor.abc_emergency_home_nearest_incident') }}km away.

  - id: abc_emergency_bushfire_close
    alias: "ABC Emergency - Bushfire Close By"
    trigger:
      - platform: numeric_state
        entity_id: sensor.abc_emergency_home_nearest_incident
        below: 20
    condition:
      - condition: template
        value_template: >
          {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') == 'Bushfire' }}
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "BUSHFIRE CLOSE BY"
          message: >
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            is {{ states('sensor.abc_emergency_home_nearest_incident') }}km
            to the {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }}!
            Monitor conditions closely.
          data:
            priority: high
            channel: alerts
```

---

## Siren/Alarm Activation

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_siren
    alias: "ABC Emergency - Activate Siren"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        to: "on"
    condition:
      # Only during waking hours unless very close
      - condition: or
        conditions:
          - condition: time
            after: "07:00:00"
            before: "22:00:00"
          - condition: numeric_state
            entity_id: sensor.abc_emergency_home_nearest_incident
            below: 5
    action:
      - service: switch.turn_on
        target:
          entity_id: switch.emergency_siren
      - delay: "00:00:30"  # Sound for 30 seconds
      - service: switch.turn_off
        target:
          entity_id: switch.emergency_siren
```

---

## All-Clear Notification

This example cannot tell whether a threat has passed.

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_all_clear
    alias: "ABC Emergency - All Clear"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_active_alert
        from: "on"
        to: "off"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "All Clear"
          message: >
            No active emergencies near your location.
            Stay safe and remain vigilant.
```

---

## Multi-Zone Monitoring

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_multi_zone_summary
    alias: "ABC Emergency - Multi-Zone Summary"
    trigger:
      - platform: time
        at: "08:00:00"  # Daily morning summary
    condition:
      - condition: or
        conditions:
          - condition: state
            entity_id: binary_sensor.abc_emergency_home_active_alert
            state: "on"
          - condition: state
            entity_id: binary_sensor.abc_emergency_office_active_alert
            state: "on"
          - condition: state
            entity_id: binary_sensor.abc_emergency_beach_house_active_alert
            state: "on"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Morning Emergency Summary"
          message: >
            Active emergencies:
            Home: {{ states('sensor.abc_emergency_home_nearby_incidents') }} nearby
            Office: {{ states('sensor.abc_emergency_office_nearby_incidents') }} nearby
            Beach House: {{ states('sensor.abc_emergency_beach_house_nearby_incidents') }} nearby
```

---

<details>
<summary>Understanding Jinja2 Templates</summary>

Templates in Home Assistant use Jinja2 syntax to insert dynamic values into text.

**Basic syntax:**
- `{{ }}` - Output a value
- `{% %}` - Logic (if/else, loops)
- `states('entity_id')` - Get entity state
- `state_attr('entity_id', 'attribute')` - Get attribute

**Example breakdown:**

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
message: >
  {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
  is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away
```

This produces: "Milsons Gully Bushfire is 12.4km away"

Test templates in **Developer Tools** -> **Template** before using them.

</details>

---

## Blueprint Template

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It reads the nearest incident, which can be a different and less serious incident than a warning that applies to you, and its urgency need not come from an official warning. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_custom
    alias: "ABC Emergency - Custom Automation"
    description: "Describe your automation purpose"

    trigger:
      # Choose your trigger type:

      # Option 1: Warning level change
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_advice
        to: "on"

      # Option 2: Distance threshold
      # - platform: numeric_state
      #   entity_id: sensor.abc_emergency_home_nearest_incident
      #   below: 25

      # Option 3: Incident count increase
      # - platform: numeric_state
      #   entity_id: sensor.abc_emergency_home_bushfires
      #   above: 0

    condition:
      # Optional conditions:

      # Time-based
      # - condition: time
      #   after: "07:00:00"
      #   before: "22:00:00"

      # Event type filter
      # - condition: template
      #   value_template: >
      #     {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') == 'Bushfire' }}

    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Your Title"
          message: >
            Your message using:
            - Headline: {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            - Distance: {{ states('sensor.abc_emergency_home_nearest_incident') }}km
            - Direction: {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }}
            - Type: {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
            - Level: {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'alert_level') }}
```

---

## Severe Hazard With No Official Tier

Raw hazard severity can be `extreme` while no Australian Warning System tier is confirmed. This earlier example makes no official-tier claim. It never says "Emergency Warning" and is not an all-clear.

It uses one template trigger that becomes true only when hazard severity is `extreme`, `active_alert` is ON, both `emergency_warning` and `watch_and_act` are OFF, and at least one nearby incident has `extreme` hazard severity with no `official_warning_tier`. An extreme incident that carries an official tier, such as Advice, never fires it: that incident already has a confirmed warning level. The trigger fires only when it changes to true. It covers a new untiered extreme hazard, and the withdrawal of an official Emergency Warning or Watch and Act while the hazard stays `extreme`. It sends no message when another untiered extreme incident is already present and the trigger stays true. It is delayed while another incident holds Watch and Act, because Watch and Act must be OFF. If the withdrawal and the hazard change arrive in the same poll, the template changes from false to true once, so one state change sends exactly one message.

The message names the nearest incident (the list is sorted nearest first) in the `incidents` attribute of the Nearby Incidents sensor (`nearby_incidents`) that has `extreme` hazard severity and no official warning tier. An incident with an official tier, such as Advice, is never named here. If no incident qualifies, the message describes the hazard without a name.

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_untiered_extreme
    alias: "ABC Emergency - Severe Hazard, No Official Tier"
    description: "Urgent notice for an extreme hazard with no confirmed AWS tier"
    trigger:
      # One trigger: true only while a nearby incident is extreme with no official tier.
      # An extreme incident with an official tier (such as Advice) does not count.
      # Arrival and tier withdrawal in the same poll fire it once, not twice.
      - platform: template
        value_template: >-
          {{ is_state('sensor.abc_emergency_home_highest_hazard_severity', 'extreme')
             and is_state('binary_sensor.abc_emergency_home_active_alert', 'on')
             and is_state('binary_sensor.abc_emergency_home_emergency_warning', 'off')
             and is_state('binary_sensor.abc_emergency_home_watch_and_act', 'off')
             and (state_attr('sensor.abc_emergency_home_nearby_incidents', 'incidents') or [])
                 | selectattr('hazard_severity', 'eq', 'extreme')
                 | rejectattr('official_warning_tier') | list | count > 0 }}
    condition:
      - condition: state
        entity_id: sensor.abc_emergency_home_highest_hazard_severity
        state: "extreme"
      - condition: state
        entity_id: binary_sensor.abc_emergency_home_active_alert
        state: "on"
      - condition: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        state: "off"
      - condition: state
        entity_id: binary_sensor.abc_emergency_home_watch_and_act
        state: "off"
      - condition: template
        value_template: >-
          {{ (state_attr('sensor.abc_emergency_home_nearby_incidents', 'incidents') or [])
             | selectattr('hazard_severity', 'eq', 'extreme')
             | rejectattr('official_warning_tier') | list | count > 0 }}
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Extreme hazard nearby - check source"
          message: >
            {% set extreme = (state_attr('sensor.abc_emergency_home_nearby_incidents', 'incidents') or [])
               | selectattr('hazard_severity', 'eq', 'extreme')
               | rejectattr('official_warning_tier') | list %}
            An extreme hazard is reported near your location, but no official warning level
            is confirmed. Check the source instructions now{% if extreme %}:
            {{ extreme[0].headline }}{% if extreme[0].distance_km is not none %}
            ({{ extreme[0].distance_km | round(1) }} km away){% endif %}{% endif %}.
            Follow the issuing authority's advice.
          data:
            priority: high
            ttl: 0
            channel: emergency
```

---

## Containment-Based Automations

When you're not just *near* an emergency, but actually **inside** the warning zone, that's a fundamentally different situation requiring different responses. The integration detects when your location is inside emergency polygon boundaries.

> **Important:** For containment sensors and events (blueprints and acting examples are withdrawn), see the **[Containment Safety Guide](containment-safety.md)**.

> **Note:** Containment detection is only available for Zone and Person modes, not State mode.

### Critical Alert: Inside Emergency Warning Zone

This earlier example ran when the Emergency Warning containment sensor turned on.

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_inside_emergency_warning
    alias: "Emergency Warning - Check Official Alert"
    description: >
      Maximum urgency alert for an Emergency Warning containment sensor.
      Check the official warning for protective actions.
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_inside_emergency_warning
        to: "on"
    action:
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
```

### Entered/Exited Polygon Events

These automations announced when a monitored point entered or left an area:

> **Withdrawn: do not install or copy this.** A “You have left” message can be wrong: the warning may only have been withdrawn or changed, or the location may be old, and the person may still be at risk. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_entered_polygon
    alias: "Entered Emergency Zone"
    description: "Alert when entering any emergency polygon"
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
          title: "Entered {{ trigger.event.data.alert_text }} Zone"
          message: >
            You have entered: {{ trigger.event.data.headline }}
            Type: {{ trigger.event.data.event_type }}
          data:
            priority: >
              {% if trigger.event.data.alert_level == 'extreme' %}critical
              {% elif trigger.event.data.alert_level == 'severe' %}high
              {% else %}normal{% endif %}

  - id: abc_emergency_exited_polygon
    alias: "Exited Emergency Zone"
    description: "Notify when leaving an emergency zone"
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
          title: "Left monitored polygon - not an all-clear"
          message: >
            You have left: {{ trigger.event.data.headline }}.
            Other incidents may still be active. Check the source instructions.
```

### Filter Entered Events by Alert Level

This earlier example filtered on warning level:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_entered_watch_and_act
    alias: "Entered Watch and Act Zone"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_entered_polygon
        event_data:
          alert_level: "severe"  # Watch and Act
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Entered Watch and Act Zone"
          message: >
            You have entered a Watch and Act zone!
            {{ trigger.event.data.headline }}
            Take action now to prepare for changing conditions.
```

### Comparing Proximity vs Containment

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It reads the nearest incident, which can be a different and less serious incident than a warning that applies to you, and its urgency need not come from an official warning. It calls any incident area a warning zone, including areas with no official warning. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  # Alert when nearby (within radius)
  - id: abc_emergency_bushfire_nearby
    alias: "Bushfire Nearby"
    trigger:
      - platform: numeric_state
        entity_id: sensor.abc_emergency_home_nearest_incident
        below: 20
    condition:
      - condition: template
        value_template: >
          {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') == 'Bushfire' }}
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Bushfire Nearby"
          message: "Bushfire {{ states('sensor.abc_emergency_home_nearest_incident') }}km away"
          data:
            priority: high

  # Alert when INSIDE (much more serious)
  - id: abc_emergency_inside_bushfire_zone
    alias: "Inside Bushfire Zone"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_inside_polygon
        to: "on"
    condition:
      - condition: template
        value_template: >
          {{ state_attr('binary_sensor.abc_emergency_home_inside_polygon', 'incidents')
             | selectattr('event_type', 'eq', 'Bushfire') | list | length > 0 }}
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "INSIDE BUSHFIRE ZONE"
          message: "You are INSIDE a bushfire warning zone! Act immediately!"
          data:
            priority: critical
            channel: alarm_stream
```

### Family Member Inside Emergency Zone

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It can name a less serious incident than the one that applies, because the list is not ordered by warning level. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_family_member_inside_zone
    alias: "Family Member Inside Emergency Zone"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_dad_inside_polygon
        to: "on"
    action:
      - service: notify.family_group
        data:
          title: "Dad is inside an emergency zone!"
          message: >
            {% set incidents = state_attr('binary_sensor.abc_emergency_dad_inside_polygon', 'incidents') %}
            {{ incidents[0].headline if incidents else 'Unknown incident' }}
            Alert level: {{ state_attr('binary_sensor.abc_emergency_dad_inside_polygon', 'highest_alert_level') }}
```

### Periodic Reminder While Inside Zone

The `abc_emergency_inside_polygon` event fires on each update while inside a zone. An earlier example used it for reminders:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_periodic_inside_reminder
    alias: "Periodic Reminder While Inside Zone"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_inside_polygon
        event_data:
          alert_level: "extreme"  # Only for Emergency Warning
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "STILL INSIDE EMERGENCY ZONE"
          message: >
            Reminder: You are still inside {{ trigger.event.data.headline }}
            Alert level: {{ trigger.event.data.alert_text }}
```

### Severity Escalation Alert

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_severity_escalation
    alias: "ABC Emergency - Severity Escalation"
    description: >
      Critical alert when an emergency you're inside escalates.
      For example, Advice -> Watch and Act or Watch and Act -> Emergency Warning.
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
          title: "⚠️ ALERT LEVEL INCREASED"
          message: >
            {{ trigger.event.data.headline }} has escalated from
            {{ trigger.event.data.previous_alert_text }} to
            {{ trigger.event.data.new_alert_text }}!
            Take action now!
          data:
            priority: critical
            ttl: 0
            channel: alarm_stream

  - id: abc_emergency_severity_deescalation
    alias: "ABC Emergency - Severity De-escalation"
    description: "Notify when an emergency you're inside de-escalates"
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
            {{ trigger.event.data.previous_alert_text }} to
            {{ trigger.event.data.new_alert_text }}.
            Continue to monitor conditions.
```

### Multiple Containment Events in One Automation

This automation handled all containment changes:

> **Withdrawn: do not install or copy this.** A “You have left” message can be wrong: the warning may only have been withdrawn or changed, or the location may be old, and the person may still be at risk. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_containment_comprehensive
    alias: "ABC Emergency - Comprehensive Containment Handler"
    description: "Handle all containment events: enter, exit, severity change"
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
        id: severity_changed
    action:
      - choose:
          - conditions:
              - condition: trigger
                id: entered
            sequence:
              - service: notify.mobile_app_your_phone
                data:
                  title: "Entered {{ trigger.event.data.alert_text }} Zone"
                  message: "{{ trigger.event.data.headline }}"
          - conditions:
              - condition: trigger
                id: exited
            sequence:
              - service: notify.mobile_app_your_phone
                data:
                  title: "Left monitored polygon - not an all-clear"
                  message: "You have left {{ trigger.event.data.headline }}. Other incidents may still be active."
          - conditions:
              - condition: trigger
                id: severity_changed
            sequence:
              - service: notify.mobile_app_your_phone
                data:
                  title: >
                    {% if trigger.event.data.escalated %}⚠️ ESCALATED{% else %}De-escalated{% endif %}
                  message: >
                    {{ trigger.event.data.headline }}:
                    {{ trigger.event.data.previous_alert_text }} → {{ trigger.event.data.new_alert_text }}
                  data:
                    priority: "{{ 'critical' if trigger.event.data.escalated else 'normal' }}"
```

---

## Event-Based Automations

The integration fires Home Assistant events when **new incidents** are detected. This lets an automation react to each individual incident as it appears, rather than relying on sensor state changes.

### Why Use Events?

- **Per-incident events** - One event for each new incident, not only a change in counts
- **Rich incident data** - Event payload contains all incident details for use in templates
- **Type-specific triggers** - Trigger only on bushfires, floods, storms, etc.
- **Instance awareness** - Event data identifies which integration instance detected the incident

### Basic New Incident Alert

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_new_incident
    alias: "ABC Emergency - New Incident Detected"
    description: "Alert when any new emergency incident is detected"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_new_incident
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "{{ trigger.event.data.event_type }}: {{ trigger.event.data.alert_text }}"
          message: >
            {{ trigger.event.data.headline }}
            {% if trigger.event.data.distance_km %}
            Distance: {{ trigger.event.data.distance_km | round(1) }}km {{ trigger.event.data.direction }}
            {% endif %}
          data:
            priority: >
              {% if trigger.event.data.alert_level == 'extreme' %}critical
              {% elif trigger.event.data.alert_level == 'severe' %}high
              {% else %}normal{% endif %}
```

### Type-Specific Incident Alerts

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It calls every new incident of a type a warning, including incidents with no official warning. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  # Bushfire-specific alert
  - id: abc_emergency_new_bushfire
    alias: "ABC Emergency - New Bushfire"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_new_bushfire
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "🔥 New Bushfire Detected"
          message: >
            {{ trigger.event.data.headline }}
            {% if trigger.event.data.distance_km %}
            {{ trigger.event.data.distance_km | round(1) }}km {{ trigger.event.data.direction }}
            {% endif %}
          data:
            priority: high

  # Flood-specific alert
  - id: abc_emergency_new_flood
    alias: "ABC Emergency - New Flood"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_new_flood
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "🌊 New Flood Warning"
          message: "{{ trigger.event.data.headline }}"

  # Storm-specific alert
  - id: abc_emergency_new_storm
    alias: "ABC Emergency - New Storm"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_new_storm
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "⛈️ New Storm Warning"
          message: "{{ trigger.event.data.headline }}"
```

### Filter by Instance

If you have multiple integration instances (e.g., home, office, beach house), an earlier example filtered events by instance:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_new_incident_home_only
    alias: "ABC Emergency - New Incident (Home Only)"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_new_incident
    condition:
      - condition: template
        value_template: "{{ trigger.event.data.instance_name == 'ABC Emergency (Home)' }}"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Emergency Near Home"
          message: "{{ trigger.event.data.headline }}"
```

### Several events at once

One check can fire an event for each warning. Home Assistant's default automation mode, `single`,
runs for the first and drops the others while it is busy. The examples use `mode: queued` and
`max: 100` so that simultaneous events wait their turn. If you copied an earlier example, add both
lines.

**The queue is not a delivery guarantee. Do not rely on a notification as your only warning.**

- Home Assistant refuses each new run while 100 are running or waiting, and logs a warning.
- Waiting runs are held in memory. A restart of Home Assistant, a reload, or the automation being
  turned off discards them, and they are not run later.
- An action can fail, for example when the notify service or the phone cannot be reached.

To see current warnings, check the entry's entities, such as its `inside_emergency_zone` and
`active_alert` binary sensors, and the official ABC Emergency and state emergency service warnings.

### Filter by Distance

This earlier example filtered on distance. A person entry's event gives
[no distance](activity-timeline.md#location-privacy), so this example's condition passes all of them. It
says `NEARBY` only when the event gives a distance:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_new_incident_close
    alias: "ABC Emergency - New Incident Within 25km or Distance Not Given"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_new_incident
    condition:
      - condition: template
        value_template: >
          {{ trigger.event.data.instance_type == 'person' or
             (trigger.event.data.distance_km is not none and
              trigger.event.data.distance_km < 25) }}
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: >-
            {{ 'NEARBY' if trigger.event.data.distance_km is not none else 'INCIDENT' }}:
            {{ trigger.event.data.event_type }}
          message: >
            {{ trigger.event.data.headline.rstrip('. ') }}.
            {%- if trigger.event.data.distance_km is not none %}
            Only {{ trigger.event.data.distance_km | round(1) }}km away!
            {% else %}
            Distance not given for a person. It can be near or far.
            {% endif %}
          data:
            priority: high
```

### Filter by Alert Level

This earlier example filtered on warning level:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_serious_incident
    alias: "ABC Emergency - Serious New Incident"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_new_incident
    condition:
      - condition: template
        value_template: >
          {{ trigger.event.data.alert_level in ['extreme', 'severe'] }}
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "{{ trigger.event.data.alert_level | upper }}"
          message: "{{ trigger.event.data.headline }}"
          data:
            priority: critical
```

### Event Reference

#### Available Events

| Event Type | Description |
|------------|-------------|
| `abc_emergency_new_incident` | Fired for any new incident |
| `abc_emergency_new_bushfire` | Fired for new bushfire incidents |
| `abc_emergency_new_flood` | Fired for new flood incidents |
| `abc_emergency_new_storm` | Fired for new storm incidents |
| `abc_emergency_new_extreme_heat` | Fired for new extreme heat incidents |
| `abc_emergency_new_cyclone` | Fired for new cyclone incidents |
| `abc_emergency_new_earthquake` | Fired for new earthquake incidents |
| `abc_emergency_entered_polygon` | Fired when entering an emergency polygon (Zone/Person mode) |
| `abc_emergency_exited_polygon` | Fired when exiting an emergency polygon (Zone/Person mode) |
| `abc_emergency_inside_polygon` | Fired each update while inside a polygon (Zone/Person mode) |
| `abc_emergency_containment_severity_changed` | Fired when alert level changes while inside a polygon (Zone/Person mode) |

> **Note:** Type-specific events use a slugified version of the incident type (lowercase, spaces replaced with underscores). Containment events (entered/exited/inside_polygon/containment_severity_changed) are only fired for Zone and Person modes, not State mode.

#### Event Data Fields

New-incident events include the following data fields. Containment events carry a different set: see
the [containment event data](containment-safety.md#event-data-fields).

| Field | Type | Description |
|-------|------|-------------|
| `config_entry_id` | string | Config entry ID of the integration instance |
| `instance_name` | string | Name of the integration instance (e.g., "ABC Emergency (Home)") |
| `instance_type` | string | Type: `"state"`, `"zone"`, or `"person"` |
| `incident_id` | string | Unique incident identifier |
| `headline` | string | Incident headline/title |
| `event_type` | string | Type: `"Bushfire"`, `"Flood"`, `"Storm"`, etc. |
| `event_icon` | string | Icon identifier for the incident type |
| `alert_level` | string | `"extreme"`, `"severe"`, `"moderate"`, or `"minor"` |
| `alert_text` | string | Alert level display text |
| `hazard_severity` | string \| null | Raw hazard severity (e.g. `"extreme"`). May be set while no AWS tier is confirmed; not an all-clear |
| `latitude` | float \| null | Incident latitude. Null for a person entry |
| `longitude` | float \| null | Incident longitude. Null for a person entry |
| `distance_km` | float \| null | Distance from monitored location (zone mode only). [Null for a person entry](activity-timeline.md#location-privacy) |
| `direction` | string \| null | Compass direction (zone mode only) |
| `bearing` | float \| null | Bearing in degrees (zone mode only) |
| `status` | string \| null | Incident status (e.g., "Out of control") |
| `size` | string \| null | Incident size (e.g., "500 ha") |
| `source` | string \| null | Data source agency (e.g., "NSW Rural Fire Service") |
| `updated` | string | ISO 8601 timestamp of last update |
| `warning_url` | string \| null | Exact, validated ABC warning link for this incident, or null when the source carried no safe link (issue #140) |

#### Severity Changed Event Additional Fields

The `abc_emergency_containment_severity_changed` event includes all standard fields plus:

> **Note:** `alert_level` is a compatibility value, not a measure of danger. `extreme`, `severe` and
> `moderate` are set from an official warning level. `minor` means only that the hazard is minor and no
> level is confirmed, and an empty value can be an extreme hazard with no confirmed level.

| Field | Type | Description |
|-------|------|-------------|
| `previous_alert_level` | string | Previous alert level (`"extreme"`, `"severe"`, `"moderate"`, `"minor"`) |
| `previous_alert_text` | string | Previous display text (`"Emergency Warning"`, `"Watch and Act"`, `"Advice"`, `""`) |
| `new_alert_level` | string | New alert level |
| `new_alert_text` | string | New display text |
| `escalated` | boolean | Compares the `alert_level` compatibility value only. It is not proof that danger or a confirmed warning level rose or fell: a change from untiered extreme to minor reports `true`, and the reverse reports `false` ([#296](https://github.com/troykelly/homeassistant-abcemergency/issues/296)) |

---

## Next Steps

- [Containment Safety Guide](containment-safety.md) - Containment sensors and events; its blueprints and acting examples are withdrawn
- [Notifications Guide](notifications.md) - Withdrawn notification guide
- [Scripts Guide](scripts.md) - Emergency scripts and sequences
- [Entities Reference](entities.md) - Complete entity documentation
- [Troubleshooting](troubleshooting.md) - Common issues and solutions

## Entry-scoped warning triggers and condition (#154)

The visual automation editor offers these choices for one ABC Emergency entry:

- **Warning area started covering this location** (`warning_entered`): an incident polygon starts covering the monitored location.
- **Warning escalated while covering this location** (`warning_escalated`): the event reports `escalated: true`. That is not proof of more danger or a higher confirmed level ([#296](https://github.com/troykelly/homeassistant-abcemergency/issues/296)).
- **Currently covered by a warning** (`currently_covered`): true while the latest snapshot shows a covering warning. It never fetches the feed. It raises an explicit error when the data is unavailable.

Each option takes a config entry and an optional hazard (`event_type`).

Decision: the minimum Home Assistant Core is the repository floor 2024.12.0 (set by #133), because the floor is already the supported minimum. Where that Core lacks the class-based trigger and condition API, the module does not import, nothing is registered, and this project offers no replacement: the blueprints are withdrawn.

---

## Stale Feed Detection (#144)

`sensor.*_last_successful_feed_check` is the UTC time of the last ABC
response this instance processed successfully. It is **not** an incident's
own `updated` time: a long-running warning's `updated` time can stay
unchanged for hours while checks keep succeeding, and a snapshot with no
active warning has no incident `updated` time at all. Use the feed-check
sensor, not `nearest_incident`, to detect that polling itself has stalled
(for example the ABC API is unreachable or returning errors).

The sensor is `unknown` before the first successful check. An automation
built on `as_timestamp()` must treat `unknown`/`unavailable` as "not yet
stale", never as overdue.

> **Caution:** Do not rely on this example to show that you are safe. A missing notification, or an `off`, `none` or `0` reading, can come from missing data, an old location or conflicting records. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_stale_feed_alert
    alias: "ABC Emergency - Stale Feed Check"
    description: "Warn when the ABC feed has not been checked successfully in a while"
    trigger:
      # True once the last successful feed check is more than 30 minutes old.
      # 'unknown' (no success yet) must never be read as stale.
      - platform: template
        value_template: >-
          {{ states('sensor.abc_emergency_home_last_successful_feed_check') not in ['unknown', 'unavailable']
             and (as_timestamp(now()) - as_timestamp(states('sensor.abc_emergency_home_last_successful_feed_check'))) > 1800 }}
      # A failed poll makes this sensor unavailable, so the template above
      # cannot read a value. Stay unavailable for 30 minutes to catch that.
      - platform: state
        entity_id: sensor.abc_emergency_home_last_successful_feed_check
        to: "unavailable"
        for: "00:30:00"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "ABC Emergency Feed Check Stale"
          message: >
            The ABC Emergency feed check (sensor.abc_emergency_home_last_successful_feed_check)
            has not succeeded in over 30 minutes. This is independent of any
            incident's own update time: a quiet period with no active
            incident looks the same here as an outage, so check the
            integration logs. Last successful check:
            {{ states('sensor.abc_emergency_home_last_successful_feed_check') }}
```
