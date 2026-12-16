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
| `kind`    | Which alert it is (required): one of the kinds on the Staff Alerts page, `door`, `code` (a lock code added or deleted), `motion`, `water`, `other`, or one an administrator added (below). Each goes to the staff types chosen for it. |
| `place`   | A place's status sensor, if it's about a place. Staff limited to some reservable groups only hear about their own.  |
| `send`    | `both` (the default): a pop-up on staff phones and the alert email; `popup`: the pop-up only; `email`: the email only. |
| `urgent`  | `true`: the pop-up is shown at once, even on a phone saving battery. Left out, it may wait a few minutes. The email is the same either way. |

The action fails if the reservation system can't be reached or doesn't send it, which shows in the automation's trace. At most 30 alerts are sent every 10 minutes from each Home Assistant.

So staff can choose the alerts they want, the kinds are a list an administrator keeps on the Staff Alerts page, under Home Assistant. It starts with door, code, motion, water and other; **Add Alert** adds one, with a name such as Laundry. The page shows each one's kind (`laundry`, made from the name: lowercase letters and digits), which is what the automation gives (`kind: laundry`; type it in, since the action's list only has the first five). Then tick the staff types that get it, as for any alert. A kind that isn't on the page is refused, and the action fails. Renaming one keeps its kind; removing one stops automations that use it. Once your automations have kinds of their own, Other device alerts can be removed too.

Use the place status sensors as conditions, so alerts only come when they matter. Compare a status by its `status_name` attribute (such as `readyforguest`) rather than its wording, which can change.

One automation can cover every cottage: list each cottage's sensor as a trigger, and work out the cottage's status sensor from the one that fired. These examples use made-up entity names, with numbers in them, such as `binary_sensor.motion_07_motion_detection` for Cottage 7's motion sensor and `sensor.cottage_7_status` for its status: change them to yours. Check your status sensors' entity ids in **Settings > Devices & services > Entities** first:

- they're made from the place's name, so they may have no leading zero (`cottage_7`) where your devices do (`motion_07`): `| int` turns `07` into `7`
- if an entity already had that id when the integration made its sensor, its sensor gets `_2` on the end (`sensor.cottage_7_status_2`). Delete the old entity (and, if it was a helper, its entry in the entities list), then change the sensor's entity id back

To try one, set a sensor's state in **Developer tools > States** (`off`, then `on`) and look at the automation's **Traces**: they show the `place` it worked out, and why it stopped.

Motion in a cottage that's ready for a guest:

```yaml
alias: Motion in a cottage while it's ready for a guest
triggers:
  - trigger: state
    entity_id:
      - binary_sensor.motion_01_motion_detection
      - binary_sensor.motion_02_motion_detection
      - binary_sensor.motion_03_motion_detection
    from: "off"
    to: "on"
variables:
  place: >
    {{ 'sensor.cottage_' ~ (trigger.entity_id
       | regex_findall_index('motion_(\d+)_motion_detection') | int) ~ '_status' }}
conditions:
  - condition: template
    value_template: "{{ state_attr(place, 'status_name') == 'readyforguest' }}"
actions:
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: motion
      urgent: true
      title: Motion while it's ready for a guest
      place: "{{ place }}"
mode: parallel
```

`mode: parallel` runs it for each cottage as it happens: with `single`, motion in a second cottage while the first's alert is being sent would be missed.

Water flowing in a cottage nobody's in, except while staff are turning it over:

```yaml
alias: Water flowing in an empty cottage
triggers:
  - trigger: numeric_state
    entity_id:
      - sensor.valve_01_water_flow
      - sensor.valve_02_water_flow
      - sensor.valve_03_water_flow
    above: 0
variables:
  place: >
    {{ 'sensor.cottage_' ~ (trigger.entity_id
       | regex_findall_index('valve_(\d+)_water_flow') | int) ~ '_status' }}
conditions:
  - condition: template
    value_template: >
      {{ state_attr(place, 'occupied') == false
         and state_attr(place, 'status_name') not in
             ['needscheckoutwalkthrough', 'needsinspection', 'needscleaning'] }}
actions:
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: water
      urgent: true
      title: Water flowing
      message: "{{ states(trigger.entity_id) }} flowing while it's empty"
      place: "{{ place }}"
mode: parallel
```

A cottage's door opened at its keypad or by hand (Z-Wave locks), except while a guest is there. The cottage comes from the lock's name, here `Guest Lock 07`:

```yaml
alias: A cottage's door opened
triggers:
  - trigger: event
    event_type: zwave_js_notification
    event_data:
      label: Access Control
variables:
  lock: >
    {{ device_attr(trigger.event.data.device_id, 'name_by_user')
       or device_attr(trigger.event.data.device_id, 'name') or '' }}
  number: >
    {{ lock | regex_findall_index('^Guest Lock (\d+)$')
       if lock is match('^Guest Lock \d+$') else '' }}
  place: "{{ 'sensor.cottage_' ~ (number | int) ~ '_status' if number else '' }}"
conditions:
  - condition: template
    value_template: >
      {{ place != ''
         and trigger.event.data.event_label not in
             ['RF lock operation', 'RF unlock operation']
         and state_attr(place, 'occupied') == false }}
actions:
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: door
      urgent: true
      title: "{{ trigger.event.data.event_label }}"
      message: >
        {% set slot = trigger.event.data.parameters.userId | default(none) %}
        {{ trigger.event.data.event_label }}{{ ' (code slot ' ~ slot ~ ')' if slot else '' }}
      place: "{{ place }}"
mode: queued
```

A pop-up only, with no email, for something staff just need to know, such as the dryer finishing (here a power-monitoring plug, `sensor.dryer_power`: check its history for the watts it draws running and idle). It uses a Laundry alert added on the Staff Alerts page, so only the staff who want it get it, and isn't urgent:

```yaml
alias: Dryer finished
triggers:
  - trigger: numeric_state
    entity_id: sensor.dryer_power
    below: 5
    for: "00:02:00"
conditions:
  # (it was running, not just idle)
  - condition: template
    value_template: "{{ trigger.from_state.state | float(0) > 50 }}"
actions:
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: laundry
      send: popup
      title: Dryer finished
mode: single
```

The Z-Wave hub jammed or unresponsive for more than a minute. Z-Wave JS's controller has a status sensor (here `sensor.hub_status`: `ready`, `jammed` or `unresponsive`):

```yaml
alias: Z-Wave hub not ready
triggers:
  - trigger: state
    entity_id: sensor.hub_status
    to:
      - jammed
      - unresponsive
    for: "00:01:00"
actions:
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: other
      title: "Z-Wave hub {{ trigger.to_state.state }}"
      message: >
        The Z-Wave hub has been {{ trigger.to_state.state }} since
        {{ trigger.to_state.last_changed.strftime('%-I:%M %p') }}: locks,
        thermostats and switches may not answer.
mode: single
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
      urgent: true
      title: "{{ trigger.event.data.event_label }} on {{ lock }}"
      message: >
        {{ trigger.event.data.event_label }} on {{ lock }}{{ ', slot ' ~ slot if slot else '' }}
mode: queued
```

A status's `status_name` and wording are whatever your reservation system has: check a sensor's attributes in **Settings > Devices & services > Entities**, or with `{{ state_attr('sensor.cottage_7_status', 'status_name') }}` in **Developer tools > Template**.
