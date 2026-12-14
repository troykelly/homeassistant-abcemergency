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

### Entities Show "Unknown" or "Unavailable"

**Symptom:** Sensors show `unknown` or `unavailable` instead of values.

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
message: >
  {% if states('sensor.abc_emergency_home_nearest_incident') not in ['unknown', 'unavailable'] %}
    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
    is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away
  {% else %}
    No active incidents
  {% endif %}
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

**The statements above are about the `data` section only, not the whole file. Share only the `data` section.** Home Assistant adds other sections. On some versions, an `issues` section holds every ABC Emergency repair in the file of every entry. A "setup needs restoring" repair there can name the areas of another entry and holds its entry ID ([#288](https://github.com/troykelly/homeassistant-abcemergency/issues/288)).

This integration asks Home Assistant to redact the area names in that section. Home Assistant 2026.12.2 and earlier releases ignore the request. The change that reads it is in the Home Assistant development code ([home-assistant/core#196585](https://github.com/home-assistant/core/pull/196585)). The entry ID stays in the section even then.

Before you share anything from a diagnostics file, delete everything except the `data` section. Your repair in Home Assistant does not change.

### Coverage codes

`coverage_status` and `coverage_reason` say how far the data can be trusted. They are not a warning level. No code proves that there are no warnings. `completeness_unverified` is the best result: the integration found no gap, but conflicting or undated source records can still hide a warning.

| `coverage_status` | `coverage_reason` | What to do |
|---|---|---|
| `completeness_unverified` | `completeness_unverified` | Nothing to repair. Still follow official warnings. |
| `incomplete` | `data_incomplete` | A state request or some records could not be read. Check your local emergency service. |
| `failed`, `setup_failed` | `connection_failed` | Check the internet connection of Home Assistant. Check your local emergency service until it recovers. |
| `failed`, `setup_failed` | `api_error` | ABC Emergency returned an error. Check your local emergency service until it recovers. |
| `failed`, `setup_failed` | `rate_limited` | ABC Emergency asked for fewer requests. Wait. Do not reload repeatedly. |
| `failed`, `setup_failed` | `processing_error`, `update_failed` | Check your local emergency service. If it continues, report it with the `data` section of this file only. |
| `failed`, `setup_failed` | `location_source_missing` | The configured person entity is missing. Restore it or reconfigure the entry. |
| `location_unavailable` | `location_unavailable` | The person has no GPS position. Turn on location for that person. |
| `outside_coverage` | `outside_supported_area` | The person is outside Australia. Use a local warning service. |
| `no_data` | `no_data` | The entry has no result. Reload it. |
| `not_loaded` | `not_loaded` | The entry is disabled or not loaded. |

`feed_incomplete` is `true` when a gap or failure is known, and `null` when completeness is unknown or the entry is not loaded. It is never `false`. `counts_basis` says what the reported counts stand for:

| `counts_basis` | Meaning |
|---|---|
| `latest_check` | From the latest check. Completeness is not verified. |
| `unconfirmed` | Warnings seen or retained. There can be more, and a retained one may no longer be active. |
| `earlier_check` | From an earlier check: the latest one failed or lists none here. Kept until a later check without a gap lists none, or a restart. |
| `null` | No data. |

A zero or "not inside" value is always reported as `null`, because it proves nothing. Event types that the integration does not know are counted as `unrecognised`.

### Marker registry counts

`marker_registry` counts the `geo_location` registry rows that belong to this entry. It is read-only and removes nothing.

| Key | Meaning |
|-----|---------|
| `total` | All marker rows for this entry |
| `current` | The row matches an incident in the entry's current results |
| `customised` | You changed the row, for example its name, entity ID, area or visibility |
| `assistant_settings_only` | The only stored option is an assistant exposure flag, which Home Assistant can also set itself |
| `not_restored` | The entity is still loaded, or has no restored state. An incident that left the results stays here until Home Assistant restarts |
| `unrecognised` | The unique ID does not match a format that this entry uses |
| `unmatched_restored` | An unchanged, restored row with no matching incident |

Only `total` appears when the entry is not loaded, the last refresh failed, the feed was incomplete, or a person's location is unknown.

`unmatched_restored` does not mean that an incident has ended. The incident can be outside your radius, or ABC can omit it from a response. Check official emergency sources.

**When you report an issue, include this as part of the `data` section. Do not share the whole file.**

To delete old markers yourself, see [Remove old map markers](#remove-old-map-markers).

### Remove old map markers

The integration keeps a marker in Home Assistant after its incident is no longer in the results. After a reload or restart, Home Assistant shows such a marker as **Not provided**. You can delete these markers with the Entities page of Home Assistant.

Read this first:

- A **Not provided** marker does not mean that an incident has ended. The incident can be outside your radius, or ABC can omit it from a response. Check official emergency sources.
- If an entry did not load, for example because Home Assistant cannot reach ABC, **all** of its markers are **Not provided**. This includes markers of active incidents.
- Removal is a one-time cleanup. It does not stop new old markers.
- Deletion cannot be undone on this page. Make a backup of your configuration first.

**1. Check every ABC Emergency entry.** To also list incidents that left the results since the last restart, reload the entries now. Then [download diagnostics](#download-diagnostics) for every ABC Emergency entry. Read `marker_registry` for each one. If an entry shows only `total`, or has no `unmatched_restored` count, stop. Do not delete anything until that entry is healthy.

**2. List the old markers.** Do this straight after step 1, without a restart in between.

1. Go to **Settings → Devices & services → ABC Emergency**.
2. Select the number of entities near the top of the page. This opens the Entities page for this integration only.
3. Open **Filters**. Under **Status**, select **Not provided**. Under **Domains** (**Domain** on some versions), select **Geolocation**. On a narrow screen, then select **Show results**.

The list covers all ABC Emergency entries.

**3. Delete them.**

1. Select the selection mode button next to **Filters** (its icon is a checklist).
2. Open **Select** and choose **Select all**. Make sure that the **Selected** number matches the number of markers in the list.
3. **Select all** also deletes markers that you renamed, moved to an area, labelled, hid or disabled. If the `customised` count in step 1 is not zero, or an automation or dashboard uses a marker, clear the check box of each marker that you want to keep.
4. Open the **Action** menu (three dots on some screens), choose **Delete selected**, and then **Delete**. To stop, choose **Cancel**.

**4. Check the result.** Reload the page, open the list again as in step 2, and look at it. With thousands of markers, the removal can stop before the end, because Home Assistant drops the busy browser connection. Repeat steps 1 to 3 until the list holds only markers that you want to keep. In tests with 3,000 markers, two passes were enough.

Markers of incidents that are still in the results are not **Not provided**, so these steps keep them. If ABC omits an active incident for a time and you delete its marker, the integration creates the marker again at its next check after the incident returns. Do not expect your changes to the deleted marker to return.

Keyboard use:

- On Home Assistant 2024.12.0, the **Select all** and **Delete selected** menu items do not respond to the keyboard. Use a mouse or touch.
- On Home Assistant 2026.2.3, the filter, select and delete steps work with a keyboard. Some controls have no spoken name, including the selection mode button, and **Escape** does not close the delete confirmation. Choose **Cancel**. No screen reader was tested.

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
   - The `data` section of the diagnostics download only. Do not attach the whole file ([#288](https://github.com/troykelly/homeassistant-abcemergency/issues/288))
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
