# Dashboard Walkthrough: Warning State

Build a no-custom-card dashboard view for the `warning_state` sensor (issue #148). It
shows one tile that distinguishes **inside**, **nearby**, **none** and **unknown**,
using only cards built into Home Assistant: Tile, Conditional, and the Alert card
(for an inside-warning escalation strip). No HACS frontend card is required.

`warning_state` is a text sensor, not a binary sensor, so a single Alert card
cannot color all four states on its own (the Alert card only reacts to a
binary sensor's on/off, an alarm panel, a cover, or a lock). This walkthrough
instead uses one **Conditional card** per state, each wrapping a **Tile card**
with its own color, icon and text. Only the card matching the current state is
shown, so the view always renders exactly one tile.

---

## Prerequisites

- Home Assistant 2026.11 or later, for the newest Tile/Conditional visual editors.
  The underlying cards work on any 2024.12+ release that this integration supports;
  older frontends need the YAML editor for the `conditional` wrapper instead of the
  visual card picker.
- One ABC Emergency zone or person instance already configured, so
  `sensor.abc_emergency_<name>_warning_state` exists.

---

## Part A — Visual editor walkthrough (no YAML)

1. Go to **Settings → Devices & Services → ABC Emergency**, open the device for
   your zone or person instance.
2. Select **Add to dashboard** on that device page. Home Assistant creates (or
   reuses) a view and adds a default card for the device's entities.
3. Edit that view. Select **Add card → Conditional**.
4. In the Conditional card editor, add one condition:
   - **Entity:** `sensor.abc_emergency_<name>_warning_state`
   - **State:** `inside`
5. Inside the conditional card's nested card area, select **Add card → Tile**.
   Configure the Tile card:
   - **Entity:** `sensor.abc_emergency_<name>_warning_state`
   - **Name:** `Inside warning zone`
   - **Icon color:** red
   - Leave **Hide state** off, so the word "inside" is always printed, not just
     a color.
6. Save the conditional card. Repeat steps 3–6 three more times for:
   - State `nearby` → Tile name "Nearby warning", icon color orange.
   - State `none` → Tile name "No active warning", icon color green.
   - State `unknown` → Tile name "Location unavailable", icon color grey.
     Never label this tile "safe" or "clear" — it means the integration could
     not determine a warning state, not that no warning exists.
7. Reorder the four conditional cards as a **Vertical stack** (select all four,
   **Add card → Vertical stack**, or drag them into one) so the view holds a
   single compact slot instead of four spread-out cards.
8. With two ABC Emergency entries configured, confirm each conditional card's
   entity picker names only the one `warning_state` entity you selected. The
   view shows only that one instance's tile; the second entry's entities are
   not referenced anywhere in this view, so only the chosen entry is shown.

This view never requires HACS or a custom card resource; every card type above
(Tile, Conditional, Vertical stack) ships with Home Assistant core.

---

## Part B — Editable YAML example

Copy this into a dashboard view (via the three-dot menu → **Edit in YAML**, or
as a file-mode dashboard) and replace `treehouse` and the device title with
your own instance:

```yaml
title: ABC Emergency Warning
views:
  - title: Warning State
    path: warning-state
    icon: mdi:alert-decagram
    cards:
      - type: vertical-stack
        cards:
          - type: conditional
            conditions:
              - condition: state
                entity: sensor.abc_emergency_treehouse_warning_state
                state: "inside"
            card:
              type: tile
              entity: sensor.abc_emergency_treehouse_warning_state
              name: Inside warning zone
              icon: mdi:alert-octagon
              color: red
          - type: conditional
            conditions:
              - condition: state
                entity: sensor.abc_emergency_treehouse_warning_state
                state: "nearby"
            card:
              type: tile
              entity: sensor.abc_emergency_treehouse_warning_state
              name: Nearby warning
              icon: mdi:alert
              color: orange
          - type: conditional
            conditions:
              - condition: state
                entity: sensor.abc_emergency_treehouse_warning_state
                state: "none"
            card:
              type: tile
              entity: sensor.abc_emergency_treehouse_warning_state
              name: No active warning
              icon: mdi:check-circle-outline
              color: green
          - type: conditional
            conditions:
              - condition: state
                entity: sensor.abc_emergency_treehouse_warning_state
                state: "unknown"
            card:
              type: tile
              entity: sensor.abc_emergency_treehouse_warning_state
              name: Location unavailable
              icon: mdi:help-circle-outline
              color: grey
```

### Optional: escalation strip with the Alert card

The native [Alert card](https://www.home-assistant.io/dashboards/alert/) only
reacts to a binary sensor, so pair it with the existing
`binary_sensor.abc_emergency_<name>_emergency_warning` (containment, red tier)
for a pulsing strip above the tile stack:

```yaml
      - type: alert
        entity: binary_sensor.abc_emergency_treehouse_emergency_warning
        name: Emergency Warning — act immediately
        alert_color: red
        pulse: true
```

Text accompanies every state in both parts of this walkthrough — the name
field is always visible — so the view never relies on color or pulsing alone,
and `unknown` is always labelled as unavailable, never as "safe" or "clear".

---

## Keep older examples available

This walkthrough is additive. The existing [Dashboard Maps](dashboard-maps.md)
guide and the [`examples/dashboard_emergency_map.yaml`](../examples/dashboard_emergency_map.yaml)
map-based example remain valid and unmodified for users who want a map view
instead of, or alongside, the warning-state tile above.

---

## Visual validation record

The following checks are required by issue #148's acceptance criteria. This
session has no browser or running Home Assistant frontend available (no
`HOMEASSISTANT_URL` reachable, no headless browser in this environment), so
none of the following could be executed, and none is claimed as done:

- Visual editor setup on a supported frontend (adding the Conditional/Tile
  cards through the UI as described in Part A) — **not run**.
- Desktop layout rendering — **not run**.
- Mobile layout rendering — **not run**.
- Reduced-motion rendering (confirming the Alert card's pulse degrades to a
  static tint) — **not run**.
- Two-entry dashboard showing only the chosen entry — **not run** as a live
  screenshot; verified only by inspection that each conditional card's
  `entity` key names a single specific `warning_state` entity, so a second
  configured entry's entities cannot appear in this view.
- The four states (inside red, nearby only, no qualifying alerts, unavailable)
  rendering distinctly on screen — **not run** as a live screenshot; verified
  only at the data layer by the `tests/test_dashboard_state.py` unit tests,
  which assert the sensor's state and attributes for each case.

Anyone with access to a running Home Assistant instance should complete the
unchecked items above before treating this dashboard as fully validated for
production use.
