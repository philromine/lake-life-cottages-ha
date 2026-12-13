"""__init__.py for Lake Life Cottages."""

import asyncio
import logging

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

DOMAIN = "lake_life_cottages"

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Lake Life Cottages integration from a config entry UI."""
    url = entry.data["url"]
    access_token = entry.data["access_token"]

    coordinator = WebSocketDataCoordinator(hass, url, access_token)
    coordinator.start_websocket_loop()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry and stop background threads."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: WebSocketDataCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        coordinator.stop_websocket_loop()
    return unload_ok


class WebSocketDataCoordinator(DataUpdateCoordinator[dict]):
    """Coordinator that handles a authenticated persistent WebSocket push connection."""

    def __init__(self, hass: HomeAssistant, url: str, access_token: str) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=None,
        )
        self.url = url
        self._access_token = access_token
        # whether it's signed in now (not in the data, which each message from
        # reservationapi replaces)
        self.connected = False
        self._session = async_get_clientsession(hass)
        self._bg_task: asyncio.Task | None = None

    def start_websocket_loop(self) -> None:
        """Spawn the persistent background listener loop."""
        self._bg_task = self.hass.async_create_background_task(
            self._async_maintain_connection(), name=f"{DOMAIN}_ws_loop"
        )

    def stop_websocket_loop(self) -> None:
        """Cancel the loop safely during integration unloads or restarts."""
        if self._bg_task and not self._bg_task.done():
            self._bg_task.cancel()
            _LOGGER.info("WebSocket background task cancelled successfully")

    async def _async_maintain_connection(self) -> None:
        """Handle persistent socket connection and in-band challenge validation."""
        while True:
            try:
                _LOGGER.info("Connecting to WebSocket: %s", self.url)

                # Crucial: The timeout block is strictly localized to the handshake phase
                async with asyncio.timeout(10):
                    ws = await self._session.ws_connect(
                        self.url,
                        heartbeat=30.0,  # Sends automated ping frames every 30 seconds to keep connection alive
                    )

                try:
                    # Phase 1: Wait for auth_required message payload (Handshake scoped)
                    async with asyncio.timeout(5):
                        first_msg = await ws.receive()
                        if first_msg.type != aiohttp.WSMsgType.TEXT:
                            _LOGGER.error(
                                "Expected text handshake; received: %s", first_msg.type
                            )
                            await ws.close()
                            await asyncio.sleep(10)
                            continue

                        challenge = first_msg.json()
                        if challenge.get("type") != "auth_required":
                            _LOGGER.error(
                                "Protocol deviation; expected auth_required, got: %s",
                                challenge.get("type"),
                            )
                            await ws.close()
                            await asyncio.sleep(10)
                            continue

                    # Phase 2: Send auth credentials payload in response
                    # ("client" tells reservationapi this isn't cottagecontrolapi, so
                    # it's sent cottage states but no site requests)
                    auth_payload = {
                        "type": "auth",
                        "access_token": self._access_token,
                        "client": "home_assistant",
                    }
                    await ws.send_json(auth_payload)
                    _LOGGER.debug("Authentication payload sent over socket")

                    # Phase 3: Wait for auth result (Handshake scoped)
                    async with asyncio.timeout(5):
                        response_msg = await ws.receive()
                        if response_msg.type != aiohttp.WSMsgType.TEXT:
                            _LOGGER.error(
                                "Invalid response received during auth verification"
                            )
                            await ws.close()
                            await asyncio.sleep(10)
                            continue

                        auth_result = response_msg.json()
                        if auth_result.get("type") != "auth_ok":
                            _LOGGER.error(
                                "Authentication failed or rejected by server: %s",
                                auth_result.get("message", "Unknown"),
                            )
                            await ws.close()
                            await asyncio.sleep(10)
                            continue

                    # Phase 4: Authorized stream pipeline loop (NO global timeout wrapper)
                    _LOGGER.info(
                        "WebSocket handshake successful! Streaming telemetry data..."
                    )
                    self.connected = True
                    self.async_set_updated_data({"connected": True})

                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            try:
                                payload = msg.json()
                                if payload.get("type") == "heartbeat":
                                    _LOGGER.info("Heartbeat received")
                                    continue

                                # Site requests are for cottagecontrolapi and can
                                # carry lock codes: never keep (or log) one, since
                                # this data becomes the Site Status sensor's
                                # attributes, which Home Assistant records
                                if "command" in payload:
                                    _LOGGER.debug("Ignoring a site request")
                                    continue

                                self.async_set_updated_data(payload)
                            except ValueError as json_err:
                                _LOGGER.error(
                                    "Failed to parse malformed JSON frame: %s", json_err
                                )

                        elif msg.type in (
                            aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.ERROR,
                        ):
                            _LOGGER.warning(
                                "WebSocket closed or encountered an internal error frame"
                            )
                            break

                finally:
                    # Ensure the socket always explicitly closes cleanly if exceptions happen inside
                    if not ws.closed:
                        await ws.close()

            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.warning(
                    "Network connection failure or handshake timeout to %s: %s. Retrying...",
                    self.url,
                    err,
                )

            self.connected = False
            self.async_set_updated_data({"connected": False})

            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                _LOGGER.debug("Sleep broken by task cancellation request")
                break
