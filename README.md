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
