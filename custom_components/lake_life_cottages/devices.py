"""The devices this Home Assistant shares with reservationapi.

Which ones is chosen with the integration's Configure button (config_flow.py).
All of them are listed on signing in and when the list changes ("devices"),
and those whose state or battery changes are sent as they do ("report").
"""

from collections.abc import Callable
from datetime import datetime
import math
from typing import Any

from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_ACTION,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    HVACMode,
)
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import (
    ATTR_TEMPERATURE,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

# The kinds of device, and the domains of the entities that can be one
KINDS: dict[str, list[str]] = {
    "lock": ["lock"],
    "thermostat": ["climate"],
    "switch": ["switch"],
    "sensor": ["sensor", "binary_sensor"],
}

# Seconds that changes are gathered for before they're sent
REPORT_SECONDS = 2

# What says which device it is; the rest is what it reports
LIST_KEYS = ("id", "kind", "name", "can")

type Device = dict[str, Any]


def _number(value: Any) -> float | None:
    """Return a value as a number, if it's one that can be sent."""
    try:
        number = float(value)
    except TypeError, ValueError:
        return None
    return number if math.isfinite(number) else None


@callback
def _node_status_entity_id(
    registry: er.EntityRegistry, entry: er.RegistryEntry
) -> str | None:
    """Return the Z-Wave node status sensor of the device an entity belongs to."""
    if entry.device_id is None or entry.platform != "zwave_js":
        return None
    for other in er.async_entries_for_device(registry, entry.device_id):
        if other.platform == "zwave_js" and other.unique_id.endswith(".node_status"):
            return other.entity_id
    return None


@callback
def _battery_entity_id(
    registry: er.EntityRegistry, entry: er.RegistryEntry
) -> str | None:
    """Return the battery level sensor of the device an entity belongs to."""
    if entry.device_id is None:
        return None
    for other in er.async_entries_for_device(registry, entry.device_id):
        if (
            other.id != entry.id
            and other.domain == "sensor"
            and (other.device_class or other.original_device_class)
            == SensorDeviceClass.BATTERY
        ):
            return other.entity_id
    return None


def _temperatures(state: State) -> Device:
    """Return the temperature at a thermostat, what it's set to, and what
    it's doing (its hvac_action: heating, cooling, idle and so on)."""
    low = _number(state.attributes.get(ATTR_TARGET_TEMP_LOW))
    high = _number(state.attributes.get(ATTR_TARGET_TEMP_HIGH))
    if low is None and high is None:
        # only one is set: what it heats to, cools to, or both
        target = _number(state.attributes.get(ATTR_TEMPERATURE))
        low = None if state.state == HVACMode.COOL else target
        high = None if state.state == HVACMode.HEAT else target
    return {
        "temperature": _number(state.attributes.get(ATTR_CURRENT_TEMPERATURE)),
        "low": low,
        "high": high,
        "action": (
            str(action)[:50]
            if (action := state.attributes.get(ATTR_HVAC_ACTION)) is not None
            else None
        ),
    }


@callback
def _describe(
    hass: HomeAssistant,
    entry: er.RegistryEntry,
    kind: str,
    battery_entity_id: str | None,
    node_status_entity_id: str | None,
) -> Device:
    """Return a device as reservationapi is told of it.

    Only what's here is sent: a lock's attributes could have a code.
    """
    state = hass.states.get(entry.entity_id)
    device: Device = {
        "id": entry.id,
        "kind": kind,
        "name": (er.async_get_full_entity_name(hass, entry).strip() or entry.entity_id)[
            :255
        ],
        # (locks set their codes through Z-Wave JS)
        "can": ["codes"] if kind == "lock" and entry.platform == "zwave_js" else [],
        "state": state.state if state else STATE_UNAVAILABLE,
    }
    if battery_entity_id and (battery := hass.states.get(battery_entity_id)):
        level = _number(battery.state)
        if level is not None and 0 <= level <= 100:
            device["battery"] = level
    # (Home Assistant keeps the last state of one that Z-Wave has given up on)
    if (
        node_status_entity_id
        and (status := hass.states.get(node_status_entity_id))
        and status.state == "dead"
    ):
        device["dead"] = True
    if state and kind == "thermostat":
        device |= _temperatures(state)
        device["unit"] = str(hass.config.units.temperature_unit)
    elif state and (unit := state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)):
        device["unit"] = str(unit)[:50]
    return {key: value for key, value in device.items() if value is not None}


class SharedDevices:
    """Lists the shared devices, and reports their changes."""

    def __init__(
        self,
        hass: HomeAssistant,
        options: dict[str, list[str]],
        send: Callable[[dict[str, Any]], None],
    ) -> None:
        """Start with none of them sent. Options has registry IDs by kind."""
        self._hass = hass
        self._kinds = {id_: kind for kind in KINDS for id_ in options.get(kind, [])}
        self._send = send
        # what was last sent, by registry ID, once signed in
        self._sent: dict[str, Device] | None = None
        self._watching: set[str] = set()
        self._unwatch: CALLBACK_TYPE | None = None
        self._unlisten: list[CALLBACK_TYPE] = []
        self._cancel_timer: CALLBACK_TYPE | None = None

    def kind_of(self, registry_id: str) -> str | None:
        """Return a shared device's kind, or None if it isn't shared."""
        return self._kinds.get(registry_id)

    @callback
    def start(self) -> None:
        """Send the whole list, as after signing in, and then the changes."""
        self.stop()
        self._unlisten = [
            # (these can rename, add or remove one of them)
            self._hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, self._changed
            ),
            self._hass.bus.async_listen(
                dr.EVENT_DEVICE_REGISTRY_UPDATED, self._changed
            ),
        ]
        self._send_changes()

    @callback
    def stop(self) -> None:
        """Stop watching for changes, as when the connection closes."""
        for unlisten in self._unlisten:
            unlisten()
        self._unlisten = []
        if self._unwatch:
            self._unwatch()
            self._unwatch = None
        self._watching = set()
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None
        self._sent = None

    @callback
    def _changed(self, event: Event[Any]) -> None:
        """Send what changed, along with any more in the next moment."""
        if self._cancel_timer is None:
            self._cancel_timer = async_call_later(
                self._hass, REPORT_SECONDS, self._timer_done
            )

    @callback
    def _timer_done(self, now: datetime) -> None:
        """Send the changes gathered."""
        self._cancel_timer = None
        self._send_changes()

    @callback
    def _send_changes(self) -> None:
        """Send the list if it isn't what was sent, or else what changed."""
        devices = self._current()
        sent = self._sent
        self._sent = devices
        if sent is None or _listed(devices) != _listed(sent):
            self._send({"type": "devices", "devices": list(devices.values())})
            return
        changed = [
            {
                key: value
                for key, value in device.items()
                if key == "id" or key not in LIST_KEYS
            }
            for id_, device in devices.items()
            if device != sent[id_]
        ]
        if changed:
            self._send({"type": "report", "devices": changed})

    @callback
    def _current(self) -> dict[str, Device]:
        """Return the devices as they are now, and watch their states."""
        registry = er.async_get(self._hass)
        devices: dict[str, Device] = {}
        watch: set[str] = set()
        for id_, kind in self._kinds.items():
            entry = registry.entities.get_entry(id_)
            if entry is None:
                continue  # it was removed from Home Assistant
            battery_entity_id = _battery_entity_id(registry, entry)
            node_status_entity_id = _node_status_entity_id(registry, entry)
            devices[id_] = _describe(
                self._hass, entry, kind, battery_entity_id, node_status_entity_id
            )
            watch.add(entry.entity_id)
            if battery_entity_id:
                watch.add(battery_entity_id)
            if node_status_entity_id:
                watch.add(node_status_entity_id)
        if watch != self._watching:
            if self._unwatch:
                self._unwatch()
            self._unwatch = async_track_state_change_event(
                self._hass, watch, self._changed
            )
            self._watching = watch
        return devices


def _listed(devices: dict[str, Device]) -> list[Device]:
    """Return only what says which devices they are."""
    return [{key: d[key] for key in LIST_KEYS} for d in devices.values()]
