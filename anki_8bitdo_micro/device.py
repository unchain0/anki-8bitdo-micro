# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from pathlib import Path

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

HAT_AXES = {ABS_HAT0X, ABS_HAT0Y}
CENTER = 127
LOW_THRESHOLD = 96
HIGH_THRESHOLD = 160
_PACKED_EVENT = struct.Struct("llHHi")


@dataclass(frozen=True, slots=True)
class ButtonEvent:
    name: str
    pressed: bool


@dataclass(frozen=True, slots=True)
class DirectionEvent:
    name: str
    pressed: bool


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    path: str
    name: str
    vendor: str
    product: str


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def find_micro_device(
    device_name: str = "8BitDo Micro gamepad",
    vendor: str = "2dc8",
    product: str = "9020",
    sysfs_root: str | os.PathLike[str] = "/sys/class/input",
    dev_root: str | os.PathLike[str] = "/dev/input",
) -> DeviceInfo | None:
    root = Path(sysfs_root)
    if not root.is_dir():
        return None
    expected = (
        device_name.strip().casefold(),
        vendor.strip().lower().removeprefix("0x").zfill(4),
        product.strip().lower().removeprefix("0x").zfill(4),
    )
    entries = sorted(
        root.glob("event*"),
        key=lambda p: int(p.name[5:]) if p.name[5:].isdigit() else 10**9,
    )
    for entry in entries:
        device = entry / "device"
        name = _read_text(device / "name")
        if name.casefold() != expected[0]:
            continue
        found_vendor = _read_text(device / "id" / "vendor").lower().zfill(4)
        found_product = _read_text(device / "id" / "product").lower().zfill(4)
        if (found_vendor, found_product) != expected[1:]:
            continue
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


class EventDecoder:
    """Turns raw evdev events into edge-triggered button and D-pad events."""

    def __init__(self) -> None:
        self._buffer = b""
        self._buttons = {name: False for name in KEY_NAMES.values()}
        self._axis_values = {
            axis: (0 if axis in HAT_AXES else CENTER) for pair in PAIRS for axis in pair
        }
        self._pair_directions = {
            pair: {"up": False, "down": False, "left": False, "right": False}
            for pair in PAIRS
        }
        self._directions = {"up": False, "down": False, "left": False, "right": False}

    def reset(self) -> None:
        self.__init__()

    def feed_bytes(self, data: bytes) -> list[ButtonEvent | DirectionEvent]:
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
    ) -> list[ButtonEvent | DirectionEvent]:
        events: list[ButtonEvent | DirectionEvent] = []
        if event_type == EV_KEY and code in KEY_NAMES:
            name = KEY_NAMES[code]
            pressed = value != 0
            if pressed != self._buttons[name]:
                self._buttons[name] = pressed
                events.append(ButtonEvent(name, pressed))
            return events
        if event_type != EV_ABS:
            return events
        for pair in PAIRS:
            if code not in pair:
                continue
            self._axis_values[code] = value
            horizontal, vertical = pair
            pair_state = self._pair_directions[pair]
            x_dir = _axis_direction(horizontal, self._axis_values[horizontal])
            y_dir = _axis_direction(vertical, self._axis_values[vertical])
            new_state = {
                "left": x_dir < 0,
                "right": x_dir > 0,
                "up": y_dir < 0,
                "down": y_dir > 0,
            }
            if new_state == pair_state:
                return events
            self._pair_directions[pair] = new_state
            combined = {
                direction: any(
                    state[direction] for state in self._pair_directions.values()
                )
                for direction in self._directions
            }
            for direction in ("up", "down", "left", "right"):
                if combined[direction] != self._directions[direction]:
                    self._directions[direction] = combined[direction]
                    events.append(DirectionEvent(direction, combined[direction]))
            return events
        return events
