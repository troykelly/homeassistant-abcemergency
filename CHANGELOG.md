# Changelog

All notable changes to ABC Emergency for Home Assistant.

The format is based on [Keep a Changelog](https://keepachangelog.com/), and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **Incident entry, level changes and exit in Activity** - Each zone and person entry now writes readable Activity rows, filterable through a new `sensor.abc_emergency_*_warning_activity` entity (state `Event log`), with a stock-card dashboard recipe. Containment events gain `location_name` and `entity_id`; event names do not change. See [Activity timeline](docs/activity-timeline.md) (#151)
- **Set all alert radii together and keep individual values** - Zone and person setup and options can apply one radius to all incident types, keep selected types at their own value, and show a review before anything is saved. Cancel leaves the entry unchanged. Radii are whole kilometres from 1 to 500; stored keys and entity IDs do not change. If radii are saved elsewhere while an options dialog is open, it shows the newer values on a review and needs a new confirmation, also when one key press sends the form twice. Saving radii keeps any other stored options (#254)

### Changed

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

- **An undated warning no longer looks current** - When a source update time is missing, unreadable, has no time zone or is in the future, `updated` and `warning_age_seconds` are empty and `warning_freshness` is `unknown`. The integration no longer uses the current time in its place. Retained warnings now become `stale` as they age (#282)
- **Records that share an incident ID no longer depend on feed order** - The integration shows one whole record, the one with the higher official tier first, and keeps each tier with its own location and source. A distant copy no longer removes a copy that covers you. When the copies disagree on tier, hazard, status, location, area or instructions, the data is marked incomplete, so it cannot read as all clear (#282)
- **Invalid and unlisted map data is not trusted** - An area that crosses itself proves nothing, and a map entry without a listed incident marks the data incomplete, so neither can read as all clear (#282)
- **A fault in one record holds only its own exit event** - Exit events of other incidents are no longer delayed by it (#282)
- **Lost records are noticed** - A response that counts more incidents than it lists IDs is incomplete (#282)
- **No false alarm across the date line** - An area that crosses the 180th meridian is no longer drawn across the mainland (#282)
- **Exit events name the warning you left** - Not another agency's warning that reused its ID (#282)
- **A higher level is not missed when a record changes** - The severity event also fires, marked `continuity: unverified`, when the link or the area changed (#282)
- **Impossible counts are not trusted** - A negative or fractional `incidentsNumber` marks the data incomplete (#282)
- **A reused incident ID is not an escalation** - A warning of another agency under the same ID is reported as newly entered (#282)
- **No "level reduced" while records disagree** - A lower level for an incident is not announced until its copies agree. A nearby record never raises or lowers the tier of the record that covers you (#282)
- **Extra map data is matched, not guessed** - A tier, agency or state from the map data is used only when more than the incident ID ties it to the record. Contradicting map data marks the data incomplete and cannot lower or remove a warning that the card states (#282)
- **A record with a missing or unreadable field, coordinate or time no longer stops the whole update** - The other warnings are still shown and the data is marked incomplete (#282)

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
