# Advanced Usage Guide

> **This documentation has no tested way to send you a warning.** The integration shows warning
> data in Home Assistant and does not notify anyone by itself. Its blueprints and alert examples
> are withdrawn, so do not rely on it to tell you about a warning. Instead,
> follow your state or territory emergency service and its official warnings, and check
> [ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

Power user features, template sensors, and third-party integrations for ABC Emergency.

---

## Template Sensors

Create custom sensors derived from ABC Emergency data.

### Bushfire Risk Level Sensor

This sensor combined several factors into a risk level:

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
template:
  - sensor:
      - name: "Bushfire Risk Level"
        unique_id: bushfire_risk_level
        state: >
          {% set bushfires = states('sensor.abc_emergency_home_bushfires') | int(0) %}
          {% set nearest = states('sensor.abc_emergency_home_nearest_incident') | float(999) %}
          {% set is_bushfire = state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') == 'Bushfire' %}
          {% set level = states('sensor.abc_emergency_home_highest_alert_level') %}

          {% if level in ['unknown', 'unavailable'] %}
            Unknown — check official warnings
          {% elif level == 'extreme' and is_bushfire and nearest < 20 %}
            Extreme
          {% elif level in ['extreme', 'severe'] and is_bushfire and nearest < 50 %}
            Very High
          {% elif bushfires > 0 and nearest < 75 %}
            High
          {% elif bushfires > 0 %}
            Moderate
          {% else %}
            Low
          {% endif %}
        icon: >
          {% if is_state('sensor.bushfire_risk_level', 'Unknown — check official warnings') %}
            mdi:help-circle-outline
          {% elif is_state('sensor.bushfire_risk_level', 'Extreme') %}
            mdi:fire-alert
          {% elif is_state('sensor.bushfire_risk_level', 'Very High') %}
            mdi:fire
          {% elif is_state('sensor.bushfire_risk_level', 'High') %}
            mdi:fire
          {% else %}
            mdi:fire-off
          {% endif %}
```

### Nearest Incident Summary Sensor

This sensor formatted a summary:

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
template:
  - sensor:
      - name: "Emergency Summary"
        unique_id: emergency_summary
        state: >
          {% if is_state('binary_sensor.abc_emergency_home_active_alert', 'on') %}
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
            {{ states('sensor.abc_emergency_home_nearest_incident') }}km
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }}
          {% elif is_state('binary_sensor.abc_emergency_home_active_alert', 'off') %}
            No active alerts
          {% else %}
            Unknown: the alert sensor is unavailable (issue #178)
          {% endif %}
        attributes:
          headline: >
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
          alert_level: >
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'alert_level') }}
          url: "https://www.abc.net.au/emergency"
```

### Family Safety Status Sensor

This sensor combined the state of family members:

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
template:
  - sensor:
      - name: "Family Emergency Status"
        unique_id: family_emergency_status
        state: >
          {% set alerts = namespace(count=0) %}
          {% set unknown = namespace(count=0) %}
          {% for entity in ['binary_sensor.abc_emergency_mum_active_alert',
                             'binary_sensor.abc_emergency_dad_active_alert',
                             'binary_sensor.abc_emergency_child_active_alert'] %}
            {% if is_state(entity, 'on') %}
              {% set alerts.count = alerts.count + 1 %}
            {% elif not is_state(entity, 'off') %}
              {% set unknown.count = unknown.count + 1 %}
            {% endif %}
          {% endfor %}

          {% if unknown.count > 0 %}
            Unknown: {{ unknown.count }} alert sensor(s) unavailable (issue #178)
          {% elif alerts.count == 0 %}
            All Clear
          {% elif alerts.count == 1 %}
            1 Member in Alert Zone
          {% else %}
            {{ alerts.count }} Members in Alert Zones
          {% endif %}
        attributes:
          mum_status: >
            {{ 'Alert' if is_state('binary_sensor.abc_emergency_mum_active_alert', 'on') else 'Clear' }}
          dad_status: >
            {{ 'Alert' if is_state('binary_sensor.abc_emergency_dad_active_alert', 'on') else 'Clear' }}
          child_status: >
            {{ 'Alert' if is_state('binary_sensor.abc_emergency_child_active_alert', 'on') else 'Clear' }}
```

---

## Custom Lovelace Cards

### Emergency Status Card

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
type: vertical-stack
cards:
  - type: markdown
    content: |
      # Emergency Status
      **Highest Alert:** {{ states('sensor.abc_emergency_home_highest_alert_level') }}

      {% if is_state('binary_sensor.abc_emergency_home_active_alert', 'on') %}
      ## ⚠️ Active Alert

      **{{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}**

      | | |
      |---|---|
      | Type | {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }} |
      | Distance | {{ states('sensor.abc_emergency_home_nearest_incident') }} km |
      | Direction | {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }} |
      | Level | {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'alert_level') }} |
      {% elif is_state('binary_sensor.abc_emergency_home_active_alert', 'off') %}
      ✅ No active emergencies near your location.
      {% else %}
      ❔ Unknown: the alert sensor is unavailable (issue #178).
      {% endif %}

  - type: entities
    entities:
      - entity: sensor.abc_emergency_home_incidents_total
      - entity: sensor.abc_emergency_home_nearby_incidents
      - entity: sensor.abc_emergency_home_bushfires
      - entity: sensor.abc_emergency_home_floods
      - entity: sensor.abc_emergency_home_storms
```

### Conditional Alert Banner

This card showed a banner while a warning was active:

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
type: conditional
conditions:
  - entity: binary_sensor.abc_emergency_home_emergency_warning
    state: "on"
card:
  type: markdown
  content: |
    # 🚨 EMERGENCY WARNING 🚨

    **{{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}**
    is **{{ states('sensor.abc_emergency_home_nearest_incident') }}km** away!

    **ACT IMMEDIATELY**
  style: |
    ha-card {
      background-color: #d31717;
      color: white;
    }
```

### Warning Level Gauge

Using a gauge to show proximity:

> **Withdrawn: do not install or copy this.** It shows green from 50 km whatever the warning level, and distance does not say whether a warning area covers you. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
type: gauge
entity: sensor.abc_emergency_home_nearest_incident
name: Nearest Emergency
min: 0
max: 100
severity:
  green: 50
  yellow: 20
  red: 10
needle: true
```

---

## Node-RED Integration

### Basic Alert Flow

> **Withdrawn: do not install or copy this.** It reads the nearest incident, which can be a different and less serious incident than a warning that applies to you, and its urgency need not come from an official warning. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```json
[
    {
        "id": "abc_emergency_trigger",
        "type": "server-state-changed",
        "name": "Emergency Warning",
        "server": "",
        "entityid": "binary_sensor.abc_emergency_home_emergency_warning",
        "entityidtype": "exact",
        "outputonlyonchange": true,
        "outputproperties": [
            {
                "property": "payload",
                "propertyType": "msg",
                "value": "",
                "valueType": "entityState"
            }
        ],
        "x": 150,
        "y": 100,
        "wires": [["filter_on"]]
    },
    {
        "id": "filter_on",
        "type": "switch",
        "name": "Filter On",
        "property": "payload",
        "rules": [
            {"t": "eq", "v": "on", "vt": "str"}
        ],
        "x": 350,
        "y": 100,
        "wires": [["get_details"]]
    },
    {
        "id": "get_details",
        "type": "api-current-state",
        "name": "Get Incident Details",
        "server": "",
        "outputs": 1,
        "entityid": "sensor.abc_emergency_home_nearest_incident",
        "x": 550,
        "y": 100,
        "wires": [["format_message"]]
    },
    {
        "id": "format_message",
        "type": "function",
        "name": "Format Message",
        "func": "msg.payload = {\n    title: 'EMERGENCY WARNING',\n    message: msg.data.attributes.headline + ' is ' + msg.data.state + 'km away!',\n    data: {\n        priority: 'critical'\n    }\n};\nreturn msg;",
        "x": 750,
        "y": 100,
        "wires": [["notify"]]
    },
    {
        "id": "notify",
        "type": "api-call-service",
        "name": "Send Notification",
        "server": "",
        "service": "notify.mobile_app_phone",
        "x": 950,
        "y": 100,
        "wires": [[]]
    }
]
```

### Distance-Based Escalation Flow

> **Withdrawn: do not install or copy this.** It reads the nearest incident, which can be a different and less serious incident than a warning that applies to you, and its urgency need not come from an official warning. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```json
[
    {
        "id": "distance_monitor",
        "type": "server-state-changed",
        "name": "Distance Changed",
        "entityid": "sensor.abc_emergency_home_nearest_incident",
        "x": 150,
        "y": 200,
        "wires": [["distance_check"]]
    },
    {
        "id": "distance_check",
        "type": "switch",
        "name": "Check Distance",
        "property": "payload",
        "rules": [
            {"t": "lt", "v": "5", "vt": "num"},
            {"t": "lt", "v": "15", "vt": "num"},
            {"t": "lt", "v": "30", "vt": "num"}
        ],
        "x": 350,
        "y": 200,
        "wires": [["critical"], ["urgent"], ["warning"]]
    }
]
```

---

## AppDaemon Integration

> **Withdrawn: do not install or copy this.** The app below is not a tested way to be warned. Follow your state or territory emergency service and its official warnings, check [ABC Emergency](https://www.abc.net.au/emergency). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

### Emergency Monitor App

The app file was `apps/emergency_monitor.py`:

> **Withdrawn: do not install or copy this.** It reads the nearest incident, which can be a different and less serious incident than a warning that applies to you, and its urgency need not come from an official warning. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```python
import appdaemon.plugins.hass.hassapi as hass
from datetime import datetime


class EmergencyMonitor(hass.Hass):
    """Monitor ABC Emergency and take actions."""

    def initialize(self):
        """Initialize the app."""
        self.log("Emergency Monitor starting")

        # Monitor emergency warning sensor
        self.listen_state(
            self.emergency_warning_changed,
            "binary_sensor.abc_emergency_home_emergency_warning",
        )

        # Monitor distance changes
        self.listen_state(
            self.distance_changed,
            "sensor.abc_emergency_home_nearest_incident",
        )

        # Track last notification time to avoid spam
        self.last_notification = {}

    def emergency_warning_changed(self, entity, attribute, old, new, kwargs):
        """Handle emergency warning state changes."""
        if new == "on":
            self.handle_emergency_warning()
        elif new == "off" and old == "on":
            self.handle_warning_withdrawn()

    def handle_emergency_warning(self):
        """React to emergency warning."""
        nearest = self.get_state("sensor.abc_emergency_home_nearest_incident")
        headline = self.get_state(
            "sensor.abc_emergency_home_nearest_incident", attribute="headline"
        )
        event_type = self.get_state(
            "sensor.abc_emergency_home_nearest_incident", attribute="event_type"
        )

        # Turn on emergency lights
        self.turn_on("light.living_room", brightness=255, color_name="red")

        # Flash lights
        for _ in range(3):
            self.turn_off("light.front_porch")
            self.run_in(lambda *args: self.turn_on("light.front_porch", color_name="red"), 0.5)
            self.run_in(lambda *args: self.turn_off("light.front_porch"), 1.0)

        # Send critical notification
        self.call_service(
            "notify/mobile_app_phone",
            title="EMERGENCY WARNING",
            message=f"{event_type}: {headline} is {nearest}km away!",
            data={"priority": "critical"},
        )

        # Announce on speakers
        self.call_service(
            "tts/google_translate_say",
            entity_id="media_player.living_room_speaker",
            message=f"Emergency Warning! {event_type} is {nearest} kilometres away. Take action immediately!",
        )

    def handle_warning_withdrawn(self):
        """Handle the official Emergency Warning tier being withdrawn.

        A withdrawn tier is not an all-clear. The hazard severity can stay
        extreme with no official tier (an untiered extreme hazard), so check
        it before relaxing anything (issue #174).
        """
        incidents = (
            self.get_state("sensor.abc_emergency_home_nearby_incidents", attribute="incidents")
            or []
        )
        untiered_extreme = any(
            incident.get("hazard_severity") == "extreme"
            and not incident.get("official_warning_tier")
            for incident in incidents
        )
        hazard = self.get_state("sensor.abc_emergency_home_highest_hazard_severity")
        active = self.get_state("binary_sensor.abc_emergency_home_active_alert")

        if active == "on" and hazard == "extreme" and (untiered_extreme or not incidents):
            # Untiered extreme hazard, or extreme with no incident data to prove
            # a tier: keep the urgent state and the lights, never all clear.
            self.call_service(
                "notify/mobile_app_phone",
                title="Extreme hazard - no official warning level",
                message=(
                    "The official warning was withdrawn, but an extreme hazard is "
                    "still active near you with no official warning level confirmed. "
                    "Check the source instructions now "
                    "and follow the issuing authority."
                ),
                data={"priority": "critical"},
            )
            return

        self.turn_on("light.living_room", color_temp_kelvin=3000, brightness=128)

        self.call_service(
            "notify/mobile_app_phone",
            title="Emergency Warning withdrawn",
            message=(
                "The Emergency Warning tier has been withdrawn. Other incidents may "
                "still be active. Check ABC Emergency and stay vigilant."
            ),
        )

    def distance_changed(self, entity, attribute, old, new, kwargs):
        """Handle distance changes for escalating alerts."""
        try:
            old_dist = float(old) if old not in ["unknown", "unavailable", None] else 999
            new_dist = float(new) if new not in ["unknown", "unavailable", None] else 999
        except (ValueError, TypeError):
            return

        # Only alert if getting closer
        if new_dist >= old_dist:
            return

        # Rate limit notifications
        now = datetime.now()
        threshold = None

        if new_dist < 5 and old_dist >= 5:
            threshold = "5km"
        elif new_dist < 15 and old_dist >= 15:
            threshold = "15km"
        elif new_dist < 30 and old_dist >= 30:
            threshold = "30km"

        if threshold:
            last = self.last_notification.get(threshold)
            if last and (now - last).total_seconds() < 1800:  # 30 min cooldown
                return

            self.last_notification[threshold] = now
            self.send_distance_alert(new_dist, threshold)

    def send_distance_alert(self, distance, threshold):
        """Send distance-based alert."""
        headline = self.get_state(
            "sensor.abc_emergency_home_nearest_incident", attribute="headline"
        )

        priority = "critical" if threshold == "5km" else "high"

        self.call_service(
            "notify/mobile_app_phone",
            title=f"Emergency Now Within {threshold}",
            message=f"{headline} is {distance:.1f}km away and approaching!",
            data={"priority": priority},
        )
```

The activation step has been removed. The app is withdrawn and is not a tested way to be warned.
A copy that you already run keeps running unchanged.

---

## REST API Access

Access ABC Emergency data via Home Assistant's REST API.

### Get Sensor State

```bash
curl -X GET \
  -H "Authorization: Bearer YOUR_LONG_LIVED_TOKEN" \
  -H "Content-Type: application/json" \
  http://your-ha-instance:8123/api/states/sensor.abc_emergency_home_nearest_incident
```

### Trigger Update

```bash
curl -X POST \
  -H "Authorization: Bearer YOUR_LONG_LIVED_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"entity_id": "sensor.abc_emergency_home_incidents_total"}' \
  http://your-ha-instance:8123/api/services/homeassistant/update_entity
```

---

## WebSocket Integration

### Subscribe to State Changes

```javascript
const socket = new WebSocket('ws://your-ha-instance:8123/api/websocket');

socket.onopen = () => {
  // Authenticate
  socket.send(JSON.stringify({
    type: 'auth',
    access_token: 'YOUR_LONG_LIVED_TOKEN'
  }));
};

socket.onmessage = (event) => {
  const data = JSON.parse(event.data);

  if (data.type === 'auth_ok') {
    // Subscribe to emergency sensor
    socket.send(JSON.stringify({
      id: 1,
      type: 'subscribe_events',
      event_type: 'state_changed'
    }));
  }

  if (data.type === 'event' && data.event.data.entity_id.startsWith('abc_emergency')) {
    console.log('Emergency update:', data.event.data);
  }
};
```

---

## Database Queries

Query ABC Emergency history from the Home Assistant database.

### SQLite Query Example

> **Caution:** Do not rely on this example to show that you are safe. A missing notification, or an `off`, `none` or `0` reading, can come from missing data, an old location or conflicting records. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000. The headline and distance in this message are those of the nearest incident, which can be a different incident from the one that raised the warning.

```sql
-- Get all emergency warning activations
SELECT
  datetime(last_changed, 'localtime') as time,
  state
FROM states
WHERE entity_id = 'binary_sensor.abc_emergency_home_emergency_warning'
  AND state IN ('on', 'off')
ORDER BY last_changed DESC
LIMIT 50;

-- Get nearest incident distance over time
SELECT
  datetime(last_changed, 'localtime') as time,
  state as distance_km,
  json_extract(attributes, '$.headline') as headline
FROM states
WHERE entity_id = 'sensor.abc_emergency_home_nearest_incident'
  AND state NOT IN ('unknown', 'unavailable')
ORDER BY last_changed DESC
LIMIT 100;
```

---

## Integration with External Services

### IFTTT Integration

This example sent incident details to IFTTT:

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - alias: "IFTTT Emergency Alert"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        to: "on"
    action:
      - service: ifttt.trigger
        data:
          event: emergency_warning
          value1: "{{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}"
          value2: "{{ states('sensor.abc_emergency_home_nearest_incident') }}"
```

### Pushover with Sounds

This example sent a Pushover message:

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - alias: "Pushover Emergency"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        to: "on"
    action:
      - service: notify.pushover
        data:
          title: "EMERGENCY"
          message: "{{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}"
          data:
            sound: siren
            priority: 2
            retry: 30
            expire: 3600
```

---

## Statistics and Long-term Storage

### InfluxDB Export

Configure for long-term analytics:

```yaml
influxdb:
  host: localhost
  include:
    entities:
      - sensor.abc_emergency_home_incidents_total
      - sensor.abc_emergency_home_nearest_incident
      - sensor.abc_emergency_home_bushfires
```

### Grafana Dashboard

Query examples for Grafana:

```sql
-- Incident count over time
SELECT mean("value")
FROM "sensor.abc_emergency_home_incidents_total"
WHERE $timeFilter
GROUP BY time($interval)

-- Emergency warning activations
SELECT count("value")
FROM "binary_sensor.abc_emergency_home_emergency_warning"
WHERE "value" = 'on' AND $timeFilter
GROUP BY time(1d)
```

---

## Performance Optimization

### Exclude from Recorder

Reduce database size:

Do not exclude `sensor.abc_emergency_*_warning_activity`: that also removes the
[Activity timeline](activity-timeline.md#keep-a-persons-history-out-of-the-recorder).

```yaml
recorder:
  exclude:
    entity_globs:
      - geo_location.abc_emergency_*
    entities:
      - sensor.abc_emergency_nsw_incidents_total  # If you don't need history
```

### Exclude from Logbook

```yaml
logbook:
  exclude:
    entity_globs:
      - geo_location.abc_emergency_*
```

---

## Security Considerations

### Sensitive Data

- ABC Emergency data is public
- Your location data stays local
- No authentication required for the API

### Automation Safety

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** Its buttons do not call anyone and are not handled as their labels suggest. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - alias: "Emergency Mode with Confirmation"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_emergency_warning
        to: "on"
    action:
      - service: notify.mobile_app_phone
        data:
          title: "Activate Emergency Mode?"
          message: "Tap to confirm"
          data:
            actions:
              - action: "ACTIVATE_EMERGENCY"
                title: "Activate"
              - action: "DISMISS"
                title: "Dismiss"
```

---

## Custom Dashboard Integration

Use the `entity_ids` attribute for dynamic entity discovery and advanced dashboard configurations.

### Dynamic Entity Discovery

The `entity_ids` attribute on count sensors provides a list of geo_location entity IDs that can be used for programmatic access:

> **Caution:** Do not rely on this example to show that you are safe. A missing notification, or an `off`, `none` or `0` reading, can come from missing data, an old location or conflicting records. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
# Template to list all incident entity IDs
template:
  - sensor:
      - name: "Active Incident Entities"
        unique_id: active_incident_entities
        state: >
          {{ state_attr('sensor.abc_emergency_home_incidents_total', 'entity_ids') | length }}
        attributes:
          entities: >
            {{ state_attr('sensor.abc_emergency_home_incidents_total', 'entity_ids') }}
```

### Iterating Over Incident Entities

Access each geo_location entity programmatically:

```yaml
# Markdown card showing all incidents with details
type: markdown
content: |
  ## Active Incidents

  {% set entity_ids = state_attr('sensor.abc_emergency_home_incidents_total', 'entity_ids') or [] %}
  {% for entity_id in entity_ids %}
  {% set incident = states[entity_id.split('.')[0]][entity_id.split('.')[1]] %}
  ### {{ incident.attributes.get('headline', 'Unknown') }}
  - **Type:** {{ incident.attributes.get('event_type', 'Unknown') }}
  - **Alert Level:** {{ incident.attributes.get('alert_text', 'Unknown') }}
  - **Distance:** {{ incident.state }}km {{ incident.attributes.get('direction', '') }}

  {% endfor %}
```

### Containment Safety Dashboard

Use `containing_entity_ids` for a safety dashboard showing only incidents that contain your location:

> **Caution:** Do not rely on this example to show that you are safe. A missing notification, or an `off`, `none` or `0` reading, can come from missing data, an old location or conflicting records. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
type: vertical-stack
cards:
  - type: conditional
    conditions:
      - entity: binary_sensor.abc_emergency_home_inside_polygon
        state: "on"
    card:
      type: markdown
      content: |
        # Incidents reported in your zone

        Check the official ABC Emergency source for current details.

        {% set entity_ids = state_attr('binary_sensor.abc_emergency_home_inside_polygon', 'containing_entity_ids') or [] %}
        {% for entity_id in entity_ids %}
        {% set incident = states[entity_id.split('.')[0]][entity_id.split('.')[1]] %}
        ## {{ incident.attributes.get('headline') or 'No incident name reported' }}
        **Issued by:** {{ incident.attributes.get('agency') or 'Issuing authority not reported' }}
        **Official tier:** {{ incident.attributes.get('alert_text') or 'Not stated by source' }}
        **Source updated:** {{ incident.attributes.get('warning_age_text') or 'Source age unavailable' }}
        **Data status:** {{ incident.attributes.get('warning_status') or 'Not reported' }}
        {% set url = incident.attributes.get('warning_url') %}
        {% if url %}**Official warning:** [ABC warning: {{ incident.attributes.get('headline', 'incident') }}]({{ url }}){% else %}**Official warning:** No official link available{% endif %}

        ---
        {% endfor %}
      style: |
        ha-card {
          background-color: #d31717;
          color: white;
        }

  - type: map
    geo_location_sources:
      - binary_sensor.abc_emergency_home_inside_polygon
    entities:
      - zone.home
    default_zoom: 12
```

### Filter by Alert Level

This card listed only high-severity incidents:

> **Withdrawn: do not install or copy this.** It can report that there is nothing to act on when data is missing, the location is old or records conflict. It stays here so that existing users can recognise it. If you use it, do not rely on it: act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
# Only Emergency Warning incidents
type: markdown
content: |
  ## Emergency Warnings

  {% set entity_ids = state_attr('sensor.abc_emergency_home_emergency_warnings', 'entity_ids') or [] %}
  {% if entity_ids | length > 0 %}
  {% for entity_id in entity_ids %}
  {% set incident = states[entity_id.split('.')[0]][entity_id.split('.')[1]] %}
  - **{{ incident.attributes.get('headline', 'Unknown') }}** ({{ incident.state }}km)
  {% endfor %}
  {% else %}
  No Emergency Warning level incidents.
  {% endif %}
```

---

## Polygon Geometry Access

Geo-location entities expose polygon geometry data via the `geojson_geometry` attribute for advanced mapping and spatial analysis.

### GeoJSON Geometry Structure

Each geo_location entity includes these geometry attributes:

| Attribute | Type | Description |
|-----------|------|-------------|
| `geojson_geometry` | object | Full GeoJSON geometry object |
| `geometry_type` | string | "Point" or "Polygon" |
| `polygon_coordinates` | list | Array of coordinate arrays (for polygons) |
| `has_polygon` | bool | True if polygon boundary data is available |

### Point Geometry (No Polygon)

When only a point location is available:

```json
{
  "geojson_geometry": {
    "type": "Point",
    "coordinates": [151.2093, -33.8688]
  },
  "geometry_type": "Point",
  "polygon_coordinates": null,
  "has_polygon": false
}
```

### Polygon Geometry (With Boundary)

When full boundary data is available:

```json
{
  "geojson_geometry": {
    "type": "Polygon",
    "coordinates": [
      [
        [151.0, -33.8],
        [151.1, -33.8],
        [151.1, -33.9],
        [151.0, -33.9],
        [151.0, -33.8]
      ]
    ]
  },
  "geometry_type": "Polygon",
  "polygon_coordinates": [
    [
      [151.0, -33.8],
      [151.1, -33.8],
      [151.1, -33.9],
      [151.0, -33.9],
      [151.0, -33.8]
    ]
  ],
  "has_polygon": true
}
```

### Accessing Polygon Data in Templates

```yaml
template:
  - sensor:
      - name: "Incidents With Polygons"
        unique_id: incidents_with_polygons
        state: >
          {% set entity_ids = state_attr('sensor.abc_emergency_home_incidents_total', 'entity_ids') or [] %}
          {% set polygon_count = namespace(count=0) %}
          {% for entity_id in entity_ids %}
          {% set parts = entity_id.split('.') %}
          {% set incident = states[parts[0]][parts[1]] %}
          {% if incident and incident.attributes.get('has_polygon', false) %}
          {% set polygon_count.count = polygon_count.count + 1 %}
          {% endif %}
          {% endfor %}
          {{ polygon_count.count }}
```

### Use Cases for Polygon Data

#### External Mapping Integration

Export polygon data to external mapping services:

```yaml
# REST command to send polygon data to external service
rest_command:
  send_polygon_to_map_service:
    url: "https://your-mapping-service.com/api/polygon"
    method: POST
    content_type: "application/json"
    payload: >
      {
        "incident_id": "{{ incident_id }}",
        "geometry": {{ geojson_geometry | tojson }}
      }
```

#### Area Calculations (With External Processing)

While Home Assistant templates can't calculate polygon areas directly, you can export the data for external processing:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
# Python script to calculate area (scripts/calculate_area.py)
automation:
  - alias: "Log Polygon Area"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_inside_polygon
        to: "on"
    action:
      - service: python_script.calculate_area
        data:
          entity_id: >
            {{ state_attr('binary_sensor.abc_emergency_home_inside_polygon', 'containing_entity_ids')[0] }}
```

#### Custom Map Card Integration

The [ABC Emergency Map Card](https://github.com/troykelly/lovelace-abc-emergency-map) uses this geometry data to render polygon boundaries:

```yaml
type: custom:abc-emergency-map-card
geo_location_sources:
  - sensor.abc_emergency_home_incidents_total
show_polygons: true
polygon_opacity: 0.3
```

### Checking for Polygon Availability

Before using polygon data, always check `has_polygon`:

```yaml
# Only show polygon info if available
type: conditional
conditions:
  - entity: geo_location.abc_emergency_home_auremer_12345
    attribute: has_polygon
    state: true
card:
  type: markdown
  content: |
    Polygon boundary data available for this incident.
    Type: {{ state_attr('geo_location.abc_emergency_home_auremer_12345', 'geometry_type') }}
```

---

## Next Steps

- [Automations Guide](automations.md) - Automation examples
- [Scripts Guide](scripts.md) - Script examples
- [Troubleshooting](troubleshooting.md) - Common issues
- [Contributing](../CONTRIBUTING.md) - How to contribute
