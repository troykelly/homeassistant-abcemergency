# ABC Emergency Dashboard Examples

This directory contains example Lovelace dashboard configurations for displaying ABC Emergency incidents.

## Files

| File | Description |
|------|-------------|
| `dashboard_emergency_map.yaml` | Complete dashboard with 4 views: Map, Overview, Bushfires, All Incidents |
| `cards/map_card.yaml` | Simple map card for embedding in any dashboard |
| `cards/alert_status_card.yaml` | Alert Status card that can show warnings and extreme hazards together |
| `cards/incident_summary_card.yaml` | Entity list showing incident counts |

## Usage

### Full Dashboard

1. Copy `dashboard_emergency_map.yaml` to your Home Assistant config directory
2. Add to your `configuration.yaml`:

```yaml
lovelace:
  mode: storage
  dashboards:
    emergency:
      mode: yaml
      title: Emergency
      icon: mdi:alert
      show_in_sidebar: true
      filename: dashboard_emergency_map.yaml
```

3. Restart Home Assistant

### Individual Cards

Copy the YAML from any card file and paste it into your Lovelace dashboard using the "Manual" card option in the UI editor.

## Configuration

All examples use placeholder entity names. You must update them to match your installation:

1. **Entity names**: Replace `your_zone` with your zone name (lowercase, underscores for spaces)
   - Example: `sensor.abc_emergency_your_zone_bushfires` -> `sensor.abc_emergency_sydney_bushfires`

2. **Map source**: Replace `ABC Emergency (Your Zone)` with your config entry title
   - Find this in Settings > Devices & Services > ABC Emergency
   - Example: `ABC Emergency (Sydney)`, `ABC Emergency (Melbourne)`

For a State entry, use the same entry’s Data Check (`sensor.abc_emergency_your_zone_data_check`)
and Last Successful Feed Check. Copy the cards again after an upgrade. The three
incident cards can confirm a complete check even when all four alerts are on.
They still require a recent check time. Data Check describes the data, not the
danger. Check official warnings.

### Incident Summary for a State entry

Replace the list under `conditions: &incomplete` with the condition below.
Keep `conditions: *incomplete` on the link row. Use the Data Check entity ID
for your State entry. Remove the `nearby_incidents` and `nearest_incident`
rows; State entries do not have these entities.
The card shows how long ago the last accepted check was
in the separate **Complete check** row.

```yaml
    conditions: &incomplete
      - condition: state
        entity: sensor.abc_emergency_your_zone_data_check
        state_not: complete
```

## Views

The full dashboard includes:

- **Map**: Full-screen interactive map showing all incidents as markers
- **Overview**: Map, Alert Status card and incident summary
- **Bushfires**: Focused view with map and bushfire incident table
- **All Incidents**: Scrollable list of all nearby incidents with details
