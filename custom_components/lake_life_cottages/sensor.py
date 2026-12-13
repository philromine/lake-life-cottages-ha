"""Sensor for Lake Life Cottages."""

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DOMAIN, WebSocketDataCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up WebSocket sensors from a config entry."""
    coordinator: WebSocketDataCoordinator = hass.data[DOMAIN][entry.entry_id]

    # Pass the shared coordinator to all entities
    async_add_entities(
        [
            SiteStatusSensor(coordinator),
            WebSocketConnectionStatusSensor(coordinator),
        ],
    )


class SiteStatusSensor(CoordinatorEntity[WebSocketDataCoordinator], SensorEntity):
    """Sensor that updates automatically when the coordinator receives data."""

    def __init__(self, coordinator: WebSocketDataCoordinator) -> None:
        """Pass coordinator to CoordinatorEntity."""
        super().__init__(coordinator)
        self._attr_name = "Site Status"
        self._attr_unique_id = f"{coordinator.url}_site_status"

    @property
    def native_value(self) -> str | None:
        """Return the state of the entity. Truncates the long string to prevent Home Assistant state crashes."""

        if self.coordinator.data:
            # Displays the total number of items as the state (e.g., "5 items")
            return f"{len(self.coordinator.data)} items"
        return "No Data"

    @property
    def extra_state_attributes(self) -> dict:
        """Store the full un-truncated string safely inside the attributes. This completely bypasses the 255-character state constraint."""
        if self.coordinator.data:
            # return {"site_status": self.coordinator.data}
            return self.coordinator.data
        return {}


class WebSocketConnectionStatusSensor(
    CoordinatorEntity[WebSocketDataCoordinator], SensorEntity
):
    """Sensor tracking the state of the socket connection itself."""

    def __init__(self, coordinator: WebSocketDataCoordinator) -> None:
        """Initialize the connection sensor."""
        super().__init__(coordinator)
        self._attr_name = "WebSocket Connection Status"
        self._attr_unique_id = f"{coordinator.url}_connection_status"

    @property
    def native_value(self) -> str:
        """Return whether the coordinator is signed in to reservationapi."""
        if self.coordinator.connected:
            return "Connected"
        return "Disconnected"
