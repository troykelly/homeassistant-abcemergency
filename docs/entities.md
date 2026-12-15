# Entities Reference

> **This documentation has no tested way to send you a warning.** The integration shows warning
> data in Home Assistant and does not notify anyone by itself. Its blueprints and alert examples
> are withdrawn, so do not rely on it to tell you about a warning. Instead,
> follow your state or territory emergency service and its official warnings, and check
> [ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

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
- `off` = The last check found no matching incident. This does not confirm safety; see [what these values mean](#a-zero-count-or-none-does-not-confirm-safety).

A change from `off` to `on` can be read by an automation.

</details>

---

## Sensors

### A zero count or `none` does not confirm safety

A count of `0`, a `warning_state` of `none` and a binary sensor that is `off` report what the last check found. None of these confirms that the person is safe, that the feeds were complete or that the location is current. For example, they can look clear when:

- the person is outside the supported states, or part of a feed is missing (counts can read `0`);
- the person is `unknown` or `unavailable` but keeps old coordinates, which are then checked;
- the location is lost, or the person moves, while a check is running;
- the source gives conflicting or undated records;
- an automation reads one sensor while another has not yet updated.

`location_available` and `feed_complete` do not rule out these cases.

Do not build an all-clear notification, or switch a warning light off, from these values. Act on a warning when one is shown, even if other data is missing. To decide whether it is safe, follow your state or territory emergency service and its official warnings. Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

### All Instance Types

These sensors are created for State, Zone, and Person modes.

#### incidents_total

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_incidents_total` |
| **State** | Integer count of reported incidents |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of the incidents that the last check reported for the monitored area; it can be incomplete. For State mode, this is the entire state. For Zone/Person modes, this is all incidents in the state (not filtered by radius).

**Example state:** `42`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of all incidents with details |
| `entity_ids` | list | Array of geo_location entity IDs for map card filtering |

The `entity_ids` attribute contains the entity IDs of all geo_location entities represented by this sensor. Use this for dynamic filtering in the [ABC Emergency Map Card](https://github.com/troykelly/lovelace-abc-emergency-map):

> **Note:** An empty companion card is not an all-clear. The [ABC Emergency Map Card](https://github.com/troykelly/lovelace-abc-emergency-map) is a separate project. It can show no incidents when the data is partial or missing, and this repository has not changed or checked that. Act on any warning that is shown, and follow your state or territory emergency service. In a life-threatening emergency, call 000.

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

> **Caution:** Do not rely on this example to show that you are safe. A missing notification, or an `off`, `none` or `0` reading, can come from missing data, an old location or conflicting records. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

| Machine state | Displayed English label | Meaning |
|--------------|-------------------------|---------|
| `extreme` | Emergency Warning | Explicit Australian Warning System (AWS) Emergency Warning (red) |
| `severe` | Watch and Act | Explicit AWS Watch and Act (orange) |
| `moderate` | Advice | Explicit AWS Advice (yellow) |
| `minor` | Information | Known minor incident without a confirmed AWS warning tier; not an AWS level. When an unclassified incident is also present and Information is the highest known level, the sensor reports `unknown`. |
| `none` | No alert | The last check found no incident that qualifies. It does not show that the data was complete, that the location was current or that you are safe; not an AWS level. Check `highest_hazard_severity` for independent raw hazard data. |
| `unknown` | Unknown | No recognized level or known lower bound, a containing unclassified incident, discarded source card, location outside supported states, or incomplete feed without a known level. Check official warnings; never treat this as clear. |

A failed complete feed (or no initial snapshot) makes the Home Assistant entity `unavailable`; this is **not** an enum option. A partial feed with an explicit recognized severe or extreme level retains that known level as a **lower bound**, not a guarantee that no higher warning exists elsewhere. If the feed is incomplete and only Information (`minor`) or Advice (`moderate`) is known, or no level is known, the sensor reports `unknown` rather than `none`. Partial state-fetch failures, cards without IDs, unmatched features, and cards that fail parsing all mark the feed incomplete. The public `feed_complete` attribute is derived from this same completeness signal. For zone/person instances, known levels use the highest of nearby and containing known levels. The internal `alert_unclassified` flag records an incident without a recognized alert level; it is not exposed as a sensor attribute. Raw hazard severity never creates an AWS tier; check `highest_hazard_severity` and the issuing authority when source severity is `extreme` but no explicit tier exists.

**Example machine state:** `severe` (displayed in English as Watch and Act)

---

#### highest_hazard_severity

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_highest_hazard_severity` |
| **State** | Highest raw hazard severity (`extreme`, `severe`, `moderate`, `minor`), `unclassified` (incidents present but none has a recognised severity), or `unknown` (no incidents) |

**Description:** Available for all instance types (State, Zone and Person modes). The highest raw hazard severity across incidents in the monitored area. It is independent of the Australian Warning System tier. An incident can be `extreme` while no official tier is confirmed (the untiered extreme case).

**Untiered extreme:** When this sensor is `extreme` but no official tier is confirmed, `active_alert` stays ON and `emergency_warning`, `watch_and_act` and `advice` stay OFF. Treat it as an urgent hazard: check the source instructions and follow the issuing authority. It is never an all-clear.

---

#### bushfires

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_bushfires` |
| **State** | Integer count |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of reported bushfire/grass fire incidents.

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
| **State** | Integer count |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of reported flood incidents.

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
| **State** | Integer count |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of reported storm/severe weather incidents.

**Example state:** `12`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of storm incidents only |
| `entity_ids` | list | Array of geo_location entity IDs for storm incidents |

Each incident contains: `headline`, `alert_level`, `event_type`, `distance_km`, `direction`

---

### Zone/Person Mode Only

These sensors are only created for Zone and Person mode instances (not State mode).

#### incidents_nearby

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_nearby_incidents` |
| **State** | Integer count |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of incidents within your configured alert radii. Different incident types have different radii (e.g., bushfires 50km, structure fires 10km).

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
| `alert_level` | string | Compatibility value: `extreme`, `severe`, `moderate`, `minor` or empty. Not a measure of danger |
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

`notice_id` lets your own automation see that a different feed record became the selected one, also when a second warning replaces the first at the same level. A new number means a tiered record that this integration selected for the first time, at a new level, or whose area now covers the location. It does **not** mean that the warning is fresh or newly issued: a warning issued years ago, for example in 2019, that is still in the feed gets a number. `notification_incident` has no freshness field, so the age of the selected warning is not known from it. Do not read it as current. The `warning_freshness` and `warning_age_seconds` attributes of the nearest incident sensor describe the nearest incident, which can be a different one. The number stays the same while that warning stays selected. It is `null` for an untiered incident, and when an announced warning is selected again. Trigger on the `notification_incident` attribute and act when `notice_id` is not `null` and differs from the previous one. Its limits:

- A warning is identified by its source ID only, and the integration cannot know how an agency assigns IDs. The same event under a new ID gets a new number. A new or updated warning that an agency issues under a present ID gets none, unless its level or covering area changes.
- A record that is present but was never the selected one gets a number when it becomes the selected one.
- A warning that leaves a complete feed, changes level, or stops covering the location gets a new number if that state returns. A person near a boundary can receive more than one message.
- A cancelled refresh that leaves the sensor available keeps the number.
- A failed or partial refresh removes nothing from this memory, and a lower level seen only in a partial refresh is not numbered. So while the feed stays partial, a warning that ends and then returns with the same ID and level is not numbered again.
- A restart or reload forgets the memory, so present warnings are numbered again.
- Records that share one ID but disagree between state feeds are not reconciled: the number follows whichever record the integration kept ([#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282)).
- It describes the data, not delivery. It does not show that any notification was sent or received, and it starts no retry.
- The shipped blueprints do not use it yet. The Tiered Notifications blueprint still sends nothing when a second warning replaces the first at the same level ([#286](https://github.com/troykelly/homeassistant-abcemergency/issues/286)).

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
```

---

#### warning_state

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_warning_state` |
| **State** | `inside`, `nearby`, `none`, or `unknown` |

**Description:** A single dashboard-friendly state for a monitored point (zone or person). It separates four outcomes. `none` is not an all-clear; see [A zero count or `none` does not confirm safety](#a-zero-count-or-none-does-not-confirm-safety).

| State | Meaning |
|-------|---------|
| `inside` | The monitored point is inside at least one incident polygon. Takes precedence over `nearby`. |
| `nearby` | No containing incident, but at least one incident centroid is within the configured radius. |
| `none` | The last check found no incident inside or nearby. This is not an all-clear. |
| `unknown` | The location or feed is unavailable (for example, a tracked person has lost GPS), or this is a state/region instance with no single monitored point. A gap that the check does not detect can still read `none`. |

**Example state:** `inside`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `location_available` | bool | Whether the check had coordinates for the monitored point; it can be an old position |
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

The [Dashboard Walkthrough](dashboard-walkthrough.md) examples built on this sensor are withdrawn.

---

### Alert-Level Count Sensors

These sensors count incidents by Australian Warning System alert level. Available for all instance types.

#### emergency_warnings

| Property | Value |
|----------|-------|
| **Entity ID** | `sensor.abc_emergency_*_emergency_warnings` |
| **State** | Integer count |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of incidents with an official Emergency Warning (red) tier - the highest confirmed alert level indicating immediate danger. Incidents with raw `extreme` hazard severity but no official tier are not counted here; see `highest_hazard_severity`.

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
| **State** | Integer count |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of incidents at Watch and Act (orange/severe) level - conditions are changing and you should prepare to act.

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
| **State** | Integer count |
| **State Class** | `measurement` |
| **Unit** | None |

**Description:** Count of incidents at Advice (yellow/moderate) level - an incident has started and you should stay informed.

**Example state:** `5`

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `incidents` | list | Array of Advice incidents |
| `entity_ids` | list | Array of geo_location entity IDs |
| `containing_count` | int | Number of Advice polygons containing your location (Zone/Person only) |

---

## Binary Sensors

Binary sensors are created for all instance types.

### active_alert

| Property | Value |
|----------|-------|
| **Entity ID** | `binary_sensor.abc_emergency_*_active_alert` |
| **Device Class** | `safety` |
| **On when** | Any incident affects the monitored area |

**Description:** Indicates whether there are active emergency incidents according to the configured monitoring mode. It stays ON for an untiered extreme hazard (raw severity `extreme`, no official tier), so it is never a safe "no emergencies" signal.

**Behavior by mode:**
- **State mode:** On when `incidents_total > 0`.
- **Zone mode:** On when the monitored point is inside any incident polygon (`inside_polygon` is ON, containing count > 0) or `incidents_nearby > 0` (an incident centroid within your radii). A large polygon whose centroid is outside your radius still turns this ON while it contains your location, even though `incidents_nearby` stays `0`.
- **Person mode:** On only when `incidents_nearby > 0` (an incident centroid within your configured radii). Polygon containment alone does not turn this sensor ON for a person instance.

`incidents_nearby` and the per-level `containing_count` attributes keep their own meanings: `incidents_nearby` counts only incidents whose centroid is within your radii, and `containing_count` counts only incidents whose polygon contains your location. For Zone/Person modes, containment can activate the corresponding warning-level binary sensors (`emergency_warning`, `watch_and_act`, `advice`) even if the incident centroid is outside your radius; it does not change the proximity count.

---

### emergency_warning

| Property | Value |
|----------|-------|
| **Entity ID** | `binary_sensor.abc_emergency_*_emergency_warning` |
| **Device Class** | `safety` |
| **On when** | Emergency Warning (red) level active |

**Description:** Indicates an official Emergency Warning (red) tier affecting the monitored area, whether nearby or containing your monitored point. This means you may be in danger and should act immediately. An untiered extreme hazard does not turn this ON; check `highest_hazard_severity` and `active_alert` as well.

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

**Note:** This sensor is "on" for both Watch and Act AND Emergency Warning levels.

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

The warning-level sensors form a hierarchy: an Emergency Warning also activates Watch and Act and Advice; Watch and Act also activates Advice. `active_alert` is based on incident presence/proximity, so it is not a strict lower rung for every mode (for example, in Person mode a containing warning outside the configured radius activates warning-level sensors while `active_alert` remains OFF).

```
emergency_warning: ON → watch_and_act: ON → advice: ON
```

> **Caution:** Do not rely on this example to show that you are safe. A missing notification, or an `off`, `none` or `0` reading, can come from missing data, an old location or conflicting records. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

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

> **Important:** For comprehensive containment documentation, containment sensors and events (its blueprints are withdrawn), see the **[Containment Safety Guide](containment-safety.md)**.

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

> **Note:** An empty companion card is not an all-clear. The [ABC Emergency Map Card](https://github.com/troykelly/lovelace-abc-emergency-map) is a separate project. It can show no incidents when the data is partial or missing, and this repository has not changed or checked that. Act on any warning that is shown, and follow your state or territory emergency service. In a life-threatening emergency, call 000.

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

The integration fires events when your containment status changes. They describe what a check saw, not delivery of a warning.

> **Important:** For comprehensive containment documentation, containment sensors and events (its blueprints are withdrawn), see the **[Containment Safety Guide](containment-safety.md)**.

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

Fired on **each update** while inside a polygon. A missed check fires nothing.

Same event data structure as `abc_emergency_entered_polygon`.

> **Note:** Events are NOT fired on the first data load to avoid false "entered" events for pre-existing situations. Events only fire on state transitions after the initial load.

---

### abc_emergency_containment_severity_changed

Fired when the `alert_level` compatibility value of an incident covering you changes between two checks.
It does not show which way the danger moved.

**Event Data:**

> **Note:** `alert_level` is a compatibility value, not a measure of danger. `extreme`, `severe` and
> `moderate` are set from an official warning level. `minor` means only that the hazard is minor and no
> level is confirmed, and an empty value can be an extreme hazard with no confirmed level.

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
| `escalated` | bool | Compares the `alert_level` compatibility value only. It is not proof that danger or a confirmed warning level rose or fell: a change from untiered extreme to minor reports `true`, and the reverse reports `false` ([#296](https://github.com/troykelly/homeassistant-abcemergency/issues/296)) |
| `monitored_latitude` | float or none | Zone latitude. Always none for a person entry |
| `monitored_longitude` | float or none | Zone longitude. Always none for a person entry |
| `latitude` | float or none | Incident centroid latitude. None for a person entry |
| `longitude` | float or none | Incident centroid longitude. None for a person entry |

**Example automation:**

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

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
| `updated` | string | ISO 8601 timestamp of last update |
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

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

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

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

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

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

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

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
action:
  - service: notify.mobile_app_phone
    data:
      title: "{{ states('sensor.abc_emergency_home_bushfires') }} Active Bushfires"
      message: >
        {% set fires = state_attr('sensor.abc_emergency_home_bushfires', 'incidents') %}
        {% for fire in fires %}
        - {{ fire.headline }} ({{ fire.distance_km }}km {{ fire.direction }}) - {{ fire.alert_level }}
        {% endfor %}
```

### Iterating Over All Nearby Incidents

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
# Create a summary of all nearby incidents
action:
  - service: notify.mobile_app_phone
    data:
      title: "Emergency Update"
      message: >
        {% set incidents = state_attr('sensor.abc_emergency_home_nearby_incidents', 'incidents') %}
        {{ incidents | length }} incidents nearby:
        {% for inc in incidents %}
        - {{ inc.event_type }}: {{ inc.headline }} ({{ inc.distance_km }}km)
        {% endfor %}
```

---

## Entity State Diagrams

### Binary Sensor State Flow

> **Caution:** Do not rely on this example to show that you are safe. A missing notification, or an `off`, `none` or `0` reading, can come from missing data, an old location or conflicting records. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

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

If you share diagnostics, share only the `data` section. Other sections can name another entry's areas ([#288](https://github.com/troykelly/homeassistant-abcemergency/issues/288)).
