"""Sensor for Lake Life Cottages."""

import logging
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import WebSocketDataCoordinator, place_unique_id, places_signal
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up WebSocket sensors from a config entry."""
    coordinator: WebSocketDataCoordinator = hass.data[DOMAIN][entry.entry_id]

    async_add_entities(
        [WebSocketConnectionStatusSensor(coordinator, entry.entry_id)],
    )

    # a status sensor for each place, as the reservation system sends them
    added: set[str] = set()

    @callback
    def add_places() -> None:
        new = [id_ for id_ in coordinator.places if id_ not in added]
        added.update(new)
        if new:
            async_add_entities(
                PlaceStatusSensor(coordinator, entry.entry_id, id_) for id_ in new
            )

    entry.async_on_unload(
        async_dispatcher_connect(hass, places_signal(entry.entry_id), add_places)
    )
    add_places()


class WebSocketConnectionStatusSensor(
    CoordinatorEntity[WebSocketDataCoordinator], SensorEntity
):
    """Sensor tracking the state of the socket connection itself."""

    def __init__(self, coordinator: WebSocketDataCoordinator, entry_id: str) -> None:
        """Initialize the connection sensor."""
        super().__init__(coordinator)
        self._attr_name = "WebSocket Connection Status"
        self._attr_unique_id = f"{entry_id}_connection_status"

    @property
    def native_value(self) -> str:
        """Return whether the coordinator is signed in to reservationapi."""
        if self.coordinator.connected:
            return "Connected"
        return "Disconnected"


class PlaceStatusSensor(CoordinatorEntity[WebSocketDataCoordinator], SensorEntity):
    """A place's status, as the reservation system has it, for automations.

    A cottage's is its status ("Ready for Guest", "Occupied", ...); a place
    staff don't turn over is "Occupied" or "Vacant". Its attributes say
    whether a guest is there, and its status's name.
    """

    def __init__(
        self, coordinator: WebSocketDataCoordinator, entry_id: str, place_id: str
    ) -> None:
        """Initialize a place's sensor."""
        super().__init__(coordinator)
        self._place_id = place_id
        self._attr_unique_id = place_unique_id(entry_id, place_id)
        self._attr_icon = "mdi:home-account"
        self._attr_name = f"{self._place['name']} status"

    @property
    def _place(self) -> dict[str, Any]:
        return self.coordinator.places.get(self._place_id, {})

    @property
    def available(self) -> bool:
        """Return whether it's known now: connected, and still a place."""
        return self.coordinator.connected and self._place_id in self.coordinator.places

    @property
    def native_value(self) -> str | None:
        """Return its status, or else whether it's occupied."""
        place = self._place
        if not place:
            return None
        if "status" in place:
            return place["status"]
        return "Occupied" if place.get("occupied") else "Vacant"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return whether a guest is there, and its status's name."""
        place = self._place
        return {
            "occupied": bool(place.get("occupied")),
            "status_name": place.get("statusName"),
        }
