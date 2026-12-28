# SPDX-License-Identifier: AGPL-3.0-or-later
"""Windows winmm joystick backend for the 8BitDo Micro controller."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
from typing import Protocol

from anki_8bitdo_micro.device import ButtonEvent, DeviceInfo, DirectionEvent

from .base import (
    DeviceConnectionError,
    DeviceDisconnectedError,
    UnsupportedPlatformError,
    format_hex_id,
    parse_hex_id,
)
from .gamepad_state import StateDecoder, WinmmValues, winmm_state

JOYERR_NOERROR = 0
JOYERR_UNPLUGGED = 167
JOY_RETURNALL = 0xFF
_PRODUCT_NAME_LENGTH = 32
_REGISTRY_KEY_LENGTH = 32
_OEM_VXD_LENGTH = 260
_DEFAULT_VENDOR = "2dc8"
_DEFAULT_PRODUCT = "9020"
_DRIVER_PATH_PREFIX = "joystick"
_WINDOWS_ONLY_ERROR = "Windows joystick API is only available on Windows"
_INVALID_PATH_ERROR = "invalid Windows joystick device path"
_STATE_UNAVAILABLE_ERROR = "joystick state unavailable"
_UNPLUGGED_ERROR = "joystick unplugged"


class JoyInfoEx(ctypes.Structure):
    """Windows JOYINFOEX structure used by joyGetPosEx."""

    _fields_ = [
        ("dwSize", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("dwXpos", ctypes.c_uint32),
        ("dwYpos", ctypes.c_uint32),
        ("dwZpos", ctypes.c_uint32),
        ("dwRpos", ctypes.c_uint32),
        ("dwUpos", ctypes.c_uint32),
        ("dwVpos", ctypes.c_uint32),
        ("dwButtons", ctypes.c_uint32),
        ("dwButtonNumber", ctypes.c_uint32),
        ("dwPOV", ctypes.c_uint32),
        ("dwReserved1", ctypes.c_uint32),
        ("dwReserved2", ctypes.c_uint32),
    ]


class JoyCapsW(ctypes.Structure):
    """Windows JOYCAPS structure with a Unicode product name."""

    _fields_ = [
        ("wMid", ctypes.c_ushort),
        ("wPid", ctypes.c_ushort),
        ("szPname", ctypes.c_wchar * _PRODUCT_NAME_LENGTH),
        ("wXmin", ctypes.c_uint),
        ("wXmax", ctypes.c_uint),
        ("wYmin", ctypes.c_uint),
        ("wYmax", ctypes.c_uint),
        ("wZmin", ctypes.c_uint),
        ("wZmax", ctypes.c_uint),
        ("wNumButtons", ctypes.c_uint),
        ("wPeriodMin", ctypes.c_uint),
        ("wPeriodMax", ctypes.c_uint),
        ("wRmin", ctypes.c_uint),
        ("wRmax", ctypes.c_uint),
        ("wUmin", ctypes.c_uint),
        ("wUmax", ctypes.c_uint),
        ("wVmin", ctypes.c_uint),
        ("wVmax", ctypes.c_uint),
        ("wCaps", ctypes.c_uint),
        ("wMaxAxes", ctypes.c_uint),
        ("wNumAxes", ctypes.c_uint),
        ("wMaxButtons", ctypes.c_uint),
        ("szRegKey", ctypes.c_wchar * _REGISTRY_KEY_LENGTH),
        ("szOEMVxD", ctypes.c_wchar * _OEM_VXD_LENGTH),
    ]


@dataclass(frozen=True, slots=True)
class JoystickCaps:
    """Product name reported for one Windows joystick slot."""

    name: str


@dataclass(frozen=True, slots=True)
class JoystickPosition:
    """Button and axis snapshot reported by the Windows joystick API."""

    buttons: int
    x: int
    y: int
    z: int
    r: int
    pov: int


class JoystickApi(Protocol):
    """Minimal Windows joystick API used by the backend."""

    def num_devices(self) -> int:
        """Return the number of joystick device slots."""
        ...

    def device_caps(self, joy_id: int) -> JoystickCaps | None:
        """Return capabilities for a joystick slot, or None when absent."""
        ...

    def read_position(self, joy_id: int) -> JoystickPosition | None:
        """Return the current joystick state, or None on a query error."""
        ...


class WindowsJoyApi:
    """ctypes wrapper around the winmm joystick API."""

    def __init__(self) -> None:
        """Load winmm and configure function prototypes."""
        win_dll = getattr(ctypes, "WinDLL", None)
        if win_dll is None:
            raise UnsupportedPlatformError(_WINDOWS_ONLY_ERROR)
        self._winmm = win_dll("winmm")
        self._winmm.joyGetNumDevs.restype = ctypes.c_uint
        self._winmm.joyGetDevCapsW.argtypes = [
            ctypes.c_uint,
            ctypes.POINTER(JoyCapsW),
            ctypes.c_uint,
        ]
        self._winmm.joyGetDevCapsW.restype = ctypes.c_uint
        self._winmm.joyGetPosEx.argtypes = [
            ctypes.c_uint,
            ctypes.POINTER(JoyInfoEx),
        ]
        self._winmm.joyGetPosEx.restype = ctypes.c_uint

    def num_devices(self) -> int:
        """Return the number of joystick device slots."""
        return int(self._winmm.joyGetNumDevs())

    def device_caps(self, joy_id: int) -> JoystickCaps | None:
        """Return capabilities for a joystick slot, or None when absent."""
        caps = JoyCapsW()
        result = self._winmm.joyGetDevCapsW(joy_id, ctypes.byref(caps), ctypes.sizeof(JoyCapsW))
        if result != JOYERR_NOERROR:
            return None
        return JoystickCaps(name=str(caps.szPname))

    def read_position(self, joy_id: int) -> JoystickPosition | None:
        """Return the current joystick state, or None on a query error."""
        info = JoyInfoEx()
        info.dwSize = ctypes.sizeof(JoyInfoEx)
        info.dwFlags = JOY_RETURNALL
        result = self._winmm.joyGetPosEx(joy_id, ctypes.byref(info))
        if result == JOYERR_UNPLUGGED:
            raise DeviceDisconnectedError(_UNPLUGGED_ERROR)
        if result != JOYERR_NOERROR:
            return None
        return JoystickPosition(
            buttons=int(info.dwButtons),
            x=int(info.dwXpos),
            y=int(info.dwYpos),
            z=int(info.dwZpos),
            r=int(info.dwRpos),
            pov=int(info.dwPOV),
        )


class WindowsHandle:
    """Open Windows joystick slot decoded through shared state tracking."""

    def __init__(self, info: DeviceInfo, api: JoystickApi, joy_id: int) -> None:
        """Store the open device info and joystick slot index."""
        self.info = info
        self._api = api
        self._joy_id = joy_id
        self._decoder = StateDecoder()

    def file_descriptor(self) -> int | None:
        """Return None because Windows joystick input is polled."""
        return None

    def poll(self) -> list[ButtonEvent | DirectionEvent]:
        """Read the current joystick state and emit changed input edges."""
        position = self._api.read_position(self._joy_id)
        if position is None:
            raise DeviceDisconnectedError(_STATE_UNAVAILABLE_ERROR)
        values = WinmmValues(
            buttons=position.buttons,
            x=position.x,
            y=position.y,
            z=position.z,
            r=position.r,
            pov=position.pov,
        )
        return self._decoder.feed(winmm_state(values))

    def is_connected(self) -> bool:
        """Return whether the joystick slot still reports a position."""
        try:
            return self._api.read_position(self._joy_id) is not None
        except DeviceDisconnectedError:
            return False

    def close(self) -> None:
        """Release the handle; the joystick API needs no close call."""


class WindowsBackend:
    """Discover and poll Windows joystick slots matching the controller."""

    name = "windows"

    def __init__(self, api: JoystickApi | None = None) -> None:
        """Initialize the backend with an optional injected API."""
        self._api = api

    def _get_api(self) -> JoystickApi:
        if self._api is None:
            self._api = WindowsJoyApi()
        return self._api

    def find_device(self, *, device_name: str, vendor: str, product: str) -> DeviceInfo | None:
        """Find the first joystick slot whose product name matches."""
        api = self._get_api()
        expected = device_name.strip().casefold()
        vendor_id = format_hex_id(parse_hex_id(vendor, _DEFAULT_VENDOR))
        product_id = format_hex_id(parse_hex_id(product, _DEFAULT_PRODUCT))
        for joy_id in range(api.num_devices()):
            caps = api.device_caps(joy_id)
            if caps is None or caps.name.strip().casefold() != expected:
                continue
            return DeviceInfo(
                path=f"{_DRIVER_PATH_PREFIX}:{joy_id}",
                name=caps.name,
                vendor=vendor_id,
                product=product_id,
            )
        return None

    def open_device(self, info: DeviceInfo) -> WindowsHandle:
        """Open a joystick slot previously described by find_device."""
        joy_id = _joy_id_from_path(info.path)
        if joy_id is None:
            raise DeviceConnectionError(_INVALID_PATH_ERROR)
        handle = WindowsHandle(info, self._get_api(), joy_id)
        if not handle.is_connected():
            raise DeviceConnectionError(_STATE_UNAVAILABLE_ERROR)
        return handle


def _joy_id_from_path(path: str) -> int | None:
    prefix, separator, suffix = path.partition(":")
    if separator != ":" or prefix != _DRIVER_PATH_PREFIX:
        return None
    if not suffix.isdigit():
        return None
    return int(suffix)
