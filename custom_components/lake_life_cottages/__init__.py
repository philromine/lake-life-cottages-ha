"""__init__.py for Lake Life Cottages."""

import asyncio
import logging
from typing import Any
import uuid

import aiohttp

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .devices import SharedDevices
from .targets import Targets

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor"]

# What it speaks to reservationapi (doc/home-assistant-design.md)
PROTOCOL = 3

# Seconds before it tries to connect again, and after its key was refused
RETRY_SECONDS = 10
REFUSED_RETRY_SECONDS = 60

# The staff alerts an automation can send: one of the kinds on the
# reservation system's Staff Alerts page (which says if there's no such
# kind); and how long it waits to hear they were sent (seconds)
ALERT_KIND_PATTERN = r"^[a-z][a-z0-9]{0,29}$"
# how it was sent, before 1.5.1 (each staff member now chooses pop-ups,
# email or both for themselves): still taken, so automations that set it
# keep working, but not sent on
ALERT_SENDS = ("both", "popup", "email")
ALERT_SECONDS = 15

SERVICE_SEND_STAFF_ALERT = "send_staff_alert"
SEND_STAFF_ALERT_SCHEMA = vol.Schema(
    {
        vol.Required("title"): vol.All(cv.string, vol.Length(min=1, max=120)),
        vol.Optional("message"): vol.All(cv.string, vol.Length(max=1000)),
        vol.Required("kind"): vol.All(cv.string, vol.Match(ALERT_KIND_PATTERN)),
        vol.Optional("place"): cv.entity_id,
        vol.Optional("send"): vol.In(ALERT_SENDS),
        # its pop-up shown at once, even on a phone saving battery
        vol.Optional("urgent", default=False): cv.boolean,
        # a shared lock it's about, and the code slot its keypad said was
        # used: the reservation system adds who (1.6.0). Empty is left out,
        # so an automation's template can leave one empty.
        vol.Optional("lock"): vol.Any(None, "", cv.entity_id),
        vol.Optional("slot"): vol.Any(
            None, "", vol.All(vol.Coerce(int), vol.Range(min=1, max=255))
        ),
    }
)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def places_signal(entry_id: str) -> str:
    """Return the signal sent when a connection's places change."""
    return f"{DOMAIN}_places_{entry_id}"


def place_unique_id(entry_id: str, place_id: str) -> str:
    """Return a place status sensor's unique ID."""
    return f"{entry_id}_place_{place_id}"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Offer the Send staff alert action."""

    async def send_staff_alert(call: ServiceCall) -> None:
        """Have the reservation system send a staff alert."""
        coordinators: dict[str, WebSocketDataCoordinator] = hass.data.get(DOMAIN, {})
        place_id: str | None = None
        coordinator: WebSocketDataCoordinator | None = None
        if "place" in call.data:
            # (a place's status sensor says which connection and place)
            entity = er.async_get(hass).async_get(call.data["place"])
            coordinator = (
                coordinators.get(entity.config_entry_id)
                if entity and entity.config_entry_id
                else None
            )
            prefix = f"{entity.config_entry_id}_place_" if entity else ""
            if (
                coordinator is None
                or entity is None
                or not entity.unique_id.startswith(prefix)
            ):
                raise ServiceValidationError(
                    f"{call.data['place']} isn't a Lake Life Cottages place's status"
                )
            place_id = entity.unique_id.removeprefix(prefix)
        lock_id: str | None = None
        if call.data.get("lock"):
            # (a lock shared on the connection, by its registry ID)
            entity = er.async_get(hass).async_get(call.data["lock"])
            sharing = [
                c
                for c in coordinators.values()
                if entity and c.shared_kind(entity.id) == "lock"
            ]
            if coordinator is not None:
                sharing = [c for c in sharing if c is coordinator]
            if entity is None or not sharing:
                raise ServiceValidationError(
                    f"{call.data['lock']} isn't a lock shared with the reservation system"
                    + (" at that place's connection" if coordinator else "")
                )
            coordinator = sharing[0]
            lock_id = entity.id
        if coordinator is None:
            if len(coordinators) == 1:
                coordinator = next(iter(coordinators.values()))
            else:
                raise ServiceValidationError(
                    "Choose a place, so it's clear which connection sends the alert"
                )
        await coordinator.async_send_alert(
            call.data["kind"],
            call.data["title"],
            call.data.get("message"),
            place_id,
            call.data["urgent"],
            lock_id,
            call.data.get("slot") or None,
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_STAFF_ALERT,
        send_staff_alert,
        schema=SEND_STAFF_ALERT_SCHEMA,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Lake Life Cottages integration from a config entry UI."""
    _update_entities(hass, entry)

    integration = await async_get_integration(hass, DOMAIN)
    coordinator = WebSocketDataCoordinator(
        hass,
        entry.entry_id,
        entry.data["url"],
        entry.data["access_token"],
        str(integration.version),
        dict(entry.options),
    )
    coordinator.start_websocket_loop()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


@callback
def _update_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Bring the sensors of versions before 1.1.0 up to date.

    The connection sensor was identified by the server's address, which can
    change now. The Site Status sensor is gone.
    """
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id.endswith("_site_status"):
            registry.async_remove(entity.entity_id)
        elif entity.unique_id.endswith("_connection_status"):
            unique_id = f"{entry.entry_id}_connection_status"
            if entity.unique_id != unique_id:
                registry.async_update_entity(entity.entity_id, new_unique_id=unique_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry and stop background threads."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: WebSocketDataCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        coordinator.stop_websocket_loop()
    return unload_ok


class WebSocketDataCoordinator(DataUpdateCoordinator[dict]):
    """Coordinator that handles a authenticated persistent WebSocket push connection."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        url: str,
        access_token: str,
        version: str,
        options: dict[str, list[str]],
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=None,
        )
        self.entry_id = entry_id
        self.url = url
        self._access_token = access_token
        # the places at its address, by their reservables' IDs, as last sent
        self.places: dict[str, dict[str, Any]] = {}
        # alerts sent, waiting to hear what came of them, by their IDs
        self._alerts: dict[str, asyncio.Future[str | None]] = {}
        self._version = version
        # whether it's signed in now
        self.connected = False
        self._session = async_get_clientsession(hass)
        self._bg_task: asyncio.Task | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._devices = SharedDevices(hass, options, self._send)
        self._targets = Targets(hass, options, self._send)

    def start_websocket_loop(self) -> None:
        """Spawn the persistent background listener loop."""
        self._bg_task = self.hass.async_create_background_task(
            self._async_maintain_connection(), name=f"{DOMAIN}_ws_loop"
        )

    def stop_websocket_loop(self) -> None:
        """Cancel the loop safely during integration unloads or restarts."""
        self._devices.stop()
        self._targets.stop()
        if self._bg_task and not self._bg_task.done():
            self._bg_task.cancel()
            _LOGGER.info("WebSocket background task cancelled successfully")

    def shared_kind(self, registry_id: str) -> str | None:
        """Return a device's kind if it's shared here, else None."""
        return self._devices.kind_of(registry_id)

    async def async_send_alert(
        self,
        kind: str,
        title: str,
        message: str | None,
        place: str | None,
        urgent: bool = False,
        lock: str | None = None,
        slot: int | None = None,
    ) -> None:
        """Send a staff alert, and raise if it isn't sent."""
        if self._ws is None:
            raise HomeAssistantError("Not connected to the reservation system")
        if place is not None and place not in self.places:
            raise ServiceValidationError("That place isn't there any more")
        id_ = uuid.uuid4().hex
        answer: asyncio.Future[str | None] = self.hass.loop.create_future()
        self._alerts[id_] = answer
        try:
            self._send(
                {
                    "type": "alert",
                    "id": id_,
                    "kind": kind,
                    "title": title,
                    **({"message": message} if message else {}),
                    **({"place": place} if place else {}),
                    # (left out when not, as before 1.5.0)
                    **({"urgent": True} if urgent else {}),
                    **({"lock": lock} if lock else {}),
                    **({"slot": slot} if slot is not None else {}),
                }
            )
            try:
                async with asyncio.timeout(ALERT_SECONDS):
                    error = await answer
            except TimeoutError as err:
                raise HomeAssistantError(
                    "The reservation system didn't say whether it sent the alert"
                ) from err
        finally:
            self._alerts.pop(id_, None)
        if error is not None:
            raise HomeAssistantError(f"The alert wasn't sent: {error}")

    @callback
    def _receive_places(self, places: list[dict[str, Any]]) -> None:
        """Keep the places, and have their sensors brought up to date."""
        self.places = {place["id"]: place for place in places}
        async_dispatcher_send(self.hass, places_signal(self.entry_id))
        self.async_update_listeners()

    @callback
    def _receive_alert_result(self, payload: dict[str, Any]) -> None:
        """Pass on what came of an alert."""
        answer = self._alerts.get(payload["id"])
        if answer is not None and not answer.done():
            answer.set_result(
                None if payload["ok"] else str(payload.get("error", "no reason"))
            )

    @callback
    def _send(self, message: dict[str, Any]) -> None:
        """Send a message, if it's still connected."""
        if self._ws is not None:
            self.hass.async_create_background_task(
                self._async_send(self._ws, message), name=f"{DOMAIN}_send"
            )

    async def _async_send(
        self, ws: aiohttp.ClientWebSocketResponse, message: dict[str, Any]
    ) -> None:
        """Send a message on one connection."""
        try:
            await ws.send_json(message)
        except (aiohttp.ClientError, ConnectionError) as err:
            # (it's closing: everything is sent again on the next one)
            _LOGGER.debug("Couldn't send %s: %s", message["type"], err)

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
                            await asyncio.sleep(RETRY_SECONDS)
                            continue

                        challenge = first_msg.json()
                        if challenge.get("type") != "auth_required":
                            _LOGGER.error(
                                "Protocol deviation; expected auth_required, got: %s",
                                challenge.get("type"),
                            )
                            await ws.close()
                            await asyncio.sleep(RETRY_SECONDS)
                            continue

                    # Phase 2: Send auth credentials payload in response
                    # ("client" tells reservationapi this isn't cottagecontrolapi)
                    auth_payload = {
                        "type": "auth",
                        "access_token": self._access_token,
                        "client": "home_assistant",
                        "protocol": PROTOCOL,
                        "version": self._version,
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
                            await asyncio.sleep(RETRY_SECONDS)
                            continue

                        auth_result = response_msg.json()
                        if auth_result.get("type") != "auth_ok":
                            _LOGGER.error(
                                "Authentication failed or rejected by server: %s",
                                auth_result.get("message", "Unknown"),
                            )
                            await ws.close()
                            await asyncio.sleep(REFUSED_RETRY_SECONDS)
                            continue

                    # Phase 4: Authorized stream pipeline loop (NO global timeout wrapper)
                    _LOGGER.info("Signed in to %s", self.url)
                    self.connected = True
                    self.async_set_updated_data({"connected": True})
                    # (with the key shared with cottagecontrolapi it isn't
                    # told which property it is, and there's nothing to share)
                    if "name" in auth_result:
                        self._ws = ws
                        self._devices.start()

                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            try:
                                payload = msg.json()
                                if (
                                    isinstance(payload, dict)
                                    and payload.get("type") == "heartbeat"
                                ):
                                    _LOGGER.debug("Heartbeat received")
                                    continue

                                if (
                                    self._ws is not None
                                    and isinstance(payload, dict)
                                    and payload.get("type") in ("targets", "action")
                                ):
                                    self._targets.receive(payload)
                                    continue

                                if self._ws is not None and isinstance(payload, dict):
                                    if payload.get("type") == "places":
                                        self._receive_places(payload["places"])
                                        continue
                                    if payload.get("type") == "alert_result":
                                        self._receive_alert_result(payload)
                                        continue

                                # With the key shared with cottagecontrolapi
                                # it's sent the cottages' states, which aren't
                                # used. (Not logged: a message could have a
                                # lock code.)
                                _LOGGER.debug("Ignoring a message")
                            except KeyError:
                                _LOGGER.error("Ignoring a message with parts missing")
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
                    self._ws = None
                    self._devices.stop()
                    for answer in self._alerts.values():
                        if not answer.done():
                            answer.set_result("the connection closed")
                    # Ensure the socket always explicitly closes cleanly if exceptions happen inside
                    if not ws.closed:
                        await ws.close()

            except (aiohttp.ClientError, TimeoutError, TypeError, ValueError) as err:
                _LOGGER.warning(
                    "Network connection failure or handshake timeout to %s: %s. Retrying...",
                    self.url,
                    err,
                )

            self.connected = False
            self.async_set_updated_data({"connected": False})

            try:
                await asyncio.sleep(RETRY_SECONDS)
            except asyncio.CancelledError:
                _LOGGER.debug("Sleep broken by task cancellation request")
                break
