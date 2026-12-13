# Lake Life Cottages for Home Assistant

Connects Home Assistant to the Lake Life Cottages reservation system and shows the status of each cottage. It's made for our own site and needs an API key for our reservation server.

## Install

1. In HACS, open the menu at the top right and choose **Custom repositories**.
2. Enter `https://github.com/philromine/lake-life-cottages-ha`, choose the type **Integration**, and add it.
3. Find **Lake Life Cottages** in HACS and download it.
4. Restart Home Assistant.
5. Go to **Settings > Devices & services > Add integration** and choose **Lake Life Cottages**.
6. Enter the server's WebSocket address, which starts with `wss://`, and the API key.

If the integration was copied in by hand before, do steps 1 to 4 only. The address and key already entered are kept.

## Update

HACS shows an update when there's a new release. Download it, then restart Home Assistant.

## Sensors

| Sensor                      | Shows                                                               |
| --------------------------- | ------------------------------------------------------------------- |
| Site Status                 | The cottage states last received, in its attributes                 |
| WebSocket Connection Status | `Connected` while signed in to the server, otherwise `Disconnected` |
