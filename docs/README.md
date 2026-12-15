# ABC Emergency Documentation

Welcome to the ABC Emergency for Home Assistant documentation.

> **This documentation has no tested way to send you a warning.** The integration shows warning
> data in Home Assistant and does not notify anyone by itself. Instead,
> follow your state or territory emergency service and its official warnings, and check
> [ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

<p align="center">
  <a href="https://my.home-assistant.io/redirect/marketplace_repository/?owner=troykelly&repository=homeassistant-abcemergency&category=integration"><img src="https://my.home-assistant.io/badges/marketplace_repository.svg" alt="Open in Home Assistant Marketplace"></a>
</p>

---

## Quick Navigation

### Getting Started

| Guide | Description |
|-------|-------------|
| [Getting Started](getting-started.md) | Installation, first-time setup, and verification |
| [Configuration](configuration.md) | All configuration options and modes explained |

### Using the Integration

| Guide | Description |
|-------|-------------|
| [Entities Reference](entities.md) | Complete list of sensors and their attributes |
| [Automations](automations.md) | Entities and events; blueprints and acting examples are withdrawn |
| [Containment Guide](containment-safety.md) | Containment sensors and events; its blueprints and acting examples are withdrawn |
| [Activity Timeline](activity-timeline.md) | Warning entry, level changes and exit in Home Assistant Activity |
| [Notifications](notifications.md) | Withdrawn: no tested way to send a warning |
| [Scripts](scripts.md) | Scripts; several are withdrawn |
| [Dashboard Maps](dashboard-maps.md) | Map card configuration |

### Advanced & Troubleshooting

| Guide | Description |
|-------|-------------|
| [Advanced Usage](advanced.md) | Templates, Node-RED, AppDaemon |
| [Troubleshooting](troubleshooting.md) | Common issues and solutions |
| [FAQ](faq.md) | Frequently asked questions |
| [Glossary](glossary.md) | Term definitions |

### Developer Documentation

| Guide | Description |
|-------|-------------|
| [API Reference](api-reference.md) | ABC Emergency API documentation |
| [API Types](api-types.md) | TypedDict definitions |

---

## Start Here

**New to ABC Emergency?** Start with [Getting Started](getting-started.md) for installation instructions.

**Already installed?** See [Automations](automations.md) for why its blueprints and acting examples are withdrawn.

**Having issues?** Check [Troubleshooting](troubleshooting.md) for solutions.

---

## Monitoring Modes

ABC Emergency supports three ways to monitor emergencies:

| Mode | Best For | Description |
|------|----------|-------------|
| **State Mode** | Overview | Monitor all incidents in a state/territory |
| **Zone Mode** | Fixed locations | Incidents within a radius of home, office, etc. |
| **Person Mode** | Family safety | Incidents near a person's last known location |

---

## Point-in-Polygon Containment Detection

Zone and Person modes can detect when you're not just *near* an emergency, but actually **inside** the warning zone boundary:

| Type | Meaning | Example |
|------|---------|---------|
| **Proximity** | Within X km of incident | "Bushfire 15km away" |
| **Containment** | Inside polygon boundary | "You are INSIDE the bushfire warning zone" |

Being inside an emergency zone is fundamentally different from being nearby.

See the **[Containment Safety Guide](containment-safety.md)** for containment sensors and events. Its blueprints and acting examples are withdrawn.

Quick links:
- [Containment Binary Sensors](entities.md#containment-binary-sensors-zoneperson-mode-only)
- [Containment Events](entities.md#containment-events) (acting examples withdrawn)
- [Containment Automations](automations.md#containment-based-automations) (acting examples withdrawn)

---

## Australian Warning System

This integration uses the official [Australian Warning System](https://www.australianwarningsystem.com.au/) levels:

| Level | Color | Meaning |
|-------|-------|---------|
| **Emergency Warning** | Red | Act immediately - you may be in danger |
| **Watch and Act** | Orange | Take action now - conditions changing |
| **Advice** | Yellow | Stay informed - incident occurring |

---

## Need Help?

- [Troubleshooting Guide](troubleshooting.md) - Common issues and solutions
- [GitHub Issues](https://github.com/troykelly/homeassistant-abcemergency/issues) - Report bugs or request features
- [CLAUDE.md](../CLAUDE.md) - Developer documentation
