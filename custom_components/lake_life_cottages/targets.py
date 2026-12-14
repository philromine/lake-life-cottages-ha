"""Makes the shared devices what reservationapi says they should be.

It sends targets ("slot 42's code is ...", "66 to 74 degrees"), which are made
true and checked, however often they're sent, and one-time actions (lock,
unlock, turn on), which are never done late. Only for devices that are shared,
and nothing else.

Codes are set through the Z-Wave connection and not with a Home Assistant
action, since the recorder saves an action's details. Nothing here logs or
reports a code, or an error's own text, which could have one.
"""

import asyncio
from collections.abc import Callable
import logging
import time
from typing import Any, NamedTuple

from homeassistant.components.climate import (
    ATTR_FAN_MODE,
    ATTR_FAN_MODES,
    ATTR_HVAC_MODE,
    ATTR_HVAC_MODES,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    DOMAIN as CLIMATE_DOMAIN,
    SERVICE_SET_FAN_MODE,
    SERVICE_SET_TEMPERATURE,
    HVACMode,
)
from homeassistant.const import ATTR_ENTITY_ID, ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_conversion import TemperatureConverter

from .devices import KINDS

_LOGGER = logging.getLogger(__name__)

# The lock slots reservationapi looks after: the guest's, and staff's
GUEST_SLOT = 2
STAFF_SLOTS = range(40, 61)

# Tries at each target, and how long to keep starting them (seconds)
TRIES = 3
BUDGET_SECONDS = 120
# Waits after a try at a code that failed: a lock can be out of reach, or
# busy, for a moment
RETRY_DELAYS = (15, 30)
# How long a lock is left alone between one thing it's sent and the next, and
# before a code is read a second time, if it answered without having it yet
GAP_SECONDS = 5
SECOND_READ_SECONDS = 10
# How long a device has to show that it did as asked
STATE_SECONDS = 45
# Devices worked on at once (a Z-Wave network is slow)
AT_ONCE = 3
# The longest an action can wait, whatever it says
LONGEST_ACTION_SECONDS = 120

# What each kind of device can be asked to do once, and its state after
ACTIONS = {
    ("lock", "lock"): "locked",
    ("lock", "unlock"): "unlocked",
    ("switch", "turn_on"): "on",
}

# The fan setting used along with temperatures, where there is one
FAN_MODE = "Auto low"


class TargetError(Exception):
    """Why something couldn't be done, in words that can be reported."""


class Target(NamedTuple):
    """What one thing about a device should be."""

    id: int
    revision: int
    item: str  # "code:42" or "temperature"
    value: Any  # a code (None: no code), or {"low": 66, "high": 74}
    confirmed: bool  # it was true when it was last checked


class _Pace:
    """Leaves a lock alone for a moment between things it's sent."""

    def __init__(self) -> None:
        """Start with nothing sent."""
        self._last: float | None = None

    async def wait(self) -> None:
        """Wait until the next thing can be sent."""
        if self._last is not None:
            await asyncio.sleep(max(0, self._last + GAP_SECONDS - time.monotonic()))

    @callback
    def sent(self) -> None:
        """Count from now: something was just sent, and answered or not."""
        self._last = time.monotonic()


class Targets:
    """Carries out targets and actions, one at a time for each device."""

    def __init__(
        self,
        hass: HomeAssistant,
        options: dict[str, list[str]],
        send: Callable[[dict[str, Any]], None],
    ) -> None:
        """Start with none. Options has the shared registry IDs by kind."""
        self._hass = hass
        self._kinds = {id_: kind for kind in KINDS for id_ in options.get(kind, [])}
        self._send = send
        # what's waiting, by device and item: a newer target takes the place
        # of one that hasn't been started
        self._waiting: dict[str, dict[str, Target]] = {}
        self._workers: dict[str, asyncio.Task[None]] = {}
        self._actions: dict[asyncio.Task[None], str] = {}
        self._device_locks: dict[str, asyncio.Lock] = {}
        self._paces: dict[str, _Pace] = {}
        self._at_once = asyncio.Semaphore(AT_ONCE)

    @callback
    def stop(self) -> None:
        """Stop, as when the integration is unloaded."""
        self._waiting.clear()
        for task in [*self._workers.values(), *self._actions]:
            task.cancel()

    @callback
    def receive(self, message: dict[str, Any]) -> None:
        """Take in a message of targets, or an action."""
        if message["type"] == "action":
            self._start_action(message)
            return
        for t in message["targets"]:
            target = Target(
                t["id"], t["revision"], t["item"], t["value"], t["confirmed"]
            )
            device = t["device"]
            self._waiting.setdefault(device, {})[target.item] = target
            if device not in self._workers:
                # (not started until the whole message is in)
                self._workers[device] = self._hass.async_create_background_task(
                    self._work(device),
                    name="lake_life_cottages_targets",
                    eager_start=False,
                )

    async def _work(self, device: str) -> None:
        """Carry out a device's targets until there are none waiting."""
        try:
            while waiting := self._waiting.get(device):
                # codes that go are first: a lock refuses one that another
                # slot still has
                item = min(waiting, key=lambda i: waiting[i].value is not None)
                target = waiting.pop(item)
                error: str | None = None
                try:
                    async with self._lock_of(device), self._at_once:
                        await self._make_true(device, target)
                except TargetError as err:
                    error = str(err)
                except Exception as err:  # noqa: BLE001
                    error = f"It couldn't be done ({type(err).__name__})"
                if error:
                    _LOGGER.warning("%s of %s: %s", target.item, device, error)
                self._send(
                    {
                        "type": "result",
                        "target": target.id,
                        "revision": target.revision,
                        "ok": error is None,
                        **({"error": error} if error else {}),
                    }
                )
        finally:
            self._workers.pop(device, None)

    def _lock_of(self, device: str) -> asyncio.Lock:
        """Return what keeps two things from being done to a device at once."""
        return self._device_locks.setdefault(device, asyncio.Lock())

    def _pace_of(self, device: str) -> _Pace:
        """Return what keeps things sent to a lock apart."""
        return self._paces.setdefault(device, _Pace())

    @callback
    def _entry(self, device: str) -> tuple[str, er.RegistryEntry]:
        """Return a shared device's kind and entity."""
        entry = er.async_get(self._hass).entities.get_entry(device)
        if device not in self._kinds or entry is None:
            raise TargetError("That device isn't shared")
        return self._kinds[device], entry

    async def _make_true(self, device: str, target: Target) -> None:
        """Carry out one target, and check that it worked."""
        kind, entry = self._entry(device)
        name, _, slot = target.item.partition(":")
        if kind == "lock" and name == "code" and slot.isdecimal():
            await _Codes(self._hass, entry, int(slot), self._pace_of(device)).make(
                target.value, target.confirmed
            )
        elif kind == "thermostat" and name == "temperature":
            await self._set_temperature(entry.entity_id, target.value)
        else:
            raise TargetError(f"A {kind} has no {name}")

    async def _set_temperature(self, entity_id: str, value: dict[str, float]) -> None:
        """Set a thermostat to keep between two temperatures (in °F)."""
        state = self._hass.states.get(entity_id)
        modes = state.attributes.get(ATTR_HVAC_MODES, []) if state else []
        unit = self._hass.config.units.temperature_unit
        low, high = (
            TemperatureConverter.convert(value[end], UnitOfTemperature.FAHRENHEIT, unit)
            for end in ("low", "high")
        )
        wanted: dict[str, float]
        data: dict[str, Any]
        if HVACMode.HEAT_COOL in modes:
            wanted = {ATTR_TARGET_TEMP_LOW: low, ATTR_TARGET_TEMP_HIGH: high}
            data = {**wanted, ATTR_HVAC_MODE: HVACMode.HEAT_COOL}
        elif state and state.state in (HVACMode.HEAT, HVACMode.COOL):
            # only one can be set
            wanted = {ATTR_TEMPERATURE: low if state.state == HVACMode.HEAT else high}
            data = wanted
        else:
            raise TargetError("The thermostat is off, or can't be reached")

        def is_set(now: State) -> bool:
            # (it may round them)
            return all(
                isinstance(now.attributes.get(key), (int, float))
                and abs(now.attributes[key] - degrees) <= 1
                for key, degrees in wanted.items()
            ) and (ATTR_HVAC_MODE not in data or now.state == data[ATTR_HVAC_MODE])

        for _ in range(TRIES):
            await self._call(CLIMATE_DOMAIN, SERVICE_SET_TEMPERATURE, entity_id, data)
            if await self._reaches(entity_id, is_set):
                break
        else:
            raise TargetError("The thermostat didn't change")
        now = self._hass.states.get(entity_id)
        if (
            now
            and FAN_MODE in (now.attributes.get(ATTR_FAN_MODES) or [])
            and now.attributes.get(ATTR_FAN_MODE) != FAN_MODE
        ):
            await self._call(
                CLIMATE_DOMAIN,
                SERVICE_SET_FAN_MODE,
                entity_id,
                {ATTR_FAN_MODE: FAN_MODE},
            )

    async def _call(
        self,
        domain: str,
        service: str,
        entity_id: str,
        data: dict[str, Any] | None = None,
    ) -> None:
        """Call a Home Assistant action (never one with a code)."""
        try:
            await self._hass.services.async_call(
                domain,
                service,
                {ATTR_ENTITY_ID: entity_id, **(data or {})},
                blocking=True,
            )
        except HomeAssistantError as err:
            raise TargetError(
                f"Home Assistant couldn't do it ({type(err).__name__})"
            ) from err

    async def _reaches(self, entity_id: str, check: Callable[[State], bool]) -> bool:
        """Return whether a device's state comes to pass a check in time."""
        until = time.monotonic() + STATE_SECONDS
        while True:
            state = self._hass.states.get(entity_id)
            if state and check(state):
                return True
            if time.monotonic() >= until:
                return False
            await asyncio.sleep(0.5)

    @callback
    def _start_action(self, message: dict[str, Any]) -> None:
        """Start a one-time action, unless it was started already."""
        id_ = message["id"]
        if id_ in self._actions.values():
            return
        seconds = min(message["expiresInSeconds"], LONGEST_ACTION_SECONDS)
        task = self._hass.async_create_background_task(
            self._act(
                id_, message["device"], message["action"], time.monotonic() + seconds
            ),
            name="lake_life_cottages_action",
            eager_start=False,
        )
        self._actions[task] = id_
        task.add_done_callback(lambda done: self._actions.pop(done, None))

    @callback
    def _action(self, device: str, action: str) -> tuple[str, str, str]:
        """Return an action's entity and domain, and the state it ends in."""
        kind, entry = self._entry(device)
        if (kind, action) not in ACTIONS:
            raise TargetError(f"A {kind} can't be asked to {action}")
        return entry.entity_id, entry.domain, ACTIONS[kind, action]

    async def _act(self, id_: str, device: str, action: str, expires: float) -> None:
        """Do something once, if it can be started in time."""
        error: str | None = None
        try:
            entity_id, domain, after = self._action(device, action)
            # (before what's waiting for the device, but after what's being
            # done to it)
            try:
                async with asyncio.timeout(max(0, expires - time.monotonic())):
                    await self._lock_of(device).acquire()
            except TimeoutError as err:
                raise TargetError("The device was busy for too long") from err
            try:
                pace = self._pace_of(device)
                await pace.wait()
                # (a free device doesn't have to be waited for, so being late
                # isn't noticed above)
                if time.monotonic() >= expires:
                    raise TargetError("It was too late to do it")
                try:
                    await self._call(domain, action, entity_id)
                    if not await self._reaches(
                        entity_id, lambda state: state.state == after
                    ):
                        raise TargetError(f"It isn't {after}")
                finally:
                    pace.sent()
            finally:
                self._lock_of(device).release()
        except TargetError as err:
            error = str(err)
        except Exception as err:  # noqa: BLE001
            error = f"It couldn't be done ({type(err).__name__})"
        self._send(
            {
                "type": "result",
                "action": id_,
                "ok": error is None,
                **({"error": error} if error else {}),
            }
        )


class _Codes:
    """One slot of a Z-Wave lock."""

    def __init__(
        self, hass: HomeAssistant, entry: er.RegistryEntry, slot: int, pace: _Pace
    ) -> None:
        """Find the lock's Z-Wave node."""
        if entry.platform != "zwave_js":
            raise TargetError("Only a Z-Wave lock's codes can be set")
        if slot != GUEST_SLOT and slot not in STAFF_SLOTS:
            raise TargetError(f"Slot {slot} isn't one that's looked after here")
        # (only here: a Home Assistant without Z-Wave doesn't have these)
        from zwave_js_server.const import CommandClass, NodeStatus  # noqa: PLC0415
        from zwave_js_server.const.command_class.lock import (  # noqa: PLC0415
            CodeSlotStatus,
        )
        from zwave_js_server.exceptions import (  # noqa: PLC0415
            BaseZwaveJSServerError,
            NotFoundError,
        )
        from zwave_js_server.util import lock  # noqa: PLC0415

        from homeassistant.components.zwave_js.helpers import (  # noqa: PLC0415
            async_get_node_from_entity_id,
        )

        self._lock = lock
        self._user_code = CommandClass.USER_CODE
        self._in_use = CodeSlotStatus.ENABLED
        self._dead = NodeStatus.DEAD
        self._error = BaseZwaveJSServerError
        self._not_found = NotFoundError
        self._slot = slot
        self._pace = pace
        try:
            self._node = async_get_node_from_entity_id(hass, entry.entity_id)
        except ValueError as err:
            raise TargetError("The lock isn't ready in Z-Wave") from err

    @staticmethod
    def _holds(found: Any, code: str | None) -> bool:
        """Return whether a slot has a code in it, or none for None."""
        if code is None:
            return found["in_use"] is False
        return bool(found["in_use"]) and str(found["usercode"]) == code

    async def make(self, code: str | None, confirmed: bool) -> None:
        """Put a code in the slot, or take it out, and read it back."""
        try:
            saved = self._lock.get_usercode(self._node, self._slot)
        except self._not_found as err:
            if code is None:
                return
            raise TargetError(f"The lock has no slot {self._slot}") from err
        # (what Z-Wave has saved is enough for one the lock confirmed before)
        if self._holds(saved, code) and confirmed:
            return

        until = time.monotonic() + BUDGET_SECONDS
        problem = "The lock didn't answer"
        # (it may be right already: then there's nothing to set)
        setting = saved["in_use"] is not None and not self._holds(saved, code)
        failed = False
        for attempt in range(TRIES):
            if failed:
                await asyncio.sleep(RETRY_DELAYS[attempt - 1])
            failed = True
            try:
                # (only one that Z-Wave has given up on is pinged: a ping is
                # sent just once, and a lock that misses it is taken for dead,
                # but anything else is sent up to 3 times)
                if self._node.status == self._dead and not await self._ping():
                    problem = "The lock didn't answer"
                elif setting:
                    await self._set(code)
                    found = await self._read(code)
                    if found is False:
                        # (it can be slow to save one)
                        await asyncio.sleep(SECOND_READ_SECONDS)
                        found = await self._read(code)
                    if found:
                        return
                    problem = (
                        "The lock didn't answer"
                        if found is None
                        else "The code is still on the lock"
                        if code is None
                        else "The lock doesn't have the code"
                    )
                else:
                    found = await self._read(code)
                    if found:
                        return
                    problem = "The lock didn't answer"
                    if found is False:
                        # (it answered, so it can be set right away)
                        setting = True
                        failed = False
            except self._error as err:
                problem = f"Z-Wave couldn't do it ({type(err).__name__})"
                setting = True
            if time.monotonic() >= until:
                break
        raise TargetError(problem)

    async def _ping(self) -> bool:
        """Return whether the lock answers."""
        await self._pace.wait()
        try:
            return await self._node.async_ping()
        finally:
            self._pace.sent()

    async def _invoke(self, method: str, *args: Any) -> Any:
        """Send the lock a command about its codes, and return its answer."""
        await self._pace.wait()
        try:
            return await self._node.async_invoke_cc_api(
                self._user_code, method, *args, wait_for_result=True
            )
        except KeyError:
            # (how the library takes there being nothing in the answer)
            return None
        finally:
            self._pace.sent()

    async def _set(self, code: str | None) -> None:
        """Send the lock a code for the slot, or clear it.

        Not by setting Z-Wave's value for it, as the library's set_usercode
        does. Z-Wave JS then reads the code back a second later, and sends
        that just once: a lock that misses it is taken for dead, and all that's
        waiting for it is dropped. _read is sent up to 3 times.
        """
        if code is None:
            await self._invoke("clear", self._slot)
        else:
            await self._invoke("set", self._slot, int(self._in_use), code)

    async def _read(self, code: str | None) -> bool | None:
        """Return whether the lock itself says it has the code.

        None if it didn't say: what Z-Wave has saved isn't an answer.
        """
        if not await self._invoke("get", self._slot):
            return None
        return self._holds(self._lock.get_usercode(self._node, self._slot), code)
