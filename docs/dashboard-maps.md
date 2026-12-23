# Dashboard Maps

Display ABC Emergency incidents on Home Assistant dashboard maps.

If an incident drops out of the monitored results, its marker can become
`unavailable`. This does not mean the emergency ended. The integration keeps
the marker for at least 30 days so it can return with the same ID and your
custom settings; see [Old markers are deleted after 30 days](#old-markers-are-deleted-after-30-days).
It no longer reports the same unavailable state on every poll while the
incident is absent. Do not use a marker's `last_reported` time or
`state_reported` events to check polling. Use the entry's **Last successful
feed check** sensor instead. A successful check does not guarantee full coverage.

> Looking for a single-tile warning status view instead of a map? See the
> [Dashboard Walkthrough](dashboard-walkthrough.md) for a no-custom-card
> inside/nearby/none/unknown status card.

## Old markers are deleted after 30 days

Markers for incidents that left the results used to stay in Home Assistant
forever, as `unavailable` entities. The integration now deletes an unchanged
marker once no complete check has listed its incident for 30 days (#124).

**What is deleted.** A `geo_location` marker of this entry that you have not
changed, whose incident no complete check listed for 30 days in a row.

**When.** A complete check is one where ABC answered for everything the entry
monitors, every record could be read, and the location was known. Failed,
partial or unreadable checks, and checks while a person's location is unknown
or outside Australia, do not count towards the 30 days. If there is no
complete check for more than a day, for example while Home Assistant is off or
ABC is unreachable, the 30 days start again. They also start again if the
system clock moves backwards by more than five minutes, or jumps forward by
more than five minutes while Home Assistant is running. Daylight saving and
time zone changes do not affect the count. A marker that already existed
before this change starts its 30 days at the first complete check after you
update. The first complete check after Home Assistant starts or the entry
reloads never deletes anything; a deletion needs a second one.

**What is never deleted.**

- A marker you changed. That is: its name, icon, area, labels, aliases,
  categories or device class is set, its options hold any setting other than
  Home Assistant's default "not exposed" to a voice assistant, or a
  `customize:` entry names it.
- A marker that is disabled or hidden, for as long as it stays disabled or
  hidden. Enable and show it again and it can be deleted.
- A marker whose entity ID is not exactly the one the integration created.
  That includes one with an added number such as `_2`: Home Assistant adds
  numbers itself when an ID is already taken, so the integration cannot tell
  them from your renames and keeps them all.
- A marker whose incident is currently listed, or whose warning area covers
  your location or did when last checked.
- A marker of another ABC Emergency entry or of another integration, or one
  whose owner the integration cannot confirm.
- A marker created by a release before v0.4.4. Its entity ID came from the
  headline, so the integration cannot tell it from one that you renamed. Delete
  it yourself in **Settings → Devices & services → Entities**.

**How to keep a marker.** Rename it, or set its icon, area or a label, in
**Settings → Devices & services → Entities**. It is then never deleted
automatically. Disabling or hiding it keeps it only while it stays that way.
Exposing it to a voice assistant also keeps it; turning exposure off again
does not, because that is the default.

**What it means.** Deleting a marker does not mean the incident has ended.
ABC can leave out a warning that is still active, and a zone or person radius
can exclude one. Check official sources. If the incident comes back, its
marker comes back too, usually with the same entity ID. Dashboards and
automations that name a deleted marker lose it until then: a map card shows
it as missing and an automation that uses it stops matching. Recorded history
that is already stored is not deleted; the Recorder purges it as usual.

---

## Quick Start

Add ABC Emergency incidents to a map card in just a few steps:

### 1. Find Your Source Name

Each ABC Emergency entry keeps its original map source. These are typical examples:

| Instance Type | Configuration Title | Source for Map Card |
|---------------|---------------------|---------------------|
| State (NSW) | ABC Emergency (NSW) | `"ABC Emergency (NSW)"` |
| State (VIC) | ABC Emergency (VIC) | `"ABC Emergency (VIC)"` |
| Zone | ABC Emergency (Home) | `"ABC Emergency (Home)"` |
| Zone | ABC Emergency (Your Zone) | `"ABC Emergency (Your Zone)"` |
| Person | ABC Emergency (Dad) | `"ABC Emergency (Dad)"` |

Check the `source` attribute of a live marker in Developer Tools. A new entry
title does not change the saved map source.

**A source filter can show more than one entry.** For example, a Person and
a Zone named Alex can both use `ABC Emergency (Alex)`. They now get separate
markers for the same incident. This can make a previously missing Person
marker appear on a shared map. Use the selected entry's live `entity_ids`
or `containing_entity_ids` for entry-specific references. Check map access,
automations and Recorder exclusions for new IDs. Do not construct marker IDs
from a name or assume that an exact entity filter covers a second marker.

The integration keeps existing markers with their registered entry. New
markers for a conflicting entry can have a suffix. Older versions could
transfer a marker to another entry. This change cannot determine who owned
an earlier distance or separate old history. A downgrade can repeat the problem.

### 2. Basic Map Card

Add this to your dashboard (via UI or YAML), replacing the source with your map source:

```yaml
type: map
title: Nearby Emergencies
geo_location_sources:
  - "ABC Emergency (Home)"
entities:
  - zone.home
default_zoom: 10
aspect_ratio: "16:9"
```

> **Note:** The source must be quoted because it contains spaces and parentheses.

### 3. View the Result

The map will show markers for each active emergency incident from that instance. Marker positions update automatically as the integration polls for new data.

---

## Map Card Configuration

### Essential Options

| Option | Description | Example |
|--------|-------------|---------|
| `geo_location_sources` | Source filter for geo-location entities | `"ABC Emergency (Home)"` |
| `default_zoom` | Initial zoom level (1-20) | `10` |
| `aspect_ratio` | Card aspect ratio | `"16:9"` |
| `dark_mode` | Force dark map tiles | `true` |

### Recommended Zoom Levels

| View | Zoom Level |
|------|------------|
| Neighborhood | 12-14 |
| City | 10-11 |
| Region | 8-9 |
| State | 5-6 |
| Country | 4-5 |

---

## Examples

### Home Zone Map

Show incidents near your home:

```yaml
type: map
title: Emergencies Near Home
geo_location_sources:
  - "ABC Emergency (Home)"
entities:
  - zone.home
default_zoom: 12
aspect_ratio: "16:9"
```

### State-Wide Emergency Map

Monitor all incidents across an entire state:

```yaml
type: map
title: NSW Emergencies
geo_location_sources:
  - "ABC Emergency (NSW)"
default_zoom: 6
aspect_ratio: "16:9"
```

### Person Tracking Map

Follow a family member's location with nearby incidents:

```yaml
type: map
title: Dad's Location
geo_location_sources:
  - "ABC Emergency (Dad)"
entities:
  - person.dad
default_zoom: 11
aspect_ratio: "16:9"
```

### Multiple Instances on One Map

Combine incidents from multiple ABC Emergency instances:

```yaml
type: map
title: Family Emergency Watch
geo_location_sources:
  - "ABC Emergency (Home)"
  - "ABC Emergency (Work)"
  - "ABC Emergency (Dad)"
entities:
  - zone.home
  - zone.work
  - person.dad
default_zoom: 8
aspect_ratio: "16:9"
```

### Full-Screen Emergency Dashboard

Create a dedicated emergency monitoring view:

```yaml
type: vertical-stack
cards:
  - type: map
    geo_location_sources:
      - "ABC Emergency (Home)"
    entities:
      - zone.home
    default_zoom: 10
    aspect_ratio: "21:9"
  - type: horizontal-stack
    cards:
      - type: entity
        entity: sensor.abc_emergency_home_nearby_incidents
        name: Nearby
      - type: entity
        entity: sensor.abc_emergency_home_bushfires
        name: Bushfires
      - type: entity
        entity: sensor.abc_emergency_home_highest_alert_level
        name: Alert Level
```

---

## Understanding Geo-Location Sources

### How Sources Work

Each ABC Emergency instance creates geo-location entities with a source matching the configuration title:

| Your Instance Title | Source for Map |
|---------------------|----------------|
| ABC Emergency (Home) | `"ABC Emergency (Home)"` |
| ABC Emergency (Beach House) | `"ABC Emergency (Beach House)"` |
| ABC Emergency (NSW) | `"ABC Emergency (NSW)"` |
| ABC Emergency (VIC) | `"ABC Emergency (VIC)"` |
| ABC Emergency (Mum) | `"ABC Emergency (Mum)"` |

The source is the **exact title** shown in your integration configuration.

### Geo-Location Entity Attributes

Each geo-location entity includes:

| Attribute | Description | Example |
|-----------|-------------|---------|
| **state** | Distance from monitored location | `12.5` (km) |
| **latitude** | Incident latitude | `-33.8688` |
| **longitude** | Incident longitude | `151.2093` |
| **source** | Instance title for map filtering | `ABC Emergency (Home)` |
| **agency** | Reporting emergency service | `NSW Rural Fire Service` |
| **alert_level** | Warning level | `moderate` |
| **alert_text** | Warning text | `Advice` |
| **event_type** | Incident type | `Bushfire` |
| **status** | Current status | `Being controlled` |
| **direction** | Direction from you | `NW` |

---

## Filtering by Instance

### Show Only One Instance

```yaml
type: map
geo_location_sources:
  - "ABC Emergency (Home)"  # Only home zone incidents
```

### Show Multiple Instances

```yaml
type: map
geo_location_sources:
  - "ABC Emergency (Home)"
  - "ABC Emergency (NSW)"
```

### Separate Maps per Instance

Create different map cards for different purposes:

**Nearby incidents (filtered by radius):**
```yaml
type: map
title: Nearby Emergencies
geo_location_sources:
  - "ABC Emergency (Home)"
entities:
  - zone.home
default_zoom: 12
```

**All state incidents:**
```yaml
type: map
title: All NSW Incidents
geo_location_sources:
  - "ABC Emergency (NSW)"
default_zoom: 6
```

---

## Conditional Maps

### Show Map Only When Alerts Exist

```yaml
type: conditional
conditions:
  - entity: binary_sensor.abc_emergency_home_active_alert
    state: "on"
card:
  type: map
  title: Active Emergencies!
  geo_location_sources:
    - "ABC Emergency (Home)"
  entities:
    - zone.home
  default_zoom: 10
```

### Show Different Maps Based on Alert Level

```yaml
type: conditional
conditions:
  - entity: binary_sensor.abc_emergency_home_emergency_warning
    state: "on"
card:
  type: map
  title: "⚠️ EMERGENCY WARNING"
  geo_location_sources:
    - "ABC Emergency (Home)"
  entities:
    - zone.home
  default_zoom: 11
```

---

## Automation Integration

### Popup Map on Alert

```yaml
automation:
  - alias: "Show Emergency Map"
    trigger:
      - platform: state
        entity_id: sensor.abc_emergency_home_nearby_incidents
    condition:
      - condition: numeric_state
        entity_id: sensor.abc_emergency_home_nearby_incidents
        above: 0
    action:
      - service: browser_mod.popup
        data:
          title: "Emergency Alert"
          card:
            type: map
            geo_location_sources:
              - "ABC Emergency (Home)"
            entities:
              - zone.home
            default_zoom: 10
```

### Navigate to Map View

```yaml
automation:
  - alias: "Show Map on Emergency Warning"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        to: "on"
    action:
      - service: navigate
        data:
          navigation_path: /lovelace/emergency-map
```

---

## Performance Tips

### Large Number of Incidents

During major events, there may be hundreds of incidents. To improve map performance:

1. **Use Zone/Person mode** - Only shows nearby incidents (filtered by radius)
2. **Set appropriate radii** - Smaller radii = fewer markers
3. **Separate maps** - One map for nearby (Zone instance), one for state overview (State instance)

### Update Frequency

The integration updates every 5 minutes by default. Map markers update automatically when new data arrives.

---

## Troubleshooting

### Map Shows No Incidents

1. **Check if incidents exist**: Look at `sensor.abc_emergency_*_incidents_total`
2. **Verify source name**: Check Developer Tools → States for your geo_location entities
3. **Source must be quoted**: Use `"ABC Emergency (Home)"` not `ABC Emergency (Home)`

### Find Your Exact Source Name

1. Go to **Developer Tools** → **States**
2. Filter for `geo_location`
3. Click on any ABC Emergency geo_location entity
4. Look at the `source` attribute - this is what you use in your map card

### Map Centered Wrong

By default, the map centers on entities in the `entities` list. To auto-fit to incidents:

```yaml
type: map
geo_location_sources:
  - "ABC Emergency (Home)"
# Omit 'entities' to auto-fit to geo_locations
```

---

## ABC Emergency Map Card

For advanced mapping with **polygon rendering**, use the companion [ABC Emergency Map Card](https://github.com/troykelly/lovelace-abc-emergency-map).

### Why Use the Custom Map Card?

| Feature | Native Map Card | ABC Emergency Map Card |
|---------|-----------------|------------------------|
| Incident markers | Yes | Yes |
| Polygon boundaries | **No** | **Yes** |
| Filter by sensor | No | **Yes** |
| Filter by alert level | No | **Yes** |
| Custom styling | Limited | **Yes** |
| Containment highlighting | No | **Yes** |

**Use the native map card** for simple incident markers. **Use ABC Emergency Map Card** when you need polygon boundaries, filtering by sensor, or visual distinction between alert levels.

### Installation

1. Install via HACS (add as custom repository)
2. Add the card to your dashboard

### Basic Configuration

```yaml
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_incidents_total
default_zoom: 10
```

### Filtering by Sensor

The ABC Emergency Map Card can filter incidents using the `entity_ids` attribute from sensors:

#### All Incidents

```yaml
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_incidents_total
```

#### By Incident Type

```yaml
# Only bushfires
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_bushfires

# Only floods
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_floods

# Only storms
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_storms
```

#### By Alert Level

```yaml
# Only Emergency Warning (red) incidents
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_emergency_warnings

# Only Watch and Act (orange) incidents
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_watch_and_acts

# Only Advice (yellow) incidents
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_advices
```

#### Incidents Containing Your Location

Show only incidents whose polygon boundary contains your monitored location:

```yaml
type: custom:abc-emergency-map-card
geo_location_sources:
  - binary_sensor.abc_emergency_home_inside_polygon
```

### Combining Multiple Sources

```yaml
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_bushfires
  - sensor.abc_emergency_home_emergency_warnings
default_zoom: 10
```

### Polygon Rendering

When an incident has polygon boundary data (available via the `geojson_geometry` attribute), the ABC Emergency Map Card renders the actual affected area instead of just a point marker:

- **Emergency Warning** - Red polygon fill
- **Watch and Act** - Orange polygon fill
- **Advice** - Yellow polygon fill

This provides a much clearer understanding of the actual affected area compared to point markers.

---

## Related Documentation

- [Entities Reference](entities.md) - All sensor and binary sensor details
- [Automations](automations.md) - Complete automation examples
- [Getting Started](getting-started.md) - Initial setup guide
