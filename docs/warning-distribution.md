# Official warning counts on your dashboard

**Before you copy:** Use ABC Emergency **v0.4.169 or later** for Data Check. Use Home Assistant **2026.3 or later** for the severity-color chart. The [Distribution card first appeared in 2026.2](https://www.home-assistant.io/blog/2026/02/04/release-20262/#a-brand-new-card-the-distribution-card), but that version ignores the colors set for each level.

**Counts only (Home Assistant 2024.12 to 2026.2):** In the visual editor, stop after step 2. In the YAML example, copy from `type: vertical-stack` up to but not including `- type: conditional`. Keep the status banner and all three rows. Replace the example IDs in both. Do not paste the conditional section. Versions before 2026.2 cannot load the chart even if its conditions hide it.

The chart uses the built-in [Distribution card](https://www.home-assistant.io/dashboards/distribution/). It stays hidden if Data Check is missing. No HACS frontend card, template sensor, or extra polling is necessary.

Choose one ABC Emergency device (State, Zone, or Person). The counts are for that entry: statewide for a State entry; near or covering the monitored location for a Zone or Person entry. The chart counts only official Australian Warning System levels. It excludes informational incidents and incidents without a confirmed official level. Do not add Total Incidents or the cumulative alert binary sensors. For example, 2 Advice, 1 Watch and Act, 1 Emergency Warning and 3 informational incidents give a chart of 2, 1 and 1, not 7.

## Set up in the dashboard editor

1. Open **Settings → Devices & services → ABC Emergency** and open the device for the entry you want. Note its Data Check, Emergency Warnings, Watch and Acts, and Advices entity IDs. Use that same device in each step.
2. Edit your dashboard. In a **Vertical stack**, add an **Entities** card with Data Check and the three count sensors. Set the count names to **Emergency Warning**, **Watch and Act**, and **Advice**. Optionally use **Device name** as secondary information on each row.
3. Below the Entities card, add a **Conditional** card. Add a **State** condition on Data Check and set the state to `complete`. Add three **Numeric state** conditions, one per count sensor, with **Above** set to `-1`. Add an **Or** condition that contains three **Numeric state** conditions, one per count sensor, with **Above** set to `0`.
4. Inside the Conditional card, add a **Vertical stack** with a **Markdown** card and a **Distribution** card. In the Markdown card, enter: “Open a count above for sensor details. A legend name hides its segment until reload. Use the rows for all levels.”
5. In **Distribution**, add the same three count sensors. Name them **Emergency Warning**, **Watch and Act**, and **Advice**, and choose red, orange, and yellow, respectively. Save and exit edit mode to verify visibility.

Or use the [complete YAML example](../examples/cards/warning_distribution_card.yaml) in a manual dashboard card. Replace all example IDs with those from one device, including the IDs in the status banner. The YAML example uses a banner instead of an Entities row for Data Check.

## Read the chart and the counts

- Open a count row for that sensor’s details. The Distribution legend hides a segment; it does not open sensor details. Reload the dashboard to restore the chart. The rows do not change when you hide a segment.
- If the check is complete and all counts are zero, the chart stays hidden and the rows show zero. Zero does not mean there is no danger.
- If Data Check is not complete, or any count is missing, unknown or unavailable, the chart stays hidden. A positive count can still appear in a row. Other warnings may be missing. Check your state emergency service.
- If you cannot find the Distribution card, keep the Entities card without the chart. Do not treat an unknown count as zero.
