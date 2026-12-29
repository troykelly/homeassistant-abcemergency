# Scripts Guide

Home Assistant script examples for ABC Emergency. **Do not use Emergency Briefing.**

Scripts are reusable sequences of actions that can be triggered by automations, buttons, voice commands, or the UI.

---

## Emergency Briefing Script

> [!WARNING]
> **Do not use Emergency Briefing.** Check official warnings and follow your
> local emergency services' instructions. The script can say “No active
> emergencies” even when a hazard covers a zone or person. The incident centre
> can be outside the search radius. Incomplete data can also hide a hazard.

If you copied this example, stop calling it from automations, voice routines
and dashboard buttons. Check for renamed copies too. Keep other warning
channels active. Updating the integration does not change your copies.
Track the [briefing fix](https://github.com/troykelly/homeassistant-abcemergency/issues/281).

The example has been withdrawn. To find copies, search your scripts for
`script.emergency_briefing`, the alias `Emergency Briefing` or the spoken line
“No active emergencies near your location.” A renamed or edited copy may not
match those words. Check what your routines actually call. Do not run the
script to test it.

---

## Evacuation Checklist Trigger

**Do not use Evacuation Checklist or copies.** Check official warnings and
follow your local emergency services’ instructions. You can be inside an
Emergency Warning polygon while the script says the emergency is hundreds
of kilometres away. Nearest Incident measures distance to an incident centre,
not the warning boundary. It may even refer to a different incident.

Disable the automation that calls `script.evacuation_checklist`. Check for
renamed copies, voice routines and the **Evacuate** button. The script gives
the same checklist regardless of the authority’s instructions. Do not run it
to test it. Keep other warning channels active. Updating the integration does
not change your copies.

---

## Family Location Check

**Do not use Family Location Check or copies.** The withdrawn script can send
“Clear” to the group while a person is inside a warning polygon. Person Active
Alert can be `off` when the incident centre is outside the configured radius.

Check for `family_location_check`, the notification title “Family Emergency Check”
and renamed copies. Stop calling this example from automations and dashboards.
Updating the integration does not change your copies. Check current warnings
from your emergency authority. See also the [withdrawn family sensor](advanced.md#family-safety-status-sensor).

---

## Emergency Mode Activation

**Disable copies of Emergency Mode On and Emergency Mode Off.** Check official warnings
and follow your local emergency services’ instructions. These scripts change
household settings, not the status of a warning.

- `script.emergency_mode_on` uses Nearest Incident. Even inside a warning
  polygon, it can announce a distance of hundreds of kilometres or send
  details of a different incident.
- `script.emergency_mode_off` restores lighting and announces a return to
  normal operations without checking for warnings. The old **All Clear**
  button calls this script. It cannot tell you whether the danger has passed.

Remove calls from automations, dashboard buttons and voice routines. Check for
renamed copies too. Keep other warning channels active. Updating the integration
does not change your copies.

---

## Fire Danger Day Preparation

Prepare for high fire danger days proactively.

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

**Do not use Generate Emergency Summary** (`script.emergency_summary`).
Check official warnings. If you adapted this script to a Person entry, it
can send “No active alerts near home” while the person is inside a warning
polygon. With a Zone or Person entry, the nearest incident in the message
may not be the warning covering that location. Stop calling copies and
check automations that send or share these summaries. Integration updates
do not change copied scripts.

---

## Pet Evacuation Reminder

Special reminder for pet owners during emergencies.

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

For situations where evacuation is not possible or advised.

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

**Disable Trigger Evacuation Checklist on Emergency**
(`abc_emergency_trigger_evacuation`). It calls the withdrawn
[Evacuation Checklist](#evacuation-checklist-trigger) when Emergency Warning
turns on. Check for renamed automations that call the script.

---

## Using Scripts with Voice Assistants

### Google Assistant / Alexa

**Do not use Emergency Briefing.** It can give a false all-clear.
Remove this call from existing routines. [Read the warning](#emergency-briefing-script).

Check for scripts exposed to Google Assistant or Alexa under a different name.

### With Assist

**Do not use Emergency Briefing.** Remove this call from existing intents.

Check for the `EmergencyBriefing` intent and any aliases.

---

## Script Dashboard Card

**Do not use Emergency Briefing.** It can give a false all-clear.
Remove the Briefing button from existing cards. [Read the warning](#emergency-briefing-script).

Remove the **Evacuate** button that runs the withdrawn
[Evacuation Checklist](#evacuation-checklist-trigger). The old **All Clear**
button only runs `script.emergency_mode_off`. It does not check whether a
warning has ended. Remove that button and check official warnings.

---

## Next Steps

- [Automations Guide](automations.md) - Trigger scripts from automations
- [Notifications Guide](notifications.md) - Notification options
- [Advanced Usage](advanced.md) - Complex integrations
