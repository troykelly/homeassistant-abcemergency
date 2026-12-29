# Troubleshooting Guide

Solutions to common issues with ABC Emergency for Home Assistant.

<p align="center">
  <a href="https://my.home-assistant.io/redirect/logs/"><img src="https://my.home-assistant.io/badges/logs.svg" alt="View Logs"></a>
  <a href="https://my.home-assistant.io/redirect/developer_states/"><img src="https://my.home-assistant.io/badges/developer_states.svg" alt="Developer States"></a>
  <a href="https://my.home-assistant.io/redirect/repairs/"><img src="https://my.home-assistant.io/badges/repairs.svg" alt="Repairs"></a>
</p>

---

## Installation Issues

### Integration Not Found After Installation

**Symptom:** You installed the files, but **ABC Emergency** does not appear under **Settings → Devices & services → Add integration**.

**Solutions:**

1. **Check whether a restart is needed**
   - For Marketplace, check **Settings → System → Repairs** for a restart request.
   - For HACS or manual installation, restart Home Assistant if you have not done so.

2. **Check Installation Location**
   - The integration should be at `/config/custom_components/abcemergency/`
   - Verify the folder structure is correct

3. **Check for Errors in Logs**
   - Settings → System → Logs
   - Look for errors mentioning `abcemergency`

4. **Clear Browser Cache**
   - Sometimes the integration list is cached
   - Hard refresh (Ctrl+F5) or clear browser cache

### Marketplace Not Showing the Integration

ABC Emergency is not in the default catalog. In **Settings → Marketplace → Add from link**, enter `https://github.com/troykelly/homeassistant-abcemergency` and connect GitHub if prompted. See the [Marketplace installation steps](getting-started.md#method-1-marketplace-home-assistant-202611).

If **Settings → Marketplace** is missing, check that you are an administrator and that Home Assistant is on version 2026.11 or newer. See [Home Assistant Marketplace troubleshooting](https://www.home-assistant.io/integrations/marketplace/#troubleshooting) if it still does not appear.

### HACS Not Showing the Integration

**Symptom:** Can't find ABC Emergency in HACS even after adding as custom repository.

**Solutions:**

1. **Verify Custom Repository URL**
   - URL should be: `https://github.com/troykelly/homeassistant-abcemergency`
   - Category should be: Integration

2. **Refresh HACS**
   - HACS → Integrations → Three dots menu → Reload

3. **Check HACS Logs**
   - HACS has its own log accessible from its menu
   - Look for errors fetching the repository

---

## Configuration Issues

### Can't Select Location on Map

**Symptom:** The map picker doesn't respond or location can't be set.

**Solutions:**

1. **Check Browser Console**
   - Press F12 → Console tab
   - Look for JavaScript errors

2. **Try Manual Coordinates**
   - You can enter latitude/longitude directly
   - Use Google Maps to find coordinates

3. **Different Browser**
   - Try a different browser (Chrome, Firefox, Safari)
   - Some map features have browser-specific issues

### Person Entity Not Appearing

**Symptom:** When setting up Person Mode, no person entities appear in the dropdown.

**Solutions:**

1. **Verify Person Has Location**
   - Developer Tools → States
   - Search for `person.`
   - Check that your person has `latitude` and `longitude` attributes

2. **Assign Device Tracker to Person**
   - Settings → People → Select person
   - Add device trackers under "Devices"

3. **Verify Device Tracker is Updating**
   - The device tracker must be reporting GPS coordinates
   - Check the Companion App settings on the mobile device

---

## Entity Issues

### Warning age unknown after a clock correction

Check the host clock and time synchronisation. If the clock moves behind a
previous age check, `warning_freshness` can be `unknown` even with an `updated`
timestamp. Newly processed reports and State diagnostics resume age estimates
when the clock catches up. If the clock was a day ahead, this can take a day.
The last check time is held in memory per entry and resets on reload or restart.
Reports retained during incomplete checks can still show their earlier age and
label. Neither an unknown age nor a retained label confirms safety. Check official warnings.

### What Data Check tells you

Each entry has a **Data Check** sensor. Open **Settings → Devices & services → ABC Emergency**, open the device, and look under **Diagnostic**. It says if the last check read all the data. It does not say if you are in danger.

| Data Check | What to do |
|---|---|
| First check running | Wait a minute. If it does not change, look in **Settings → System → Logs**. |
| All data read | Nothing to repair. There can still be warnings: read them as usual. |
| Feed check incomplete | Check your local emergency service. The next check, usually within 5 minutes, can repair this. If it stays, [download diagnostics](#download-diagnostics) and look up the [coverage code](#coverage-codes). |
| Check failed | Check your local emergency service. Check that Home Assistant has internet access and can open `www.abc.net.au`. The integration tries again by itself. |
| No recent check | Check your local emergency service. Other entities can show old values. Reload the entry. If it comes back, open the entry menu, **System options**, and see if polling for changes is switched off. |
| Location not checked: No position | Check that the person has a device that shares its position. If you deleted the person, reconfigure the entry. |
| Location not checked: Position changed, waiting for the next check | Wait for the next check. This is normal for a person who is moving. |
| Location not checked: Outside the area that ABC Emergency reports on | Use a local warning service. Nothing is checked until the person comes back. |

If the first check has not succeeded, Data Check is the only sensor with a result. For full details, see [data_check](entities.md#data_check).

### Entities Show "Unknown" or "Unavailable"

**Symptom:** Sensors show `unknown` or `unavailable` instead of values.

Look at [Data Check](#what-data-check-tells-you) first. It gives the reason.

[![Open Developer Tools States](https://my.home-assistant.io/badges/developer_states.svg)](https://my.home-assistant.io/redirect/developer_states/)

**Solutions:**

1. **Wait for First Update**
   - After setup, data takes up to 5 minutes to populate
   - Check back after the first refresh cycle

2. **Check API Connectivity**
   - Developer Tools → Services
   - Call `homeassistant.update_entity` on any ABC Emergency sensor
   - Check logs for API errors

3. **Verify Internet Connectivity**
   - The integration requires internet access to `www.abc.net.au`
   - Check if the ABC Emergency website is accessible

4. **Check for API Changes**
   - Occasionally the ABC Emergency API may change
   - Check the GitHub repository for known issues

### Nearest Incident Shows Wrong Distance

**Symptom:** The distance to nearest incident seems incorrect.

**Solutions:**

1. **Verify Configured Location**
   - Go to Settings → Devices & Services → ABC Emergency
   - Check that latitude/longitude are correct

2. **Check Person Entity Location**
   - For Person Mode, verify the person entity's coordinates
   - Developer Tools → States → Search for your person

3. **Understand Distance Calculation**
   - Distance is calculated as-the-crow-flies (not road distance)
   - Large incidents may have centroids far from their edges

### Binary Sensors Not Triggering

**Symptom:** Automations based on binary sensors don't fire.

**Solutions:**

1. **Check Binary Sensor States**
   - Developer Tools → States
   - Search for `binary_sensor.abc_emergency_`
   - Verify the sensor transitions from `off` to `on`

2. **Verify Alert Level**
   - Binary sensors only turn on for nearby incidents (Zone/Person mode)
   - State mode uses state-wide alerts

3. **Test with Lower Thresholds**
   - Temporarily increase your alert radii
   - This can help determine if it's a threshold issue

---

## API and Connectivity

### "Unable to Fetch Data" Error

**Symptom:** Error in logs about failing to fetch emergency data.

**Solutions:**

1. **Check ABC Emergency Website**
   - Visit https://www.abc.net.au/emergency
   - If the website is down, the API won't work

2. **Check Network Connectivity**
   - Verify Home Assistant can reach external websites
   - Try `ping www.abc.net.au` from the host machine

3. **Check for Firewall/Proxy Issues**
   - Some networks block certain domains
   - Verify outbound HTTPS (port 443) is allowed

### API Errors and Safe Logs

The integration logs the operation and error category. It does not log request URLs, coordinates, person IDs, incident text, or API response bodies. This protects location details in Home Assistant logs.

If an update fails, check **Settings → System → Logs** for the ABC Emergency error category and HTTP status. Check that Home Assistant can reach `www.abc.net.au` over HTTPS, then retry the update. A timeout or connection error usually indicates a network problem. An HTTP status or invalid response can indicate a temporary service issue; report the status and time without sharing raw logs that contain personal data.

### Rate Limiting

**Symptom:** Occasional errors or delays in data updates.

**Solutions:**

The ABC Emergency API doesn't appear to have strict rate limits, but:

1. **Don't Lower Update Interval**
   - The 5-minute interval is appropriate
   - More frequent polling won't be more effective

2. **Check for Multiple Instances**
   - Many instances will multiply API calls
   - Consider consolidating if you have many

---

## Automation Issues

### Automations Not Triggering

**Symptom:** Automations using ABC Emergency entities don't run.

[![Open Automations](https://my.home-assistant.io/badges/automations.svg)](https://my.home-assistant.io/redirect/automations/)

**Solutions:**

1. **Check Automation is Enabled**
   - Settings → Automations & Scenes
   - Ensure the automation toggle is on

2. **Trace the Automation**
   - Open the automation → Three dots → Traces
   - See why it didn't trigger

3. **Verify Entity Names**
   - Entity IDs must match exactly
   - Check for typos in entity names

4. **Test Trigger Conditions**
   - Manually check if conditions would be true
   - Use Developer Tools → Template to test

### Template Errors in Notifications

**Symptom:** Notifications show template text instead of values, or error messages.

**Solutions:**

1. **Check Template Syntax**
   - Jinja2 templates are sensitive to syntax
   - Use Developer Tools → Template to test

2. **Handle Missing Attributes**
   - Attributes may not exist when no incidents are present
   - Use default filters: `{{ state_attr('sensor...', 'headline') | default('No incident') }}`

3. **Check Entity State**
   - If sensor is `unknown`, attributes won't exist
   - Add conditions to check sensor availability

**Example with error handling:**

```yaml
# For Zone and Person entries. A State entry has no Warning State sensor:
# this example then says that its sensors cannot be found.
# Test each template in Developer Tools > Template before you rely on it:
# a template error sends no notification.
action:
  - variables:
      e: abc_emergency_home_  # the start of your ABC Emergency entity IDs; also change notify.mobile_app_phone below to your notify service
      ws: "{{ 'sensor.' ~ e ~ 'warning_state' }}"
      lc: "{{ 'sensor.' ~ e ~ 'last_successful_feed_check' }}"
      z: "{{ 'binary_sensor.' ~ e ~ 'inside_emergency_zone' }}"
      at: "{{ states(lc) | as_timestamp(0) }}"
      when: >-
        {{ at | timestamp_custom('%-I:%M %p' if at | timestamp_custom('%Y%m%d') == now().strftime('%Y%m%d') else '%-d %b %-I:%M %p') }}
      complete: >-
        {{ at > 0 and -120 <= now().timestamp() - at < 600
           and is_state_attr(ws, 'location_available', true)
           and is_state_attr(ws, 'feed_complete', true) }}
      reason: >-
        {{ 'The last check time is ahead of the Home Assistant clock.' if at > 0 and now().timestamp() - at < -120
           else 'No complete check since ' ~ when ~ '.' if at > 0 and now().timestamp() - at >= 600
           else 'The last check is not confirmed complete.' }}
      reported: "{{ is_state(ws, 'inside') or state_attr(ws, 'inside_count') | int(0) > 0 or is_state(z, 'on') }}"
      clear: "{{ complete and is_state(z, 'off') and states(ws) in ['none', 'nearby'] }}"
      covering: >-
        {%- set ns = namespace(lines=[], ids=[]) -%}
        {%- set items = (state_attr(z, 'incidents') or []) | select('mapping') | list if is_state(z, 'on') else [] -%}
        {%- for k in ['Emergency Warning', 'Watch and Act', 'Advice', 'other'] -%}
        {%- for i in items if (i.official_warning_tier if i.official_warning_tier in ['Emergency Warning', 'Watch and Act', 'Advice'] else 'other') == k and (not i.id or i.id not in ns.ids) -%}
        {%- set ns.ids = ns.ids + [i.id] -%}
        {%- set lvl = i.official_warning_tier if k != 'other' else 'No official level confirmed' -%}
        {%- set ns.lines = ns.lines + ['- ' ~ lvl ~ ': ' ~ (i.headline or 'Unnamed incident')] -%}
        {%- endfor -%}
        {%- endfor -%}
        {{ ns.lines }}
      since: >-
        {{ (as_timestamp(states[z].last_changed) | timestamp_custom('%-d %b %-I:%M %p')) if is_state(z, 'on') else '' }}
      cover_head: >-
        {{ ['The location checked at ' ~ when ~ ' is inside ' ~ ('an incident area:' if covering | count == 1 else covering | count ~ ' incident areas:')]
           if complete and covering else
           ['Since ' ~ since ~ ', the checked location has been reported inside an incident area:'] if covering else
           ['The checked location is reported inside an incident area, but the details could not be read.'] if reported else [] }}
      ongoing: "{{ [] if not reported or (complete and covering) else ['', 'Treat this as current until an official update says that it has ended.'] }}"
      nothing: >-
        {{ 'Nothing listed for the location checked at ' ~ when ~ '. This does not confirm that you are safe.'
           ~ ' If that location has changed, the new one has not been checked.' }}
      s: "{{ 'sensor.' ~ e ~ 'nearest_incident' }}"
      covers: "{{ state_attr(s, 'contains_point') == true }}"
      closest: >-
        {%- set dist = "Inside this incident's area" if covers else (states(s) | float(0) | round(1) ~ ' km ' ~ (state_attr(s, 'direction') or '')) | trim -%}
        {{ ('Closest incident: ' if complete else 'Closest incident in this list: ') ~ (state_attr(s, 'headline') or 'Unnamed incident') ~ ' (' ~ dist ~ ') - ' ~ (state_attr(s, 'official_warning_tier') if state_attr(s, 'official_warning_tier') in ['Emergency Warning', 'Watch and Act', 'Advice'] else 'No official level confirmed') ~ '.' }}
      lost: "{{ [lc, ws, z, s] | reject('in', expand([lc, ws, z, s]) | map(attribute='entity_id') | list) | list }}"
      unknown: >-
        {{ 'Status not known. This automation cannot find ' ~ lost | join(', ') ~ '. Check the e: line at the top of its variables, and that those entities are enabled.'
           if lost else 'Status not known. ' ~ reason }}
      official: "Check official warnings: https://www.abc.net.au/emergency"
  - service: notify.mobile_app_phone
    data:
      title: Nearest incident
      message: >-
        {{ (cover_head + covering + ongoing
             + ([unknown] if lost else [])
             + ([] if lost and lost != [lc] else
                (([] if complete else ['This may not be the nearest incident. ' ~ reason])
                 + (['The incident below does not cover the checked location.'] if reported and not covers else [])
                 + [closest]
                 + ([] if reported or covers else ['A more serious one may be further away.'])) if states(s) | is_number else
                ([] if complete else ['Other incidents may not be listed. ' ~ reason]) if reported else
                [] if lost else [nothing] if clear and is_state(s, 'unknown') and is_state(ws, 'none') else [unknown])
             + [official]) | join('\n') }}
```

---

## Performance Issues

### Slow Dashboard Loading

**Symptom:** Dashboards with ABC Emergency entities load slowly.

**Solutions:**

1. **Limit Map Entities**
   - Geo-location entities can be numerous
   - Consider filtering by distance in custom cards

2. **Use History Exclusions**
   - Exclude ABC Emergency entities from history if not needed:
   ```yaml
   recorder:
     exclude:
       entity_globs:
         - geo_location.abc_emergency_*
   ```

### High Memory Usage

**Symptom:** Home Assistant memory usage increases over time.

**Solutions:**

1. **Check for Many Instances**
   - Each instance maintains its own data
   - Reduce instances if memory is limited

2. **Restart Periodically**
   - Schedule regular Home Assistant restarts if needed
   - This clears any accumulated memory

---

## Debug Logging

### Enable Debug Logs

To see detailed logs for troubleshooting:

```yaml
# In configuration.yaml
logger:
  default: warning
  logs:
    custom_components.abcemergency: debug
```

After adding, restart Home Assistant.

### View Logs

[![Open Logs](https://my.home-assistant.io/badges/logs.svg)](https://my.home-assistant.io/redirect/logs/)

1. **Via UI**
   - Settings → System → Logs
   - Filter by "abcemergency"

2. **Via File**
   - `/config/home-assistant.log`
   - Search for "abcemergency"

### What to Look For

| Log Pattern | Meaning |
|-------------|---------|
| `Fetching emergency data for...` | Normal update cycle |
| `Found X emergencies` | Successful data fetch |
| `Error fetching data` | API or network issue |
| `Coordinator update failed` | Update cycle problem |

---

## Diagnostic Information

### Download Diagnostics

[![Open Integrations](https://my.home-assistant.io/badges/integrations.svg)](https://my.home-assistant.io/redirect/integrations/)

Navigate to ABC Emergency, or manually:

1. Settings → Devices & Services → ABC Emergency
2. Click on your instance
3. Click "Download Diagnostics"

The `data` section of this file contains only status information:
- Integration version
- Instance mode (state, zone, or person) and the selected state code
- Whether the instance is loaded and whether the last refresh succeeded
- Coverage codes (see below)
- Whether a person's location is available (person mode)
- Incident counts: total, nearby, containing, inside a polygon, and by type

The `data` section does not contain coordinates, zone or person names, person entity IDs, incident IDs, headlines, or raw upstream data.

**Do not share the original download.** The statements above are about the `data` section only. Home Assistant adds other sections. On some versions, an `issues` section holds every ABC Emergency repair in the file of every entry. A "setup needs restoring" repair there can name the areas of another entry and holds its entry ID ([#288](https://github.com/troykelly/homeassistant-abcemergency/issues/288)).

This integration asks Home Assistant to redact the area names in that section. Home Assistant 2026.12.2 and earlier releases ignore the request. The change that reads it is in the Home Assistant development code ([home-assistant/core#196585](https://github.com/home-assistant/core/pull/196585)). The entry ID stays in the section even then.

### Check a private copy for repair details

If you need to inspect more than the [offline summary](#create-an-offline-summary-for-sharing) shows, work offline on a local copy outside any synced folder. Keep the original private. Never paste the file into an online JSON editor or change Home Assistant's stored repairs: you may need the restore instructions later.

1. In a local editor, check the top-level `issues` list. In each repair, `issue_id` can contain another entry's ID (`legacy_v2_restore_<entry_id>`), and `translation_placeholders.restore` can name its zone or states. A hidden zone name does not hide the ID.
2. Omit the **entire** `issues` section, not just the restore text. For example, with `jq` in a local POSIX shell, run this in a new private directory with your copy named `copy.json`:

   ```sh
   (umask 077; set -C; jq -es '
     if length == 1 and (.[0].data | type == "object")
     then .[0] | del(.issues)
     else error("Expected one diagnostics object with data") end
   ' copy.json > review.json) && echo 'Ready for private review'
   ```

3. Stop unless you see `Ready for private review`. An error can leave an empty file or an older copy. Open the new `review.json` locally. Check that `issues` is absent and look throughout for entry IDs, area names and other private details, even if the original had no `issues` section. The command keeps all other sections, including system details and any `selected_state`. **Keep both files private.** For a support report, use only the reviewed summary below, not this review copy.

### Create an offline summary for sharing

If you choose to share diagnostics, use the standalone script from this repository. Download the ABC Emergency diagnostics file and keep it private. On your computer, with Python 3 installed, run this in a shell from the repository directory (replace the input path with your download):

```sh
python3 -I scripts/diagnostics_summary.py < "path/to/diagnostics.json"
```

The script prints only the coverage status and reason codes, `loaded`, and the `last_refresh_succeeded` and `feed_incomplete` flags when known. It omits `selected_state`, incident counts, and marker registry details. It does not upload anything, write files, or modify the download or any Home Assistant repair. It accepts UTF-8 downloads up to 1 MiB with a recognized structure and coverage codes, but cannot verify where a file came from. If it reports an error, keep the original private.

Review the printed JSON before sharing it. This is an optional local summary of the `data` section. It does not fix the upstream Home Assistant download or make the original file safe to share.

### Coverage codes

`coverage_status` and `coverage_reason` say how far the data can be trusted. They are not a warning level. No code proves that there are no warnings. `completeness_unverified` is the best result: the integration found no gap, but conflicting or undated source records can still hide a warning.

| `coverage_status` | `coverage_reason` | What to do |
|---|---|---|
| `completeness_unverified` | `completeness_unverified` | Nothing to repair. Still follow official warnings. |
| `incomplete` | `data_incomplete` | A state request or some records could not be read. Check your local emergency service. |
| `incomplete` | `publication_pending` | A newer Zone, Person or State check is not published yet. A location check can still be waiting for other states or preparing polygons. Counts and refresh success still describe the earlier check. State source freshness is withheld. Check official warnings and download again after the refresh finishes. An existing feed failure or partial report keeps its own reason. Older offline summary scripts may reject this code. |
| `incomplete` | `publication_cancelled` | A Zone, Person or State check was cancelled before publication. Older Home Assistant versions can still report success for the previous check. Counts are from that earlier check. Follow official warnings and download again after the next successful refresh. A reported refresh failure or a change to the tracked location takes precedence. Use the current offline summary script. |
| `incomplete` | `source_conflict` | Multiple records shared an ID and could not be reconciled on this check. One displayed report can hide another hazard. The records may be far away. Check official warnings for your area. Other gaps can coexist; a rejected boundary takes precedence. Use the current offline summary script; older copies may reject this reason. |
| `incomplete` | `polygon_rejected` | This Zone or Person check could not use at least one warning boundary for containment. A self-intersecting boundary more than 10 km away no longer causes this, unless that warning last covered this location, including before a restart. In that case it can last until the warning is withdrawn or sends a usable boundary. After an upgrade it can still appear until one complete check. Other unusable boundaries can still be far away. Other gaps can coexist. Do not assume you are outside the warning area. Check your local emergency service. |
| `failed`, `setup_failed` | `connection_failed` | Check the internet connection of Home Assistant. Check your local emergency service until it recovers. |
| `failed`, `setup_failed` | `api_error` | ABC Emergency returned an error. Check your local emergency service until it recovers. |
| `failed`, `setup_failed` | `rate_limited` | ABC Emergency asked for fewer requests. Wait. Do not reload repeatedly. |
| `failed`, `setup_failed` | `processing_error`, `update_failed` | Check your local emergency service. If it continues, you can include a [reviewed offline summary](#create-an-offline-summary-for-sharing) of the `data` section in your report. |
| `failed`, `setup_failed` | `location_source_missing` | The configured person entity is missing. Restore it or reconfigure the entry. |
| `location_unavailable` | `location_unavailable` | Home Assistant has no usable location for the person. Check whether the person entity exists and has a valid GPS fix. |
| `location_unverified` | `location_unverified` | There is a usable location now, but the integration cannot match it to its last check. Wait for a refresh. |
| `outside_coverage` | `outside_supported_area` | The person is outside Australia. Nothing was checked: the Person count sensors show `unknown`, not `0` ([#287](https://github.com/troykelly/homeassistant-abcemergency/issues/287)). Use a local warning service. See [Counts for a Person outside Australia](entities.md#counts-for-a-person-outside-australia). |
| `no_data` | `no_data` | The entry has no result. Reload it. |
| `no_data` | `configuration_changed` | The loaded coordinator cannot confirm coverage for the current settings. The download omits the old check and its warning counts, even after an undo. This does not mean warnings have ended. Check official warnings and download again after the entry reloads. |
| `not_loaded` | `not_loaded` | The entry is disabled or not loaded. |

`feed_incomplete` is `true` when a gap or failure is known, and `null` when completeness is unknown or the entry is not loaded. It is never `false`. `counts_basis` says what the reported counts stand for:

| `counts_basis` | Meaning |
|---|---|
| `latest_check` | From the latest check. Completeness is not verified. |
| `unconfirmed` | Warnings seen or retained in the latest snapshot despite a known gap, such as a refresh without a usable GPS fix. There can be more, and a retained warning may no longer be active. |
| `earlier_check` | Counts from a previous check, not verified for the current location. For example, the latest check failed, the live person fix changed after the poll, or the latest snapshot lists no warnings and diagnostics report previously seen warnings instead. |
| `null` | No data. |

A zero or "not inside" value is always reported as `null`, because it proves nothing. Event types that the integration does not know are counted as `unrecognised`.

In person mode, `last_refresh_succeeded` describes the last refresh, not the current location. Downloading diagnostics does not start a refresh. If a usable fix is lost or changes after a successful poll, the counts from that poll are marked as `earlier_check`. If a subsequent refresh without a fix retains those warnings in its snapshot, the counts are marked `unconfirmed`. If that snapshot lists no warnings but diagnostics still report previously seen warnings, those counts are `earlier_check` instead. None of these counts establish what is happening at the person's current location.

| Person diagnostics example | `counts_basis` |
|---|---|
| GPS loss: before the next refresh | `earlier_check` |
| GPS loss: after a refresh retains the warning without a fix | `unconfirmed` |
| The person or location source changes at the same coordinates before the next refresh | `earlier_check` |

Diagnostics compare the person and location source as well as the coordinates and Home Assistant state revision. This is a best-effort check: an attribute change unrelated to location can make the location unverified, and a change and return to the same fix and revision may go undetected. `latest_check` describes the last successful poll, not continuous coverage between polls.

### Marker registry counts

`marker_registry` counts the `geo_location` registry rows that belong to this entry. The report itself is read-only. Unchanged markers whose incident no complete check listed for 30 days are deleted automatically; see [Old markers are deleted after 30 days](dashboard-maps.md#old-markers-are-deleted-after-30-days).

| Key | Meaning |
|-----|---------|
| `total` | All marker rows for this entry |
| `current` | The row matches an incident in the entry's current results |
| `customised` | You changed the row, for example its name, entity ID, area or visibility |
| `assistant_settings_only` | The only stored option is an assistant exposure flag, which Home Assistant can also set itself |
| `not_restored` | The entity is still loaded, or has no restored state. An incident that left the results stays here until Home Assistant restarts |
| `unrecognised` | The unique ID does not match a format that this entry uses |
| `unmatched_restored` | An unchanged, restored row with no matching incident |

Only `total` appears when the entry is not loaded, the last refresh failed, the feed was incomplete, or the person's current location is unavailable or does not match the last check.

`unmatched_restored` does not mean that an incident has ended. The incident can be outside your radius, or ABC can omit it from a response. Check official emergency sources.

Use these counts only for local troubleshooting. The [offline summary](#create-an-offline-summary-for-sharing) omits them; do not paste the marker registry or the raw `data` section into a report.

---

## Common Error Messages

### "Authentication failed"

This shouldn't occur as the API is public. If you see this:
- Clear the integration and re-add
- Check for network proxy issues

### "Connection timeout"

- Check internet connectivity
- ABC Emergency website may be temporarily unavailable
- Check for DNS issues

### "Unexpected response format"

- The API may have changed
- Check GitHub issues for reports
- Wait for an integration update

---

## Reporting Issues

If you can't resolve an issue:

1. **Search Existing Issues**
   - https://github.com/troykelly/homeassistant-abcemergency/issues

2. **Gather Information**
   - Home Assistant version
   - Integration version
   - Debug logs
   - If you choose to include diagnostics, [create and review an offline summary](#create-an-offline-summary-for-sharing) of the `data` section. Do not attach the original file ([#288](https://github.com/troykelly/homeassistant-abcemergency/issues/288)).
   - Steps to reproduce

3. **Create New Issue**
   - Use the Bug Report template
   - Include all gathered information

---

## FAQ

<details>
<summary>Why does data update every 5 minutes?</summary>

The integration polls the ABC Emergency API every 5 minutes. This interval is fixed and cannot be changed.

**Why 5 minutes?**
1. **Source data freshness** - Emergency services typically update data every few minutes, so polling faster wouldn't give fresher data
2. **Responsible API usage** - The ABC Emergency service is free and public; we shouldn't overload it
3. **Battery/resource usage** - More frequent polling means more processing and network usage
4. **Emergency response** - 5 minutes is fast enough for emergency awareness while being responsible

**What if I need faster updates?**
For critical situations, rely on official emergency service apps which may push notifications in real-time. ABC Emergency integration is for awareness, not as a primary alert system.

</details>

### Q: Why is data only updated every 5 minutes?

The 5-minute interval balances:
- Timely emergency information
- Responsible use of the ABC Emergency service
- Typical update frequency of source data

Emergency data at the source typically updates every few minutes, so more frequent polling wouldn't provide significantly fresher data.

### Q: Can I change the update interval?

No, the update interval is fixed at 5 minutes to ensure consistent, responsible behavior across all installations.

### Q: Why are there no incidents showing?

During calm periods, there may be few or no emergency incidents. Check the ABC Emergency website to verify current activity in your area.

### Q: Does this work outside Australia?

No. The ABC Emergency service only covers Australia. The integration requires Australian coordinates to be configured.

A Person entry for someone travelling overseas shows `unknown` counts while they are away, because nothing is checked. See [Counts for a Person outside Australia](entities.md#counts-for-a-person-outside-australia).

### Q: Is my data sent anywhere?

No. The integration only:
- Fetches public data from ABC Emergency
- Processes it locally in your Home Assistant
- No data is sent from your system

---

## Next Steps

- [Getting Started](getting-started.md) - Initial setup guide
- [Configuration](configuration.md) - Configuration options
- [Entities Reference](entities.md) - Entity documentation
- [GitHub Issues](https://github.com/troykelly/homeassistant-abcemergency/issues) - Report bugs
