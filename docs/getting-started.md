# Getting Started with ABC Emergency

This guide walks you through installing and configuring ABC Emergency for Home Assistant.

## Prerequisites

- **Home Assistant** 2024.12.0 or newer. Marketplace itself requires **2026.11 or newer**.
- A Home Assistant administrator account for installation and setup.
- An Australian location configured in Home Assistant for Zone or Person mode.

## Installation

Choose one method. Marketplace and HACS install the same integration from the same release. Do not use both to manage it.

| Method | Home Assistant version | When to use it |
|--------|------------------------|----------------|
| [Marketplace](#method-1-marketplace-home-assistant-202611) | 2026.11 or newer | Recommended. No HACS installation needed. |
| [HACS](#method-2-hacs-home-assistant-2024120-through-202610) | 2024.12.0 through 2026.10 | Use the legacy store on releases without Marketplace. |
| [Manual installation](#method-3-manual-installation) | 2024.12.0 or newer | Use the GitHub release ZIP without either store. |

### Method 1: Marketplace (Home Assistant 2026.11+)

ABC Emergency is a custom repository, not a default catalog listing. If you already installed it with HACS, see [Switching from HACS to Marketplace](#switching-from-hacs-to-marketplace) instead.

[![Open ABC Emergency in Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=troykelly&repository=homeassistant-abcemergency&category=integration)

Use the button above or follow these steps:

1. Open **Settings → Marketplace** and accept the warning if this is your first visit.
2. Select **Add from link** and enter `https://github.com/troykelly/homeassistant-abcemergency` under **GitHub link**.
3. If Marketplace asks you to connect GitHub, select **Continue**. Open the GitHub link, enter the code, approve the connection, and return to Home Assistant.
4. Select **Add**. If prompted for a type, select **Integration**, then **Add** again.
5. Open **ABC Emergency**, select **Install**, review the version, and select **Install** to confirm.
6. Follow the setup wizard if it opens. If a restart is required, follow the prompt under **Settings → System → Repairs**. Then [add the integration](#adding-the-integration) if the wizard did not open.

### Method 2: HACS (Home Assistant 2024.12.0 through 2026.10)

1. [Install and configure HACS](https://www.hacs.xyz/docs/use/) if it is not already set up.
2. Open **HACS** in the sidebar.
3. Open the three dots menu and select **Custom repositories**.
4. Enter `https://github.com/troykelly/homeassistant-abcemergency`, select **Integration** as the category, and select **Add**.
5. Close the dialog, search for **ABC Emergency** in HACS, and open it.
6. Select **Download**, choose the latest compatible stable release, and confirm.
7. Restart Home Assistant, then [add the integration](#adding-the-integration).

### Method 3: Manual installation

1. Open [GitHub Releases](https://github.com/troykelly/homeassistant-abcemergency/releases).
2. Under **Assets** for a compatible release, download **`abcemergency.zip`**. Do not download **Source code (zip)**.
3. Create `custom_components/abcemergency/` in your Home Assistant configuration directory if it does not exist.
4. Extract the ZIP directly into that folder. Check that the manifest is at `custom_components/abcemergency/manifest.json`, not in a second nested folder.
5. Restart Home Assistant, then [add the integration](#adding-the-integration).

### Switching from HACS to Marketplace

1. Back up Home Assistant before you [upgrade](https://www.home-assistant.io/common-tasks/general/#updating-home-assistant) to 2026.11 or newer.
2. Leave HACS and ABC Emergency in place. Home Assistant [migrates HACS installations and custom repositories automatically](https://www.home-assistant.io/integrations/marketplace/#coming-from-hacs) on startup after the upgrade.
3. Open **Settings → Marketplace** and confirm that ABC Emergency appears as installed. Connect GitHub if asked so Marketplace can check for custom repository updates.
4. Check your existing ABC Emergency entries under **Settings → Devices & services**. Keep them in place; do not reinstall or create duplicate entries for the same locations.

## Adding the Integration

Skip this section if you already configured ABC Emergency for the location or completed the wizard that Marketplace opened.

[![Add ABC Emergency Integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=abcemergency)

Click the button above to add the integration, or manually:

1. Go to **Settings** → **Devices & Services**
2. Click **+ Add Integration** (bottom right)
3. Search for **ABC Emergency**
4. Click on it to begin setup

---

## Configuration Wizard

The setup wizard guides you through configuring your monitoring preferences.

### Step 1: Choose Monitoring Mode

You'll be asked to select how you want to monitor emergencies:

| Option | Use Case |
|--------|----------|
| **Monitor a State/Territory** | See all emergencies in a state (NSW, VIC, QLD, etc.) |
| **Monitor a fixed location (zone)** | See incidents within a radius of a specific location |
| **Monitor a person's location** | See incidents near a person's last known location |

### Step 2: Configure Your Choice

#### For State Mode

1. Select your state from the dropdown:
   - New South Wales (NSW)
   - Victoria (VIC)
   - Queensland (QLD)
   - South Australia (SA)
   - Western Australia (WA)
   - Tasmania (TAS)
   - Northern Territory (NT)
   - Australian Capital Territory (ACT)
2. Click **Submit**

#### For Zone Mode

1. Enter a **name** for this zone (e.g., "Home", "Office", "Beach House")
2. Select the location on the map, or enter coordinates manually
3. Configure **alert radii** for each incident type (optional - defaults shown below):

| Incident Type | Default Radius | Why |
|---------------|----------------|-----|
| Bushfire | 50 km | Bushfires can spread rapidly and affect large areas |
| Earthquake | 100 km | Seismic events are felt over wide distances |
| Storm | 75 km | Severe storms affect broad regions |
| Flood | 30 km | Floods are typically more localized |
| Structure Fire | 10 km | Structure fires rarely affect distant areas |
| Extreme Heat | 100 km | Heatwaves cover entire regions |
| Other | 25 km | Balanced default for miscellaneous incidents |

4. Click **Submit**

#### For Person Mode

1. Select a **person entity** from the dropdown
   - This must be a `person.*` entity configured in Home Assistant
   - The person entity tracks location via mobile app or device trackers
2. Configure **alert radii** for each incident type (same defaults as Zone Mode)
3. Click **Submit**

---

## Verifying Installation

After configuration, verify everything is working:

### Check the Device

1. Go to **Settings** → **Devices & Services**
2. Find **ABC Emergency**
3. Click on your configured instance
4. You should see a device with multiple entities

### Check the Entities

Navigate to **Developer Tools** → **States** and search for `abc_emergency`. You should see:

**Sensors:**
- `sensor.abc_emergency_[name]_incidents_total` - Total incidents in monitored area
- `sensor.abc_emergency_[name]_highest_alert_level` - Current highest warning level
- `sensor.abc_emergency_[name]_bushfires` - Reported bushfire count
- `sensor.abc_emergency_[name]_floods` - Reported flood count
- `sensor.abc_emergency_[name]_storms` - Reported storm count

**For Zone/Person modes only:**
- `sensor.abc_emergency_[name]_nearby_incidents` - Incidents within your radii
- `sensor.abc_emergency_[name]_nearest_incident` - Distance to nearest incident

**Binary Sensors:**
- `binary_sensor.abc_emergency_[name]_active_alert` - Any alert active
- `binary_sensor.abc_emergency_[name]_emergency_warning` - Red level alert
- `binary_sensor.abc_emergency_[name]_watch_and_act` - Orange level or higher
- `binary_sensor.abc_emergency_[name]_advice` - Yellow level or higher

### Check the Map

If using Zone or Person mode with geo-location entities enabled:

1. Go to your Home Assistant **Map**
2. You should see markers for active incidents in your monitored area

---

## Adding Multiple Instances

You can add multiple instances to monitor different areas:

[![Add Another Instance](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=abcemergency)

Or manually:

1. Go to **Settings** → **Devices & Services**
2. Click **ABC Emergency**
3. Click **+ Add Entry**
4. Configure the new instance

**Example configurations:**

- One State instance for NSW overview + one Zone instance for your home
- Zone instances for home, office, and holiday house
- Person instances for each family member

---

## Next Steps

**This documentation has no tested way to send you a warning.** The integration shows warning
data in Home Assistant and does not notify anyone by itself. Its blueprints and alert examples
are withdrawn, so do not rely on it to tell you about a warning. Instead,
follow your state or territory emergency service and its official warnings, and check
[ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

1. **[Read the warning sensors](entities.md#binary-sensors)** - `emergency_warning`, `watch_and_act`
   and `advice` are `on` when a warning of that level is found; `off` does not confirm safety
2. **[Explore entities](entities.md)** - Understand all available data
3. **[Troubleshoot issues](troubleshooting.md)** - If something's not working

---

## Updating the Integration

### Via Marketplace

1. Open **Settings → Updates** and select the ABC Emergency update when it appears. Keep GitHub connected for custom repository updates.
2. Review the release notes and install the update.
3. Restart Home Assistant to apply it. If prompted, use the restart action in **Settings → System → Repairs**.

### Via HACS

1. Open **HACS** and select **ABC Emergency** when an update is available.
2. Review the release notes and download the update.
3. Restart Home Assistant to apply it.

### Manual update

1. Download `abcemergency.zip` from the **Assets** section of the new [GitHub release](https://github.com/troykelly/homeassistant-abcemergency/releases).
2. Replace the contents of `custom_components/abcemergency/` with the new ZIP contents. Leave your Home Assistant settings and integration entries in place.
3. Restart Home Assistant to apply the update.

---

## Uninstalling

**Do not uninstall to switch from HACS to Marketplace.** Uninstall only if you no longer want ABC Emergency. Removing its setup removes its devices and entities.

1. Remove the ABC Emergency entries under **Settings → Devices & services**.
2. Remove the installed files with the method you used:
   - **Marketplace:** Open **ABC Emergency**, open the three dots menu, and select **Uninstall**. If Home Assistant already offered to uninstall the files after you removed the last entry, skip this action.
   - **HACS:** Open **ABC Emergency** in HACS and select **Remove** from its menu.
   - **Manual:** Delete `custom_components/abcemergency/` from your configuration directory.
3. Restart Home Assistant.
