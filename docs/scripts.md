# Scripts Guide

> **This documentation has no tested way to send you a warning.** The integration shows warning
> data in Home Assistant and does not notify anyone by itself. Its blueprints and alert examples
> are withdrawn, so do not rely on it to tell you about a warning. Instead,
> follow your state or territory emergency service and its official warnings, and check
> [ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

Home Assistant script examples for ABC Emergency. Several are withdrawn; read the notice beside an example before you use it.

Scripts are reusable sequences of actions.

---

## Emergency Briefing Script

This script spoke a summary of emergency conditions.

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
script:
  emergency_briefing:
    alias: "Emergency Briefing"
    description: "Announce current emergency status"
    sequence:
      - choose:
          # Emergency Warning active
          - conditions:
              - condition: state
                entity_id: binary_sensor.abc_emergency_home_emergency_warning
                state: "on"
            sequence:
              - service: tts.google_translate_say
                target:
                  entity_id: media_player.living_room_speaker
                data:
                  message: >
                    Emergency Warning in effect.
                    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
                    at {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
                    is {{ states('sensor.abc_emergency_home_nearest_incident') }} kilometres
                    to the {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }}.
                    Total incidents nearby: {{ states('sensor.abc_emergency_home_nearby_incidents') }}.
                    You may need to act immediately.

          # Watch and Act active. Name notification_incident (official tier
          # first), never nearest_incident directly: the nearest incident of
          # any severity can be an untiered hazard, not the tiered one that
          # triggered this branch (issue #193).
          - conditions:
              - condition: state
                entity_id: binary_sensor.abc_emergency_home_watch_and_act
                state: "on"
            sequence:
              - service: tts.google_translate_say
                target:
                  entity_id: media_player.living_room_speaker
                data:
                  message: >
                    {% set i = state_attr('sensor.abc_emergency_home_nearest_incident', 'notification_incident') or {} %}
                    Watch and Act warning in effect.
                    {{ i.get('event_type') }}
                    is {{ i.get('distance_km') }} kilometres away.
                    Stay alert and prepare to take action.
                    Total incidents nearby: {{ states('sensor.abc_emergency_home_nearby_incidents') }}.

          # Untiered extreme hazard: a nearby incident is extreme with no official AWS tier.
          # Never announce "no active emergencies" here (issue #171).
          # Runs before Advice so a separate Advice incident cannot mask it with
          # "Stay informed". An extreme incident with an official tier, such as
          # Advice, does not match and keeps its own announcement below.
          - conditions:
              - condition: state
                entity_id: binary_sensor.abc_emergency_home_active_alert
                state: "on"
              - condition: state
                entity_id: sensor.abc_emergency_home_highest_hazard_severity
                state: "extreme"
              - condition: template
                value_template: >-
                  {{ (state_attr('sensor.abc_emergency_home_nearby_incidents', 'incidents') or [])
                     | selectattr('hazard_severity', 'eq', 'extreme')
                     | rejectattr('official_warning_tier') | list | count > 0 }}
            sequence:
              - service: tts.google_translate_say
                target:
                  entity_id: media_player.living_room_speaker
                data:
                  message: >
                    Urgent: an extreme hazard is active near your location, but no official
                    warning level has been confirmed. Check the source instructions now
                    and follow official advice from the issuing authority.

          # Advice active
          - conditions:
              - condition: state
                entity_id: binary_sensor.abc_emergency_home_advice
                state: "on"
            sequence:
              - service: tts.google_translate_say
                target:
                  entity_id: media_player.living_room_speaker
                data:
                  message: >
                    Emergency Advice in effect.
                    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
                    is {{ states('sensor.abc_emergency_home_nearest_incident') }} kilometres away.
                    Stay informed and monitor conditions.

          # Alert sensor unavailable: the state is unknown, never "no emergencies" (issue #190).
          - conditions:
              - condition: state
                entity_id: binary_sensor.abc_emergency_home_active_alert
                state:
                  - "unavailable"
                  - "unknown"
            sequence:
              - service: tts.google_translate_say
                target:
                  entity_id: media_player.living_room_speaker
                data:
                  message: >
                    Emergency status is unknown. The alert sensor is unavailable.
                    Check the ABC Emergency integration and official sources now.

        # No active alerts (alert sensor is off)
        default:
          - service: tts.google_translate_say
            target:
              entity_id: media_player.living_room_speaker
            data:
              message: >
                No active emergencies near your location.
                {{ states('sensor.abc_emergency_nsw_incidents_total') }} incidents are
                currently active across New South Wales.
```

---

## Evacuation Checklist Trigger

This example sent a checklist when an alert became active.

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
script:
  evacuation_checklist:
    alias: "Evacuation Checklist"
    description: "Trigger evacuation preparation checklist"
    sequence:
      # Turn on bright lights throughout the house
      - service: light.turn_on
        target:
          entity_id:
            - light.living_room
            - light.bedroom
            - light.hallway
            - light.garage
        data:
          brightness: 255
          color_temp_kelvin: 6500

      # Announce the checklist
      - service: tts.google_translate_say
        target:
          entity_id: media_player.living_room_speaker
        data:
          message: >
            Attention. Evacuation may be required.
            Emergency is {{ states('sensor.abc_emergency_home_nearest_incident') }} kilometres away.
            Beginning evacuation checklist.

      - delay: "00:00:05"

      # Send detailed checklist to phones
      - service: notify.family_group
        data:
          title: "EVACUATION CHECKLIST"
          message: |
            Emergency is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away.

            Immediate actions:
            [ ] Close all windows and doors
            [ ] Move cars to driveway, facing out
            [ ] Fill bathtubs and sinks with water
            [ ] Locate important documents

            Grab:
            [ ] Medications
            [ ] Phone chargers
            [ ] Cash/cards
            [ ] Pet supplies
            [ ] Emergency kit

            Before leaving:
            [ ] Turn off gas
            [ ] Unlock gates
            [ ] Inform neighbors
          data:
            priority: high

      - delay: "00:00:02"

      # Announce key items
      - service: tts.google_translate_say
        target:
          entity_id: media_player.living_room_speaker
        data:
          message: >
            Step 1. Close all windows and doors.
            Step 2. Move cars to driveway, facing out for quick exit.
            Step 3. Fill bathtubs with water.
            Step 4. Gather medications, documents, and emergency kit.
            Step 5. Put pets in carriers.
            Monitor ABC Emergency for updates.
```

---

## Family Location Check

This script announced the status of family members.

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
script:
  family_location_check:
    alias: "Family Location Check"
    description: "Check emergency status for all family members"
    sequence:
      - service: notify.family_group
        data:
          title: "Family Emergency Check"
          message: |
            Current emergency status for family:

            🏠 Home: {{ 'ALERT' if is_state('binary_sensor.abc_emergency_home_active_alert', 'on') else ('Clear' if is_state('binary_sensor.abc_emergency_home_active_alert', 'off') else 'Unknown') }}
            {% if is_state('binary_sensor.abc_emergency_home_active_alert', 'on') %}
            Nearest: {{ states('sensor.abc_emergency_home_nearest_incident') }}km
            {% endif %}

            👨 Dad: {{ 'ALERT' if is_state('binary_sensor.abc_emergency_dad_active_alert', 'on') else ('Clear' if is_state('binary_sensor.abc_emergency_dad_active_alert', 'off') else 'Unknown') }}
            {% if is_state('binary_sensor.abc_emergency_dad_active_alert', 'on') %}
            Nearest: {{ states('sensor.abc_emergency_dad_nearest_incident') }}km
            {% endif %}

            👩 Mum: {{ 'ALERT' if is_state('binary_sensor.abc_emergency_mum_active_alert', 'on') else ('Clear' if is_state('binary_sensor.abc_emergency_mum_active_alert', 'off') else 'Unknown') }}
            {% if is_state('binary_sensor.abc_emergency_mum_active_alert', 'on') %}
            Nearest: {{ states('sensor.abc_emergency_mum_nearest_incident') }}km
            {% endif %}

            Reply with your status.
```

---

## Emergency Mode Activation

This script switched a house into and out of an "emergency mode".

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
script:
  emergency_mode_on:
    alias: "Emergency Mode On"
    description: "Activate emergency mode for the house"
    sequence:
      # Set an input boolean to track mode
      - service: input_boolean.turn_on
        target:
          entity_id: input_boolean.emergency_mode

      # Flash exterior lights to alert neighbors
      - repeat:
          count: 3
          sequence:
            - service: light.turn_on
              target:
                entity_id: light.front_porch
              data:
                color_name: red
                brightness: 255
            - delay: "00:00:01"
            - service: light.turn_off
              target:
                entity_id: light.front_porch
            - delay: "00:00:01"

      # Leave exterior lights on red
      - service: light.turn_on
        target:
          entity_id:
            - light.front_porch
            - light.back_porch
        data:
          color_name: red
          brightness: 255

      # Interior lights bright white
      - service: light.turn_on
        target:
          entity_id:
            - light.living_room
            - light.kitchen
            - light.hallway
        data:
          brightness: 255
          color_temp_kelvin: 6500

      # Turn on all TVs to ABC
      - service: media_player.turn_on
        target:
          entity_id: media_player.living_room_tv

      # Announce
      - service: tts.google_translate_say
        target:
          entity_id: media_player.living_room_speaker
        data:
          message: >
            Emergency mode activated.
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
            detected {{ states('sensor.abc_emergency_home_nearest_incident') }} kilometres away.
            Check TV for updates.

      # Notify everyone
      - service: notify.family_group
        data:
          title: "EMERGENCY MODE ACTIVATED"
          message: >
            Home is now in emergency mode.
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away.
          data:
            priority: critical

  emergency_mode_off:
    alias: "Emergency Mode Off"
    description: "Deactivate emergency mode"
    sequence:
      - service: input_boolean.turn_off
        target:
          entity_id: input_boolean.emergency_mode

      # Restore normal lighting
      - service: light.turn_on
        target:
          entity_id:
            - light.front_porch
            - light.back_porch
        data:
          color_temp_kelvin: 3000
          brightness: 128

      - service: scene.turn_on
        target:
          entity_id: scene.evening_lighting

      # Announce all clear
      - service: tts.google_translate_say
        target:
          entity_id: media_player.living_room_speaker
        data:
          message: >
            Emergency mode deactivated. Returning to normal operations.

      - service: notify.family_group
        data:
          title: "Emergency Mode Off"
          message: "Home has returned to normal mode. Stay safe."
```

**Supporting input_boolean:**

```yaml
input_boolean:
  emergency_mode:
    name: Emergency Mode
    icon: mdi:alert-circle
```

---

## Fire Danger Day Preparation

Prepare for high fire danger days proactively.

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
script:
  fire_danger_prep:
    alias: "Fire Danger Day Preparation"
    description: "Prepare for high fire danger conditions"
    sequence:
      # Morning announcement
      - service: tts.google_translate_say
        target:
          entity_id: media_player.living_room_speaker
        data:
          message: >
            Good morning. Today is a high fire danger day.
            Currently {{ states('sensor.abc_emergency_nsw_bushfires') }} bushfires active in New South Wales.
            Remember to clear gutters, check your bushfire survival plan, and monitor conditions.

      # Send detailed checklist
      - service: notify.mobile_app_your_phone
        data:
          title: "Fire Danger Day Checklist"
          message: |
            High fire danger day - preparation checklist:

            Morning tasks:
            [ ] Check ABC Emergency for current incidents
            [ ] Clear any debris from gutters
            [ ] Move flammable items away from house
            [ ] Connect hoses and fill containers with water
            [ ] Ensure pets can be quickly secured

            Keep handy:
            [ ] Car keys and phones
            [ ] Important documents
            [ ] Medications

            Know your plan:
            [ ] Review evacuation routes
            [ ] Confirm meeting point with family
            [ ] Know when to leave (don't wait)

      # Set a reminder for evening
      - service: input_datetime.set_datetime
        target:
          entity_id: input_datetime.fire_danger_reminder
        data:
          time: "18:00:00"
```

---

## Emergency Info Summary

This script generated an emergency summary.

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
script:
  emergency_summary:
    alias: "Generate Emergency Summary"
    description: "Create a text summary of current emergency conditions"
    fields:
      notify_target:
        description: "Notification service to send summary to"
        example: "notify.mobile_app_your_phone"
    sequence:
      - service: "{{ notify_target }}"
        data:
          title: "Emergency Summary - {{ now().strftime('%H:%M %d/%m') }}"
          message: |
            === ABC EMERGENCY SUMMARY ===

            🏠 HOME STATUS
            {% if is_state('binary_sensor.abc_emergency_home_active_alert', 'on') %}
            ⚠️ ACTIVE ALERT
            Nearest: {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            Distance: {{ states('sensor.abc_emergency_home_nearest_incident') }}km {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }}
            Level: {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'alert_level') }}
            Type: {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
            {% elif is_state('binary_sensor.abc_emergency_home_active_alert', 'off') %}
            ✅ No active alerts near home
            {% else %}
            ❔ Alert status unknown: the alert sensor is unavailable (issue #190)
            {% endif %}

            📊 STATE OVERVIEW (NSW)
            Total Incidents: {{ states('sensor.abc_emergency_nsw_incidents_total') }}
            Bushfires: {{ states('sensor.abc_emergency_nsw_bushfires') }}
            Floods: {{ states('sensor.abc_emergency_nsw_floods') }}
            Storms: {{ states('sensor.abc_emergency_nsw_storms') }}
            Highest Level: {{ states('sensor.abc_emergency_nsw_highest_alert_level') }}

            🔗 More info: abc.net.au/emergency

            Generated: {{ now().strftime('%Y-%m-%d %H:%M:%S') }}
```

This call ran the script:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: script.emergency_summary
data:
  notify_target: notify.mobile_app_your_phone
```

---

## Pet Evacuation Reminder

Special reminder for pet owners. It is a manual checklist, not from an official warning.

```yaml
script:
  pet_evacuation_reminder:
    alias: "Pet Evacuation Reminder"
    description: "Remind about pet safety during evacuation"
    sequence:
      - service: notify.mobile_app_your_phone
        data:
          title: "PET EVACUATION REMINDER"
          message: |
            Don't forget your pets!

            🐕 Dogs:
            [ ] Leash and collar with ID
            [ ] Carrier or crate
            [ ] Food and water bowls
            [ ] Medications

            🐈 Cats:
            [ ] Secure carrier
            [ ] Litter tray and litter
            [ ] Food
            [ ] Medications

            🐦 Birds/Small Animals:
            [ ] Covered cage
            [ ] Food and water
            [ ] Towel for warmth

            🐴 Horses/Livestock:
            [ ] Open gates if you must leave them
            [ ] Remove rugs and halters if leaving
            [ ] Photograph and note identifying marks

            Never leave pets in vehicles!
          data:
            priority: high

      - service: tts.google_translate_say
        target:
          entity_id: media_player.living_room_speaker
        data:
          message: >
            Don't forget your pets during evacuation.
            Make sure all animals are secured in carriers or on leashes.
```

---

## Shelter in Place Mode

This script started shelter-in-place actions.

> **Withdrawn: do not install or copy this.** Its message tells people to wait for an all-clear from ABC Emergency, which this integration cannot give. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
script:
  shelter_in_place:
    alias: "Shelter in Place Mode"
    description: "Activate shelter in place procedures"
    sequence:
      - service: input_boolean.turn_on
        target:
          entity_id: input_boolean.shelter_in_place

      # Close all blinds/covers
      - service: cover.close_cover
        target:
          entity_id: all

      # Turn on all interior lights
      - service: light.turn_on
        target:
          entity_id: light.all_interior
        data:
          brightness: 255

      # Announcement
      - service: tts.google_translate_say
        target:
          entity_id: media_player.living_room_speaker
        data:
          message: >
            Shelter in place mode activated.
            Close all windows and doors.
            Block gaps under doors with wet towels.
            Turn off air conditioning.
            Move to an interior room away from windows.
            Monitor ABC Emergency for updates.

      - service: notify.family_group
        data:
          title: "SHELTER IN PLACE"
          message: |
            Shelter in place mode activated.

            Immediate actions:
            [ ] Close all windows and doors
            [ ] Block gaps with wet towels
            [ ] Turn off A/C and fans
            [ ] Go to interior room

            Stay away from:
            - Windows
            - External walls
            - Attics

            Monitor ABC Emergency for all-clear.
          data:
            priority: critical
```

---

## Using Scripts in Automations

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_trigger_evacuation
    alias: "Trigger Evacuation Checklist on Emergency"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        to: "on"
    action:
      - service: script.evacuation_checklist
```

---

## Using Scripts with Voice Assistants

### Google Assistant / Alexa

This configuration exposed the withdrawn briefing script to a voice assistant.

> **Withdrawn: do not install or copy this.** It runs the withdrawn Emergency Briefing script. It stays here so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
# In configuration.yaml, expose the script:
homeassistant:
  customize:
    script.emergency_briefing:
      google_assistant_type: script
      google_assistant_name: Emergency Briefing
```

### With Assist

> **Withdrawn: do not install or copy this.** It runs the withdrawn Emergency Briefing script. It stays here so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
intent_script:
  EmergencyBriefing:
    speech:
      text: "Getting emergency briefing"
    action:
      - service: script.emergency_briefing
```

---

## Script Dashboard Card

This card ran the withdrawn scripts:

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
type: vertical-stack
cards:
  - type: markdown
    content: |
      ## Emergency Scripts
      Tap to activate emergency procedures
  - type: horizontal-stack
    cards:
      - type: button
        entity: script.emergency_briefing
        name: Briefing
        icon: mdi:bullhorn
        tap_action:
          action: call-service
          service: script.emergency_briefing
      - type: button
        entity: script.evacuation_checklist
        name: Evacuate
        icon: mdi:exit-run
        tap_action:
          action: call-service
          service: script.evacuation_checklist
  - type: horizontal-stack
    cards:
      - type: button
        entity: script.emergency_mode_on
        name: Emergency On
        icon: mdi:alert
        tap_action:
          action: call-service
          service: script.emergency_mode_on
      - type: button
        entity: script.emergency_mode_off
        name: All Clear
        icon: mdi:check-circle
        tap_action:
          action: call-service
          service: script.emergency_mode_off
```

---

## Next Steps

- [Automations Guide](automations.md) - Trigger scripts from automations
- [Notifications Guide](notifications.md) - Notification options
- [Advanced Usage](advanced.md) - Complex integrations
