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
