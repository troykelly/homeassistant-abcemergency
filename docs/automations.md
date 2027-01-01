# Automations Guide

Ready-to-use Home Assistant automations for ABC Emergency alerts.

<p align="center">
  <a href="https://my.home-assistant.io/redirect/automations/"><img src="https://my.home-assistant.io/badges/automations.svg" alt="View Automations"></a>
  <a href="https://my.home-assistant.io/redirect/blueprints/"><img src="https://my.home-assistant.io/badges/blueprints.svg" alt="View Blueprints"></a>
</p>

> **Note:** All examples use placeholder entity names like `abc_emergency_home_*`. Replace `home` with your configured instance name.

---

## Importable Blueprints

Import these ready-to-use blueprints with one click:

### Proximity Blueprints

> **Tiered Notifications: re-import it.** Copies imported before the #286 fix can stay silent when a different warning at the same tier is selected or a warning starts covering your monitored location. Updating the integration does not update an imported blueprint. After a complete check, the current blueprint can announce a second warning even if the selected warning does not change. Do not rely on it as your only alert. See the [Tiered Notifications limits](#tiered-notifications-by-warning-level).

| Blueprint | Description | Import |
|-----------|-------------|--------|
| **Basic Alert** | Simple notification for any alert | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_basic_alert.yaml) |
| **Tiered Notifications** | Different priorities by warning level; [not a per-warning alert](#tiered-notifications-by-warning-level) | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_tiered_notifications.yaml) |
| **Distance Escalation** | Alerts as incidents approach (30km, 15km, 5km) | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_distance_escalation.yaml) |
| **TTS Announcement** | Announce on smart speakers | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_tts_announcement.yaml) |
| **Light Alert** | Flash/color lights based on alert level | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_light_alert.yaml) |
| **Family Safety** | Monitor alerts near family members | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_family_safety.yaml) |

### Containment Safety Blueprints

These blueprints use containment sensors. Keep official warnings enabled.

> **Inside Emergency Warning:** Do not rely on its button to identify the warning. If the feed link is missing or rejected, this blueprint can build a link from the incident ID or open the ABC Emergency homepage. Check official warnings directly for your location. This also applies to existing imports, even if you renamed the automation.

See the **[Containment Safety Guide](containment-safety.md)** for comprehensive documentation.

| Blueprint | Description | Import |
|-----------|-------------|--------|
| **Entered Zone Alert** | Notify when entering any emergency zone | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_entered_zone.yaml) |
| **Exited Zone Alert** | Notify when leaving an emergency zone | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_exited_zone.yaml) |
| **Severity Escalation** | Critical alert when emergency escalates while inside | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_severity_escalation.yaml) |
| **Inside Emergency Warning** | Maximum urgency when inside red-level zone | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_inside_emergency_warning.yaml) |
| **Family Member Inside Zone** | Alert family when someone enters a zone | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_family_inside_zone.yaml) |
| **Periodic Zone Reminder** | Recurring alerts while inside a zone | [![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftroykelly%2Fhomeassistant-abcemergency%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fabc_emergency_periodic_zone_reminder.yaml) |

---

## Basic Alert Notification

**Do not use the Basic Alert YAML previously shown here.** It can name an
unrelated incident and miss a second warning at the same tier. Check official warnings for your location. A distant incident centre does not mean you are
outside the warning polygon.

Search for `abc_emergency_basic_alert` or `ABC Emergency - Basic Alert`.
Disable copies that use the Advice sensor to send the headline directly from
Nearest Incident. Updates do not change copies. This withdrawal concerns the
copied YAML, not the similarly named blueprint.

---

## Tiered Notifications by Warning Level

Send different notification priorities based on the warning level.

> **Re-import this blueprint.** Updating the integration does not update an imported blueprint. Copies imported before the [#286](https://github.com/troykelly/homeassistant-abcemergency/issues/286) fix watch only the tier: they can stay silent when another warning at the same tier replaces the selected warning, or when a warning starts covering the monitored location without a tier change. After a total outage they can notify again for the same warning without a new `notice_id`, and after a partial report they can send Watch and Act and then repeat the Emergency Warning. To re-import, open the blueprint under **Settings → Automations & scenes → Blueprints**, choose **Re-import blueprint**, then reload automations. Your automation settings stay as they are.

The current blueprint can announce a new nearby or covering warning even when another warning stays selected. Secondary warnings require a complete check. A repeat check does not repeat the warning, and no all-clear is ever sent. The selected record still gets a new `notice_id` for a new warning, a tier change, or when its area starts covering the location. Older integrations supply only the selected record; before v0.4.56, the blueprint uses changes to its tier. Each message describes the warning from the update that triggered it, so a queued message does not describe a later warning.

The current blueprint keeps no new automation traces by default, because traces can expose warning details linked to a Person entry. Re-import to get this default. A per-automation YAML setting takes precedence. See [Automation traces](recorder-history.md#automation-traces) for overrides, old traces and troubleshooting limits.

Limits of the current blueprint:

- **Restart and reload.** Each automation records its own successful calls to the mobile app action. Home Assistant keeps up to 4,096 receipts in memory. A restart, integration reload, or receipt eviction can cause a repeat.
- **Lower levels.** A lower notification is not confirmation that danger has eased. Check the issuing authority’s current instructions.
- **Burst policy.** The automation tries the selected warning first. Each complete check can offer up to ten other warnings that this automation has not sent. The batch prioritizes higher tiers, with one place reserved for the least recently tried warning across all tiers. Within a tier, untried warnings take precedence over retries. If warnings keep arriving faster than the batch can handle them, some transient warnings can end before their turn. Partial checks do not replay secondary warnings. Long headlines are shortened. Home Assistant keeps at most ten runs and logs excess runs as dropped.
- **Action failures.** An action error does not count as a successful call. The automation continues with the other records after a recoverable Home Assistant error. A later sensor change can retry an unconfirmed warning that still applies. If the integration cannot provide the receipt action when it publishes the sensor, the blueprint uses selected-only notices.
- **Turned off.** A later update can announce a warning that still applies if this automation missed its earlier run. The blueprint does not replay ended warnings. Check official warnings when you turn the automation on.
- **Delivery.** A sent notification is not a delivered one. Identity relies on the source ID; a warning reissued under the same ID at the same level and coverage is not sent again ([#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282)).

Already imported it? In Home Assistant, open **Settings → Automations & scenes → Blueprints** and look for **ABC Emergency - Tiered Notifications**. An automation made from it may have a different name; in its YAML, look for a `use_blueprint.path` ending in `abc_emergency_tiered_notifications.yaml`.

Keep your other warnings enabled and follow official emergency warnings. This blueprint is supplemental and does not guarantee delivery. Silence does not mean there are no warnings.

The messages describe the selected `notification_incident` or a secondary warning, not necessarily the nearest incident. Re-import the blueprint after updating the integration: older copies may miss secondary warnings.

`notification_incident` also carries `warning_url` from the selected record. The integration checks the ABC host and `/emergency/warning/<id>` path format. It does not verify that the page matches the incident or that the warning is current. Check the area, headline and issuing authority before acting. Tiered Notifications omits `Open ABC warning` when `warning_url` is missing or rejected. This differs from the Inside Emergency Warning blueprint ([#140](https://github.com/troykelly/homeassistant-abcemergency/issues/140)):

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

Increase urgency as an incident gets closer.

The current **Distance Escalation** blueprint keeps no new automation traces
by default. Numeric threshold traces can link a Person entry to the previous
and current incident distances and directions. Re-import the blueprint and
reload automations; an integration update does not replace imported copies.
An automation's own `trace` setting takes precedence. The standalone YAML
examples below do not inherit the blueprint setting. See
[Automation traces](recorder-history.md#automation-traces) for overrides.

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

The **Family Safety** blueprint now stores no new automation traces by default.
Traces can reveal a family member's distance from an incident. Re-import the
blueprint and reload automations to get this default. An automation's own
`trace` setting takes precedence. This change does not erase old traces.
See [Automation traces](recorder-history.md#automation-traces) for details.

**Family Member Inside Zone** also keeps no new traces by default. A trace can
link a person to a warning area through the Inside Emergency Zone sensor's
incident IDs and headlines. Re-import `abc_emergency_family_inside_zone.yaml`
and reload automations. Check each automation for a `trace` override. The new
default does not delete old traces or hide the message on a recipient's device.
See [containment troubleshooting](containment-safety.md#automations-not-triggering).

**Do not use Dad Near Emergency or copies.** Check official warnings for the
person's location. The message can name an unrelated incident because Nearest
Incident selects by distance, not coverage. From v0.4.158 Person Active Alert
also turns on inside a warning polygon with a distant centre, so old copies can
send more of these wrong messages.

Search your automations for `abc_emergency_dad_alert`, `Dad Near Emergency`
or `Family Member Near Emergency`. Disable copies that use Person Active Alert
to send Nearest Incident details. Updates do not change your automations.

The separate example below listens for the Emergency Warning sensor turning
on. It does not report untiered hazards or a second warning while the sensor
stays on. Silence does not mean anyone is safe.

```yaml
automation:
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

**Do not use Quiet Hours Aware.** Check official warnings. This automation can
suppress Advice overnight and then miss an escalation to Emergency Warning:
Advice stays on, so the trigger does not fire again. When the automation does
run it can name an unrelated incident.

Disable copies of `abc_emergency_quiet_hours` that trigger on Advice and send
the nearest headline. Updates do not change copies.

---

## TTS Announcements

**Do not use the Google or Alexa TTS Announcement examples.** Check official warnings.
A warning can cover your location while the speaker describes an unrelated
incident. Another warning while Watch and Act stays on can go unannounced.

Disable copies of `abc_emergency_tts_google` and `abc_emergency_tts_alexa`
that announce Nearest Incident details. Updates do not change copies.

---

## Smart Light Alerts

**Do not use the Light Alert blueprint or older Warning Level Light Color
copies to track a Person.** They can switch off after the person enters a
warning polygon or loses GPS. Re-importing the blueprint does not fix this.
Check official warnings.

For the **Warning Level Light Color YAML below**, replace `REPLACE_LOCATION_SOURCE`
with the exact `person.*` entity ID tracked by the entry, or `fixed_zone`
only for a fixed Zone. The placeholder blocks switch-off. A wrong choice can
allow a false clear. The example skips switch-off if the person is unavailable,
has no coordinates or has updated since the level changed, even for unrelated
updates. It cannot detect unreported or later moves. It disables stored traces
for this automation, not old traces or Recorder history.

The Light Alert blueprint and the pulsing example below alternate bright and
dimmer red without turning the light off. If a run is interrupted after an on
command succeeds, the last commanded setting can remain. The pulse requires
brightness control, and red requires color control: a dimmable white light can
pulse without changing color, while an on/off-only light stays steadily on.
Device behavior and availability vary; this cannot keep a light lit through
power loss, failed commands, or other automations changing it.

The blueprint and warning-level example check that the same `none` transition
still holds after a short pause and that the emergency warning sensor is `off`
before turning a light off. Use Highest Alert Level and Emergency Warning
from the **same ABC Emergency entry**. Both must have the same registered
entry for the off command. This blocks a false clear if one ID moves to
another entry. It does not verify sensor roles, detect both IDs moving to
another location or check a person's live position. Check both IDs after
renaming or replacing sensors. Other light commands do not check ownership.
A new warning or confirmed clear can supersede a running pulse; if the emergency
binary sensor starts a pulse before the level sensor reports `extreme`, the
level change can replace that pulse with steady red. Attribute-only updates do
not interrupt a pulse. An automation that stops or cannot confirm a clear may
leave the previous light setting in place. Do not use a light as proof of safety.

Existing Home Assistant installations keep their local blueprint copy. Re-import
the updated blueprint to overwrite that copy, then reload automations. For
automations or scripts copied from the examples, update their YAML and reload
them separately.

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
            - service: light.turn_on
              target:
                entity_id: light.living_room
              data:
                color_name: red
                brightness: 128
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
    trace:
      stored_traces: 0
    mode: restart
    trigger:
      - platform: state
        entity_id: sensor.abc_emergency_home_highest_alert_level
        to: ["extreme", "severe", "moderate", "none"]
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
              - delay:
                  milliseconds: 100
              - condition: template
                value_template: >-
                  {% set entry = config_entry_id(trigger.entity_id) %}
                  {% set warning = 'binary_sensor.abc_emergency_home_emergency_warning' %}
                  {% set source = 'REPLACE_LOCATION_SOURCE' %}
                  {{ (source == 'fixed_zone' or
                      (source.startswith('person.') and has_value(source) and
                       state_attr(source, 'latitude') is number and
                       state_attr(source, 'longitude') is number and
                       states[source].last_updated < trigger.to_state.last_changed)) and
                     entry is not none and config_entry_id(warning) == entry and
                     is_state(warning, 'off') and is_state(trigger.entity_id, 'none') and
                     states[trigger.entity_id].last_changed == trigger.to_state.last_changed }}
              - service: light.turn_off
                target:
                  entity_id: light.status_lamp
        # No default: minor/unknown/unavailable never imply all-clear.
```

---

## Bushfire-Specific Alerts

Alert specifically for bushfire incidents.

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

**Disable copies of ABC Emergency - Activate Siren** (`abc_emergency_siren`).
If the automation is running, check the switch after disabling it. Stopping
the automation during its 30-second delay can leave the siren on because
Home Assistant never sends the command to switch off. Follow the device’s
instructions and check official warnings. Updates do not change copies.

The withdrawn example can stay silent overnight even when an Emergency
Warning covers the location. The nearest incident centre can be far away.
An unrelated incident within 5 km can make the same warning sound the alarm.

---

## All-Clear Notification

**Disable all copies of ABC Emergency - All Clear** (`abc_emergency_all_clear`),
including the version that asks for a person ID or `fixed_zone`. Check official warnings.
Integration updates do not change your copies.

The withdrawn automation can send “No active emergencies near your location”
even after the integration has detected a new warning area covering a fixed
Zone. If another refresh starts during the delay, all four sensors can still
show the previous result while Home Assistant saves incident history. The
100 ms delay and location checks do not guarantee an all-clear. Older copies
can also miss a person moving into a warning area or losing GPS.

---

## Multi-Zone Monitoring

**Disable copies of ABC Emergency - Multi-Zone Summary**
(`abc_emergency_multi_zone_summary`). Integration updates do not change your copy.

The withdrawn **Morning Emergency Summary** could say `0 nearby` for a location
inside an Emergency Warning polygon. The nearby count uses distance to the
incident centre, not the boundary. If you used a Person entry, the summary
could also stay silent while the person was inside the polygon. Check official warnings
for each location. Neither zero nor silence means it is safe.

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

Use this as a starting point for custom automations:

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

**Do not use ABC Emergency - Severe Hazard, No Official Tier**
(`abc_emergency_untiered_extreme`). Disable copies. Check official warnings.

This example can stay silent when a warning polygon covers your location but
its centre is outside the configured radius. It can also say “no official
warning level is confirmed” while a separate Emergency Warning covers the
same location. Home Assistant can update the sensors at different times.
Neither silence nor that message rules out danger. Updating the integration
does not change automations you copied.

---

## Containment-Based Automations

When you're not just *near* an emergency, but actually **inside** the warning zone, that's a fundamentally different situation requiring different responses. The integration detects when your location is inside emergency polygon boundaries.

> **Important:** For comprehensive containment documentation, blueprints, and safety automations, see the **[Containment Safety Guide](containment-safety.md)**.

> **Note:** Containment detection is only available for Zone and Person modes, not State mode.

### Critical Alert: Inside Emergency Warning Zone

Unlike the imported blueprint, this YAML example omits the button when `warning_url` is empty. The alert still fires. Updating the integration does not replace an imported blueprint or a copied automation.

This automation fires when the Emergency Warning containment sensor turns on. Check the official warning for protective actions; the automation does not infer evacuation or shelter instructions.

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

Use event-based triggers for more precise control over when you enter or exit zones:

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

Only trigger for specific warning levels:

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

Different alerts for nearby incidents vs being inside the zone:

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

Monitor when a tracked family member enters an emergency zone:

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

Use `abc_emergency_inside_polygon` for periodic reminders. For a Person during
an incomplete update, Inside can stay on for a retained warning even when the
latest GPS fix is outside its polygon. That warning no longer sends a reminder
at that fix. **Silence is not an exit or an all-clear.** Check official warnings.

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

Get notified when the severity level of an incident **changes** while you're inside its polygon. This is critical for situations where an Advice level warning escalates to Watch and Act or Emergency Warning.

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

Handle all containment transitions in a single automation:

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

The integration fires Home Assistant events when **new incidents** are detected. This enables real-time alerting for each individual incident as it appears, rather than relying on sensor state changes.

### Why Use Events?

- **Per-incident notifications** - Get alerted for each new incident, not just when counts change
- **Rich incident data** - Event payload contains all incident details for use in templates
- **Type-specific triggers** - Trigger only on bushfires, floods, storms, etc.
- **Instance awareness** - Event data identifies which integration instance detected the incident

### Basic New Incident Alert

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

Trigger automations only for specific incident types:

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

If you have multiple integration instances (e.g., home, office, beach house), filter events by instance:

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

Only alert for incidents within a certain distance. A person entry's event gives
[no distance](activity-timeline.md#location-privacy), so this example's condition passes all of them. It
says `NEARBY` only when the event gives a distance:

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

Only trigger for serious warnings:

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

#### Person event interruptions

If a Home Assistant event listener changes or loses the person's location while
events are being sent, the integration stops sending events from that poll,
even if the fix returns immediately. An event already sent, such as the first
polygon exit, is not withdrawn. Home Assistant may still run other listeners
for that event. A generic new-incident event can be sent without its
type-specific companion; the integration does not replay that pair on recovery.

Later incident IDs that had not been sent and unsent containment changes can
be reported on the next verified poll, if that poll still confirms them.
On a partial feed, an old retained polygon cannot by itself reverse an exit
that was already sent. Do not treat a missing event as proof of safety or
assume a location change detected after dispatch can undo an automation action.
If a `notice_id` was already published before dispatch stopped, the number is
not reused; the notification sensor can skip a number on recovery.
A fresh report that puts the person back inside a polygon whose exit was
already sent can receive a new `notice_id` when selected. An unsent exit does
not reset the coverage notice for that polygon.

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
| `updated` | string \| null | ISO 8601 timestamp of the source's last update, or null when the source gave no usable time (missing, malformed, without a time zone, or implausibly far in the future). Null means the age is unknown, not current; guard templates, for example `as_timestamp(trigger.event.data.updated, default=none)` |
| `notice_effective` | string \| null | When the notice takes effect according to the source, in the `updated` format. **Not when the hazard starts.** Do not delay or silence an alert because of it. Null when unusable, and always null for a person entry. See [Notice times](entities.md#notice-times) |
| `notice_sent` | string \| null | When the source sent the notice, in the `updated` format. Null when unusable, and always null for a person entry |
| `warning_url` | string \| null | ABC link from the record, checked for host and path format only, or null when missing or rejected (issue #140) |

#### Severity Changed Event Additional Fields

The `abc_emergency_containment_severity_changed` event includes all standard fields plus:

| Field | Type | Description |
|-------|------|-------------|
| `previous_alert_level` | string | Previous alert level (`"extreme"`, `"severe"`, `"moderate"`, `"minor"`) |
| `previous_alert_text` | string | Previous display text (`"Emergency Warning"`, `"Watch and Act"`, `"Advice"`, `""`) |
| `new_alert_level` | string | New alert level |
| `new_alert_text` | string | New display text |
| `escalated` | boolean | `true` if severity increased, `false` if decreased |

---

## Next Steps

- [Containment Safety Guide](containment-safety.md) - **Critical:** In-depth containment detection and safety automations
- [Notifications Guide](notifications.md) - Detailed notification setup
- [Scripts Guide](scripts.md) - Emergency scripts and sequences
- [Entities Reference](entities.md) - Complete entity documentation
- [Troubleshooting](troubleshooting.md) - Common issues and solutions

## Entry-scoped warning triggers and condition (#154)

The visual automation editor offers these choices for one ABC Emergency entry:

- **Warning area started covering this location** (`warning_entered`): an incident polygon starts covering the monitored location.
- **Warning escalated while covering this location** (`warning_escalated`): a covering warning moves to a higher alert level.
- **Currently covered by a warning** (`currently_covered`): true while the latest snapshot shows a covering warning. It never fetches the feed. It raises an explicit error when the data is unavailable.

After changing entry data or options, **Currently covered** treats the old
snapshot as unavailable, even if you undo the change. Neither the condition
nor its negation passes during that gap. Wait for the entry to reload and
publish a new snapshot. Actions skipped during reload do not replay.

A Zone poll that detects changed settings before publishing containment
fails rather than reporting entry, escalation or exit for the old location.
This does not cancel a dispatch already underway. A new-incident event may
already have fired before the integration finishes saving its history.

For a Zone or Person, the last published result can still say no warning
covers the location. Once the first state response or error arrives, neither
**Currently covered** nor its negation passes on that earlier miss while
other states are outstanding or new polygons are being prepared. This applies
even with a hazard filter. Before any response or error, the previous check
still applies. During a history save, the earlier miss is withheld if the
incoming poll shows a matching area or is incomplete.
An existing published match still counts. Actions skipped here do not replay.
Use the covering-area trigger rather than filtering a new-incident event to
detect entry into a warning area.

Each option takes a config entry and an optional hazard (`event_type`).
Omit the hazard or use an empty string (`""`) to match all hazards for that
entry. Other values must match exactly, including case and spaces. A space
is not an empty string. An incorrect filter can silence warnings.

**Before upgrading**, check automations with `event_type: ""` in these three
options. They previously matched only an empty hazard. Actions may now start
running, and a negated condition may stop passing. Disable the automation if
you do not want it to run. Set a specific hazard if you only want one type.

For simultaneous warnings use `queued` mode if actions must run in order.
The default `single` mode can skip actions. Queues have a limit and do not
survive a restart. In an action, `trigger.incident_id` and `trigger.headline`
refer to the warning that caused that run.

**Do not use this condition to declare an all-clear or to suppress a warning.**
It checks the last published result, not the person's position right now.
A warning area can expand over a stationary person. A source can also send an
older warning area after a newer one. An exit does not prove the danger ended.

Use a Zone or Person entry. A State entry has no point to test. If a poll
failed or the snapshot has no location, the condition reports an error.
Otherwise a matching warning covering the polled position still counts, even
if a Person tracker has since stopped reporting. That is not proof of current
coverage.

**Zone and Person automation change:** If reports share an ID, more than one
hazard can pass this condition even though Inside lists only one. For example,
a Flood condition can pass while Inside lists a bushfire with a higher tier
from this or an earlier update. The flood polygon must itself cover the
polled position. Do not use the bushfire's tier, headline or link for the
flood. This does not create another entry or escalation event.

For a Person, Inside can stay on during an incomplete update for an earlier
polygon that no longer covers the polled position. That polygon alone no
longer passes this condition. Review actions that depend on this condition:
they may start or stop running. A missing match on a partial update never
confirms an exit.

If there is no match, an incomplete feed or a Person location that no longer
matches the accepted poll also causes an error. This can happen after a small
move, a tracker change or a location update at the same coordinates. Wait for
a successful check at the new position. During an error, neither this condition
nor a simple `not` around it passes. Home Assistant may log the error.

Zone containment events use the new result. Entity states can still lag these
events. A generic `abc_emergency_new_incident` event can arrive before the new
result. Delayed actions can read a later poll.

Decision: the minimum Home Assistant Core is the repository floor 2024.12.0 (set by #133), because the floor is already the supported minimum. Where that Core lacks the class-based trigger and condition API, the module does not import, nothing is registered, and the blueprints remain the fallback.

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
