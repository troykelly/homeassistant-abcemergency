# ABC Emergency Dashboard Examples

This directory contains example Lovelace dashboard configurations for displaying ABC Emergency incidents.

## Files

| File | Description |
|------|-------------|
| `dashboard_emergency_map.yaml` | Withdrawn. Dashboard with 4 views: Map, Overview, Bushfires, All Incidents |
| `cards/map_card.yaml` | Simple map card for embedding in any dashboard |
| `cards/alert_status_card.yaml` | Withdrawn. Color-coded alert status tiles with status message |
| `cards/incident_summary_card.yaml` | Withdrawn. Entity list showing incident counts |

## Usage

> **Withdrawn: do not install or copy this.** The dashboard, alert status card and incident summary card can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](../docs/entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

There are no install steps for the dashboard, the alert status card or the incident
summary card.

`cards/map_card.yaml` only draws incident markers. You can paste it with the "Manual"
card option in the dashboard editor. An empty map does not confirm safety.

The files use the placeholder `your_zone` in entity names. For the map card, replace
`ABC Emergency (Your Zone)` with the title of your config entry.

## Views

The withdrawn dashboard has these views:

- **Map**: Full-screen interactive map showing all incidents as markers
- **Overview**: Dashboard with embedded map, alert tiles, and incident summary
- **Bushfires**: Focused view with map and bushfire incident table
- **All Incidents**: Scrollable list of all nearby incidents with details
