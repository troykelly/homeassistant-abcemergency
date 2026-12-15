# Dashboard Walkthrough: Warning State

Build a no-custom-card dashboard view for the `warning_state` sensor (issue #148). It
shows one tile that distinguishes **inside**, **nearby**, **none** and **unknown**,
and for **inside** further distinguishes the highest applicable Australian Warning
System tier (Emergency Warning, Watch and Act, or Advice) with its own text and
colour — using only cards built into Home Assistant: Tile, Conditional, and the
Alert card (for an optional escalation strip). No HACS frontend card is required.

`warning_state` is a text sensor, not a binary sensor, so a single Alert card
cannot color all four states on its own (the Alert card only reacts to a
binary sensor's on/off, an alarm panel, a cover, or a lock). This walkthrough
instead uses one **Conditional card** per state, each wrapping a **Tile
card** with its own colour, icon and text. A Conditional card accepts
exactly one child card, so for the `inside` state that one child is a
**Vertical stack** holding four further Conditional cards — one per
official tier (keyed on the sensor's `inside_official_warning_tier`
attribute) plus one null-tier fallback — each in turn wrapping its own Tile.
Exactly one tile is shown at a time.

---

## Prerequisites

- Home Assistant 2026.11 or later, for the newest Tile/Conditional visual editors.
  The underlying cards work on any 2024.12+ release that this integration supports;
  older frontends need the YAML editor for the `conditional` wrapper instead of the
  visual card picker.
- One ABC Emergency zone or person instance already configured, so
  `sensor.abc_emergency_<name>_warning_state` exists.
- Read [entities.md](entities.md#warning_state) for the full `inside_official_warning_tier`
  and `nearby_official_warning_tier` attribute meanings used by the conditions below.

---

## Part A — Visual editor walkthrough (no YAML)

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety).

1. Go to **Settings → Devices & Services → ABC Emergency**, open the device for
   your zone or person instance.
2. Select **Add to dashboard** on that device page. Home Assistant creates (or
   reuses) a view and adds a default card for the device's entities.
3. Edit that view. Select **Add card → Conditional**.
4. In the Conditional card editor, add one condition:
   - **Entity:** `sensor.abc_emergency_<name>_warning_state`
   - **State:** `inside`
5. A Conditional card can hold only **one** child card, so that child must be
   a container for the four tier cards you are about to add. Inside that
   conditional card's single card slot, select **Add card → Vertical
   stack**. Every card from here through step 8 goes inside this inner
   stack, as its own sibling entry — never as a second direct child of the
   outer `inside` conditional.
6. Inside that inner vertical stack, select **Add card → Conditional**, to
   pick the first tier. Add one condition:
   - **Entity:** `sensor.abc_emergency_<name>_warning_state`
   - **Attribute:** `inside_official_warning_tier`
   - **State:** `Emergency Warning`

   Inside *this* conditional's own single card slot, select **Add card →
   Tile** and configure it:
   - **Entity:** `sensor.abc_emergency_<name>_warning_state`
   - **Name:** `Emergency Warning — act immediately`
   - **Icon color:** red
   - Leave **Hide state** off, so the tier text is always printed, not just
     a colour.
7. Back in the inner vertical stack from step 5, add two more sibling
   Conditional cards the same way as step 6, each with its own single Tile
   child:
   - Attribute `inside_official_warning_tier` = `Watch and Act` → Tile name
     "Watch and Act — take action now", icon colour orange.
   - Attribute `inside_official_warning_tier` = `Advice` → Tile name "Advice
     — stay informed", icon colour yellow.
8. Add one more sibling Conditional card to the same inner vertical stack,
   as the fallback for an inside reading whose source issued no official
   tier (a hazard, not an inferred warning). Give it one condition so it
   shows *only* when none of the three tier conditions above matched,
   instead of always showing alongside them:
   - **Entity:** `sensor.abc_emergency_<name>_warning_state`
   - **Attribute:** `inside_official_warning_tier`
   - **State:** `unknown`. The frontend reports a null attribute as the
     text "unknown", not as YAML null, so this is the value that actually
     matches an untiered inside reading; see Part B.

   Inside this conditional's single card slot, add a Tile:
   - **Name:** `Inside warning zone`
   - **Icon color:** red

   After this step, the inner vertical stack holds exactly four Conditional
   cards (one per tier, one for the null fallback), and the outer `inside`
   conditional holds exactly that one vertical stack as its single child.
9. Save the conditional card. Repeat steps 3–8 for the other three top-level
   states:
   - State `nearby` → Tile name "Nearby warning", icon colour orange. If you
     want the same tier distinction for nearby incidents, nest tier
     conditions on the `nearby_official_warning_tier` attribute the same
     way as steps 5–8.

   > **Caution:** Do not rely on this example to show that you are safe. A missing notification, or an `off`, `none` or `0` reading, can come from missing data, an old location or conflicting records. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety).

   - State `none` → Tile name "No active warning", icon colour green.
   - State `unknown` → Tile name "Location unavailable", icon colour grey.
     Never label this tile "safe" or "clear" — it means the integration could
     not determine a warning state, not that no warning exists.
10. Reorder the four top-level conditional cards as a **Vertical stack**
    (select all four, **Add card → Vertical stack**, or drag them into one)
    so the view holds a single compact slot instead of four spread-out
    cards.
11. With two ABC Emergency entries configured, confirm every conditional and
    tile card in this view names only the one `warning_state` entity you
    selected. The view shows only that one instance's tile; the second
    entry's entities are not referenced anywhere in this view, so only the
    chosen entry is shown.

This view never requires HACS or a custom card resource; every card type above
(Tile, Conditional, Vertical stack) ships with Home Assistant core.

---

## Part B — Editable YAML example

Copy this into a dashboard view (via the three-dot menu → **Edit in YAML**, or
as a file-mode dashboard) and replace `treehouse` and the device title with
your own instance:

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety).

```yaml
title: ABC Emergency Warning
views:
  - title: Warning State
    path: warning-state
    icon: mdi:alert-decagram
    cards:
      - type: vertical-stack
        cards:
          # --- inside: one card per official tier, plus an untiered fallback ---
          - type: conditional
            conditions:
              - condition: state
                entity: sensor.abc_emergency_treehouse_warning_state
                state: "inside"
            card:
              type: vertical-stack
              cards:
                - type: conditional
                  conditions:
                    - condition: state
                      entity: sensor.abc_emergency_treehouse_warning_state
                      attribute: inside_official_warning_tier
                      state: "Emergency Warning"
                  card:
                    type: tile
                    entity: sensor.abc_emergency_treehouse_warning_state
                    name: Emergency Warning — act immediately
                    icon: mdi:alert-octagon
                    color: red
                - type: conditional
                  conditions:
                    - condition: state
                      entity: sensor.abc_emergency_treehouse_warning_state
                      attribute: inside_official_warning_tier
                      state: "Watch and Act"
                  card:
                    type: tile
                    entity: sensor.abc_emergency_treehouse_warning_state
                    name: Watch and Act — take action now
                    icon: mdi:alert
                    color: orange
                - type: conditional
                  conditions:
                    - condition: state
                      entity: sensor.abc_emergency_treehouse_warning_state
                      attribute: inside_official_warning_tier
                      state: "Advice"
                  card:
                    type: tile
                    entity: sensor.abc_emergency_treehouse_warning_state
                    name: Advice — stay informed
                    icon: mdi:information
                    color: yellow
                # Fallback: inside a polygon from a source that issued no
                # official tier (a hazard, not an inferred warning). The
                # frontend reports a null attribute value as the text
                # "unknown", not YAML null, so the condition must match
                # "unknown" -- state: null never matches here.
                - type: conditional
                  conditions:
                    - condition: state
                      entity: sensor.abc_emergency_treehouse_warning_state
                      attribute: inside_official_warning_tier
                      state: "unknown"
                  card:
                    type: tile
                    entity: sensor.abc_emergency_treehouse_warning_state
                    name: Inside warning zone
                    icon: mdi:alert-octagon
                    color: red
          # --- nearby ---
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
          # --- none ---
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
          # --- unknown ---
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

The `inside_official_warning_tier` attribute is one of `"Emergency Warning"`,
`"Watch and Act"`, `"Advice"`, or `null` (see [entities.md](entities.md#warning_state)).
The three tier cards above match on the exact tier text and colour the tile
accordingly (red, orange, yellow). The fourth card is the fallback for that
`null` case: the frontend's state/attribute condition reports a null
attribute value as the text `"unknown"`, not YAML `null`, so the condition
must use `state: "unknown"` — a literal `state: null` never matches and the
fallback tile would never show. That fallback card only renders when none
of the three tier cards matched, covering an inside reading from a source
that issued no explicit tier.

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

Text accompanies every state and every tier in this walkthrough — the name
field is always visible — so the view never relies on colour or pulsing
alone, and `unknown` is always labelled as unavailable, never as "safe" or
"clear".

---

## Keep older examples available

This walkthrough is additive. The existing [Dashboard Maps](dashboard-maps.md)
guide and the [`examples/dashboard_emergency_map.yaml`](../examples/dashboard_emergency_map.yaml)
map-based example are still in the repository. That example is withdrawn: it can
show that nothing is nearby when data is missing.

---

## Visual validation record

The following checks are required by issue #148's acceptance criteria. This
session has no browser or running Home Assistant frontend available (no
`HOMEASSISTANT_URL` reachable, no headless browser in this environment), so
none of the following could be executed, and none is claimed as done:

- Visual editor setup on a supported frontend (adding the nested
  Conditional/Tile cards through the UI as described in Part A) — **not
  run**.
- Desktop layout rendering — **not run**.
- Mobile layout rendering — **not run**.
- Reduced-motion rendering (confirming the Alert card's pulse degrades to a
  static tint) — **not run**.
- Two-entry dashboard showing only the chosen entry — **not run** as a live
  screenshot; verified only by inspection that every conditional and tile
  card in this view names a single specific `warning_state` entity, so a
  second configured entry's entities cannot appear in this view.
- The four top-level states, and the three inside tiers with their distinct
  text and colour (Emergency Warning red, Watch and Act orange, Advice
  yellow), rendering distinctly on screen — **not run** as a live
  screenshot; verified only at the data layer by the
  `tests/test_dashboard_state.py` unit tests, which assert the sensor's
  state and `inside_official_warning_tier`/`nearby_official_warning_tier`
  attributes for each case.

Anyone with access to a running Home Assistant instance should complete the
unchecked items above before treating this dashboard as fully validated for
production use.
