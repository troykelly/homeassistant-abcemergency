# Recorder history and live attributes

ABC Emergency entities publish their full attributes in the live state, for map cards and automations. Home Assistant Recorder does not copy the bulky or time-varying ones into new history rows.

## What is not recorded

| Entities | Attributes not recorded |
|----------|-------------------------|
| `geo_location` markers | `geojson`, `warning_age_seconds`, `warning_age_text` |
| Sensors | `incidents`, `notification_incident`, `warning_age_seconds`, `warning_age_text` |
| Binary sensors | `incidents` (including the `instructions` and `warning_age_text` of each incident) |

Home Assistant does not exclude any of these attributes itself.

Everything else is still recorded: entity states, warning transitions, warning levels, `status`, `has_polygon`, `geometry_type`, counts, `entity_ids` and `containing_entity_ids`.

## Person-location privacy limitation

Person-mode live entities include values derived from the tracked person's current location. Recorder stores native entity states even when an entity excludes attributes. In particular, `sensor.*_nearest_incident` stores its numeric distance as its state, and each person-mode `geo_location.*` marker stores its distance as its state. A marker's `latitude` and `longitude` identify the public incident, not the tracked person. Other position-derived attributes can include `direction`, `nearest_distance_km` and `nearest_direction`; these are not covered by the attribute exclusions above.

This means Recorder history from person-mode entities can reveal or help infer the person's past position. The integration does not suppress these states: doing so would remove live numeric values used by dashboards and automations. Distances are exact data values; display precision does not round the stored sensor state.

To keep these values out of future Recorder history, add the person entry's ABC Emergency entity IDs to Home Assistant Recorder's `exclude.entities` configuration. Excluding an entity affects history for that entity only; its live state, attributes, dashboards and automations remain available. This excludes the entity's entire history, including useful alert states. To limit only history for the person entry, exclude its sensors, binary sensors and geo-location markers; do not exclude the underlying `person.*` entity unless desired. Confirm IDs in Settings under Devices & services, then ABC Emergency.

Recorder exclusions do not erase rows already stored. Use Home Assistant's Recorder `purge_entities` service for the selected entity IDs to remove their past state history, and retain a backup before purging. Attribute exclusions in this integration do not erase old attributes from existing rows.

## What you lose

History, the logbook and history queries no longer show the excluded attributes for new rows. For example, you cannot look up a past polygon, a past incident list or past instruction text. Do not use history as a source for these values.

The change does not delete or rewrite existing history, and it does not change any global Recorder setting. Older rows keep their attributes until normal retention purges them.

## Measured effect

`tests/test_recorder_attributes.py` runs the integration against a synthetic feed with a real Recorder and an on-disk SQLite database. The workload has two polygon warnings (360 and 1,200 vertices), five polls five minutes apart with a changing warning age, one warning downgrade, and a restart. The figures are read from the database for the integration's 24 entities. Bytes are the total size of the distinct attribute rows in `state_attributes`.

| Entities | State rows (before and after) | Attribute rows before → after | Attribute bytes before → after |
|----------|------------------------------:|------------------------------:|-------------------------------:|
| `geo_location` | 14 | 9 → 5 | 43,038 → 1,949 |
| Sensors | 74 | 59 → 34 | 37,548 → 5,210 |
| Binary sensors | 30 | 23 → 19 | 19,561 → 2,613 |
| Total | 118 | 91 → 58 | 100,147 → 9,772 |

The number of state rows does not change. These are figures for this synthetic workload, not a forecast for your database.

Recorder stores **no attributes at all** for a state whose attributes exceed 16,384 bytes. In this test, that already happened to the 1,200-vertex marker before the change: neither its GeoJSON nor its warning level was in history. Now that GeoJSON is excluded, its other attributes are recorded.

## Read the live values

Read the current values from the live state, in templates, automations and map cards:

```yaml
{{ state_attr('geo_location.abc_emergency_home_<incident_id>', 'geojson') }}
{{ state_attr('sensor.abc_emergency_home_total_incidents', 'incidents') }}
{{ state_attr('binary_sensor.abc_emergency_home_inside_emergency_zone', 'incidents') }}
```

Replace `home` with your instance name.

After a Home Assistant restart, these attributes are not restored from Recorder. The integration fills them again from its first successful ABC poll.
