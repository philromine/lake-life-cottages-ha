"""Sensor for Lake Life Cottages."""

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import WebSocketDataCoordinator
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
