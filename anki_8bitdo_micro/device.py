# SPDX-License-Identifier: AGPL-3.0-or-later
"""Linux evdev decoding and device discovery for the 8BitDo Micro."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import os
    from collections.abc import Sequence

EV_KEY = 1
EV_ABS = 3

BTN_A = 0x130
BTN_B = 0x131
BTN_X = 0x133
BTN_Y = 0x134
BTN_L1 = 0x136
BTN_R1 = 0x137
BTN_L2 = 0x138
BTN_R2 = 0x139
BTN_MINUS = 0x13A
BTN_PLUS = 0x13B
BTN_HOME = 0x13C

# The Micro reports its D-pad as a stick in D mode and optionally as a hat
# when the user switches it with Minus + D-pad. All three layouts are decoded.
ABS_X = 0
ABS_Y = 1
ABS_Z = 2
ABS_RZ = 5
ABS_HAT0X = 16
ABS_HAT0Y = 17

KEY_NAMES = {
    BTN_A: "A",
    BTN_B: "B",
    BTN_X: "X",
    BTN_Y: "Y",
    BTN_L1: "L1",
    BTN_R1: "R1",
    BTN_L2: "L2",
    BTN_R2: "R2",
    BTN_MINUS: "minus",
    BTN_PLUS: "plus",
    BTN_HOME: "home",
}

PAIRS = (
    (ABS_X, ABS_Y),
    (ABS_Z, ABS_RZ),
    (ABS_HAT0X, ABS_HAT0Y),
)

DIRECTION_NAMES = ("up", "down", "left", "right")
HAT_AXES = {ABS_HAT0X, ABS_HAT0Y}
CENTER = 127
LOW_THRESHOLD = 96
HIGH_THRESHOLD = 160
MAX_EVENT_NUMBER = 10**9
HEX_WIDTH = 4
_PACKED_EVENT = struct.Struct("llHHi")

Pair = tuple[int, int]
PairDirections = dict[Pair, dict[str, bool]]


@dataclass(frozen=True, slots=True)
class ButtonEvent:
    """Edge-triggered button press or release."""

    name: str
    pressed: bool


@dataclass(frozen=True, slots=True)
class DirectionEvent:
    """Edge-triggered D-pad direction press or release."""

    name: str
    pressed: bool


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    """Matching Linux input device exposed by sysfs."""

    path: str
    name: str
    vendor: str
    product: str


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _event_number(path: Path) -> int:
    suffix = path.name.removeprefix("event")
    if suffix.isdigit():
        return int(suffix)
    return MAX_EVENT_NUMBER


def _normalized_id(value: str) -> str:
    return value.strip().lower().removeprefix("0x").zfill(HEX_WIDTH)


def _matches_device(
    entry: Path, expected_name: str, vendor: str, product: str
) -> tuple[str, str, str] | None:
    device = entry / "device"
    name = _read_text(device / "name")
    if name.casefold() != expected_name:
        return None
    found_vendor = _read_text(device / "id" / "vendor").lower().zfill(HEX_WIDTH)
    found_product = _read_text(device / "id" / "product").lower().zfill(HEX_WIDTH)
    if (found_vendor, found_product) != (vendor, product):
        return None
    return name, found_vendor, found_product


def find_micro_device(
    device_name: str = "8BitDo Micro gamepad",
    vendor: str = "2dc8",
    product: str = "9020",
    sysfs_root: str | os.PathLike[str] = "/sys/class/input",
    dev_root: str | os.PathLike[str] = "/dev/input",
) -> DeviceInfo | None:
    """Find the first matching 8BitDo Micro input device in sysfs."""
    root = Path(sysfs_root)
    if not root.is_dir():
        return None
    expected_name = device_name.strip().casefold()
    expected_vendor = _normalized_id(vendor)
    expected_product = _normalized_id(product)
    entries = sorted(root.glob("event*"), key=_event_number)
    for entry in entries:
        match = _matches_device(entry, expected_name, expected_vendor, expected_product)
        if match is None:
            continue
        name, found_vendor, found_product = match
        return DeviceInfo(
            path=str(Path(dev_root) / entry.name),
            name=name,
            vendor=found_vendor,
            product=found_product,
        )
    return None


def _axis_direction(code: int, value: int) -> int:
    if code in HAT_AXES:
        return (value > 0) - (value < 0)
    if value <= LOW_THRESHOLD:
        return -1
    if value >= HIGH_THRESHOLD:
        return 1
    return 0


def _initial_axis_values() -> dict[int, int]:
    return {axis: (0 if axis in HAT_AXES else CENTER) for pair in PAIRS for axis in pair}


def _empty_directions() -> dict[str, bool]:
    return dict.fromkeys(DIRECTION_NAMES, False)


def _initial_pair_directions() -> PairDirections:
    return {pair: _empty_directions() for pair in PAIRS}


def _pair_for_code(code: int) -> Pair | None:
    for pair in PAIRS:
        if code in pair:
            return pair
    return None


def _pair_direction_state(pair: Pair, values: dict[int, int]) -> dict[str, bool]:
    horizontal, vertical = pair
    x_dir = _axis_direction(horizontal, values[horizontal])
    y_dir = _axis_direction(vertical, values[vertical])
    return {
        "left": x_dir < 0,
        "right": x_dir > 0,
        "up": y_dir < 0,
        "down": y_dir > 0,
    }


class EventDecoder:
    """Turns raw evdev events into edge-triggered button and D-pad events."""

    def __init__(self) -> None:
        """Initialize an idle decoder with neutral axes and no pressed buttons."""
        self._buffer = b""
        self._buttons = dict.fromkeys(KEY_NAMES.values(), False)
        self._axis_values = _initial_axis_values()
        self._pair_directions = _initial_pair_directions()
        self._directions = _empty_directions()

    def reset(self) -> None:
        """Reset buffered bytes and all button and axis state."""
        self.__init__()

    def feed_bytes(self, data: bytes) -> list[ButtonEvent | DirectionEvent]:
        """Decode any complete events in a chunk of raw evdev bytes."""
        self._buffer += data
        size = _PACKED_EVENT.size
        events: list[ButtonEvent | DirectionEvent] = []
        while len(self._buffer) >= size:
            chunk = self._buffer[:size]
            self._buffer = self._buffer[size:]
            _, _, event_type, code, value = _PACKED_EVENT.unpack(chunk)
            events.extend(self.feed_event(event_type, code, value))
        return events

    def feed_event(
        self, event_type: int, code: int, value: int
    ) -> Sequence[ButtonEvent | DirectionEvent]:
        """Decode one evdev event into zero or more edge events."""
        if event_type == EV_KEY:
            return self._feed_key(code, value)
        if event_type == EV_ABS:
            return self._feed_abs(code, value)
        return []

    def _feed_key(self, code: int, value: int) -> list[ButtonEvent]:
        name = KEY_NAMES.get(code)
        if name is None:
            return []
        pressed = value != 0
        if pressed == self._buttons[name]:
            return []
        self._buttons[name] = pressed
        return [ButtonEvent(name, pressed)]

    def _feed_abs(self, code: int, value: int) -> list[DirectionEvent]:
        pair = _pair_for_code(code)
        if pair is None:
            return []
        self._axis_values[code] = value
        new_state = _pair_direction_state(pair, self._axis_values)
        if new_state == self._pair_directions[pair]:
            return []
        self._pair_directions[pair] = new_state
        return self._combined_events()

    def _combined_events(self) -> list[DirectionEvent]:
        combined = {
            direction: any(state[direction] for state in self._pair_directions.values())
            for direction in DIRECTION_NAMES
        }
        events: list[DirectionEvent] = []
        for direction in DIRECTION_NAMES:
            if combined[direction] != self._directions[direction]:
                self._directions[direction] = combined[direction]
                events.append(DirectionEvent(direction, combined[direction]))
        return events
