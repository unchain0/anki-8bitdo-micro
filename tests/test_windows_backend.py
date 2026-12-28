# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ctypes
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.backends.base import (  # noqa: E402
    DeviceConnectionError,
    DeviceDisconnectedError,
)
from anki_8bitdo_micro.backends.windows import (  # noqa: E402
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

    def num_devices(self) -> int:
        return self.device_count

    def device_caps(self, joy_id: int) -> JoystickCaps | None:
        return self.devices.get(joy_id)

    def read_position(self, joy_id: int) -> JoystickPosition | None:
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
        handle.close()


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
