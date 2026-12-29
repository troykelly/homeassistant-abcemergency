# Changelog

All notable changes to ABC Emergency for Home Assistant.

The format is based on [Keep a Changelog](https://keepachangelog.com/), and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Safety advisory

- **Check copied automations that use a count sensor.** Two changes affect them ([#477](https://github.com/troykelly/homeassistant-abcemergency/issues/477)). First, for Zone and Person entries, Emergency Warnings, Watch and Acts, Advices, Bushfires, Floods and Storms now also count a warning whose area covers the location while its centre is outside your radius, so automations that use them can run more often. Nearby Incidents does not change: it still counts and lists only incidents whose centre is inside your radius, so a covering warning is in the Emergency Warnings list but not in the Nearby Incidents list. Second, all eight count sensors, for every entry type, now read `unknown` instead of `0` after an incomplete check. A trigger on an exact change from `"0"` to `"1"` can miss a warning that follows such a check, because the count goes from `unknown` straight to `1`. Change it to a `numeric_state` trigger with `above: 0`, which runs when the count goes above 0 from any state. Templates that use `int(0)` still read `unknown` as `0`, that is as no warnings, while nothing was confirmed: test for `unknown` first. Updates do not change copies. See [When a count reads unknown](docs/entities.md#when-a-count-reads-unknown).
- **Re-import ABC Emergency - Tiered Notifications.** It now sends a notification when a second warning replaces the first at the same level, or when a warning starts covering your location. A repeat check, a failed or partial check and recovery after an outage send nothing new. Updating the integration does not update an imported blueprint: copies imported earlier still miss these warnings. Re-import it under **Settings → Automations & scenes → Blueprints**, then reload automations; your automation settings stay as they are. It still describes one selected warning at a time, so a second warning that starts while another stays selected is not sent until it is selected. After Home Assistant starts it sends the selected warning once again. Keep other warnings enabled. See [Tiered Notifications limits](docs/automations.md#tiered-notifications-by-warning-level) ([#286](https://github.com/troykelly/homeassistant-abcemergency/issues/286)).
- **Check copied automations that wait for a Person count to change from exactly `"0"` to `"1"`.** Outside Australia, the eight Person count sensors now show `unknown` instead of `0`. Such a trigger can miss a warning that is active when the person comes back. Change it to a `numeric_state` trigger with `above: 0`. Templates that use `int(0)` still treat `unknown` as no warnings. Updates do not change copies. See [Counts for a Person outside Australia](docs/entities.md#counts-for-a-person-outside-australia) ([#287](https://github.com/troykelly/homeassistant-abcemergency/issues/287)).
- **Copy the Nearest Incident, Active Bushfires and Nearby Incidents cards and the incident list examples again.** Updates to the integration do not change copies in your dashboards or automations ([#292](https://github.com/troykelly/homeassistant-abcemergency/issues/292)). Old copies of the [example dashboard](examples/dashboard_emergency_map.yaml) can say "No nearby incidents detected" while the status is not known, for example after an incomplete check, or when an incident is 0.0 km away or its area covers the location. Old copies of the [entities examples](docs/entities.md#using-incidents-list-in-messages) can send "0 incidents nearby" or an empty list, and the [troubleshooting example](docs/troubleshooting.md#template-errors-in-notifications) can say "No active incidents", in the same cases. The new cards say "Status not known" when the last check is incomplete or out of date, name an entity they cannot find, and list the areas that cover the checked location first. Add the new "Complete check" row from the [incident summary card](examples/cards/incident_summary_card.yaml) to your copies.
- **Update your copies of the example Alert Status card, the Overview dashboard status card and the AppDaemon example.** Highest Hazard Severity now includes hazards that cover the location. Old copies read only nearby incidents, so they can say no official warning level is confirmed when a covering warning has one. Copy the `inside_emergency_zone` line from the current [card](examples/cards/alert_status_card.yaml) ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- **Before updating, disable old copies of [Emergency Briefing](docs/scripts.md#emergency-briefing-script), Dad Near Emergency and Family Member Near Emergency.** Person Active Alert and Highest Hazard Severity now react in more cases. Copies that run when they change can say “No active emergencies” or name an unrelated incident while a warning covers the person. Updates do not change copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278), [#281](https://github.com/troykelly/homeassistant-abcemergency/issues/281)).
- Disable copies of [ABC Emergency - Activate Siren](docs/automations.md#sirenalarm-activation) and [Siren for Emergency Warning Containment](docs/containment-safety.md#siren-activation). Check the switch afterwards: interrupting either delay can leave the siren on. The first example can miss a covering Emergency Warning overnight. Check official warnings. Updates do not change copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Disable copies of Dad Entered Emergency Zone. The [withdrawn automation](docs/containment-safety.md#alert-family-when-member-enters-zone) can identify the wrong person or miss a warning after a rename. Check recipients and official warnings. Updates do not change copies ([#154](https://github.com/troykelly/homeassistant-abcemergency/issues/154)).
- Disable copies of [Bushfire Risk Level](docs/advanced.md#bushfire-risk-level-sensor). It can show Low while a bushfire Emergency Warning covers your location. Check official warnings and review dependent automations. Updates do not change copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Disable copies of IFTTT Emergency Alert and Pushover Emergency. The [withdrawn automations](docs/advanced.md#integration-with-external-services) can send an unrelated headline and miss a replacement Emergency Warning. Check official warnings. Updates do not change copies ([#286](https://github.com/troykelly/homeassistant-abcemergency/issues/286)).
- Disable copies of Emergency Mode with Confirmation. The [withdrawn prompt](docs/advanced.md#automation-safety) can miss a replacement warning and has no built-in response handler. Check local `ACTIVATE_EMERGENCY` automations and official warnings. Updates do not change copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278), [#286](https://github.com/troykelly/homeassistant-abcemergency/issues/286)).
- Disable copies of Emergency Mode On and Emergency Mode Off. The [withdrawn scripts](docs/scripts.md#emergency-mode-activation) can describe an unrelated incident or announce a return to normal operations while a warning still covers the location. Remove the old All Clear button and check official warnings. Updates do not change copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Disable copies of Evacuation Checklist and its automation (`abc_emergency_trigger_evacuation`). The [withdrawn script](docs/scripts.md#evacuation-checklist-trigger) can say the emergency is hundreds of kilometres away while you are inside the warning polygon. Remove its Evacuate button. Check official warnings. Updates do not change copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Disable copies of [Rate Limited Notification and Rate Limited v2](docs/notifications.md#rate-limiting). Both can miss the first Emergency Warning and a replacement warning. Check official warnings. Updates do not change copies ([#286](https://github.com/troykelly/homeassistant-abcemergency/issues/286)).
- Disable copies of ABC Emergency - Multi-Zone Summary (`abc_emergency_multi_zone_summary`). The [morning summary](docs/automations.md#multi-zone-monitoring) can say `0 nearby` inside an Emergency Warning polygon or stay silent for a Person. Check official warnings for each location. Updates do not change copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Do not use Light Alert or older Warning Level Light Color copies to track a Person. They can switch off after polygon entry or GPS loss. The [revised YAML example](docs/automations.md#smart-light-alerts) requires the tracked person ID or an explicit fixed Zone choice. Re-importing the blueprint only adds an entry check: older copies could switch off if another entry took over the level sensor ID. Reload automations after updating. A dark light does not mean safe ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Disable all copies of ABC Emergency - All Clear (`abc_emergency_all_clear`), including the [withdrawn revision](docs/automations.md#all-clear-notification) with location checks. It can send an all-clear while a new warning covering a fixed Zone waits for publication. Older copies can miss a person entering a warning area or losing GPS. Check official warnings. Updates do not change copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Stop using the Nearest Incident Summary Sensor, Emergency Status Card and Emergency Info Summary (`script.emergency_summary`). When adapted to Person entries they can report no alerts inside a warning polygon. Check official warnings. Updates do not change copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Disable copies of Severe Hazard, No Official Tier (`abc_emergency_untiered_extreme`). It can miss a covering hazard or say no level is confirmed while a separate Emergency Warning covers the location. Check official warnings. Updates do not change copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Disable copies of Quiet Hours Aware, TTS Announcement, ABC Emergency Warning Alert and the [notification examples](docs/notifications.md#basic-notification) (including `emergency_notify_` scripts) that describe warnings using direct Nearest Incident fields. They can miss an escalation or send unrelated or missing details. Check official warnings. Updates do not change copies ([#286](https://github.com/troykelly/homeassistant-abcemergency/issues/286)).
- Do not use the old Emergency Warning Alert, README tiered alerts or Basic Alert (`abc_emergency_basic_alert`) YAML that sends headlines directly from Nearest Incident. Disable those copies and check official warnings. They can name an unrelated incident and miss a second warning at the same tier. This withdrawal does not change imported blueprints or installed automations ([#286](https://github.com/troykelly/homeassistant-abcemergency/issues/286)).
- Do not use Dad Near Emergency or Family Member Near Emergency. Disable copies that send Nearest Incident details on Person Active Alert. They can miss an Emergency Warning covering the person or describe an unrelated incident. Check official warnings. Updates do not change copied automations ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Do not use Family Emergency Status or Family Location Check. Both examples can report a person as clear inside a warning polygon. Stop relying on copied templates and scripts and check official warnings. Updates do not change your copies ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- Do not use the Emergency Briefing example. It can give a false all-clear. Check official warnings and stop calling copied scripts. Updates do not change your copies ([#281](https://github.com/troykelly/homeassistant-abcemergency/issues/281)).

### Added

- **Data Check says if the last check read all the data** - Each State, Zone and Person entry has a new diagnostic sensor, `sensor.abc_emergency_*_data_check`. It shows "All data read", "Feed check incomplete", "Check failed", "No recent check" or "First check running", and for a Person also "Location not checked" with a reason. It stays available when other entities are not, and it exists before the first check succeeds. It is about the data, not about danger: "All data read" does not mean that there are no warnings. It makes no extra requests. Existing entities, events and automations do not change. See [data_check](docs/entities.md#data_check) for what to do in each case ([#253](https://github.com/troykelly/homeassistant-abcemergency/issues/253), [#485](https://github.com/troykelly/homeassistant-abcemergency/issues/485))
- **Notice times on each incident** - Markers, the `incidents` lists, `notification_incident` and new-incident and containment events now carry `notice_effective` and `notice_sent`: the source's `effective` and `sent` times, in the `updated` format, or `null` when missing, malformed or disputed. `notice_effective` is when the notice takes effect according to the source, not when the hazard starts; the feed has no start or expiry time. A future time is normal. Do not delay or silence a warning because of it. Nothing in the integration changes because of these times. They are not stored with Person markers or sensors in Recorder, are `null` in Person events and are not in diagnostics. See [Notice times](docs/entities.md#notice-times) ([#479](https://github.com/troykelly/homeassistant-abcemergency/issues/479)).
- **`notification_incident` gains `notice_id`** - The number changes when a tiered feed record is selected for the first time, at a new level, or when its area starts to cover the location. It does not mean that the warning is newly issued, and it relies on the source ID. Your own automations can use it to see a second warning at the same level. It does not prove delivery. Of the shipped blueprints, only Tiered Notifications uses it (#286)
- **Incident entry, level changes and exit in Activity** - Each zone and person entry now writes readable Activity rows, filterable through a new `sensor.abc_emergency_*_warning_activity` entity (state `Event log`), with a stock-card dashboard recipe. Containment events gain `location_name` and `entity_id`; event names do not change. See [Activity timeline](docs/activity-timeline.md) (#151)
- **Diagnostics say why coverage is incomplete** - The diagnostics download now has `coverage_status`, `coverage_reason`, `feed_incomplete` and `counts_basis`, including for entries whose first check failed. A zero or "not inside" count is now `null` instead of `0` or `false`, and unknown event types are counted as `unrecognised`. Entities do not change. See [Troubleshooting](docs/troubleshooting.md#coverage-codes) (#253)
- **Set all alert radii together and keep individual values** - Zone and person setup and options can apply one radius to all incident types, keep selected types at their own value, and show a review before anything is saved. Cancel leaves the entry unchanged. Radii are whole kilometres from 1 to 500; stored keys and entity IDs do not change. If radii are saved elsewhere while an options dialog is open, it shows the newer values on a review and needs a new confirmation, also when one key press sends the form twice. Saving radii keeps any other stored options (#254)

### Changed

- **Unchanged map markers are deleted after 30 days** - A `geo_location` marker you have not changed is deleted once no complete check has listed its incident for 30 days in a row. Partial or failed checks, gaps of more than a day and clock changes restart the count; markers you renamed or customised, markers whose entity ID has an added number such as `_2`, listed markers, markers covering your location and other entries' markers are never deleted; disabled or hidden markers are kept while they stay disabled or hidden. Dashboards and automations that name a deleted marker lose it until the incident comes back, when its marker is recreated. Deleting a marker does not mean the incident has ended. Recorded history is not deleted. To keep a marker, rename it. Markers created by releases from before 30 December 2025 are also kept: their entity IDs came from headlines and cannot be told from ones you renamed. See [Dashboard maps](docs/dashboard-maps.md#old-markers-are-deleted-after-30-days) (#124)
- **Person marker history** - New Recorder rows omit the incident latitude and longitude on Person markers. Historical maps that use these attributes may lose points. Live maps and alerts are unchanged. Distances and incident references can still reveal location. Nothing is erased. See [Recorder history](docs/recorder-history.md#person-location-privacy-limitation) (#276).
- **Person diagnostics detect a replacement at the same coordinates** - Counts are marked as from an earlier check when the person or their location source changes, even if Home Assistant reuses the state revision. Diagnostics still do not export the person or source identity (#253).
- **Stop obsolete polygon work on unload** - A zone poll that finishes fetching after unload skips containment. Zone and Person polls finish the current worker batch but do not queue the remaining batches after unload (#294).
- **Recorder filters for person entries** - Both new-incident events now include the enabled warning activity sensor's `entity_id`. Recorder filters that omit this anchor stop storing these events. Live events still fire. Check consumers that expect no `entity_id`. Disabling the sensor leaves events unlinked and can allow recording again. This does not erase history. See [Location privacy](docs/activity-timeline.md#location-privacy) (#276).
- **Diagnostics report leftover map markers** - The diagnostics download now counts this entry's `geo_location` registry rows in `marker_registry`, without names or IDs. It is read-only and removes nothing. See [Troubleshooting](docs/troubleshooting.md#marker-registry-counts) (#124)
- **Events of person entries no longer give any position** - new-incident events set `latitude`, `longitude`, `distance_km`, `direction` and `bearing` to none; containment events set `latitude`, `longitude`, `monitored_latitude` and `monitored_longitude` to none, and several events fire in incident ID order. A person automation that filters on `distance_km` stops passing until you change it; read live values from the entry's sensors instead. Zone and state entries do not change. Events already in the Recorder keep the old values until they expire. See [Activity timeline](docs/activity-timeline.md#location-privacy) (#151)

- **History no longer keeps bulky live attributes** - Recorder stops storing marker `geojson` and warning ages, sensor incident lists and notification payloads, and binary sensor incident lists. Live attributes and existing history do not change. History queries for these attributes return nothing for new rows. See [Recorder history](docs/recorder-history.md) (#251)
- **Person history omits location-derived attributes, not states** - Person-only sensor, binary-sensor and marker entities omit direction and nearest-distance attributes from new Recorder rows while keeping them live and preserving zone history. Native states remain recorded and may still reveal location; see the Recorder privacy guidance. Tested with Home Assistant Core 2026.2.3 and 2026.10.4 (#277)

- **Minimum Home Assistant Core raised to 2024.12.0** - The previously declared 2024.1.0 could not load the config flow (`ConfigFlowResult` arrived in 2024.4.0) and the options flow relies on `OptionsFlow.config_entry`, which Core provides only from 2024.12.0. HACS metadata, README and docs now declare 2024.12.0, and CI installs the release zip on that Core and on the current pinned Core (#133)

- **`emergency_warning` no longer fires from raw hazard severity alone** - An incident with hazard severity `extreme` but no explicit Australian Warning System tier (empty prepared text, no matched AWS level) now leaves `binary_sensor.*_emergency_warning` off (#145)
  - Only an explicitly issued Emergency Warning tier turns the sensor on; `watch_and_act` and `advice` stay off for the same incident
  - `active_alert` still turns on because the incident is present in the monitored area
  - The incident keeps `hazard_severity: extreme` and `official_warning_tier: null` so the raw severity remains visible

### Fixed

- **One Enter press creates one setup** - Home Assistant 2026.2.3 can send a setup form twice for one Enter press. The integration now runs one submit, does not fetch or create twice, and checks the target again before it saves. In some cases Home Assistant answers the extra request itself, and the dialog can briefly show "Invalid flow specified" or a field error. **Known limitation:** if the connection is lost while the entry is set up, the entry can be left unfinished, and sending the form again does not repair it. For a zone or person, earlier versions on Home Assistant 2026.2.3 and later could replace it, but that made a new device and new entity IDs, for example ending in `_2`, and dropped entity settings.
  - **Until it is repaired:** do not rely on the integration. An alert sensor of an unfinished entry can show Off. Follow official warning sources, such as your state or territory emergency service and ABC radio. In a life-threatening emergency, call 000.
  - **A restart can help**, but it cannot bring back alerts or automation runs that you missed. While Home Assistant is down there are no emergency alerts and no automations, and runs that are running or waiting in a queue are lost. Restart only when you can follow official warnings without Home Assistant. If you cannot, or a warning is current in your area, restart later.
  - **After a restart** the unfinished entry can be gone, or still be retrying, for example while the feed cannot be read or a person or zone has no location. Keep a retrying entry. If it is gone, add it again. A listed entry is not proof that it works: check that it shows no error and that its **Last Successful Feed Check** sensor shows a time after the restart that moves forward about every five minutes. That sensor shows that the feed was read, not that you are safe. A missing or old time, or an alert sensor that is off, missing or unavailable, does not mean there is no danger. Also check your automations and dashboards, because entities can get new IDs, for example ending in `_2`.
  - **Delete only as a last resort**, when the entry keeps a setup error and **Settings** > **System** > **Logs** shows a fault that stays after you fix its cause. Deleting clears the entry's stored incident history and can lose its warning settings, names and other changes.
  - Do not use Reload on the unfinished entry: it can leave sensors that no longer update.
- **Highest Official Warning Tier includes warnings that cover the location** - For person and zone entries, `highest_official_warning_tier` read `unknown` inside a warning area whose centre was outside the radius. It now uses every warning that is nearby or covers the location. Automations that use it can run more often. The level still comes only from what ABC published ([#482](https://github.com/troykelly/homeassistant-abcemergency/issues/482)).
- **Counts include warnings that cover the location, and an unconfirmed `0` is `unknown`** - For Zone and Person entries, the Emergency Warnings count could read `0` inside an Emergency Warning area whose centre was outside the radius, and Floods, Bushfires and Storms could miss the same warning. Emergency Warnings, Watch and Acts, Advices, Bushfires, Floods and Storms now count every incident that is nearby or covers the location, each once, and their `incidents` lists include it. Levels come only from the official tier that ABC published. When reports with one ID differ, the highest official tier is used. Nearby Incidents still counts and lists only nearby incidents. After an incomplete check, all eight count sensors read `unknown` instead of `0`; a count above `0` is still shown. The entity stays available and keeps its `incidents` and `entity_ids` lists. A failed check is still `unavailable`. One complete check shows a real `0` again. State entries count as before, but follow the same `unknown` rule. Covering warnings kept after an incomplete check stay counted until a complete check no longer finds them ([#477](https://github.com/troykelly/homeassistant-abcemergency/issues/477))
- **Map data without a list entry no longer counts as a complete check** - ABC sends each incident as a list entry and as map data. If map data for a monitored state arrived without its list entry, the incident was ignored but the check still counted as complete, so Active Alert could read `off`. The check is now incomplete: known warnings stay, and sensors that cannot be confirmed are `unavailable`. The incident itself is still not shown. Three samples of the live feed did not contain this case ([#476](https://github.com/troykelly/homeassistant-abcemergency/issues/476)).
- **Person counts outside Australia are `unknown`, not `0`** - Nothing is checked while a tracked Person is outside the supported area, so `0` was a false all-clear. Total Incidents, Nearby Incidents, Bushfires, Floods, Storms, Emergency Warnings, Watch and Acts and Advices now show `unknown`. The first complete check after return shows the real numbers, including a real `0`. Until then an incomplete check shows only the warnings that it found. A failed check and GPS loss are still `unavailable`. For partial checks and Zone and State entries, see the entry for #477 above. Binary sensors, Warning State and count attributes do not change (#287)
- **Highest Hazard Severity includes hazards that cover the location** - For person and zone entries, `highest_hazard_severity` counted only incidents with a centre inside the radius. It could read `unknown` or `minor` inside an extreme hazard. It now also counts every incident whose warning area covers the location. Automations that use it can run more often ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- **Person Active Alert turns on inside a warning polygon** - `active_alert` of a person entry stayed off when a warning area covered the person but its centre was outside the radius. It now turns on, as for zone entries. Automations that use it can run more often ([#278](https://github.com/troykelly/homeassistant-abcemergency/issues/278)).
- **Distant self-intersecting warning boundaries no longer hold every location** - A boundary that crosses itself and lies more than 10 km away is ruled out for a Zone or Person, instead of leaving coverage unknown. It never counts as a match. A warning that last covered the location still holds until it is withdrawn or sends a usable boundary, including after a restart. Known limit: if history cannot be saved after a check first shows a covering warning, or Home Assistant crashes right after a Person check does, and that warning then sends such a distant boundary, the hold can be missed after a restart. After an upgrade, one complete check is needed first (#253)
- **No DeviceInfo deprecation warning on Home Assistant 2026.12** - The Warning activity anchor no longer unpacks a `DeviceInfo` when it registers the entry device. Home Assistant 2026.12 logs a warning for this and will reject it in 2027.12. The device and its fields do not change.
- **Person diagnostics distinguish earlier counts from the current location** - If a person's fix is unavailable or no longer matches the last poll, the download labels retained counts as earlier rather than current. Downloading diagnostics does not refresh the feed or change sensors (#253)
- **Person events stop when an event listener invalidates the location** - If a Home Assistant listener changes or loses the person's fix during dispatch, the integration does not send further events from that poll. Events already sent remain valid at the point of dispatch; the next verified poll can report pending changes it still confirms. See [Person event interruptions](docs/automations.md#person-event-interruptions) (#293)
- **Conflicting Person reports no longer cause a false polygon exit on recovery** - The first clean poll after conflicting source reports establishes a new containment baseline for the affected incident rather than announcing an exit (#293)
- **A delivered Person exit allows a new coverage notice after re-entry** - If location changes interrupt dispatch, a fresh re-entry can receive a new `notice_id` for that polygon. Exits that were not sent do not reset notice tracking (#293)

- **Restore repair asks Home Assistant to redact its area names** - The diagnostics file of one entry can hold the "setup needs restoring" repair of another entry. The integration now asks Home Assistant to redact the area names there. This has no effect on Home Assistant 2026.12.2 or earlier, and the other entry's ID stays in the file. Share only the `data` section. Your repair does not change (#288)

- **A second setup for the same person or zone now explains itself** - On Home Assistant versions that showed the raw text `already_in_progress`, the dialog now says that the first setup is still active and what you can and cannot do about it. Newer versions show Home Assistant's own message (#273)
- **Recorder exclusion guidance keeps the Activity timeline** - Excluding the `warning_activity` entity drops the entry's Activity rows. The new examples exclude a person's history and keep that entity. Exclusions and purges do not delete long-term statistics that already exist, such as a person entry's nearest-incident distance; the guide explains how to delete them. See [Keep a person's history out of the Recorder](docs/activity-timeline.md#keep-a-persons-history-out-of-the-recorder) (#151)

- **Documented event automations queue simultaneous warnings** - The examples and the four event blueprints used the default `single` mode, which ran only the first. They now use `mode: queued` with `max: 100`. This is not a delivery guarantee: Home Assistant refuses runs above the limit, and waiting runs are lost at a restart or reload. Re-import the blueprints, and add both lines to automations that you copied from the examples. The distance example now says `NEARBY` only when the event gives a distance. See [Several events at once](docs/automations.md#several-events-at-once) (#151)

- **Map references name the real markers** - `entity_ids` and `containing_entity_ids` now use the entity ID that Home Assistant assigned to each marker, also after a collision suffix or a rename. An incident with no live marker (disabled or deleted) stays in `incidents` but has no entry in these lists (#255)

- **Entities no longer keep an old all-clear after overlapping refreshes** - Refreshes of one entry now run one at a time on every supported Core. On Home Assistant 2024.12, a failure that followed an overlapping success could leave entities available, and an older response could replace a newer warning (#260)
  - A cancelled refresh that marks the feed as failed now updates the entities

- **Overlapping state reads make one upstream request** - State, zone and person entries that need the same state at the same time share one ABC request. Finished responses are not cached, each entry keeps its own alert state, and the request is cancelled when no entry still waits for it (#246)

- **Notifications no longer describe the previous refresh** - Binary sensors now update after the sensors, so an automation that triggers on a binary sensor reads the current incident instead of an old one or "Incident unknown" (#245)

- **Incident history is written only when it changes** - Polls with unchanged history no longer rewrite the store, and a person with no GPS fix no longer renews the last-seen time of old incidents (#252)
  - A failed write is retried by the next poll
  - An empty first poll is recorded, so a restart announces the next new incident
  - A refresh that finishes after an entry is unloaded or removed no longer writes history or fires new-incident events

- **Incomplete incident feeds never publish a false clear warning state** - Partial state-fetch failures, emergency cards without IDs, cards without matching features, and cards that fail parsing mark warning data incomplete (#226)
  - Keep known severe and extreme warnings visible as conservative lower bounds while incomplete feed data remains flagged
  - Publish `unknown`, not `none`, when incomplete data contains only a lower tier or no known warning
  - Derive `feed_complete` from the single `feed_incomplete` signal, including when a person moves outside supported states

## [0.4.6] - 2026-01-10

### Fixed

- **Cross-state incident filtering** - Fixed issue where state-configured instances received incidents from neighboring states (#117)
  - The ABC Emergency API returns incidents from nearby states when querying a specific state
  - Added client-side filtering using the `features` array to ensure only incidents from the configured state are included
  - Applied to all three modes: State, Zone, and Person
  - Graceful fallback when features array is empty

### Changed

- **Updated CI workflow** - Migrated PR review workflow to official Claude Code GitHub Action (#119)
  - Replaced third-party `grll/claude-code-action@beta` with official `anthropics/claude-code-action@v1`
  - Simplified authentication using OAuth token or API key
  - More reliable and actively maintained by Anthropic

## [0.4.5] - 2025-12-30

### Fixed

- **Longitude normalization** - Fixed state determination for locations with longitude outside the standard -180 to 180 range
  - Longitude -237.115606 now correctly normalizes to 122.884394 (Western Australia)
  - Normalization applied at start of `get_state_from_coordinates()` before checking state bounding boxes

## [0.4.4] - 2025-12-30

### Fixed

- **Entity ID predictability** - Geo-location entities now use explicit entity IDs matching the format exposed in sensor `entity_ids` attributes
  - Previous: Entity IDs generated from headline (could collide for duplicate headlines)
  - New: Entity IDs follow format `geo_location.{source}_{incident_id}` matching sensor references
  - Eliminates mismatch between sensor `entity_ids` attribute and actual geo-location entity IDs

## [0.4.3] - 2025-12-30

### Added

- **Entity discovery attributes** - Sensors and binary sensors now expose entity IDs for dynamic geo-location entity discovery
  - `entity_ids` attribute on count sensors: `incidents_total`, `bushfires`, `floods`, `storms`, `incidents_nearby`
  - `containing_entity_ids` attribute on containment binary sensors
- **Alert-level count sensors** - New sensors for filtering by Australian Warning System level:
  - `sensor.*_emergency_warnings` - Count of incidents at Emergency Warning (red) level
  - `sensor.*_watch_and_acts` - Count of incidents at Watch and Act (orange) level
  - `sensor.*_advices` - Count of incidents at Advice (yellow) level
  - Each includes `entity_ids`, `incidents`, and `containing_count` attributes

## [0.4.2] - 2025-12-30

### Added

- **GeoJSON geometry exposure** - Geo-location entities now expose polygon geometry data for map rendering
  - `geojson_geometry` attribute with full GeoJSON geometry object (Point or Polygon)
  - `geometry_type` attribute indicating "Point" or "Polygon"
  - `polygon_coordinates` attribute with coordinate arrays (when polygon available)
  - Supports single polygons, multi-polygons, and inner rings (holes)
  - Enables [ABC Emergency Map Card](https://github.com/troykelly/lovelace-abc-emergency-map) to render incident boundaries

## [0.4.1] - 2025-12-08

### Added

- **Containment Severity Change Event** - New `abc_emergency_containment_severity_changed` event fires when an emergency's alert level changes while you're inside its polygon
  - Enables automations to respond to escalation (e.g., Advice → Emergency Warning) or de-escalation
  - Event includes `previous_alert_level`, `new_alert_level`, and `escalated` boolean flag
- New automation examples in documentation for severity escalation alerts

### Changed

- **Refactored containment tracking** - Now tracks actual containment state per incident rather than just IDs
  - Enables detection of polygon boundary changes (expansion/contraction)
  - Polygon expansion now correctly fires `abc_emergency_entered_polygon`
  - Polygon contraction now correctly fires `abc_emergency_exited_polygon`

### Fixed

- Containment events now fire correctly when polygon boundaries change without the incident ID changing
- Exit events now fire when a polygon shrinks to no longer contain your location (even if the incident still exists)

## [0.4.0] - 2025-12-08

### Added

- **Point-in-Polygon Containment Detection** - Detect when your monitored location is inside an emergency polygon boundary, not just nearby
- New binary sensors (Zone/Person modes only):
  - `binary_sensor.abc_emergency_*_inside_polygon` - Inside any emergency polygon
  - `binary_sensor.abc_emergency_*_inside_emergency_warning` - Inside Emergency Warning (red) polygon
  - `binary_sensor.abc_emergency_*_inside_watch_and_act` - Inside Watch and Act (orange+) polygon
  - `binary_sensor.abc_emergency_*_inside_advice` - Inside Advice (yellow+) polygon
- New events (Zone/Person modes only):
  - `abc_emergency_entered_polygon` - Fired when entering a polygon
  - `abc_emergency_exited_polygon` - Fired when exiting a polygon
  - `abc_emergency_inside_polygon` - Fired each update while inside
- New sensor attributes:
  - `contains_point` - Whether incident polygon contains your location
  - `has_polygon` - Whether incident has polygon geometry data
  - `containing_count` - Number of polygons containing your location
  - `inside_polygon` - Quick boolean flag for template use
  - `highest_containing_level` - Highest alert level of containing incidents
- Added `shapely` dependency for accurate geospatial polygon calculations
- Comprehensive documentation for containment detection
- TTL-based cleanup for seen incident storage to prevent unbounded growth
- Cached Shapely prepared geometries for efficient containment checks

### Changed

- EmergencyIncident model now stores polygon geometry data
- Coordinator performs containment checks during each update cycle

### Fixed

- Added missing containment binary sensor translations
- Added types-shapely for mypy type checking in CI

## [0.3.0] - 2025-12-07

### Added
- my.home-assistant.io one-click buttons throughout documentation for easier navigation
- Importable Home Assistant Blueprints for common automations (Basic Alert, Tiered Notifications, Distance Escalation, TTS Announcement, Light Alert, Family Safety)
- FAQ documentation with common questions and answers
- Glossary of Australian emergency terminology
- Documentation index (`docs/README.md`) for easier navigation
- Collapsible technical explanations for beginners throughout documentation
- Additional shields.io badges for Home Assistant and Python version compatibility

### Changed
- Improved documentation structure with better organization
- Event documentation moved to user-facing docs (`docs/automations.md`)

## [0.2.0] - 2025-12-07

### Added
- **Instance-based map filtering** - Geo-location entities now use the config entry title as `source` attribute
- **Enhanced geo-location attributes** - Agency, status, size, and direction now included
- **New incident events** - `abc_emergency_new_incident` and type-specific events for automation triggers
- **Improved dashboard maps** - Filter incidents by instance using `geo_location_sources`

### Changed
- Geo-location source now matches config entry title exactly (e.g., "ABC Emergency (Home)")
- Updated documentation with map card examples

## [0.1.0] - 2025-12-07

### Added
- Initial release of ABC Emergency for Home Assistant
- **Three monitoring modes:**
  - State Mode - Monitor all incidents in a state/territory
  - Zone Mode - Alerts within radius of a fixed location
  - Person Mode - Track alerts near a person as they move
- **Per-incident-type radius** - Configure different alert distances for bushfires, floods, storms, etc.
- **Sensor entities:**
  - Total incidents count
  - Nearby incidents count (Zone/Person mode)
  - Nearest incident distance
  - Highest alert level
  - Bushfire, flood, and storm counts
- **Binary sensor entities:**
  - Active alert indicator
  - Emergency Warning level
  - Watch and Act level
  - Advice level
- **Geo-location entities** - Map markers for each incident
- Support for Australian Warning System alert levels
- Configurable via Home Assistant UI
- Comprehensive documentation

### Technical
- Full type safety with TypedDict definitions
- 100% test coverage
- Async API client with proper error handling
- DataUpdateCoordinator for efficient polling

---

## Version History Summary

| Version | Date | Highlights |
|---------|------|------------|
| 0.4.6 | 2026-01-10 | Cross-state incident filtering, official Claude Code GitHub Action |
| 0.4.5 | 2025-12-30 | Longitude normalization for state determination |
| 0.4.4 | 2025-12-30 | Predictable geo-location entity IDs matching sensor attributes |
| 0.4.3 | 2025-12-30 | Entity discovery attributes, alert-level count sensors |
| 0.4.2 | 2025-12-30 | GeoJSON geometry exposure for map card polygon rendering |
| 0.4.1 | 2025-12-08 | Containment severity change event, improved polygon boundary change detection |
| 0.4.0 | 2025-12-08 | Point-in-polygon containment detection, new containment binary sensors and events |
| 0.3.0 | 2025-12-07 | Documentation improvements, Blueprints, my.home-assistant.io buttons |
| 0.2.0 | 2025-12-07 | Instance-based map filtering, new events, enhanced attributes |
| 0.1.0 | 2025-12-07 | Initial release with all core features |

[Unreleased]: https://github.com/troykelly/homeassistant-abcemergency/compare/v0.4.6...HEAD
[0.4.6]: https://github.com/troykelly/homeassistant-abcemergency/compare/v0.4.5...v0.4.6
[0.4.5]: https://github.com/troykelly/homeassistant-abcemergency/compare/v0.4.4...v0.4.5
[0.4.4]: https://github.com/troykelly/homeassistant-abcemergency/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/troykelly/homeassistant-abcemergency/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/troykelly/homeassistant-abcemergency/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/troykelly/homeassistant-abcemergency/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/troykelly/homeassistant-abcemergency/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/troykelly/homeassistant-abcemergency/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/troykelly/homeassistant-abcemergency/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/troykelly/homeassistant-abcemergency/releases/tag/v0.1.0
