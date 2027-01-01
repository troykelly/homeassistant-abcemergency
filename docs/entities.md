# Entities Reference

Complete documentation for all entities created by ABC Emergency for Home Assistant.

[![Open Developer Tools States](https://my.home-assistant.io/badges/developer_states.svg)](https://my.home-assistant.io/redirect/developer_states/)

Use Developer Tools to view entity states in your Home Assistant instance.

---

## Entity Naming Convention

All entities follow the naming pattern:

```
{domain}.abc_emergency_{instance_name}_{entity_key}
```

Where:
- `{domain}` - `sensor`, `binary_sensor`, or `geo_location`
- `{instance_name}` - Your configured name (e.g., "home", "nsw", "dad")
- `{entity_key}` - The specific entity type (e.g., "incidents_total")

**Examples:**
- `sensor.abc_emergency_home_incidents_total`
- `binary_sensor.abc_emergency_nsw_emergency_warning`
- `sensor.abc_emergency_dad_nearest_incident`

<details>
<summary>How do Entity IDs work?</summary>

Entity IDs in Home Assistant follow a pattern: `domain.unique_name`

For ABC Emergency:
```
sensor.abc_emergency_home_incidents_total
│      │              │    └── Entity type
│      │              └── Your instance name
│      └── Integration name
└── Entity domain (sensor, binary_sensor, etc.)
```

Your instance name comes from what you configured during setup. If you named your zone "Home", entities use `home`. If "Beach House", they use `beach_house`.

</details>

<details>
<summary>What is a Binary Sensor?</summary>

A binary sensor is a Home Assistant entity that can only be in one of two states: **on** or **off**.

For ABC Emergency, binary sensors indicate whether a condition is true:
- `on` = Alert is active
- `off` = No alert

Binary sensors are ideal for automation triggers because the state change from `off` to `on` is easy to detect.

</details>

---

## When a count reads unknown

These eight count sensors read `0` only after a complete check ([#477](https://github.com/troykelly/homeassistant-abcemergency/issues/477)):

- Total Incidents (`incidents_total`)
- Nearby Incidents (`incidents_nearby`, Zone and Person only)
- Bushfires, Floods and Storms
- Emergency Warnings, Watch and Acts and Advices

A check is incomplete when a state request fails or times out, a record cannot be read, two records share an ID but differ, or a warning boundary cannot be used. After an incomplete check, a count that would be `0` reads `unknown`: the check could have missed a warning. A count above `0` is still shown, because those warnings were found. It can be lower than the real number. The next complete check shows the real number again, including a real `0`. This applies to State, Zone and Person entries.

The entity stays available while a count reads `unknown`. Its `incidents` and `entity_ids` attributes are still lists: empty, or the warnings that are known. A count is `unavailable` only when the check failed completely or a Person's location is lost.

For older replies without state information, a count can read `0` while Data Check says `incomplete`. See [Data Check](#data_check).

`unknown` means "not confirmed". It does not mean "no warnings". Check your local emergency service.

Automations that wait for a count to change from exactly `"0"` to `"1"` can miss a warning that arrives after an incomplete check: the count goes from `unknown` straight to `1`. Use a numeric trigger with `above: 0` instead, as shown in [Check copied automations](#check-copied-automations). Templates that use `| int(0)` still read `unknown` as `0`, which means "no warnings" while nothing was confirmed.

### What each count includes

| Count | State entry | Zone and Person entries |
|---|---|---|
| Total Incidents | Every incident listed for the state | Every incident in the states that were checked, whatever the distance |
| Nearby Incidents | Not created | Incidents whose centre is inside your radius for its type. A warning that covers the location but has its centre outside the radius is **not** counted or listed |
| Bushfires, Floods, Storms | Incidents of that type in the state | Incidents of that type that are nearby **or** whose warning area covers the location |
| Emergency Warnings, Watch and Acts, Advices | Incidents with that official tier in the state | Incidents with that official tier that are nearby **or** whose warning area covers the location |

Each incident is counted once, also when it is nearby and covers the location, and when several reports share its ID. When reports with one ID differ, the count uses the report with the highest official tier, so a lower report never hides a covering Emergency Warning. A level count only uses the official tier that ABC published. An incident with an `extreme` hazard but no official tier is not an Emergency Warning; see `highest_hazard_severity`.

The `incidents` list of each count holds exactly the incidents it counts. So for a Zone or Person, a covering warning with a distant centre appears in the Emergency Warnings and Floods lists, but not in the Nearby Incidents list. Automations that read the Nearby Incidents list do not see it. Read the Inside Emergency Zone sensor, or a level count, for warnings that cover the location.

---

## Counts for a Person outside Australia

ABC Emergency only covers Australia. When a tracked Person is outside the supported area, the integration does not ask ABC for anything, so nothing is checked. These eight Person count sensors then show `unknown`, not `0` ([#287](https://github.com/troykelly/homeassistant-abcemergency/issues/287)):

- Total Incidents (`incidents_total`)
- Nearby Incidents (`incidents_nearby`)
- Bushfires, Floods and Storms
- Emergency Warnings, Watch and Acts and Advices

`unknown` means "not checked". It does not mean "no warnings". Use a local warning service while you are away.

When the Person comes back, the first complete check shows the real numbers again, including a real `0`. An incomplete check shows a count only for warnings that it found; the other counts stay `unknown`. If a check fails, the counts are `unavailable` until a check succeeds. Earlier versions showed `0` while the Person was away. A lost GPS fix still makes the counts `unavailable`. Inside Australia, the same rule now applies to every entry: see [When a count reads unknown](#when-a-count-reads-unknown).

The binary sensors, Warning State and the `containing_count`, `inside_polygon` and `nearby_count` attributes do not change. While the Person is away, the binary sensors are `unavailable` and Warning State is `unknown`. The count attributes can still read `0` or `false`: do not treat them as a result.

### Check copied automations

An automation that waits for a count to change from exactly `"0"` to `"1"` can miss a warning when the Person comes back, or after any incomplete check. The count goes from `unknown` straight to `1`, which never matches `from: "0"`. Updates do not change copied automations.

Change a trigger like this:

```yaml
trigger:
  - platform: state
    entity_id: sensor.abc_emergency_alex_bushfires
    from: "0"
    to: "1"
```

to a numeric trigger. It runs when the count goes above 0 from any state, including `unknown`:

```yaml
trigger:
  - platform: numeric_state
    entity_id: sensor.abc_emergency_alex_bushfires
    above: 0
```

Templates that turn the count into a number with a default, such as `states('sensor.abc_emergency_alex_bushfires') | int(0) == 0`, still treat `unknown` as `0`. That reads as "no warnings" while nothing was checked. Test for `unknown` and `unavailable` first, or use `| int(-1)` and treat a negative result as "not checked".

Long-term statistics skip `unknown`. The 5-minute period in which the Person leaves, or in which a check is incomplete, keeps the last real number; later periods while the count is `unknown` have no statistics. No `0` is stored for that time.

---

## Sensors

### All Instance Types

These sensors are created for State, Zone, and Person modes.

#### incidents_total

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_incidents_total` |
| **State** | Integer count of total active incidents, or `unknown` when a `0` is not confirmed by a complete check ([when](#when-a-count-reads-unknown)) |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Total count of all active emergency incidents in the monitored area. For State mode, this is the entire state. For Zone/Person modes, this is all incidents in the states that were checked (not filtered by radius). The `incidents` list holds only the nearby incidents of a Zone or Person, as before. Reads `0` only after a complete check, and `unknown` when an incomplete check found none.

**Example state:** `42`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of all incidents with details |
| `entity_ids` | list | Array of geo_location entity IDs for map card filtering |

The `entity_ids` attribute contains the entity IDs of all geo_location entities represented by this sensor. Use this for dynamic filtering in the [ABC Emergency Map Card](https://github.com/troykelly/lovelace-abc-emergency-map):

```yaml
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_incidents_total  # Uses entity_ids attribute
```

Each incident in the `incidents` list contains:
- `headline` (string): Incident location description
- `alert_level` (string): Confirmed Australian Warning System tier (`extreme`, `severe`, `moderate`, or empty). `minor` is hazard only: it is set when the hazard severity is `minor` and no official tier is confirmed. Can be empty while `hazard_severity` is `extreme`; see `highest_hazard_severity`
- `event_type` (string): Type of incident (Bushfire, Flood, Storm, etc.)
- `distance_km` (float\|null): Distance from monitored location in km
- `direction` (string\|null): Compass direction (N, NE, E, etc.)
- `contains_point` (bool): True if your location is inside this incident's polygon
- `has_polygon` (bool): True if this incident has polygon boundary data
- `notice_effective` (string\|null): When the notice takes effect according to the source. Not a hazard start: see [Notice times](#notice-times)
- `notice_sent` (string\|null): When the source sent the notice

**Example attributes:**
```yaml
incidents:
  - headline: "Milsons Gully"
    alert_level: "extreme"
    event_type: "Bushfire"
    distance_km: 12.4
    direction: "NW"
    contains_point: true
    has_polygon: true
  - headline: "Mount Victoria"
    alert_level: "severe"
    event_type: "Bushfire"
    distance_km: 28.7
    direction: "W"
    contains_point: false
    has_polygon: true
```

**Additional attributes for Zone/Person modes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `containing_count` | int | Number of incidents whose polygon contains your location |
| `inside_polygon` | bool | True if inside any incident polygon |
| `highest_containing_level` | string | Highest alert level of containing incidents |

---

#### highest_alert_level

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_highest_alert_level` |
| **State** | Enum machine value: `none`, `minor`, `moderate`, `severe`, `extreme`, or `unknown` |
| **Device class** | `enum` |
| **State Class** | None |
| **Unit** | None |

**Description:** The highest *confirmed explicit warning level* in the monitored area. The frontend translates the machine values for display; templates and automations must compare the machine values, not the displayed labels. The unique ID and established `none`/`minor`/`moderate`/`severe`/`extreme` values remain unchanged.

**Possible states:**
| Machine state | Displayed English label | Meaning |
|--------------|-------------------------|---------|
| `extreme` | Emergency Warning | Explicit Australian Warning System (AWS) Emergency Warning (red) |
| `severe` | Watch and Act | Explicit AWS Watch and Act (orange) |
| `moderate` | Advice | Explicit AWS Advice (yellow) |
| `minor` | Information | Known minor incident without a confirmed AWS warning tier; not an AWS level. When an unclassified incident is also present and Information is the highest known level, the sensor reports `unknown`. |
| `none` | No alert | Successful, complete empty snapshot in the monitored area; not an AWS level or unconditional safety guarantee. Check `highest_hazard_severity` for independent raw hazard data. |
| `unknown` | Unknown | No recognized level or known lower bound, a containing unclassified incident, discarded source card, location outside supported states, or incomplete feed without a known level. Check official warnings; never treat this as clear. |

A failed complete feed (or no initial snapshot) makes the Home Assistant entity `unavailable`; this is **not** an enum option. A partial feed with an explicit recognized severe or extreme level retains that known level as a **lower bound**, not a guarantee that no higher warning exists elsewhere. If the feed is incomplete and only Information (`minor`) or Advice (`moderate`) is known, or no level is known, the sensor reports `unknown` rather than `none`. Partial state-fetch failures, cards without IDs, unmatched features, and cards that fail parsing all mark the feed incomplete. The public `feed_complete` attribute is derived from this same completeness signal. For zone/person instances, known levels use the highest of nearby and containing known levels. The internal `alert_unclassified` flag records an incident without a recognized alert level; it is not exposed as a sensor attribute. Raw hazard severity never creates an AWS tier; check `highest_hazard_severity` and the issuing authority when source severity is `extreme` but no explicit tier exists.

**Example machine state:** `severe` (displayed in English as Watch and Act)

---

#### highest_official_warning_tier

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_highest_official_warning_tier` |
| **State** | `Emergency Warning`, `Watch and Act`, `Advice`, or `unknown` |

**Description:** The highest official Australian Warning System level that ABC published. State mode uses incidents in the state. Zone and Person modes use warnings that are near the location and warnings that cover the location, even when the centre is far away ([#482](https://github.com/troykelly/homeassistant-abcemergency/issues/482)). It never uses hazard severity.

`unknown` means that no official level is known. An extreme hazard can still be present: see `highest_hazard_severity`. `unknown` is never an all-clear. After an incomplete check the last known level is kept, unless a tracked person has moved since that level was found. After a failed check the sensor is `unavailable`. The sensor does not say which incident has the level, or whether it covers you: check **Inside Emergency Zone**.

---

#### highest_hazard_severity

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_highest_hazard_severity` |
| **State** | Highest raw hazard severity (`extreme`, `severe`, `moderate`, `minor`), `unclassified` (no recognised severity among the incidents counted), or `unknown` (no reading) |

**Description:** State mode uses incidents in the state. Zone and Person modes use incidents near the location and incidents whose warning area covers the location, even when the centre is far away. Raw severity is independent of the Australian Warning System tier.

**This sensor does not say which incident is the most severe, or whether it covers you.** Check **Inside Emergency Zone** and its `incidents` list for hazards that cover the location. Follow official warnings. An empty list is not proof of safety.

**Before you update:** older releases counted only nearby incidents here, so automations that use this sensor can now run more often. Disable old copies of Emergency Briefing first: they can say “No active emergencies” when they run ([#281](https://github.com/troykelly/homeassistant-abcemergency/issues/281)).

**Untiered extreme:** With just one extreme hazard, nearby or covering the location, and no official tier on a complete check, `active_alert` stays ON and `emergency_warning`, `watch_and_act` and `advice` stay OFF. Treat it as an urgent hazard: check the source instructions and follow the issuing authority. It is never an all-clear.

---

#### bushfires

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_bushfires` |
| **State** | Integer count, or `unknown` when a `0` is not confirmed by a complete check ([when](#when-a-count-reads-unknown)) |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of active bushfire/grass fire incidents. State mode counts them in the state. Zone and Person modes count each one that is nearby or whose warning area covers the location, even when its centre is outside your radius ([#477](https://github.com/troykelly/homeassistant-abcemergency/issues/477)). Each incident counts once. Reads `0` only after a complete check, and `unknown` when an incomplete check found none. The `incidents` list holds exactly the counted incidents.

**Example state:** `7`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of bushfire incidents only |
| `entity_ids` | list | Array of geo_location entity IDs for bushfire incidents |

Each incident contains: `headline`, `alert_level`, `event_type`, `distance_km`, `direction`

**Example attributes:**
```yaml
incidents:
  - headline: "Milsons Gully"
    alert_level: "extreme"
    event_type: "Bushfire"
    distance_km: 12.4
    direction: "NW"
```

---

#### floods

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_floods` |
| **State** | Integer count, or `unknown` when a `0` is not confirmed by a complete check ([when](#when-a-count-reads-unknown)) |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of active flood incidents. State mode counts them in the state. Zone and Person modes count each one that is nearby or whose warning area covers the location, even when its centre is outside your radius ([#477](https://github.com/troykelly/homeassistant-abcemergency/issues/477)). Each incident counts once. Reads `0` only after a complete check, and `unknown` when an incomplete check found none. The `incidents` list holds exactly the counted incidents.

**Example state:** `3`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of flood incidents only |
| `entity_ids` | list | Array of geo_location entity IDs for flood incidents |

Each incident contains: `headline`, `alert_level`, `event_type`, `distance_km`, `direction`

---

#### storms

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_storms` |
| **State** | Integer count, or `unknown` when a `0` is not confirmed by a complete check ([when](#when-a-count-reads-unknown)) |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of active storm/severe weather incidents. State mode counts them in the state. Zone and Person modes count each one that is nearby or whose warning area covers the location, even when its centre is outside your radius ([#477](https://github.com/troykelly/homeassistant-abcemergency/issues/477)). Each incident counts once. Reads `0` only after a complete check, and `unknown` when an incomplete check found none. The `incidents` list holds exactly the counted incidents.

**Example state:** `12`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of storm incidents only |
| `entity_ids` | list | Array of geo_location entity IDs for storm incidents |

Each incident contains: `headline`, `alert_level`, `event_type`, `distance_km`, `direction`

---

#### data_check

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_data_check` |
| **Name** | Data Check |
| **State** | `starting`, `complete`, `incomplete`, `failed`, `stale`, and for a Person also `location_not_checked` |
| **Category** | Diagnostic |

**Description:** Says if the last check read all the data, and if not, why. It is about the data, not about danger. No state means that there are no warnings.

`complete` means that the integration could check the replies, not that the area is safe. A State entry can show `complete` even when all four alerts are `on` ([#485](https://github.com/troykelly/homeassistant-abcemergency/issues/485)). Do not infer `complete` from a zero count or an alert that is `off`.

| State | Text you see | What it means | What to do |
|-------|--------------|---------------|------------|
| `starting` | First check running | Home Assistant started or the entry was reloaded. There is no result yet. | Wait a minute. |
| `complete` | All data read | The last check read all the data that ABC Emergency sent for this entry. There can still be warnings. | Read the warnings as usual. |
| `incomplete` | Feed check incomplete | Some data was missing, unusable or could not be verified. Check the warnings that are shown. There can be more. | Check your local emergency service. |
| `failed` | Check failed | The last check got no usable answer. The other entities are `unavailable` or do not exist yet. Interrupted alert setup also reports `failed`, but an alert can stay `on` as described below. | Check your local emergency service. Then check the internet connection or recover the entry as described below. |
| `stale` | No recent check | No check has finished for more than 10 minutes. The other entities can still show old values. | Check your local emergency service. Then reload the entry, and see if polling is switched off for it. |
| `location_not_checked` | Location not checked | Person only. Warnings were not checked for where the person is now. The `reason` attribute says why. | See the reasons below. |

**State name and counts.** The reply must name the requested state, and its state count must match the exact number of incident cards for that state. The search total normally counts all cards, including cards from neighbouring states. If the search total is `0` with cards present, Data Check treats that zero as advisory only when the state count matches the exact local count. This includes a local count of `0` when all cards are from neighbouring states. A real mismatch leaves the check `incomplete` and preserves known warnings rather than clearing them.

**Missing state information.** For compatibility with [older replies](https://github.com/troykelly/homeassistant-abcemergency/issues/146), an entry with no prior evidence of state information can still use readable records when both the state name and state count are absent. A matching search total alone does not identify the state. Even on first install, an empty reply like this can give `0`, `off` and a new Last Successful Feed Check while Data Check says `incomplete`. Check official sources.

During a session, once a search includes a state name or state count, even a contradictory one, later searches for that state need the name and counts to meet the rules above. A conflicting search total on otherwise readable cards also sets this rule. A later reply without that evidence can report warnings but cannot establish an all-clear or advance the feed time. A neighbouring state with older replies does not change the rule for the first state. Mixed replies leave Data Check `incomplete`.

After a complete, verified check with an accepted history checkpoint, an orderly entry unload or Home Assistant shutdown saves one flag in the incident history. The flag contains no state names or locations. On restart, that flag requires proof for every state, because the entry cannot identify the previous searches. This can also affect a Person who moves to an area with older replies. A mixed or partial check alone does not set the flag. A crash or forced stop before the final write, entry removal, lost history or a failed save can leave the entry without it.

Reloads and restarts do not restore the previous live warning or feed time. With the flag set and only an empty reply without state information, Emergency Warning is `unavailable`, not `off`, and the count is `unknown` until a usable result arrives.

**Interrupted alert setup.** Data Check shows `failed`. Alert entities are `unavailable` or not yet present, except a binary alert that was already `on` can stay `on` so it does not falsely clear. The entry does not poll or publish new warnings until it successfully recovers. Check official warnings from your local emergency service. To recover, explicitly reload the entry or disable and re-enable it. If an early retry cannot finish because setup work is still pending, try again after that work finishes.

| `reason` | Text you see | What to do |
|----------|--------------|------------|
| `no_location` | No position | Check that the person has a device that shares its position. |
| `location_changed` | Position changed, waiting for the next check | Wait for the next check, usually within 5 minutes. |
| `outside_area` | Outside the area that ABC Emergency reports on | Use a local warning service. |

If more than one applies, the first in this order is shown: `starting`, `stale`, `failed`, `location_not_checked`, `incomplete`, `complete`. A failed check because the person entity is missing shows `location_not_checked`.

A State entry reports only the data of its own state. A Zone or Person near a border needs the data of each state in range, so one missing state gives `incomplete`. The entity never names a state, a place or a warning. [Diagnostics](troubleshooting.md#coverage-codes) give a more exact code.

**It stays available** when the other entities are `unavailable`. It is `unavailable` only while the entry is unloaded.

**It is not the same as Last Successful Feed Check.** That sensor gives the time of the last feed the alert entities accepted since setup. Data Check also checks the state and counts, including for older replies as described above.

**History:** a new row is added only when the state changes. The `reason` and, for a Person, the name are not recorded. History can still show when a person's location was not checked. See [Recorder history](recorder-history.md#data-check-history-of-a-person).

**Example:** send a message when the data has not been complete for 30 minutes. It does not run for a person who is away.

```yaml
automation:
  - alias: "ABC Emergency data is not complete"
    trigger:
      - platform: state
        entity_id: sensor.abc_emergency_home_data_check
        to:
          - incomplete
          - failed
          - stale
        for: "00:30:00"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "ABC Emergency data is not complete"
          message: "Warnings can be missing. Check your local emergency service."
```

The 30 minutes start again when the state changes, for example from `incomplete` to `failed`.

---

### Zone/Person Mode Only

These sensors are only created for Zone and Person mode instances (not State mode).

#### incidents_nearby

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_nearby_incidents` |
| **State** | Integer count, or `unknown` when a `0` is not confirmed by a complete check ([when](#when-a-count-reads-unknown)) |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of incidents within your configured alert radii. Different incident types have different radii (e.g., bushfires 50km, structure fires 10km). Only the centre counts: a warning that covers the location while its centre is outside the radius is not counted and not listed in `incidents`. Use Inside Emergency Zone, or the level and type counts, for those. Reads `0` only after a complete check, and `unknown` when an incomplete check found none. The `incidents` list holds exactly the counted incidents.

**Example state:** `2`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of nearby incidents with details |
| `entity_ids` | list | Array of geo_location entity IDs for nearby incidents |

Each incident in the `incidents` list contains:
- `headline` (string): Incident location description
- `alert_level` (string): Confirmed Australian Warning System tier (`extreme`, `severe`, `moderate`, or empty). `minor` is hazard only: it is set when the hazard severity is `minor` and no official tier is confirmed. Can be empty while `hazard_severity` is `extreme`; see `highest_hazard_severity`
- `event_type` (string): Type of incident (Bushfire, Flood, Storm, etc.)
- `distance_km` (float): Distance from monitored location in km
- `direction` (string): Compass direction (N, NE, E, etc.)

**Example attributes:**
```yaml
incidents:
  - headline: "Milsons Gully"
    alert_level: "extreme"
    event_type: "Bushfire"
    distance_km: 12.4
    direction: "NW"
  - headline: "Severe Thunderstorm"
    alert_level: "moderate"
    event_type: "Storm"
    distance_km: 45.0
    direction: "SE"
entity_ids:
  - geo_location.abc_emergency_home_auremer_12345
  - geo_location.abc_emergency_home_auremer_67890
```

---

#### nearest_incident

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_nearest_incident` |
| **State** | Distance in kilometers |
| **Device Class** | `distance` |
| **State Class** | `measurement` |
| **Unit** | `km` |

**Description:** Distance to the nearest emergency incident from your monitored location.

**State:** Numeric value in kilometers, rounded to 1 decimal place. Returns `unknown` if no incidents exist.

**Example state:** `12.4`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `headline` | string | Brief description of the incident |
| `alert_level` | string | Warning level (`extreme`, `severe`, `moderate`, `minor`) |
| `event_type` | string | Type of incident (Bushfire, Flood, Storm, etc.) |
| `direction` | string | Compass direction to the incident (N, NE, E, etc.) |
| `notification_incident` | object or null | The one incident to describe in a notification (see below). `null` when nothing qualifies or the location is unknown |

The legacy attributes above always describe the **nearest** incident of any severity. `notification_incident` is additive and may describe a different incident. It is selected once per update from incidents whose polygon contains your location **or** whose centroid is within your configured radius. Ranking: an explicit official warning tier first (Emergency Warning, then Watch and Act, then Advice, then incidents with no official tier). Ties go to an incident whose polygon contains the location, then the nearer one, then the lower incident ID. All of its fields come from that single incident:

| Field | Type | Description |
|-------|------|-------------|
| `id` | string | Incident ID (stable identity, even when headlines are blank or repeated) |
| `headline` | string | That incident's headline (may be empty) |
| `official_warning_tier` | string or null | Explicitly issued tier; `null` means no official tier was issued (a hazard, not an all-clear) |
| `contains_point` | bool | `true` only when that incident's polygon contains the location |
| `distance_km` | float or null | Distance to that incident's reported location |
| `event_type` | string | Incident type |
| `hazard_severity` | string | Raw source hazard severity, independent of the tier |
| `warning_url` | string or null | Validated ABC link for that incident |
| `notice_id` | int or null | Number of a newly selected tiered feed record (see below) |
| `notice_effective` | string or null | When that incident's notice takes effect according to the source, in the `updated` format. Not a hazard start (see [Notice times](#notice-times)). `null` when the source gives no usable time, and always `null` in Person events |
| `notice_sent` | string or null | When the source sent that incident's notice, in the `updated` format, or `null` |

`notice_id` lets your own automation see that a different feed record became the selected one, also when a second warning replaces the first at the same level. A new number means a tiered record that this integration selected for the first time, at a new level, or whose area now covers the location. It does **not** mean that the warning is fresh or newly issued: a warning issued years ago, for example in 2019, that is still in the feed gets a number. `notification_incident` has no freshness field, so the age of the selected warning is not known from it. Do not read it as current. The `warning_freshness` and `warning_age_seconds` attributes of the nearest incident sensor describe the nearest incident, which can be a different one. The number stays the same while that warning stays selected. It is `null` for an untiered incident, and when an announced warning is selected again. Trigger on the `notification_incident` attribute and act when `notice_id` is not `null` and differs from the previous one. Its limits:

- A warning is identified by its source ID only, and the integration cannot know how an agency assigns IDs. The same event under a new ID gets a new number. A new or updated warning that an agency issues under a present ID gets none, unless its level or covering area changes.
- A record that is present but was never the selected one gets a number when it becomes the selected one.
- A warning that leaves a complete feed, changes level, or stops covering the location gets a new number if that state returns. A person near a boundary can receive more than one message.
- A cancelled refresh that leaves the sensor available keeps the number.
- A failed or partial refresh removes nothing from this memory, and a lower level seen only in a partial refresh is not numbered. So while the feed stays partial, a warning that ends and then returns with the same ID and level is not numbered again.
- A restart or reload forgets the memory, so present warnings are numbered again.
- Records that share one ID but disagree between state feeds are not reconciled: the number follows whichever record the integration kept ([#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282)).
- It describes the data, not delivery. It does not show that any notification was sent or received, and it starts no retry.
- The shipped [Tiered Notifications blueprint](automations.md#tiered-notifications-by-warning-level) sends once per new `notice_id` ([#286](https://github.com/troykelly/homeassistant-abcemergency/issues/286)). Copies imported before that fix watch only the tier: they can stay silent when a different warning replaces it at the same tier or when the warning starts covering the monitored location at the same tier, and after a total outage they can notify again for the same warning without a new `notice_id`. Re-import the blueprint: updating the integration does not update it. Keep other warnings enabled and follow official emergency warnings.

**Example attributes:**
```yaml
headline: "Milsons Gully"
alert_level: "extreme"
event_type: "Bushfire"
direction: "NW"
notification_incident:
  id: "AUREMER-72f8a1"
  headline: "Milsons Gully"
  official_warning_tier: "Emergency Warning"
  contains_point: false
  distance_km: 12.4
  event_type: "Bushfire"
  hazard_severity: "extreme"
  warning_url: "https://www.abc.net.au/emergency/warning/AUREMER-72f8a1"
  notice_id: 1
  notice_effective: "2026-12-25T06:00:00+11:00"
  notice_sent: "2026-12-24T10:59:56+11:00"
```

---

#### warning_state

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_warning_state` |
| **State** | `inside`, `nearby`, `none`, or `unknown` |

**Description:** A single dashboard-friendly state for a monitored point (zone or person). It separates four distinct outcomes so a dashboard never shows a false "safe" reading:

| State | Meaning |
|-------|---------|
| `inside` | The monitored point is inside at least one incident polygon. Takes precedence over `nearby`. |
| `nearby` | No containing incident, but at least one incident centroid is within the configured radius. |
| `none` | Location is known and no incident qualifies as inside or nearby. |
| `unknown` | The location or feed is unavailable (for example, a tracked person has lost GPS), or this is a state/region instance with no single monitored point. **Never** reported as `none`. |

**Example state:** `inside`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `location_available` | bool | Whether the monitored point currently has a usable location |
| `inside_count` | int | Number of incidents whose polygon contains the monitored point |
| `inside_official_warning_tier` | string or null | Highest explicit AWS tier among containing incidents, or `null` |
| `nearby_count` | int or null | Number of incidents within the configured radius, or `null` when location is unavailable |
| `nearby_official_warning_tier` | string or null | Highest explicit AWS tier among nearby incidents, or `null` |

**Example attributes:**
```yaml
location_available: true
inside_count: 1
inside_official_warning_tier: "Emergency Warning"
nearby_count: 2
nearby_official_warning_tier: "Watch and Act"
```

See [Dashboard Walkthrough](dashboard-walkthrough.md) for a no-custom-card dashboard built on this sensor.

---

### Alert-Level Count Sensors

These sensors count incidents by Australian Warning System alert level. Available for all instance types.

#### emergency_warnings

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_emergency_warnings` |
| **State** | Integer count, or `unknown` when a `0` is not confirmed by a complete check ([when](#when-a-count-reads-unknown)) |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of incidents with an official Emergency Warning (red) tier - the highest confirmed alert level indicating immediate danger. Incidents with raw `extreme` hazard severity but no official tier are not counted here; see `highest_hazard_severity`. State mode counts them in the state. Zone and Person modes count each one that is nearby or whose warning area covers the location, even when its centre is outside your radius ([#477](https://github.com/troykelly/homeassistant-abcemergency/issues/477)). Each incident counts once. Reads `0` only after a complete check, and `unknown` when an incomplete check found none.

**Example state:** `2`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of Emergency Warning incidents |
| `entity_ids` | list | Array of geo_location entity IDs |
| `containing_count` | int | Number of Emergency Warning polygons containing your location (Zone/Person only) |

**Example attributes:**
```yaml
incidents:
  - id: "AUREMER-12345"
    headline: "Bushfire at Milsons Gully"
    alert_level: "extreme"
    event_type: "Bushfire"
    distance_km: 12.4
    direction: "NW"
    contains_point: true
    has_polygon: true
entity_ids:
  - geo_location.abc_emergency_home_auremer_12345
containing_count: 1
```

---

#### watch_and_acts

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_watch_and_acts` |
| **State** | Integer count, or `unknown` when a `0` is not confirmed by a complete check ([when](#when-a-count-reads-unknown)) |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of incidents with an official Watch and Act (orange/severe) tier - conditions are changing and you should prepare to act. State mode counts them in the state. Zone and Person modes count each one that is nearby or whose warning area covers the location, even when its centre is outside your radius ([#477](https://github.com/troykelly/homeassistant-abcemergency/issues/477)). Each incident counts once. Reads `0` only after a complete check, and `unknown` when an incomplete check found none.

**Example state:** `3`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of Watch and Act incidents |
| `entity_ids` | list | Array of geo_location entity IDs |
| `containing_count` | int | Number of Watch and Act polygons containing your location (Zone/Person only) |

---

#### advices

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_advices` |
| **State** | Integer count, or `unknown` when a `0` is not confirmed by a complete check ([when](#when-a-count-reads-unknown)) |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of incidents with an official Advice (yellow/moderate) tier - an incident has started and you should stay informed. State mode counts them in the state. Zone and Person modes count each one that is nearby or whose warning area covers the location, even when its centre is outside your radius ([#477](https://github.com/troykelly/homeassistant-abcemergency/issues/477)). Each incident counts once. Reads `0` only after a complete check, and `unknown` when an incomplete check found none.

**Example state:** `5`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of Advice incidents |
| `entity_ids` | list | Array of geo_location entity IDs |
| `containing_count` | int | Number of Advice polygons containing your location (Zone/Person only) |

---

## Binary Sensors

Binary sensors are created for all instance types and are ideal for automations.

### active_alert

| Property | Value |
|----------|-------|
| **Entity ID** | `binary_sensor.abc_emergency_*_active_alert` |
| **Device Class** | `safety` |
| **On when** | An incident meets the mode-specific criteria below |

**Description:** On when a warning area covers the monitored location or an incident is nearby, including an untiered hazard with no official warning level. The sensor does not say which incident turned it on: Nearest Incident can be a different one. Check **Inside Emergency Zone** and its `incidents` list. Never use OFF as an all-clear.

**Behavior by mode:**
- **State mode:** On when `incidents_total > 0`.
- **Zone mode:** On when the monitored point is inside any incident polygon (`inside_polygon` is ON, containing count > 0) or `incidents_nearby > 0` (an incident centroid within your radii). A large polygon whose centroid is outside your radius still turns this ON while it contains your location, even though `incidents_nearby` stays `0`.
- **Person mode:** On when the person is inside any incident polygon or `incidents_nearby > 0`, the same as Zone mode. Before v0.4.158 a polygon alone did not turn this sensor ON, so automations that use it can now run more often. **Disable old copies of Emergency Briefing first:** they can say “No active emergencies” when this sensor turns on ([#281](https://github.com/troykelly/homeassistant-abcemergency/issues/281)).

`incidents_nearby` and the per-level `containing_count` attributes keep their own meanings: `incidents_nearby` counts only incidents whose centroid is within your radii, and `containing_count` counts only incidents whose polygon contains your location. For Zone/Person modes, containment can activate the corresponding warning-level binary sensors (`emergency_warning`, `watch_and_act`, `advice`) even if the incident centroid is outside your radius; it does not change the proximity count. The level and type counts (`emergency_warnings`, `bushfires` and the others) include those covering incidents ([#477](https://github.com/troykelly/homeassistant-abcemergency/issues/477)).

---

### emergency_warning

| Property | Value |
|----------|-------|
| **Entity ID** | `binary_sensor.abc_emergency_*_emergency_warning` |
| **Device Class** | `safety` |
| **On when** | Emergency Warning (red) level active |

**Description:** Indicates an official Emergency Warning (red) tier affecting the monitored area, whether nearby or containing your monitored point. This means you may be in danger and should act immediately. An untiered extreme hazard does not turn this ON. For Zone and Person, check **Inside Emergency Zone** as well. Follow official warnings.

**Attributes (when on):**

For Zone/Person modes:
| Attribute | Type | Description |
|-----------|------|-------------|
| `count` | integer | Number of Emergency Warning incidents |
| `nearest_headline` | string | Description of nearest red-level incident |
| `nearest_distance_km` | float | Distance to nearest in km |
| `nearest_direction` | string | Compass direction |

For State mode:
| Attribute | Type | Description |
|-----------|------|-------------|
| `count` | integer | Total Emergency Warning incidents in state |
| `headline` | string | Description of first red-level incident |

---

### watch_and_act

| Property | Value |
|----------|-------|
| **Entity ID** | `binary_sensor.abc_emergency_*_watch_and_act` |
| **Device Class** | `safety` |
| **On when** | Watch and Act (orange) OR Emergency Warning (red) active |

**Description:** Indicates Watch and Act level or higher affecting the monitored area, whether nearby or containing your monitored point. Conditions are changing and you should prepare to take action.

**Note:** This sensor is "on" for both Watch and Act AND Emergency Warning levels, making it useful for "at least this severity" automations.

**Attributes:** Same structure as `emergency_warning`, but includes incidents at both levels.

---

### advice

| Property | Value |
|----------|-------|
| **Entity ID** | `binary_sensor.abc_emergency_*_advice` |
| **Device Class** | `safety` |
| **On when** | Any warning level active (Advice, Watch and Act, or Emergency Warning) |

**Description:** Indicates any official warning is active. An incident has started and you should stay informed.

**Note:** This is the most sensitive alert level - it turns on for any official warning.

---

## Binary Sensor Hierarchy

The warning-level sensors form a hierarchy: an Emergency Warning also activates Watch and Act and Advice; Watch and Act also activates Advice. `active_alert` is separate: it turns on for any incident that covers the monitored location or is nearby, with or without an official tier. In State mode it follows any incident in the state.

```
emergency_warning: ON → watch_and_act: ON → advice: ON
```

The table assumes a complete check and a nearby incident for Zone and Person. An incident that covers the location counts even when its centre is far away.

| Scenario | emergency_warning | watch_and_act | advice | active_alert |
|----------|-------------------|---------------|--------|--------------|
| No incidents | OFF | OFF | OFF | OFF |
| Minor incident (no warning) | OFF | OFF | OFF | ON |
| Advice level | OFF | OFF | ON | ON |
| Watch and Act | OFF | ON | ON | ON |
| Emergency Warning | ON | ON | ON | ON |
| Untiered extreme hazard (no official tier) | OFF | OFF | OFF | ON |

---

## Containment Binary Sensors (Zone/Person Mode Only)

These sensors indicate when your monitored location is **inside** the actual boundary of an emergency incident polygon. This is different from proximity sensors which only check distance.

> **Important:** For comprehensive containment documentation, ready-to-use blueprints, and safety automations, see the **[Containment Safety Guide](containment-safety.md)**.

> **Important:** Containment sensors are only available for Zone and Person instance types. State mode monitors an entire state, not a specific point, so containment detection doesn't apply.

### inside_polygon

| Property | Value |
|----------|-------|
| **Entity ID** | `binary_sensor.abc_emergency_*_inside_polygon` |
| **Device Class** | `safety` |
| **On when** | Your location is inside ANY emergency polygon |

**Description:** Indicates whether your monitored location is physically inside the boundary of any emergency incident. This is the most critical indicator - being inside an emergency zone is fundamentally different from being nearby.

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `containing_count` | int | Number of polygons containing your location |
| `highest_alert_level` | string | Highest alert level of containing incidents |
| `containing_entity_ids` | list | Array of geo_location entity IDs for containing incidents |
| `incidents` | list | Details of each containing incident |

The `containing_entity_ids` attribute contains entity IDs of incidents that contain your location. Use this for filtering map displays to show only the incidents affecting you:

`entity_ids` (sensors) and `containing_entity_ids` use the entity ID that Home Assistant assigned to each marker, including a collision suffix or your rename. An incident with no live marker (disabled or deleted) is listed in `incidents` only, so do not match the two lists by position.

```yaml
type: custom:abc-emergency-map-card
geo_location_sources:
  - binary_sensor.abc_emergency_home_inside_polygon  # Uses containing_entity_ids
```

Each incident in the `incidents` list contains:
- `id` (string): Unique incident identifier
- `headline` (string): Incident description
- `alert_level` (string): Warning level
- `alert_text` (string): Warning text (e.g., "Emergency Warning")
- `event_type` (string): Type of incident

**Example attributes:**
```yaml
containing_count: 2
highest_alert_level: "extreme"
containing_entity_ids:
  - geo_location.abc_emergency_home_auremer_123456
  - geo_location.abc_emergency_home_auremer_123457
incidents:
  - id: "AUREMER-123456"
    headline: "Bushfire at Milsons Gully"
    alert_level: "extreme"
    alert_text: "Emergency Warning"
    event_type: "Bushfire"
  - id: "AUREMER-123457"
    headline: "Flood Warning"
    alert_level: "severe"
    alert_text: "Watch and Act"
    event_type: "Flood"
```

---

### inside_emergency_warning

| Property | Value |
|----------|-------|
| **Entity ID** | `binary_sensor.abc_emergency_*_inside_emergency_warning` |
| **Device Class** | `safety` |
| **On when** | Inside an Emergency Warning (red/extreme) polygon |

**Description:** Indicates you are inside an official Emergency Warning zone. This means you may be in immediate danger and should act now. An untiered extreme hazard does not set this ON; check the source instructions.

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `count` | int | Number of Emergency Warning polygons containing you |
| `containing_entity_ids` | list | Array of geo_location entity IDs for Emergency Warning incidents containing you |
| `incidents` | list | Details of containing Emergency Warning incidents |

---

### inside_watch_and_act

| Property | Value |
|----------|-------|
| **Entity ID** | `binary_sensor.abc_emergency_*_inside_watch_and_act` |
| **Device Class** | `safety` |
| **On when** | Inside a Watch and Act (orange/severe) OR Emergency Warning polygon |

**Description:** Indicates you are inside a Watch and Act or higher level zone. Conditions are changing and you should prepare to take action.

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `count` | int | Number of Watch and Act (or higher) polygons containing you |
| `containing_entity_ids` | list | Array of geo_location entity IDs for Watch and Act (or higher) incidents containing you |
| `incidents` | list | Details of containing incidents at this level or higher |

---

### inside_advice

| Property | Value |
|----------|-------|
| **Entity ID** | `binary_sensor.abc_emergency_*_inside_advice` |
| **Device Class** | `safety` |
| **On when** | Inside any warning level polygon (Advice, Watch and Act, or Emergency Warning) |

**Description:** Indicates you are inside any official warning zone. Stay informed about the incident affecting your location.

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `count` | int | Number of warning polygons containing you |
| `containing_entity_ids` | list | Array of geo_location entity IDs for all incidents containing you |
| `incidents` | list | Details of all containing incidents |

---

## Containment Events

The integration fires events when your containment status changes. These are useful for automation triggers.

> **Important:** For comprehensive containment documentation, ready-to-use blueprints, and safety automations, see the **[Containment Safety Guide](containment-safety.md)**.

### When reports share an ID but disagree

If source reports share an ID but disagree, the integration cannot confirm which report describes the same warning. It skips new-incident events and containment entry, exit, and severity-change events for that ambiguous ID. The first complete refresh without the conflict sets a new containment baseline. It does not report a transition from the ambiguous data.

Positive warning sensors and periodic `abc_emergency_inside_polygon` events can still report a warning that the data supports. For example, a nearby Emergency Warning point and an Advice area that covers the location are separate observations. The point does not make the location part of an Emergency Warning area.

Do not rely only on transition events for safety automations. Also monitor the relevant nearby and inside warning sensors, and check current official warnings. No event, an incomplete feed, or an unavailable sensor does not mean all clear.

### abc_emergency_entered_polygon

Fired when your monitored location **enters** an emergency polygon.

**Event Data:**

| Field | Type | Description |
|-------|------|-------------|
| `config_entry_id` | string | Config entry ID |
| `instance_name` | string | "Home Zone", "Troy", etc. |
| `instance_type` | string | "zone" or "person" |
| `incident_id` | string | Unique incident ID |
| `headline` | string | Incident headline |
| `event_type` | string | "Bushfire", "Flood", etc. |
| `alert_level` | string | "extreme", "severe", "moderate", "minor" |
| `alert_text` | string | "Emergency Warning", "Watch and Act", "Advice" |
| `monitored_latitude` | float or none | Zone latitude. Always none for a person entry |
| `monitored_longitude` | float or none | Zone longitude. Always none for a person entry |
| `location_name` | string | Zone or person name |
| `entity_id` | string | The entry's [Activity anchor](activity-timeline.md), when enabled |
| `latitude` | float or none | Incident centroid latitude. None for a person entry |
| `longitude` | float or none | Incident centroid longitude. None for a person entry |

---

### abc_emergency_exited_polygon

Fired when your monitored location **exits** an emergency polygon.

Same event data structure as `abc_emergency_entered_polygon`.

---

### abc_emergency_inside_polygon

Fired on **each update** while inside a polygon. Useful for periodic reminders.

Same event data structure as `abc_emergency_entered_polygon`.

> **Note:** The first data load sets a baseline without containment events. On later refreshes, `abc_emergency_inside_polygon` can repeat without a transition.

---

### abc_emergency_containment_severity_changed

Reports a change in official warning tier while the incident continues to cover the monitored point. It does not report every change shown by a sensor.

If a dated update goes backwards, even after repeats without a usable update time, the integration withholds this event. A later complete observation with a strictly newer update time and consistent identity establishes a baseline without firing the event. For example, you may see an Emergency Warning without an escalation event. Monitor the warning sensors too and check official warnings. The comparison is in memory, not across reloads, and does not establish the order of undated reports or polygon changes.

**Event Data:**

| Field | Type | Description |
|-------|------|-------------|
| `config_entry_id` | string | Config entry ID |
| `instance_name` | string | "Home Zone", "Troy", etc. |
| `instance_type` | string | "zone" or "person" |
| `incident_id` | string | Unique incident ID |
| `headline` | string | Incident headline |
| `event_type` | string | "Bushfire", "Flood", etc. |
| `alert_level` | string | Current alert level ("extreme", "severe", "moderate", "minor") |
| `alert_text` | string | Current warning text ("Emergency Warning", "Watch and Act", "Advice") |
| `previous_alert_level` | string | Previous alert level |
| `previous_alert_text` | string | Previous warning text |
| `new_alert_level` | string | New alert level (same as `alert_level`) |
| `new_alert_text` | string | New warning text (same as `alert_text`) |
| `escalated` | bool | `true` if severity increased, `false` if decreased |
| `monitored_latitude` | float or none | Zone latitude. Always none for a person entry |
| `monitored_longitude` | float or none | Zone longitude. Always none for a person entry |
| `latitude` | float or none | Incident centroid latitude. None for a person entry |
| `longitude` | float or none | Incident centroid longitude. None for a person entry |

**Example automation:**

```yaml
automation:
  - alias: "Emergency Escalated While Inside"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_containment_severity_changed
        event_data:
          escalated: true
    action:
      - service: notify.mobile_app_phone
        data:
          title: "⚠️ EMERGENCY ESCALATED"
          message: >
            {{ trigger.event.data.headline }} has escalated from
            {{ trigger.event.data.previous_alert_text }} to
            {{ trigger.event.data.new_alert_text }}!
            You are INSIDE this emergency zone.
          data:
            priority: critical
            channel: alarm
```

---

## Geo-Location Entities

When enabled, the integration creates geo-location entities for mapping incidents.

### Geo-Location Entity

| Property | Value |
|----------|-------|
| **Entity ID** | `geo_location.abc_emergency_*_{incident_id}` |
| **State** | Distance in km |
| **Latitude** | Incident location |
| **Longitude** | Incident location |

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `source` | string | Instance title for map filtering (e.g., `ABC Emergency (Home)`) |
| `agency` | string | Reporting emergency service (e.g., `NSW Rural Fire Service`) |
| `alert_level` | string | Warning level |
| `alert_text` | string | Warning level text (e.g., `Advice`, `Watch and Act`, `Emergency`) |
| `event_type` | string | Type of incident |
| `event_icon` | string | Icon identifier for the event type |
| `status` | string | Current incident status |
| `direction` | string | Compass direction from monitored location |
| `updated` | string \| null | ISO 8601 timestamp of the source's last update, or null without a usable timestamp. A timestamp does not guarantee a known age: `warning_freshness` can be `unknown` after a host clock correction. Guard templates with `as_timestamp(state_attr(entity, 'updated'), default=none)` |
| `notice_effective` | string \| null | When the notice takes effect according to the source, in the `updated` format. Not a hazard start: see [Notice times](#notice-times) |
| `notice_sent` | string \| null | When the source sent the notice, in the `updated` format |
| `size` | string | Affected area size (for fires, when available) |
| `abc_radio_station` | string | Affected ABC local radio station brand name (e.g., `ABC Radio Sydney`), present only when the source carries this regional metadata |
| `abc_radio_url` | string | Public ABC local radio live-audio page for that station (e.g., `https://www.abc.net.au/sydney/live`), present only when a safe link could be built |

Both `abc_radio_station` and `abc_radio_url` are a regional broadcast reference,
not the official warning. The station may be relevant to the affected area, but
it carries no guarantee of covering this specific incident, and it is never a
substitute for `warning_url` or `instructions`. A failed or missing lookup
(no regional metadata, or an unrecognized region slug) simply omits both
attributes; it never affects the incident's warning tier or instructions
(issue #147). See [Accessible Radio Station Links](#accessible-radio-station-links)
below for a links-only dashboard presentation.

**GeoJSON Geometry Attributes:**

These attributes expose polygon geometry data for advanced map rendering with the [ABC Emergency Map Card](https://github.com/troykelly/lovelace-abc-emergency-map):

| Attribute | Type | Description |
|-----------|------|-------------|
| `geojson_geometry` | object | Full GeoJSON geometry object (Point or Polygon) |
| `geometry_type` | string | Geometry type: "Point" or "Polygon" |
| `polygon_coordinates` | list | Coordinate arrays (when polygon available) |
| `has_polygon` | bool | True if incident has polygon boundary data |

**Example GeoJSON attributes (Point - no polygon data):**
```yaml
geojson_geometry:
  type: "Point"
  coordinates: [151.2093, -33.8688]
geometry_type: "Point"
polygon_coordinates: null
has_polygon: false
```

**Example GeoJSON attributes (Polygon - with boundary data):**
```yaml
geojson_geometry:
  type: "Polygon"
  coordinates:
    - - [151.0, -33.8]
      - [151.1, -33.8]
      - [151.1, -33.9]
      - [151.0, -33.9]
      - [151.0, -33.8]
geometry_type: "Polygon"
polygon_coordinates:
  - - [151.0, -33.8]
    - [151.1, -33.8]
    - [151.1, -33.9]
    - [151.0, -33.9]
    - [151.0, -33.8]
has_polygon: true
```

**Note:** The `source` attribute matches your configuration title exactly. Use this in map card `geo_location_sources` to filter incidents by instance. For example:

```yaml
type: map
geo_location_sources:
  - "ABC Emergency (Home)"  # Must be quoted due to spaces/parentheses
```

---

### Accessible Radio Station Links

`abc_radio_station` and `abc_radio_url` (issue #147) describe the ABC local
radio station that may cover the affected area, with a plain, user-initiated
link to that station's public live-audio page. The integration never plays,
polls, or streams that page itself: opening it is the listener's own action.

A links-only markdown card keeps the distinction clear — regional broadcast
versus official warning — and gives the link a real accessible name instead of
a bare URL, so a keyboard or screen-reader user hears "Listen to ABC Radio
Sydney" rather than just the link text:

```yaml
type: markdown
content: |
  {% set station = state_attr('sensor.abc_emergency_home_nearest_incident', 'abc_radio_station') %}
  {% set station_url = state_attr('sensor.abc_emergency_home_nearest_incident', 'abc_radio_url') %}
  {% if station %}
  **Regional radio ({{ station }}):** This is a regional broadcast reference,
  not the official warning instruction.
  {% if station_url %}
  [Listen to {{ station }}]({{ station_url }})
  {% endif %}
  {% endif %}
```

The link text names the station (`Listen to ABC Radio Sydney`), which is
itself the accessible label a screen reader announces for a markdown link —
no separate `aria-label` markup is needed or supported in the Lovelace
markdown card. When `abc_radio_url` is absent (a station lookup failure, or no
regional metadata at all), the card shows the station name alone with no
dead link, and when `abc_radio_station` is also absent the whole block is
skipped.

---

## Using Entities in Automations

### Triggering on Warning Levels

```yaml
# Trigger on any warning
trigger:
  - platform: state
    entity_id: binary_sensor.abc_emergency_home_advice
    to: "on"

# Trigger on Watch and Act or higher
trigger:
  - platform: state
    entity_id: binary_sensor.abc_emergency_home_watch_and_act
    to: "on"

# Trigger only on Emergency Warning
trigger:
  - platform: state
    entity_id: binary_sensor.abc_emergency_home_emergency_warning
    to: "on"
```

### Triggering on Distance

```yaml
# Trigger when nearest incident is within 20km
trigger:
  - platform: numeric_state
    entity_id: sensor.abc_emergency_home_nearest_incident
    below: 20

# Trigger when nearest incident gets closer than 10km
trigger:
  - platform: numeric_state
    entity_id: sensor.abc_emergency_home_nearest_incident
    below: 10
```

### Using Attributes in Messages

```yaml
action:
  - service: notify.mobile_app_phone
    data:
      title: "Emergency Alert"
      message: >
        {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
        is {{ states('sensor.abc_emergency_home_nearest_incident') }}km to the
        {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }}
```

### Conditional Logic Based on Event Type

```yaml
condition:
  - condition: template
    value_template: >
      {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') == 'Bushfire' }}
```

### Using Incidents List in Messages

Access the list of incidents from count sensors:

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
        {{ 'No bushfires listed for the location checked at ' ~ when ~ '. This does not confirm that you are safe.'
           ~ ' If that location has changed, the new one has not been checked.' }}
      s: "{{ 'sensor.' ~ e ~ 'bushfires' }}"
      fires: >-
        {%- set ns = namespace(lines=[]) -%}
        {%- set items = (state_attr(s, 'incidents') or []) | select('mapping') | list -%}
        {%- for i in (items | selectattr('contains_point', 'eq', true) | list) + (items | rejectattr('contains_point', 'eq', true) | list) -%}
        {%- set lvl = i.official_warning_tier if i.official_warning_tier in ['Emergency Warning', 'Watch and Act', 'Advice'] else 'No official level confirmed' -%}
        {%- set dist = "Inside this incident's area" if i.contains_point == true else (i.distance_km | round(1) ~ ' km ' ~ (i.direction or '')) | trim if i.distance_km is number else 'distance not known' -%}
        {%- set ns.lines = ns.lines + ['- ' ~ (i.headline or 'Unnamed incident') ~ ' (' ~ dist ~ ') - ' ~ lvl] -%}
        {%- endfor -%}
        {{ ns.lines }}
      lost: "{{ [lc, ws, z, s] | reject('in', expand([lc, ws, z, s]) | map(attribute='entity_id') | list) | list }}"
      unknown: >-
        {{ 'Status not known. This automation cannot find ' ~ lost | join(', ') ~ '. Check the e: line at the top of its variables, and that those entities are enabled.'
           if lost else 'Status not known. ' ~ reason }}
      official: "Check official warnings: https://www.abc.net.au/emergency"
  - service: notify.mobile_app_phone
    data:
      title: "Bushfire check"
      message: >-
        {{ (cover_head + covering + ongoing
             + ([unknown] if lost else [])
             + ([] if lost and lost != [lc] else
                (([] if complete else ['This list may be incomplete. ' ~ reason]) + fires) if fires else
                ([] if complete else ['Other incidents may not be listed. ' ~ reason]) if reported else
                [] if lost else [nothing] if clear and is_state(s, '0') else [unknown])
             + [official]) | join('\n') }}
```

### Iterating Over All Nearby Incidents

```yaml
# For Zone and Person entries. A State entry has no Warning State sensor:
# this example then says that its sensors cannot be found.
# Test each template in Developer Tools > Template before you rely on it:
# a template error sends no notification.
# Create a summary of all nearby incidents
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
      s: "{{ 'sensor.' ~ e ~ 'nearby_incidents' }}"
      nearby: >-
        {%- set ns = namespace(lines=[]) -%}
        {%- set items = (state_attr(s, 'incidents') or []) | select('mapping') | list -%}
        {%- for i in (items | selectattr('contains_point', 'eq', true) | list) + (items | rejectattr('contains_point', 'eq', true) | list) -%}
        {%- set lvl = i.official_warning_tier if i.official_warning_tier in ['Emergency Warning', 'Watch and Act', 'Advice'] else 'No official level confirmed' -%}
        {%- set dist = "Inside this incident's area" if i.contains_point == true else (i.distance_km | round(1) ~ ' km ' ~ (i.direction or '')) | trim if i.distance_km is number else 'distance not known' -%}
        {%- set ns.lines = ns.lines + ['- ' ~ (i.event_type or 'Incident') ~ ': ' ~ (i.headline or 'Unnamed incident') ~ ' (' ~ dist ~ ') - ' ~ lvl] -%}
        {%- endfor -%}
        {{ ns.lines }}
      lost: "{{ [lc, ws, z, s] | reject('in', expand([lc, ws, z, s]) | map(attribute='entity_id') | list) | list }}"
      unknown: >-
        {{ 'Status not known. This automation cannot find ' ~ lost | join(', ') ~ '. Check the e: line at the top of its variables, and that those entities are enabled.'
           if lost else 'Status not known. ' ~ reason }}
      official: "Check official warnings: https://www.abc.net.au/emergency"
  - service: notify.mobile_app_phone
    data:
      title: "Emergency Update"
      message: >-
        {{ (cover_head + covering + ongoing
             + ([unknown] if lost else [])
             + ([] if lost and lost != [lc] else
                (([] if complete else ['This list may be incomplete. ' ~ reason]) + nearby) if nearby else
                ([] if complete else ['Other incidents may not be listed. ' ~ reason]) if reported else
                [] if lost else [nothing] if clear and is_state(s, '0') and is_state(ws, 'none') else [unknown])
             + [official]) | join('\n') }}
```

---

## Entity State Diagrams

### Binary Sensor State Flow

```
┌──────────────────────────────────────────────────────────────┐
│                    No Active Incidents                       │
│                                                              │
│  active_alert: OFF    advice: OFF    watch_and_act: OFF      │
│  emergency_warning: OFF                                      │
└────────────────────────────┬─────────────────────────────────┘
                             │ Incident starts
                             ▼
┌──────────────────────────────────────────────────────────────┐
│                    Minor Incident (no warning)               │
│                                                              │
│  active_alert: ON     advice: OFF    watch_and_act: OFF      │
│  emergency_warning: OFF                                      │
└────────────────────────────┬─────────────────────────────────┘
                             │ Advice warning issued
                             ▼
┌──────────────────────────────────────────────────────────────┐
│                    Advice Level                              │
│                                                              │
│  active_alert: ON     advice: ON     watch_and_act: OFF      │
│  emergency_warning: OFF                                      │
└────────────────────────────┬─────────────────────────────────┘
                             │ Upgraded to Watch and Act
                             ▼
┌──────────────────────────────────────────────────────────────┐
│                    Watch and Act Level                       │
│                                                              │
│  active_alert: ON     advice: ON     watch_and_act: ON       │
│  emergency_warning: OFF                                      │
└────────────────────────────┬─────────────────────────────────┘
                             │ Upgraded to Emergency Warning
                             ▼
┌──────────────────────────────────────────────────────────────┐
│                    Emergency Warning Level                   │
│                                                              │
│  active_alert: ON     advice: ON     watch_and_act: ON       │
│  emergency_warning: ON                                       │
└──────────────────────────────────────────────────────────────┘
```

---

## Notice times

Markers, the `incidents` lists of the count sensors and containment binary sensors, `notification_incident`, and new-incident and containment events carry two source times ([#479](https://github.com/troykelly/homeassistant-abcemergency/issues/479)):

| Attribute | Source field | Meaning |
|-----------|--------------|---------|
| `notice_effective` | `effective` | When the notice takes effect according to the source |
| `notice_sent` | `sent` | When the source sent the notice |

Both use the `updated` format: ISO 8601 with the source's offset, or `null`. A missing, malformed or date-only value, or one without a time zone, is `null`; the integration never guesses or uses the current time. A `notice_sent` time too far in the future is also `null`, as for `updated`. A future `notice_effective` time is normal and kept. When two reports of one warning give different values for a time, that time is `null`.

`notice_effective` is when the notice takes effect according to the source. It is **not** when the hazard starts, and the feed has no start or expiry time. A severe weather warning for winds expected on a later morning can have a `notice_effective` time seconds before it was sent, and a Bureau warning can have one 14 to 19 hours ahead. Do not delay, hold back or silence a warning because of this time, and never treat a warning as inactive or less urgent while it is in the future. The integration does not: no state, count, alert, event, trigger or selection depends on it. Read the warning text for when the hazard is expected and follow official advice ([#479](https://github.com/troykelly/homeassistant-abcemergency/issues/479)).

If you want to hold an announcement such as “damaging winds from Friday”, this field cannot tell you when it is safe to wait. Announce the warning when it arrives, and add the time as information only.

Person entries: markers and incident lists show both times live, but Recorder does not store them with a Person marker or sensor, and Person events carry `null`. An exact source time can identify a public warning and so show where the person was. See [Recorder history](recorder-history.md). Diagnostics never include them.

---

## Event Types

The `event_type` attribute can contain various values depending on the incident:

| Event Type | Description |
|------------|-------------|
| `Bushfire` | Bush or grass fire |
| `Structure Fire` | Building fire |
| `Flood` | Flooding event |
| `Storm` | Severe storm |
| `Thunderstorm` | Electrical storm |
| `Earthquake` | Seismic event |
| `Extreme Heat` | Heatwave warning |
| `Heatwave` | Extended heat event |
| `Cyclone` | Tropical cyclone |
| `Planned Burn` | Hazard reduction burn |
| `Burn Off` | Controlled burn |
| `Other` | Miscellaneous events |

---

## Diagnostic Information

For troubleshooting, entities include diagnostic information accessible via:

[![Open Integrations](https://my.home-assistant.io/badges/integrations.svg)](https://my.home-assistant.io/redirect/integrations/)

Navigate to **ABC Emergency** → **[Your Instance]** → **Download Diagnostics**

Or manually: **Settings** → **Devices & Services** → **ABC Emergency** → **[Your Instance]** → **Download Diagnostics**

The `data` section of the file holds status fields, coverage codes and counts. It holds no incidents, locations, names, configuration options or API responses. See [Troubleshooting](troubleshooting.md#download-diagnostics).

If you share diagnostics, use a [reviewed offline summary](troubleshooting.md#create-an-offline-summary-for-sharing) of the `data` section, not the original download or its raw contents. The summary omits the selected state, incident counts, and marker registry details. The original can name another entry's areas ([#288](https://github.com/troykelly/homeassistant-abcemergency/issues/288)).
