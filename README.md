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

Alerts about devices, such as a door opened, motion or water flowing, are your own automations. Use the **Lake Life Cottages: Send staff alert** action (`lake_life_cottages.send_staff_alert`) to have the reservation system send one. It goes to the staff types an administrator chose for that kind of alert (**Administrator, System Setup, Staff Alerts**, under Home Assistant), each as they chose under **My Alerts**: a pop-up on their phones, an email, or both.

| Field     | What it is                                                                                                           |
| --------- | -------------------------------------------------------------------------------------------------------------------- |
| `title`   | What happened, in a few words. When there's a place, its name goes in front.                                         |
| `message` | More about it (optional).                                                                                            |
| `kind`    | Which alert it is (required): one of the kinds on the Staff Alerts page, `door`, `code` (a lock code added or deleted), `motion`, `water`, `other`, or one an administrator added (below). Each goes to the staff types chosen for it. |
| `place`   | A place's status sensor, if it's about a place. Staff limited to some reservable groups only hear about their own.  |
| `urgent`  | `true`: the pop-up is shown at once, even on a phone saving battery. Left out, it may wait a few minutes. An email is the same either way. |
| `lock`    | A shared lock, if it's about one (empty is the same as left out). If it was locked or unlocked from the reservation system's staff pages in the last minute or so, " by" and who did it go after the title. |
| `slot`    | The code slot its keypad said was used (`userId` in the event), if any (empty is the same as left out). Whose code it is goes after the title: " by" and the staff member's name for slots 40 to 60, or "with the guest's code" for slot 2. |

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

A motion sensor can be turned off once someone's in a cottage, so it stops reporting (saving its battery and Z-Wave traffic) until the cottage's status changes again, and on again then. These two do that. They use Z-Wave configuration parameter 6 (1 on, 0 off), which is what the cottages' motion sensors use; check yours in **Settings > Devices & services > Devices**, the sensor, **Configure**.

On when a cottage's status changes:

```yaml
alias: Motion sensor on when a cottage's status changes
triggers:
  - trigger: state
    entity_id:
      - sensor.cottage_1_status
      - sensor.cottage_2_status
      - sensor.cottage_3_status
    # (not_from/not_to: a change of status, not of its other attributes)
    not_from: unavailable
    not_to: unavailable
variables:
  motion: >
    {{ 'binary_sensor.motion_%02d_motion_detection'
       | format(trigger.entity_id | regex_findall_index('cottage_(\d+)_status') | int) }}
actions:
  - action: zwave_js.set_config_parameter
    target:
      entity_id: "{{ motion }}"
    data:
      parameter: 6
      value: 1
mode: parallel
```

Off at the first motion while the cottage isn't ready for a guest (staff or a guest are in). Its status unknown, as while Home Assistant starts, it's left on:

```yaml
alias: Motion sensor off once someone's in a cottage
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
    value_template: >
      {{ state_attr(place, 'status_name') not in ['readyforguest', None] }}
actions:
  - action: zwave_js.set_config_parameter
    target:
      entity_id: "{{ trigger.entity_id }}"
    data:
      parameter: 6
      value: 0
mode: parallel
```

The motion alert above still fires for the motion that turns it off: both are triggered by the same change.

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
      title: Dryer finished
mode: single
```

A room staying too cold or too hot for its thermostat, such as a heater that's off at its breaker or out of fuel, or an air conditioner that's stopped cooling. It fires when the room has been at least 2 degrees outside the thermostat's settings for an hour and hasn't come 1 degree closer in that hour: below the heat setting while set to heat or auto (`target_temp_low`, or `temperature` in heat), or above the cool setting while set to cool or auto (`target_temp_high`, or `temperature` in cool). It doesn't need the thermostat to report whether it's heating or cooling, and alerts whether the heater or air conditioner has failed or the thermostat never asked for it. List each thermostat with its place's status sensor. It uses a Climate alert added on the Staff Alerts page:

```yaml
alias: Thermostat's room not warming or cooling
triggers:
  - trigger: numeric_state
    entity_id:
      - climate.thermostat_01
      - climate.thermostat_02
      - climate.thermostat_03
    # (how far the room is outside the settings its mode uses)
    value_template: >
      {% set a = state.attributes %}
      {% set t = a.current_temperature %}
      {% set dual = state.state in ['auto', 'heat_cool'] %}
      {% set low = a.target_temp_low if dual
         else a.temperature if state.state == 'heat' else none %}
      {% set high = a.target_temp_high if dual
         else a.temperature if state.state == 'cool' else none %}
      {% if t is not number %}0
      {% elif low is number and t < low %}{{ low - t }}
      {% elif high is number and t > high %}{{ t - high }}
      {% else %}0{% endif %}
    above: 2
    for: "01:00:00"
variables:
  places:
    climate.thermostat_01: sensor.cottage_1_status
    climate.thermostat_02: sensor.cottage_2_status
    climate.thermostat_03: sensor.cottage_3_status
  thermostat: "{{ trigger.entity_id }}"
  place: "{{ places[thermostat] }}"
  # (the room's temperature an hour ago, when it went 2 degrees outside)
  start: "{{ trigger.to_state.attributes.current_temperature }}"
  temp: "{{ state_attr(thermostat, 'current_temperature') }}"
  # (true: too cold, false: too hot)
  cold: >
    {% set a = trigger.to_state.attributes %}
    {{ start < (a.target_temp_low or a.temperature) }}
  setting: >
    {{ state_attr(thermostat, 'target_temp_low' if cold else 'target_temp_high')
       or state_attr(thermostat, 'temperature') }}
conditions:
  - condition: template
    value_template: >
      {{ states(thermostat) != 'off' and temp is number
         and (temp < start + 1 if cold else temp > start - 1) }}
actions:
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: climate
      urgent: true
      title: "{{ 'Not warming' if cold else 'Not cooling' }}"
      message: >
        Set to {{ 'heat' if cold else 'cool' }} to {{ setting }}°, but after an
        hour it's {{ temp }}° (it was {{ start }}°)
      place: "{{ place }}"
mode: parallel
max: 50
```

The room has to stay more than 2 degrees outside the settings for the whole hour: coming within 2 degrees, changing the mode, or a setting being moved toward the room's temperature starts the hour over. A large change in a setting, such as a cottage going from away to a guest's temperature, can take more than an hour to catch up with, which is why it also checks that the room has come at least 1 degree closer. It can't tell a failed heater or air conditioner from a thermostat that never asked for it, or from one losing ground on a very cold or hot day. A restart of Home Assistant during the hour drops that check. To try it, move a thermostat's setting well past the room's temperature with its heater or air conditioner switched off, or shorten `for` to a few minutes.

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

A staff door (such as `Lock Laundry` or a barn door) locked or unlocked, and by whom: at its keypad (the staff member whose code it was), by hand, by itself, or from the reservation system's staff pages (who did it there). It uses a Staff Door alert added on the Staff Alerts page (here `staffdoor`), so only the staff who want it get it.

It finds the staff doors by a label rather than a list of their names, so adding a staff door later doesn't mean changing the automation. You make one label, named `Staff door`, and put that same label on each staff door's lock. You type the name only when you create the label; for each lock you choose it from a list. The automation looks for the label by that name (capital letters and spaces don't matter), so it has to be called `Staff door`.

For example, with three staff doors, `Lock Laundry`, `Lock Barn Kitchen` and `Lock Barn West`:

1. Create the label, once: go to **Settings > Areas, labels & zones**, open the **Labels** tab, select **Create label**, enter `Staff door` as its name, and select **Create**.
2. Put it on all three locks at once: go to **Settings > Devices & services** and open the **Devices** tab. Select **Enter selection mode**, tick `Lock Laundry`, `Lock Barn Kitchen` and `Lock Barn West`, then select **Add label** in the bar at the top (or in its three-dots menu) and choose **Staff door** from the list.
3. Add the automation below, once, as it is.

The label goes on each lock's device, as above, not on its lock entity (from the **Entities** tab): the lock's events name the device, and a device's labels aren't passed down to its entities.

Labels belong to one Home Assistant. With staff doors on more than one, do all three steps on each: create its own `Staff door` label, put it on that Home Assistant's staff door locks, and add the automation there too.

A staff door added later needs only step 2, for its lock. The automation:

```yaml
alias: Staff door locked or unlocked
triggers:
  - trigger: event
    event_type: zwave_js_notification
    event_data:
      label: Access Control
variables:
  door: >
    {{ device_attr(trigger.event.data.device_id, 'name_by_user')
       or device_attr(trigger.event.data.device_id, 'name') or '' }}
  label: "{{ trigger.event.data.event_label | lower }}"
conditions:
  # (every lock and unlock: "Keypad unlock operation", "RF lock operation",
  # "Manual unlock operation", "Auto lock locked operation" and so on)
  - condition: template
    value_template: >
      {{ label_id('Staff door') in labels(trigger.event.data.device_id)
         and 'lock operation' in label }}
actions:
  - variables:
      lock: >
        {{ device_entities(trigger.event.data.device_id)
           | select('match', 'lock\\.') | first | default('') }}
      parameters: "{{ trigger.event.data.parameters | default({}) }}"
      slot: >
        {{ parameters.userId if parameters is mapping and 'userId' in parameters
           else '' }}
      did: "{{ 'unlocked' if 'unlock' in label else 'locked' }}"
      how: >
        {{ 'at its keypad' if 'keypad' in label
           else 'remotely' if label.startswith('rf ')
           else 'by hand' if 'manual' in label
           else 'by itself' if 'auto' in label
           else '' }}
  - action: lake_life_cottages.send_staff_alert
    data:
      kind: staffdoor
      title: "{{ door }} {{ did }} {{ how }}"
      message: "{{ trigger.event.data.event_label }}"
      lock: "{{ lock }}"
      slot: "{{ slot }}"
mode: queued
```

The reservation system adds who to the title, such as "Lock Laundry unlocked at its keypad by Jane Smith". A remote lock or unlock is named for the person only if it was asked for in the reservation system in the last minute or so; one from Home Assistant itself has no name. Locks differ in what they send: listen for `zwave_js_notification` in **Settings > Developer tools > Events** while using a door to see yours. A lock that sends no `userId` for its keypad can't say whose code it was.

A status's `status_name` and wording are whatever your reservation system has: check a sensor's attributes in **Settings > Devices & services > Entities**, or with `{{ state_attr('sensor.cottage_7_status', 'status_name') }}` in **Developer tools > Template**.
