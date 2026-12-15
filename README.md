<p align="center">
  <img src="https://github.com/troykelly/homeassistant-abcemergency/blob/70d4d2ecacfc94bf93ea839b5303861445a27e36/images/logo.png" alt="ABC Emergency Logo">
</p>

<h1 align="center">ABC Emergency for Home Assistant</h1>

<p align="center">
  <strong>Real-time Australian emergency alerts in your smart home</strong>
</p>

<p align="center">
  <a href="https://github.com/troykelly/homeassistant-abcemergency/releases"><img src="https://img.shields.io/github/release/troykelly/homeassistant-abcemergency.svg?style=flat-square" alt="GitHub Release"></a>
  <a href="https://github.com/troykelly/homeassistant-abcemergency/commits/main"><img src="https://img.shields.io/github/commit-activity/y/troykelly/homeassistant-abcemergency.svg?style=flat-square" alt="GitHub Activity"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/troykelly/homeassistant-abcemergency.svg?style=flat-square" alt="License"></a>
  <a href="https://www.home-assistant.io/integrations/marketplace/"><img src="https://img.shields.io/badge/Marketplace-Custom%20repository-blue.svg?style=flat-square" alt="Home Assistant Marketplace custom repository"></a>
</p>

<p align="center">
  <a href="https://www.home-assistant.io/"><img src="https://img.shields.io/badge/Home%20Assistant-2024.12.0+-blue?style=flat-square&logo=home-assistant" alt="Home Assistant"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.12+-blue?style=flat-square&logo=python" alt="Python"></a>
  <a href="https://github.com/troykelly/homeassistant-abcemergency/actions"><img src="https://img.shields.io/github/actions/workflow/status/troykelly/homeassistant-abcemergency/ci.yml?style=flat-square&logo=github" alt="CI"></a>
  <a href="#advanced-polygon-mapping"><img src="https://img.shields.io/badge/Polygon%20Mapping-Supported-green?style=flat-square" alt="Polygon Mapping"></a>
</p>

<p align="center">
  <a href="#-quick-start">Quick Start</a> &bull;
  <a href="docs/getting-started.md">Installation Guide</a> &bull;
  <a href="docs/automations.md">Automations</a> &bull;
  <a href="#companion-projects">Map Card</a> &bull;
  <a href="docs/troubleshooting.md">Troubleshooting</a>
</p>

<!-- ha-marketplace:exclude-start -->
<p align="center">
  <a href="https://my.home-assistant.io/redirect/marketplace_repository/?owner=troykelly&repository=homeassistant-abcemergency&category=integration"><img src="https://my.home-assistant.io/badges/marketplace_repository.svg" alt="Open in Home Assistant Marketplace"></a>
</p>
<!-- ha-marketplace:exclude-end -->

---

> **Important:** This integration is **NOT** authorised, endorsed, or affiliated with the Australian Broadcasting Corporation (ABC). This is an independent community project that uses publicly available data from [ABC Emergency](https://www.abc.net.au/emergency) to help Australians stay informed during emergencies.

---

## Why ABC Emergency for Home Assistant?

When bushfires, floods, or storms threaten your home, every minute counts. This integration brings Australia's most comprehensive emergency information service directly into your smart home, enabling:

- **Instant mobile alerts** when emergencies occur near your home
- **Tiered notifications** based on Australian Warning System levels
- **Family safety monitoring** - track alerts near loved ones as they travel
- **Smart home automation** - trigger lights, sirens, or announcements during emergencies
- **Multi-location awareness** - monitor your home, workplace, and holiday house simultaneously

---

## Key Features

### Three Monitoring Modes

| Mode | Best For | How It Works |
|------|----------|--------------|
| **State Mode** | Overview of all emergencies | Monitors every incident in a state/territory |
| **Zone Mode** | Protecting fixed locations | Alerts within configurable radius of your home, office, etc. |
| **Person Mode** | Family safety | Follows a person's location as they move |

### Australian Warning System Integration

This integration uses the official [Australian Warning System](https://www.australianwarningsystem.com.au/) levels:

| Level | Color | Meaning | Your Action |
|-------|-------|---------|-------------|
| **Emergency Warning** | Red | You may be in danger | Act immediately to protect yourself |
| **Watch and Act** | Orange | Conditions changing | Take action now to prepare |
| **Advice** | Yellow | Incident occurring | Stay informed and monitor conditions |

### Comprehensive Incident Coverage

- Bushfires and grass fires
- Floods and storms
- Severe weather and cyclones
- Earthquakes
- Extreme heat and heatwaves
- Structure fires
- And more...

### Smart Alerting

- **Per-incident events** - Get notified for each new incident as it appears
- **Per-incident-type radius** - Bushfires alert at 50km, structure fires at 10km
- **Nearest incident tracking** - Know exactly how far away the closest threat is
- **Binary sensors** - Simple on/off triggers for each warning level
- **Geo-location entities** - See all incidents on your Home Assistant map

### Point-in-Polygon Containment Detection

Know when you're not just *near* an emergency, but **inside** the actual warning zone:

- **Containment vs Proximity** - Being inside an emergency zone is fundamentally different from being nearby
- **Polygon boundary detection** - Uses actual emergency polygon boundaries, not just distance
- **Enter/exit events** - Get notified when you enter or leave an emergency zone
- **Severity change events** - Get alerted when an emergency escalates (e.g., Advice → Emergency Warning) while you're inside
- **Per-alert-level containment** - Know if you're inside an Emergency Warning, Watch and Act, or Advice zone

### Advanced Polygon Mapping

This integration exposes incident polygon boundaries as GeoJSON, enabling advanced map visualizations:

- **Polygon geometry data** - Full boundary coordinates available on geo-location entities
- **Entity discovery** - Sensors expose `entity_ids` for dynamic geo-location entity filtering
- **Companion map card** - See the [ABC Emergency Map Card](#companion-projects) for polygon rendering

Home Assistant history does not keep GeoJSON or incident lists; they stay in the live state. See [Recorder history](docs/recorder-history.md).

---

## Companion Projects

### ABC Emergency Map Card

For advanced dashboard mapping with **polygon rendering**, use the companion [ABC Emergency Map Card](https://github.com/troykelly/lovelace-abc-emergency-map):

| Feature | Native Map Card | ABC Emergency Map Card |
|---------|-----------------|------------------------|
| Incident markers | Yes | Yes |
| Polygon boundaries | No | **Yes** |
| Filter by sensor | No | **Yes** |
| Custom styling | Limited | **Yes** |

The native Home Assistant map card shows incidents as points only. The ABC Emergency Map Card renders actual emergency zone boundaries using the GeoJSON data exposed by this integration.

> **Note:** An empty companion card is not an all-clear. The [ABC Emergency Map Card](https://github.com/troykelly/lovelace-abc-emergency-map) is a separate project. It can show no incidents when the data is partial or missing, and this repository has not changed or checked that. Act on any warning that is shown, and follow your state or territory emergency service. In a life-threatening emergency, call 000.

```yaml
# Example: Show bushfire polygons on map
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_bushfires
```

See [Dashboard Maps](docs/dashboard-maps.md) for configuration details.

---

## Quick Start

<!-- ha-marketplace:exclude-start -->
### 1. Install ABC Emergency

Use **[Home Assistant Marketplace](https://www.home-assistant.io/integrations/marketplace/)** on Home Assistant **2026.11 or newer**. ABC Emergency is a custom repository, not a default catalog listing.

1. Sign in to Home Assistant as an administrator and open **Settings → Marketplace**.
2. Accept the Marketplace warning if prompted.
3. Select **Add from link** and enter `https://github.com/troykelly/homeassistant-abcemergency`.
4. Connect GitHub if prompted. Select **Add** and choose **Integration** if asked for a type.
5. Open **ABC Emergency**, select **Install**, and confirm. Restart only if Home Assistant asks you to.

On Home Assistant **2024.12.0 through 2026.10**, use [HACS](docs/getting-started.md#method-2-hacs-home-assistant-2024120-through-202610). You can also [install the release ZIP manually](docs/getting-started.md#method-3-manual-installation) without either store.

**Already installed through HACS?** Home Assistant migrates existing HACS installations to Marketplace at startup after the upgrade. [Keep your current setup](docs/getting-started.md#switching-from-hacs-to-marketplace); do not uninstall or re-add it.
<!-- ha-marketplace:exclude-end -->

### 2. Add the Integration

If Marketplace opens the setup wizard, use it. If ABC Emergency is already configured for the location you want, skip this step.

[![Add ABC Emergency Integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=abcemergency)

Click the button above to add the integration, or manually:

1. Go to **Settings** → **Devices & Services**
2. Click **Add Integration**
3. Search for **ABC Emergency**
4. Follow the setup wizard

### 3. Warning entities

`binary_sensor.abc_emergency_<name>_emergency_warning`, `_watch_and_act` and `_advice`
turn on when a warning of that level is found. Act on a warning that is shown. An
`off` sensor does not confirm safety.

The first automation that was here is withdrawn:

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](docs/entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - alias: "Emergency Warning Alert"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        to: "on"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "EMERGENCY WARNING"
          message: >
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away
          data:
            priority: high
            channel: emergency
```

**That's it!** You'll now receive critical alerts when emergencies threaten your home.

---

## Documentation

| Guide | Description |
|-------|-------------|
| [Getting Started](docs/getting-started.md) | Detailed installation and first-time setup |
| [Configuration](docs/configuration.md) | All configuration options explained |
| [Entities Reference](docs/entities.md) | Complete list of sensors and their attributes |
| [Automations](docs/automations.md) | Automation examples and their limits; several are withdrawn |
| [**Containment Safety Guide**](docs/containment-safety.md) | **Critical:** Alerts when inside emergency zones |
| [**Activity Timeline**](docs/activity-timeline.md) | Warning entry, level changes and exit in Home Assistant Activity |
| [Dashboard Walkthrough](docs/dashboard-walkthrough.md) | Warning-state dashboard view; its examples are withdrawn |
| [Events](docs/automations.md#event-based-automations) | Event-based per-incident alerting |
| [Notifications](docs/notifications.md) | Mobile alerts, critical notifications, TTS |
| [Scripts](docs/scripts.md) | Emergency briefings, evacuation checklists |
| [Troubleshooting](docs/troubleshooting.md) | Common issues and solutions |
| [FAQ](docs/faq.md) | Frequently asked questions |
| [Glossary](docs/glossary.md) | Term definitions |
| [Changelog](CHANGELOG.md) | Version history |
| [Advanced Usage](docs/advanced.md) | Templates, Node-RED, AppDaemon |

---

## Example Automations

### Tiered Notifications by Warning Level

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](docs/entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  # Advice level - informational notification
  - alias: "ABC Emergency - Advice Notification"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_advice
        to: "on"
    condition:
      - condition: state
        entity_id: binary_sensor.abc_emergency_home_watch_and_act
        state: "off"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Emergency Advice"
          message: >
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            ({{ states('sensor.abc_emergency_home_nearest_incident') }}km away)

  # Watch and Act - more urgent
  - alias: "ABC Emergency - Watch and Act"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_watch_and_act
        to: "on"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "WATCH AND ACT"
          message: >
            Take action now! {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away
          data:
            priority: high

  # Emergency Warning - critical
  - alias: "ABC Emergency - Emergency Warning"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        to: "on"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "EMERGENCY WARNING"
          message: >
            Act immediately! {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away
          data:
            priority: critical
            channel: alarm
```

### Family Member Safety Alert

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](docs/entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - alias: "Family Member Near Emergency"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_dad_active_alert
        to: "on"
    action:
      - service: notify.family_group
        data:
          title: "Emergency Near Dad"
          message: >
            There's an active emergency near Dad's location.
            Distance: {{ states('sensor.abc_emergency_dad_nearest_incident') }}km
            Type: {{ state_attr('sensor.abc_emergency_dad_nearest_incident', 'event_type') }}
```

### New Incident Event Alert

Get notified for each new incident as it appears:

```yaml
automation:
  - alias: "New Emergency Incident"
    # Not every warning is certain to run: Home Assistant refuses runs above max,
    # and waiting runs are lost at a restart. Check the warning entities too.
    mode: queued
    max: 100
    trigger:
      - platform: event
        event_type: abc_emergency_new_incident
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "{{ trigger.event.data.event_type }}: {{ trigger.event.data.alert_text }}"
          message: >
            {{ trigger.event.data.headline }}
            {% if trigger.event.data.distance_km %}
            ({{ trigger.event.data.distance_km | round(1) }}km {{ trigger.event.data.direction }})
            {% endif %}
```

See [Automations Guide](docs/automations.md) for more examples including TTS announcements, event-based alerting, and quiet hours handling.

---

## Entities Created

Each instance creates a device with these entities:

### Sensors

| Entity | Description |
|--------|-------------|
| `sensor.abc_emergency_*_incidents_total` | Incidents reported by the last check |
| `sensor.abc_emergency_*_nearby_incidents` | Incidents within your configured radii |
| `sensor.abc_emergency_*_nearest_incident` | Distance (km) to nearest incident |
| `sensor.abc_emergency_*_highest_alert_level` | Highest warning level active |
| `sensor.abc_emergency_*_bushfires` | Reported bushfires |
| `sensor.abc_emergency_*_floods` | Reported floods |
| `sensor.abc_emergency_*_storms` | Reported storms |

### Binary Sensors

| Entity | Meaning |
|--------|---------|
| `binary_sensor.abc_emergency_*_active_alert` | Any alert active |
| `binary_sensor.abc_emergency_*_emergency_warning` | Red level (highest) |
| `binary_sensor.abc_emergency_*_watch_and_act` | Orange level or higher |
| `binary_sensor.abc_emergency_*_advice` | Yellow level or higher |

### Containment Binary Sensors (Zone/Person Mode)

| Entity | ON When |
|--------|---------|
| `binary_sensor.abc_emergency_*_inside_polygon` | Inside ANY emergency polygon |
| `binary_sensor.abc_emergency_*_inside_emergency_warning` | Inside Emergency Warning (red) polygon |
| `binary_sensor.abc_emergency_*_inside_watch_and_act` | Inside Watch and Act (orange+) polygon |
| `binary_sensor.abc_emergency_*_inside_advice` | Inside Advice (yellow+) polygon |

---

## Contributing

We welcome contributions! Please see [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

This project follows:
- Test-Driven Development (TDD)
- Issue-Driven Development (all changes require a linked GitHub issue)
- Strict type safety (no `Any` types)

---

## The Story Behind This Integration

This integration was created in early December 2025 when bushfires broke out near a friend's house in Woy Woy, NSW. We needed a way to easily add alerting to our chosen family group so everyone could stay informed and safe.

What started as a quick hack to help friends became a full-featured integration that we hope helps other Australians protect their homes and loved ones.

---

## Acknowledgment of Country

This code was written on the land of the Gadigal and Wangal peoples of the Eora Nation. We pay our respects to Elders past, present, and emerging, and acknowledge that sovereignty was never ceded.

In the spirit of this integration's purpose - helping communities stay safe during emergencies - we acknowledge the tens of thousands of years of land management by First Nations peoples, including the use of cultural burning practices that helped maintain the health of Country.

---

## Data Source & Disclaimer

This integration uses publicly available data from [ABC Emergency](https://www.abc.net.au/emergency), which aggregates emergency information from state and territory emergency services across Australia.

**This is NOT an official ABC product.** The ABC Emergency website states:

> The information displayed on this page is assembled from multiple data sources and may not reflect the most up-to-date information available. For emergency information, contact your local emergency services.

**Always follow official emergency service instructions.** This integration is a convenience tool and should not be your only source of emergency information. In a life-threatening emergency, call **000**.

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

<p align="center">
  <sub>Made with care for the Australian community</sub>
</p>
