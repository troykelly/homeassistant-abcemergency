# Notifications Guide

> **This documentation has no tested way to send you a warning.** The integration shows warning
> data in Home Assistant and does not notify anyone by itself. Its blueprints and alert examples
> are withdrawn, so do not rely on it to tell you about a warning. Instead,
> follow your state or territory emergency service and its official warnings, and check
> [ABC Emergency](https://www.abc.net.au/emergency). In a life-threatening emergency, call 000.

A guide to notification settings with ABC Emergency for Home Assistant.

---

> **Note:** The messages on this page describe the nearest incident. It can be a different incident from the one that raised a warning, so its headline and distance can understate the warning. Act on the warning, and follow your state or territory emergency service. In a life-threatening emergency, call 000.

> **Note:** Examples on this page that name the nearest incident are withdrawn. No example on this page is a way to learn that you are safe.

## Overview

This page records notification settings and earlier examples. None of them is a tested warning
route, and a setting cannot make missing or late data arrive.
---

## Mobile App Notifications

### Prerequisites

Install and configure the Home Assistant Companion App:
- **iOS:** [App Store](https://apps.apple.com/app/home-assistant/id1099568401)
- **Android:** [Google Play](https://play.google.com/store/apps/details?id=io.homeassistant.companion.android)

After setup, register the app with Home Assistant and enable notifications:

1. Open the Companion App and connect it to your Home Assistant server.
2. Grant notification permission when the app asks. Enable it later in your device settings if needed.
3. In Home Assistant, open **Settings → Devices & Services → Mobile App** and confirm your phone appears as a device.
4. Open **Developer Tools → Actions** and find the `notify.mobile_app_<device_name>` action for that device. Replace `<device_name>` in examples with the action name that Home Assistant created.

This guide uses `notify.mobile_app_your_phone` as a placeholder. It does not send a test notification. Do not use an unregistered placeholder as a real target.

### Basic Notification

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: notify.mobile_app_your_phone
data:
  title: "Emergency Alert"
  message: >
    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
    is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away
```

### With Entity Picture

Include an image in the notification (requires external image URL):

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: notify.mobile_app_your_phone
data:
  title: "Emergency Alert"
  message: "Active emergency nearby"
  data:
    image: "https://www.abc.net.au/emergency/img/icons/fire-icon.png"
```

### Notification Channel (Android)

Android allows notification channels for different alert types:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: notify.mobile_app_your_phone
data:
  title: "Emergency Alert"
  message: "Details here"
  data:
    channel: emergency_alerts
    importance: high
    vibrationPattern: "100, 1000, 100, 1000, 100"
    ledColor: red
```

---

## Critical Alerts

Whether a critical notification gets past Do Not Disturb or silent mode depends on the phone and its permissions. This project has not verified it.

### iOS Critical Alerts

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: notify.mobile_app_your_iphone
data:
  title: "EMERGENCY WARNING"
  message: >
    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
    is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away!
  data:
    push:
      sound:
        name: default
        critical: 1
        volume: 1.0
```

**Note:** Critical alerts require enabling in iOS Settings:
1. Settings → Notifications → Home Assistant
2. Enable "Critical Alerts"

### Android High Priority

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: notify.mobile_app_your_android
data:
  title: "EMERGENCY WARNING"
  message: >
    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
    is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away!
  data:
    ttl: 0
    priority: high
    channel: alarm_stream
```

### Time-Sensitive Notifications (iOS 15+)

> **Withdrawn: do not install or copy this.** It can label an incident with a warning level that the incident does not have. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: notify.mobile_app_your_iphone
data:
  title: "WATCH AND ACT"
  message: "Take action now"
  data:
    push:
      interruption-level: time-sensitive
```

Interruption levels:
- `passive` - Silent delivery
- `active` - Default behavior
- `time-sensitive` - Breaks through Focus
- `critical` - Requires permission; its effect has not been verified by this project

---

## Actionable Notifications

These examples added buttons to notifications. They are withdrawn: a button does not call anyone. In a life-threatening emergency, call 000 from your phone yourself.

### iOS Actionable Notification

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** Its buttons do not call anyone and are not handled as their labels suggest. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
ios:
  push:
    categories:
      - name: Emergency Alert
        identifier: 'emergency_alert'
        actions:
          - identifier: 'VIEW_MAP'
            title: 'View Map'
            activationMode: 'foreground'
          - identifier: 'MARK_SAFE'
            title: 'Mark as Safe'
            activationMode: 'background'
          - identifier: 'CALL_000'
            title: 'Call 000'
            activationMode: 'foreground'
            destructive: true
```

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** Its buttons do not call anyone and are not handled as their labels suggest. It can label an incident with a warning level that the incident does not have. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: notify.mobile_app_your_iphone
data:
  title: "Emergency Warning"
  message: "Bushfire nearby"
  data:
    push:
      category: emergency_alert
```

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** Its buttons do not call anyone and are not handled as their labels suggest. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_notification_action
    alias: "Handle Emergency Notification Action"
    trigger:
      - platform: event
        event_type: ios.notification_action_fired
        event_data:
          actionName: MARK_SAFE
    action:
      - service: input_boolean.turn_on
        target:
          entity_id: input_boolean.family_safe
```

### Android Actionable Notification

This earlier example is kept for recognition:

> **Withdrawn: do not install or copy this.** It can label an incident with a warning level that the incident does not have. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
variables:
  incident: "{{ state_attr('sensor.abc_emergency_home_nearest_incident', 'notification_incident') or {} }}"
  warning_url: "{{ incident.get('warning_url') or '' }}"
action:
  - service: notify.mobile_app_your_android
    data:
      title: "Emergency Warning"
      message: "{{ incident.get('headline') or 'Emergency warning' }}"
      data:
        actions: >-
          {{ [{'action': 'URI', 'title': 'Open ABC warning', 'uri': warning_url}] if warning_url else [] }}
```

---

## Group Notifications

A notification group addresses several phones at once.

### Notification Group

In `configuration.yaml`:

```yaml
notify:
  - name: family_group
    platform: group
    services:
      - service: mobile_app_mum_iphone
      - service: mobile_app_dad_android
      - service: mobile_app_child_phone
```

### Use the Group

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: notify.family_group
data:
  title: "Family Emergency Alert"
  message: >
    Emergency near our home!
    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
    is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away.
```

---

## Telegram Integration

Telegram setup, for reference.

### Setup

1. Create a Telegram bot via [@BotFather](https://t.me/botfather)
2. Get your chat ID
3. Add to `configuration.yaml`:

```yaml
telegram_bot:
  - platform: polling
    api_key: YOUR_BOT_API_KEY
    allowed_chat_ids:
      - YOUR_CHAT_ID

notify:
  - name: telegram_emergency
    platform: telegram
    chat_id: YOUR_CHAT_ID
```

### Message Example

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
variables:
  incident: "{{ state_attr('sensor.abc_emergency_home_nearest_incident', 'notification_incident') or {} }}"
  warning_url: "{{ incident.get('warning_url') or '' }}"
action:
  - service: notify.telegram_emergency
    data:
      title: "ABC Emergency Alert"
      message: >-
        {{ incident.get('event_type') or 'Emergency' }}: {{ incident.get('headline') or 'Active warning' }}
        ({{ incident.get('official_warning_tier') or 'Unrated' }}).
        {% if warning_url %}Open ABC warning: {{ warning_url }}{% endif %}
```

### With Inline Buttons

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: telegram_bot.send_message
data:
  target: YOUR_CHAT_ID
  message: "Emergency Alert - Respond with your status"
  inline_keyboard:
    - - text: "I'm Safe"
        callback_data: "/safe"
      - text: "Need Help"
        callback_data: "/help"
```

---

## Discord Integration

Discord setup, for reference.

### Setup

1. Create a webhook in your Discord server
2. Add to `configuration.yaml`:

```yaml
notify:
  - name: discord_emergency
    platform: discord
    token: YOUR_BOT_TOKEN
```

### Message Example

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: notify.discord_emergency
data:
  target: YOUR_CHANNEL_ID
  title: "ABC Emergency Alert"
  message: >
    **{{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}**

    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}

    📍 **Distance:** {{ states('sensor.abc_emergency_home_nearest_incident') }}km
    🧭 **Direction:** {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }}
  data:
    embed:
      color: 16711680  # Red
```

---

## Signal Messenger

Using the Signal Messenger integration:

```yaml
notify:
  - name: signal_emergency
    platform: signal_messenger
    url: "http://localhost:8080"  # signal-cli-rest-api URL
    number: "+61400000000"
    recipients:
      - "+61400111111"
      - "+61400222222"
```

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
variables:
  incident: "{{ state_attr('sensor.abc_emergency_home_nearest_incident', 'notification_incident') or {} }}"
  warning_url: "{{ incident.get('warning_url') or '' }}"
action:
  - service: notify.signal_emergency
    data:
      message: >-
        🚨 {{ incident.get('official_warning_tier') or 'Emergency alert' }}
        {{ incident.get('headline') or 'Active warning' }}.
        {% if warning_url %}Open ABC warning: {{ warning_url }}{% endif %}
```

---

## Email Notifications

Email setup, for reference.

### Setup SMTP

In `configuration.yaml`:

```yaml
notify:
  - name: email_emergency
    platform: smtp
    server: smtp.gmail.com
    port: 587
    sender: your.email@gmail.com
    username: your.email@gmail.com
    password: YOUR_APP_PASSWORD
    recipient:
      - family@example.com
    sender_name: Home Assistant Emergency
```

### Send Email

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
variables:
  incident: "{{ state_attr('sensor.abc_emergency_home_nearest_incident', 'notification_incident') or {} }}"
  warning_url: "{{ incident.get('warning_url') or '' }}"
action:
  - service: notify.email_emergency
    data:
      title: "ABC Emergency Alert: {{ incident.get('official_warning_tier') or 'Update' }}"
      message: >-
        {{ incident.get('event_type') or 'Emergency' }}: {{ incident.get('headline') or 'Active warning' }}.
        {% if warning_url %}Open ABC warning: {{ warning_url }}{% endif %}
```

### HTML Email

This is an automation or script action fragment. Add it under an automation's `action` or a script's sequence.

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
variables:
  incident: "{{ state_attr('sensor.abc_emergency_home_nearest_incident', 'notification_incident') or {} }}"
  warning_url: "{{ incident.get('warning_url') or '' }}"
action:
  - service: notify.email_emergency
    data:
      title: "Emergency Alert: {{ incident.get('official_warning_tier') or 'Update' }}"
      message: "See HTML version"
      data:
        html: >
          <h1 style="color: red;">Emergency Alert</h1>
          <p><strong>{{ incident.get('event_type') or 'Emergency' }}</strong></p>
          <p>{{ incident.get('headline') or 'Active warning' }}</p>
          {% if warning_url %}<p><a href="{{ warning_url }}">Open ABC warning</a></p>{% endif %}
```

---

## Smart Speaker Announcements

### Google Home / Nest

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: tts.google_translate_say
target:
  entity_id:
    - media_player.living_room_speaker
    - media_player.bedroom_speaker
data:
  message: >
    Attention. Emergency Alert.
    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
    detected {{ states('sensor.abc_emergency_home_nearest_incident') }} kilometres
    to the {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }}.
    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}.
    Check ABC Emergency for more information.
```

### Amazon Alexa

Using Alexa Media Player integration:

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: notify.alexa_media
data:
  target:
    - media_player.living_room_echo
    - media_player.kitchen_echo
  message: >
    <voice name="Nicole">
    <amazon:emotion name="excited" intensity="high">
    Attention! Emergency Alert!
    </amazon:emotion>
    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
    detected {{ states('sensor.abc_emergency_home_nearest_incident') }} kilometres away.
    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}.
    </voice>
  data:
    type: announce
```

### Apple HomePod

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
service: tts.cloud_say
target:
  entity_id: media_player.homepod
data:
  message: >
    Emergency Alert.
    {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'event_type') }}
    {{ states('sensor.abc_emergency_home_nearest_incident') }} kilometres away.
  options:
    voice: en-AU-Standard-A
```

---

## Notification Templates

### Emergency Levels

These scripts sent one notification per warning level:

> **Withdrawn: do not install or copy this.** Its message names the nearest incident, which can be a different and less serious incident than the one that raised the alert. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
script:
  emergency_notify_advice:
    alias: "Send Advice Level Notification"
    sequence:
      - service: notify.mobile_app_your_phone
        data:
          title: "Emergency Advice"
          message: >
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            ({{ states('sensor.abc_emergency_home_nearest_incident') }}km
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }})

  emergency_notify_watch_and_act:
    alias: "Send Watch and Act Notification"
    sequence:
      - service: notify.mobile_app_your_phone
        data:
          title: "WATCH AND ACT"
          message: >
            Take action now!
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            is {{ states('sensor.abc_emergency_home_nearest_incident') }}km to the
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'direction') }}
          data:
            priority: high

  emergency_notify_emergency_warning:
    alias: "Send Emergency Warning Notification"
    sequence:
      - service: notify.mobile_app_your_phone
        data:
          title: "EMERGENCY WARNING"
          message: >
            ACT IMMEDIATELY!
            {{ state_attr('sensor.abc_emergency_home_nearest_incident', 'headline') }}
            is {{ states('sensor.abc_emergency_home_nearest_incident') }}km away!
          data:
            priority: critical
            push:
              sound:
                critical: 1
                volume: 1.0
```

---

## Rate Limiting

These earlier examples limited repeat messages, which also drops later warnings.

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
automation:
  - id: abc_emergency_rate_limited
    alias: "ABC Emergency - Rate Limited Notification"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_active_alert
        to: "on"
    condition:
      # Don't send if we've notified in the last 30 minutes
      - condition: template
        value_template: >
          {{ (as_timestamp(now()) - as_timestamp(state_attr('automation.abc_emergency_rate_limited', 'last_triggered'))) > 1800 }}
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Emergency Alert"
          message: "Active emergency nearby"
```

Or use an input_datetime to track:

> **Withdrawn: do not install or copy this.** It can miss a warning, or suggest more urgency or safety than the data supports. It is kept only so that existing users can recognise it. Act on any warning that is shown, and follow your state or territory emergency service. See [what these values mean](entities.md#a-zero-count-or-none-does-not-confirm-safety). Known gaps: [#282](https://github.com/troykelly/homeassistant-abcemergency/issues/282) and [#293](https://github.com/troykelly/homeassistant-abcemergency/issues/293). In a life-threatening emergency, call 000.

```yaml
input_datetime:
  last_emergency_notification:
    name: Last Emergency Notification
    has_date: true
    has_time: true

automation:
  - id: abc_emergency_rate_limited_v2
    alias: "ABC Emergency - Rate Limited v2"
    trigger:
      - platform: state
        entity_id: binary_sensor.abc_emergency_home_active_alert
        to: "on"
    condition:
      - condition: template
        value_template: >
          {{ (now() - states('input_datetime.last_emergency_notification') | as_datetime).total_seconds() > 1800 }}
    action:
      - service: input_datetime.set_datetime
        target:
          entity_id: input_datetime.last_emergency_notification
        data:
          datetime: "{{ now().isoformat() }}"
      - service: notify.mobile_app_your_phone
        data:
          title: "Emergency Alert"
          message: "Active emergency nearby"
```

---

## Notification Debugging

### Check Notification Service

```yaml
service: notify.mobile_app_your_phone
data:
  title: "Test Notification"
  message: "If you see this, notifications are working!"
```

### View Notification History

Check the Home Assistant logs:
**Settings** → **System** → **Logs**

Search for `notify` or your device name.

### Common Issues

| Issue | Solution |
|-------|----------|
| No notifications | Check device is registered in HA Companion App |
| Delayed notifications | Check phone battery optimization settings |
| Critical alerts not working | Enable in iOS Settings |
| Android channels not working | Recreate channel or reinstall app |

---

## Next Steps

- [Automations Guide](automations.md) - Complete automation examples
- [Scripts Guide](scripts.md) - Emergency scripts and sequences
- [Troubleshooting](troubleshooting.md) - Common issues and solutions
