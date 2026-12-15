# Dashboard Walkthrough: Warning State

This page described a dashboard view for the `warning_state` sensor (issue #148), with
one tile each for **inside** (by official Australian Warning System tier), **nearby**,
**none** and **unknown**. The view is withdrawn: its green "No active warning" tile can
show when data is missing, the location is old or records conflict.

`warning_state` is a text sensor, not a binary sensor, so a single Alert card
cannot color all four states on its own (the Alert card only reacts to a
binary sensor's on/off, an alarm panel, a cover, or a lock). The view
instead used one **Conditional card** per state, each wrapping a **Tile
card** with its own colour, icon and text. A Conditional card accepts
exactly one child card, so for the `inside` state that one child is a
**Vertical stack** holding four further Conditional cards — one per
official tier (keyed on the sensor's `inside_official_warning_tier`
attribute) plus one null-tier fallback — each in turn wrapping its own Tile.
Exactly one tile is shown at a time.

---

## Part A — Visual editor walkthrough (no YAML)

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

The visual editor steps are removed. So that you can recognise the view: a
Conditional card holds only **one** child card, so the `inside` state used one inner
Vertical stack for its tier cards, never as a second direct child of the `inside`
conditional.

---

## Part B — Editable YAML example

The YAML below is kept so that you can recognise a dashboard built from it.

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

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
for a pulsing strip that shows while that warning is active:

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
