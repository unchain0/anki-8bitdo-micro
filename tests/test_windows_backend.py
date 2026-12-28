# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ctypes
import sys
import types
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.backends.base import (  # noqa: E402
    DeviceConnectionError,
    DeviceDisconnectedError,
    UnsupportedPlatformError,
)
from anki_8bitdo_micro.backends.windows import (  # noqa: E402
    JOYERR_NOERROR,
    JOYERR_UNPLUGGED,
    JoyCapsW,
    JoyInfoEx,
    JoystickCaps,
    JoystickPosition,
    WindowsBackend,
    WindowsJoyApi,
)
from anki_8bitdo_micro.device import (  # noqa: E402
    ButtonEvent,
    DeviceInfo,
    DirectionEvent,
)

_NEUTRAL = JoystickPosition(buttons=0, x=32767, y=32767, z=32767, r=32767, pov=65535)


class FakeJoyApi:
    def __init__(self) -> None:
        self.devices: dict[int, JoystickCaps] = {}
        self.positions: dict[int, JoystickPosition | None] = {}
        self.device_count = 4
        self.error: Exception | None = None

    def num_devices(self) -> int:
        return self.device_count

    def device_caps(self, joy_id: int) -> JoystickCaps | None:
        return self.devices.get(joy_id)

    def read_position(self, joy_id: int) -> JoystickPosition | None:
        if self.error is not None:
            raise self.error
        return self.positions.get(joy_id)


class WindowsBackendTests(unittest.TestCase):
    def _api_with_device(self) -> FakeJoyApi:
        api = FakeJoyApi()
        api.devices[0] = JoystickCaps("Other Gamepad")
        api.devices[2] = JoystickCaps("8BitDo Micro gamepad")
        api.positions[2] = _NEUTRAL
        return api

    def test_find_device_matches_name_case_insensitively(self) -> None:
        api = self._api_with_device()
        backend = WindowsBackend(api)
        info = backend.find_device(
            device_name="  8bitdo micro GAMEPAD ",
            vendor="2DC8",
            product="0x9020",
        )
        assert info is not None
        self.assertEqual(info.path, "joystick:2")
        self.assertEqual(info.name, "8BitDo Micro gamepad")
        self.assertEqual(info.vendor, "2dc8")
        self.assertEqual(info.product, "9020")

    def test_find_device_returns_none_when_absent(self) -> None:
        api = FakeJoyApi()
        api.devices[1] = JoystickCaps("Different Controller")
        backend = WindowsBackend(api)
        self.assertIsNone(
            backend.find_device(
                device_name="8BitDo Micro gamepad",
                vendor="2dc8",
                product="9020",
            )
        )

    def test_open_device_rejects_invalid_and_missing_slots(self) -> None:
        api = self._api_with_device()
        backend = WindowsBackend(api)
        bad_paths = ("bad:1", "joystick:", "joystick:x", "other")
        for path in bad_paths:
            with self.assertRaises(DeviceConnectionError):
                backend.open_device(self._info(path))
        api.positions[2] = None
        with self.assertRaises(DeviceConnectionError):
            backend.open_device(self._info("joystick:2"))

    @staticmethod
    def _info(path: str) -> DeviceInfo:
        return DeviceInfo(path, "8BitDo Micro gamepad", "2dc8", "9020")

    def test_handle_decodes_buttons_and_directions(self) -> None:
        api = self._api_with_device()
        handle = WindowsBackend(api).open_device(self._info("joystick:2"))
        self.assertIsNone(handle.file_descriptor())
        self.assertEqual(handle.poll(), [])
        api.positions[2] = JoystickPosition(
            buttons=(1 << 0) | (1 << 3),
            x=32767,
            y=32767,
            z=32767,
            r=32767,
            pov=65535,
        )
        self.assertEqual(
            handle.poll(),
            [ButtonEvent("A", True), ButtonEvent("X", True)],
        )
        self.assertEqual(handle.poll(), [])
        api.positions[2] = _NEUTRAL
        self.assertEqual(
            handle.poll(),
            [ButtonEvent("A", False), ButtonEvent("X", False)],
        )

    def test_handle_decodes_axis_pairs_and_pov(self) -> None:
        api = self._api_with_device()
        handle = WindowsBackend(api).open_device(self._info("joystick:2"))
        api.positions[2] = replace(_NEUTRAL, x=0, y=0)
        self.assertEqual(
            handle.poll(),
            [DirectionEvent("up", True), DirectionEvent("left", True)],
        )
        api.positions[2] = replace(_NEUTRAL, z=65535, r=65535)
        self.assertEqual(
            handle.poll(),
            [
                DirectionEvent("up", False),
                DirectionEvent("down", True),
                DirectionEvent("left", False),
                DirectionEvent("right", True),
            ],
        )
        api.positions[2] = _NEUTRAL
        self.assertEqual(
            handle.poll(),
            [DirectionEvent("down", False), DirectionEvent("right", False)],
        )
        api.positions[2] = replace(_NEUTRAL, pov=27000)
        self.assertEqual(handle.poll(), [DirectionEvent("left", True)])
        api.positions[2] = _NEUTRAL
        self.assertEqual(handle.poll(), [DirectionEvent("left", False)])

    def test_handle_disconnect_and_close(self) -> None:
        api = self._api_with_device()
        handle = WindowsBackend(api).open_device(self._info("joystick:2"))
        api.positions[2] = None
        self.assertFalse(handle.is_connected())
        with self.assertRaises(DeviceDisconnectedError):
            handle.poll()
        api.error = DeviceDisconnectedError("gone")
        self.assertFalse(handle.is_connected())
        handle.close()


class FakeWinmm:
    def __init__(self) -> None:
        self.position = (5, 100, 200, 300, 400, 9000)
        self.position_error = JOYERR_NOERROR

    def joyGetNumDevs(self) -> int:  # noqa: N802
        return 4

    def joyGetDevCapsW(  # noqa: N802
        self, joy_id: int, caps_ptr: Any, size: int
    ) -> int:
        del size
        if joy_id != 0:
            return JOYERR_UNPLUGGED
        caps = ctypes.cast(caps_ptr, ctypes.POINTER(JoyCapsW)).contents
        caps.szPname = "8BitDo Micro gamepad"
        return JOYERR_NOERROR

    def joyGetPosEx(  # noqa: N802
        self, joy_id: int, info_ptr: Any
    ) -> int:
        del joy_id
        if self.position_error != JOYERR_NOERROR:
            return self.position_error
        info = ctypes.cast(info_ptr, ctypes.POINTER(JoyInfoEx)).contents
        (
            info.dwButtons,
            info.dwXpos,
            info.dwYpos,
            info.dwZpos,
            info.dwRpos,
            info.dwPOV,
        ) = self.position
        return JOYERR_NOERROR


class WindowsJoyApiWrapperTests(unittest.TestCase):
    def _api(self) -> tuple[WindowsJoyApi, FakeWinmm]:
        api = WindowsJoyApi.__new__(WindowsJoyApi)
        winmm = FakeWinmm()
        api._winmm = winmm
        return api, winmm

    def test_num_devices_and_caps(self) -> None:
        api, _winmm = self._api()
        self.assertEqual(api.num_devices(), 4)
        caps = api.device_caps(0)
        assert caps is not None
        self.assertEqual(caps.name, "8BitDo Micro gamepad")
        self.assertIsNone(api.device_caps(1))

    def test_read_position_and_errors(self) -> None:
        api, winmm = self._api()
        position = api.read_position(0)
        assert position is not None
        self.assertEqual(position.buttons, 5)
        self.assertEqual(position.x, 100)
        self.assertEqual(position.pov, 9000)
        winmm.position_error = JOYERR_UNPLUGGED
        with self.assertRaises(DeviceDisconnectedError):
            api.read_position(0)
        winmm.position_error = 5
        self.assertIsNone(api.read_position(0))


class WindowsJoyApiAvailabilityTests(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "negative test for non-Windows")
    def test_windows_api_unavailable_off_windows(self) -> None:
        with self.assertRaises(UnsupportedPlatformError):
            WindowsJoyApi()
        backend = WindowsBackend()
        with self.assertRaises(UnsupportedPlatformError):
            backend.find_device(
                device_name="8BitDo Micro gamepad",
                vendor="2dc8",
                product="9020",
            )

    def test_api_init_loads_winmm_prototypes(self) -> None:
        winmm = types.SimpleNamespace(
            joyGetNumDevs=mock.MagicMock(return_value=2),
            joyGetDevCapsW=mock.MagicMock(),
            joyGetPosEx=mock.MagicMock(),
        )
        loader = mock.MagicMock(return_value=winmm)
        with mock.patch.object(ctypes, "WinDLL", loader, create=True):
            api = WindowsJoyApi()
        self.assertEqual(api.num_devices(), 2)
        loader.assert_called_once_with("winmm")
        self.assertIs(
            winmm.joyGetDevCapsW.restype,
            ctypes.c_uint,
        )
        self.assertIs(
            winmm.joyGetPosEx.restype,
            ctypes.c_uint,
        )


@unittest.skipUnless(sys.platform == "win32", "Windows winmm only")
class WindowsJoyApiTests(unittest.TestCase):
    def test_native_winmm_structures_and_enumeration(self) -> None:
        self.assertEqual(ctypes.sizeof(JoyInfoEx), 52)
        self.assertEqual(ctypes.sizeof(JoyCapsW), 728)
        api = WindowsJoyApi()
        self.assertGreaterEqual(api.num_devices(), 0)
        backend = WindowsBackend(api)
        info = backend.find_device(
            device_name="8BitDo Micro gamepad",
            vendor="2dc8",
            product="9020",
        )
        self.assertIsNone(info)


if __name__ == "__main__":
    unittest.main()
