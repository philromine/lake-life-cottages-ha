# Lake Life Cottages for Home Assistant

Connects Home Assistant to the Lake Life Cottages reservation system. It's made for our own site and needs an API key for our reservation server.

## Install

You need Home Assistant 2026.11 or newer, which has the Marketplace built in.

1. Go to **Settings > Marketplace** and select **Add from link**.
2. Enter `https://github.com/philromine/lake-life-cottages-ha` and select **Add**. If you're asked to connect GitHub, follow the steps shown.
3. Open **Lake Life Cottages** in the Marketplace and select **Install**.
4. If its setup doesn't open by itself, go to **Settings > Devices & services > Add integration** and choose **Lake Life Cottages**.
5. Enter the server's WebSocket address, which starts with `wss://`, and the API key.

If the integration was copied in by hand before, do steps 1 to 3 only, then restart Home Assistant. The address and key already entered are kept.

## Choose the devices to share

Nothing is shared until you choose it. Go to **Settings > Devices & services > Lake Life Cottages** and select the gear icon (**Configure**) next to the connection, then choose the locks, thermostats, switches and sensors the reservation system can see. To start with all the locks and thermostats, turn on **Add every lock and thermostat** and select **Submit**: they're filled in for you to look over, and saved when you submit again.

For each device, the server is sent its name, its state, its battery level, and a thermostat's temperatures. Lock codes are never sent to the server.

## What the server can do

Only to the devices you share, and only once an administrator has the reservation system control them:

- set and clear a Z-Wave lock's codes, in slot 2 (the guest's) and slots 40 to 60 (staff). Other slots are never changed.
- set a thermostat's temperatures
- lock or unlock a lock, or turn on a switch

Codes are written to the lock directly and then read back from it to check them. They aren't logged, shown in a sensor, or saved in Home Assistant's history.

## Update

New versions appear under **Settings > Updates**. Install the update, then restart Home Assistant.

## Change the key or server address

Go to **Settings > Devices & services > Lake Life Cottages**, open the menu next to the connection, and select **Reconfigure**.

## Sensors

| Sensor                      | Shows                                                               |
| --------------------------- | ------------------------------------------------------------------- |
| WebSocket Connection Status | `Connected` while signed in to the server, otherwise `Disconnected` |
| _Place_ status              | For each place at this address that the reservation system turns over or controls: its status (such as `Ready for Guest`, `Occupied`, `Needs Cleaning`), or `Occupied` or `Vacant` for a place without one. Its `occupied` attribute is `true` while a guest is there, and `status_name` is the status's short name (such as `readyforguest`). |

## Staff alerts

Alerts about devices, such as a door opened, motion or water flowing, are your own automations. Use the **Lake Life Cottages: Send staff alert** action (`lake_life_cottages.send_staff_alert`) to have the reservation system send one. It sends the alert email, and alerts to the phones of the staff types an administrator chose for that kind of alert (**Administrator, System Setup, Staff Alerts**, under Home Assistant).

| Field     | What it is                                                                                                           |
| --------- | -------------------------------------------------------------------------------------------------------------------- |
| `title`   | What happened, in a few words. When there's a place, its name goes in front.                                         |
| `message` | More about it (optional).                                                                                            |
| `kind`    | `door`, `code` (a lock code added or deleted), `motion`, `water` or `other`: each is its own alert on the Staff Alerts page. |
| `place`   | A place's status sensor, if it's about a place. Staff limited to some reservable groups only hear about their own.  |

The action fails if the reservation system can't be reached or doesn't send it, which shows in the automation's trace. At most 30 alerts are sent every 10 minutes from each Home Assistant.

Use the place status sensors as conditions, so alerts only come when they matter. These examples use made-up entity names: change them to yours.

Motion in a cottage that should be empty:

```yaml
alias: Motion in Cottage 3 while it's empty
triggers:
  - trigger: state
    entity_id: binary_sensor.cottage_3_motion
    from: "off"
    to: "on"
conditions:
  - condition: state
    entity_id: sensor.cottage_3_status
    state: Ready for Guest
actions:
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: motion
      title: Motion while it's ready for a guest
      place: sensor.cottage_3_status
mode: single
```

Water flowing while nobody's there:

```yaml
alias: Water flowing in Cottage 3 while it's empty
triggers:
  - trigger: numeric_state
    entity_id: sensor.cottage_3_water_flow
    above: 0
conditions:
  - condition: state
    entity_id: sensor.cottage_3_status
    attribute: occupied
    state: false
  - condition: not
    conditions:
      - condition: state
        entity_id: sensor.cottage_3_status
        state:
          - Needs Checkout Walkthrough
          - Needs Inspection
          - Needs Cleaning
actions:
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: water
      title: Water flowing
      message: "{{ states('sensor.cottage_3_water_flow') }} flowing while it's empty"
      place: sensor.cottage_3_status
mode: single
```

A door opened at its keypad or by hand (Z-Wave locks), except while a guest is there:

```yaml
alias: Cottage 3 door opened
triggers:
  - trigger: event
    event_type: zwave_js_notification
    event_data:
      label: Access Control
conditions:
  - condition: template
    value_template: >
      {{ device_attr(trigger.event.data.device_id, 'name_by_user') == 'Cottage 3 Lock'
         and trigger.event.data.event_label not in
             ['RF lock operation', 'RF unlock operation'] }}
  - condition: state
    entity_id: sensor.cottage_3_status
    attribute: occupied
    state: false
actions:
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: door
      title: "{{ trigger.event.data.event_label }}"
      message: >
        {% set slot = trigger.event.data.parameters.userId | default(none) %}
        {{ trigger.event.data.event_label }}{{ ' (code slot ' ~ slot ~ ')' if slot else '' }}
      place: sensor.cottage_3_status
mode: queued
```

A lock code added or deleted on any shared Z-Wave lock, with the lock and the slot. Z-Wave JS calls these "New user code added" (event 14), "Single user code deleted" (event 13) and "All user codes deleted" (event 12, which has no slot). Locks differ in which they send, and some send them for codes the reservation system sets too: listen for `zwave_js_notification` in **Settings > Developer tools > Events** while changing a code to see what yours send.

```yaml
alias: Lock code added or deleted
triggers:
  - trigger: event
    event_type: zwave_js_notification
    event_data:
      label: Access Control
conditions:
  - condition: template
    value_template: "{{ trigger.event.data.event in [12, 13, 14] }}"
actions:
  - variables:
      lock: >
        {{ device_attr(trigger.event.data.device_id, 'name_by_user')
           or device_attr(trigger.event.data.device_id, 'name') }}
      parameters: "{{ trigger.event.data.parameters | default({}) }}"
      slot: >
        {{ parameters.userId if parameters is mapping and 'userId' in parameters
           else '' }}
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: code
      title: "{{ trigger.event.data.event_label }} on {{ lock }}"
      message: >
        {{ trigger.event.data.event_label }} on {{ lock }}{{ ', slot ' ~ slot if slot else '' }}
mode: queued
```

A status's exact wording is whatever your reservation system calls it: check the sensor in **Settings > Devices & services > Entities**.
