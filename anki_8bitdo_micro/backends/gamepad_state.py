# SPDX-License-Identifier: AGPL-3.0-or-later
"""Platform-neutral gamepad state decoding shared by platform backends."""

from __future__ import annotations

from dataclasses import dataclass

from anki_8bitdo_micro.device import ButtonEvent, DirectionEvent

BUTTON_USAGE_PAGE = 0x09
GENERIC_DESKTOP_PAGE = 0x01
HAT_USAGE = 0x39
JOY_POV_CENTERED = 65535
JOY_POV_MAX = 35999
WINMM_AXIS_MAX = 65535

BUTTON_USAGE_NAMES: dict[int, str] = {
    1: "A",
    2: "B",
    4: "X",
    5: "Y",
    7: "L1",
    8: "R1",
    9: "L2",
    10: "R2",
    11: "minus",
    12: "plus",
    13: "home",
}
BUTTON_ORDER = (
    "A",
    "B",
    "X",
    "Y",
    "L1",
    "R1",
    "L2",
    "R2",
    "minus",
    "plus",
    "home",
)
DIRECTION_ORDER = ("up", "down", "left", "right")
AXIS_USAGES = frozenset({0x30, 0x31, 0x32, 0x35})
_HAT_INDEX_LIMIT = 7
_DEADZONE_DIVISOR = 8
_POV_BUCKET_DEGREES = 4500
_POV_HALF_BUCKET = 2250
_HORIZONTAL_DIRECTIONS = {-1: "left", 1: "right"}
_VERTICAL_DIRECTIONS = {-1: "up", 1: "down"}
_HAT_8 = {
    0: ("up",),
    1: ("up", "right"),
    2: ("right",),
    3: ("down", "right"),
    4: ("down",),
    5: ("down", "left"),
    6: ("left",),
    7: ("up", "left"),
}
_HAT_4 = {
    0: ("up",),
    1: ("right",),
    2: ("down",),
    3: ("left",),
}
_POV_DIRECTIONS = (
    ("up",),
    ("up", "right"),
    ("right",),
    ("down", "right"),
    ("down",),
    ("down", "left"),
    ("left",),
    ("up", "left"),
)


@dataclass(frozen=True, slots=True)
class GamepadState:
    """Snapshot of currently pressed buttons and held D-pad directions."""

    buttons: frozenset[str]
    directions: frozenset[str]


@dataclass(frozen=True, slots=True)
class WinmmValues:
    """Raw values returned by the Windows joystick API."""

    buttons: int
    x: int
    y: int
    z: int
    r: int
    pov: int = JOY_POV_CENTERED


def directions_for_axis(x_dir: int, y_dir: int) -> frozenset[str]:
    """Convert signed axis directions into named D-pad directions."""
    directions: list[str] = []
    if x_dir in _HORIZONTAL_DIRECTIONS:
        directions.append(_HORIZONTAL_DIRECTIONS[x_dir])
    if y_dir in _VERTICAL_DIRECTIONS:
        directions.append(_VERTICAL_DIRECTIONS[y_dir])
    return frozenset(directions)


def axis_thresholds(logical_min: int, logical_max: int) -> tuple[int, int]:
    """Return symmetric low and high axis thresholds for a logical range."""
    if logical_max <= logical_min:
        return 0, 0
    center = (logical_min + logical_max) // 2
    deadzone = (logical_max - logical_min) // _DEADZONE_DIVISOR
    return center - deadzone, center + deadzone


def axis_direction(value: int, low_threshold: int, high_threshold: int) -> int:
    """Return -1, 0, or 1 for an axis value outside the dead zone."""
    if value <= low_threshold:
        return -1
    if value >= high_threshold:
        return 1
    return 0


def hat_directions(value: int, logical_max: int) -> frozenset[str]:
    """Convert a HID hat switch index into named directions."""
    table = _HAT_8 if logical_max >= _HAT_INDEX_LIMIT else _HAT_4
    names = table.get(value)
    if names is None:
        return frozenset()
    return frozenset(names)


def buttons_from_mask(mask: int) -> frozenset[str]:
    """Convert a Windows joystick button bitmask into button names."""
    return frozenset(
        name for usage, name in BUTTON_USAGE_NAMES.items() if mask & (1 << (usage - 1))
    )


def pov_directions(pov: int) -> frozenset[str]:
    """Convert a Windows joystick POV angle into named directions."""
    if pov == JOY_POV_CENTERED or pov > JOY_POV_MAX:
        return frozenset()
    index = ((pov + _POV_HALF_BUCKET) // _POV_BUCKET_DEGREES) % len(_POV_DIRECTIONS)
    return frozenset(_POV_DIRECTIONS[index])


def winmm_state(values: WinmmValues) -> GamepadState:
    """Build a gamepad snapshot from Windows joystick API values."""
    low, high = axis_thresholds(0, WINMM_AXIS_MAX)
    directions = set(
        directions_for_axis(
            axis_direction(values.x, low, high),
            axis_direction(values.y, low, high),
        )
    )
    directions.update(
        directions_for_axis(
            axis_direction(values.z, low, high),
            axis_direction(values.r, low, high),
        )
    )
    directions.update(pov_directions(values.pov))
    return GamepadState(buttons_from_mask(values.buttons), frozenset(directions))


class StateDecoder:
    """Turns successive gamepad snapshots into edge-triggered events."""

    def __init__(self) -> None:
        """Initialize idle button and direction state."""
        self._buttons = dict.fromkeys(BUTTON_ORDER, False)
        self._directions = dict.fromkeys(DIRECTION_ORDER, False)

    def reset(self) -> None:
        """Clear all tracked button and direction state."""
        self._buttons = dict.fromkeys(BUTTON_ORDER, False)
        self._directions = dict.fromkeys(DIRECTION_ORDER, False)

    def feed(self, state: GamepadState) -> list[ButtonEvent | DirectionEvent]:
        """Return edges between the previous snapshot and state."""
        events: list[ButtonEvent | DirectionEvent] = []
        events.extend(self._feed_buttons(state.buttons))
        events.extend(self._feed_directions(state.directions))
        return events

    def _feed_buttons(self, buttons: frozenset[str]) -> list[ButtonEvent]:
        events: list[ButtonEvent] = []
        for name in BUTTON_ORDER:
            pressed = name in buttons
            if pressed != self._buttons[name]:
                self._buttons[name] = pressed
                events.append(ButtonEvent(name, pressed))
        return events

    def _feed_directions(self, directions: frozenset[str]) -> list[DirectionEvent]:
        events: list[DirectionEvent] = []
        for name in DIRECTION_ORDER:
            pressed = name in directions
            if pressed != self._directions[name]:
                self._directions[name] = pressed
                events.append(DirectionEvent(name, pressed))
        return events


class HidStateTracker:
    """Accumulate HID element updates into the latest gamepad snapshot."""

    def __init__(self) -> None:
        """Initialize neutral buttons and empty axis and hat state."""
        self._buttons = dict.fromkeys(BUTTON_USAGE_NAMES, False)
        self._axes: dict[int, tuple[int, int, int]] = {}
        self._hats: dict[int, tuple[int, int]] = {}

    def update(
        self,
        usage_page: int,
        usage: int,
        value: int,
        logical_min: int,
        logical_max: int,
    ) -> GamepadState:
        """Apply one HID element value update and return the new snapshot."""
        if usage_page == BUTTON_USAGE_PAGE:
            self._update_button(usage, value)
        elif usage_page == GENERIC_DESKTOP_PAGE:
            self._update_desktop(usage, value, logical_min, logical_max)
        return self.snapshot()

    def snapshot(self) -> GamepadState:
        """Return the current snapshot of buttons and D-pad directions."""
        return GamepadState(self._buttons_snapshot(), self._directions_snapshot())

    def _update_button(self, usage: int, value: int) -> None:
        if usage in self._buttons:
            self._buttons[usage] = value != 0

    def _update_desktop(
        self,
        usage: int,
        value: int,
        logical_min: int,
        logical_max: int,
    ) -> None:
        if usage in AXIS_USAGES:
            self._axes[usage] = (value, logical_min, logical_max)
        elif usage == HAT_USAGE:
            self._hats[usage] = (value, logical_max)

    def _buttons_snapshot(self) -> frozenset[str]:
        return frozenset(name for usage, name in BUTTON_USAGE_NAMES.items() if self._buttons[usage])

    def _directions_snapshot(self) -> frozenset[str]:
        directions = set(self._pair_directions(0x30, 0x31))
        directions.update(self._pair_directions(0x32, 0x35))
        for value, logical_max in self._hats.values():
            directions.update(hat_directions(value, logical_max))
        return frozenset(directions)

    def _pair_directions(self, horizontal_usage: int, vertical_usage: int) -> frozenset[str]:
        return directions_for_axis(
            self._axis_direction(horizontal_usage),
            self._axis_direction(vertical_usage),
        )

    def _axis_direction(self, usage: int) -> int:
        axis = self._axes.get(usage)
        if axis is None:
            return 0
        value, logical_min, logical_max = axis
        low, high = axis_thresholds(logical_min, logical_max)
        return axis_direction(value, low, high)
