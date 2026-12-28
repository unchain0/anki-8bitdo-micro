# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.backends.base import (  # noqa: E402
    DeviceConnectionError,
    DeviceDisconnectedError,
    UnsupportedPlatformError,
)
from anki_8bitdo_micro.backends.gamepad_state import (  # noqa: E402
    BUTTON_USAGE_PAGE,
    GENERIC_DESKTOP_PAGE,
    HAT_USAGE,
)
from anki_8bitdo_micro.backends.macos import (  # noqa: E402
    MacBackend,
    MacIOKitApi,
)
from anki_8bitdo_micro.device import (  # noqa: E402
    ButtonEvent,
    DeviceInfo,
    DirectionEvent,
)


class FakeSession:
    def __init__(self) -> None:
        self.updates: list[tuple[int, int, int, int, int]] = []
        self.connected = True
        self.closed = False

    def poll(self) -> list[tuple[int, int, int, int, int]]:
        updates, self.updates = self.updates, []
        return updates

    def is_connected(self) -> bool:
        return self.connected

    def close(self) -> None:
        self.closed = True


class FakeMacApi:
    def __init__(self) -> None:
        self.found: tuple[str, str] | None = None
        self.session = FakeSession()
        self.open_error: Exception | None = None
        self.vendor_calls: list[int] = []
        self.product_calls: list[int] = []

    def find_device(self, vendor: int, product: int) -> tuple[str, str] | None:
        self.vendor_calls.append(vendor)
        self.product_calls.append(product)
        return self.found

    def open_session(self, vendor: int, product: int) -> FakeSession:
        self.vendor_calls.append(vendor)
        self.product_calls.append(product)
        if self.open_error is not None:
            raise self.open_error
        return self.session


class MacBackendTests(unittest.TestCase):
    def test_find_device_parses_ids_and_returns_info(self) -> None:
        api = FakeMacApi()
        api.found = ("iokit:2dc8:9020", "8BitDo Micro gamepad")
        info = MacBackend(api).find_device(
            device_name="Fallback",
            vendor="2DC8",
            product="0x9020",
        )
        assert info is not None
        self.assertEqual(info.path, "iokit:2dc8:9020")
        self.assertEqual(info.name, "8BitDo Micro gamepad")
        self.assertEqual(info.vendor, "2dc8")
        self.assertEqual(info.product, "9020")
        self.assertEqual(api.vendor_calls, [0x2DC8])
        self.assertEqual(api.product_calls, [0x9020])

    def test_find_device_uses_fallback_name_and_none(self) -> None:
        api = FakeMacApi()
        api.found = ("iokit:2dc8:9020", "")
        info = MacBackend(api).find_device(
            device_name="8BitDo Micro gamepad",
            vendor="2dc8",
            product="9020",
        )
        assert info is not None
        self.assertEqual(info.name, "8BitDo Micro gamepad")
        api.found = None
        self.assertIsNone(
            MacBackend(api).find_device(
                device_name="8BitDo Micro gamepad",
                vendor="2dc8",
                product="9020",
            )
        )

    def test_open_device_wraps_errors(self) -> None:
        api = FakeMacApi()
        api.open_error = OSError("permission denied")
        backend = MacBackend(api)
        info = DeviceInfo("iokit:2dc8:9020", "Micro", "2dc8", "9020")
        with self.assertRaises(DeviceConnectionError):
            backend.open_device(info)
        api.open_error = DeviceConnectionError("missing")
        with self.assertRaises(DeviceConnectionError):
            backend.open_device(info)

    def test_handle_decodes_updates_and_disconnects(self) -> None:
        api = FakeMacApi()
        backend = MacBackend(api)
        info = DeviceInfo("iokit:2dc8:9020", "Micro", "2dc8", "9020")
        handle = backend.open_device(info)
        self.assertIsNone(handle.file_descriptor())
        self.assertTrue(handle.is_connected())
        api.session.updates = [
            (BUTTON_USAGE_PAGE, 1, 1, 0, 1),
            (GENERIC_DESKTOP_PAGE, 0x30, 0, 0, 255),
        ]
        self.assertEqual(
            handle.poll(),
            [
                ButtonEvent("A", True),
                DirectionEvent("left", True),
            ],
        )
        api.session.updates = [
            (BUTTON_USAGE_PAGE, 1, 0, 0, 1),
            (GENERIC_DESKTOP_PAGE, 0x30, 128, 0, 255),
        ]
        self.assertEqual(
            handle.poll(),
            [
                ButtonEvent("A", False),
                DirectionEvent("left", False),
            ],
        )
        handle.close()
        self.assertTrue(api.session.closed)
        api.session.connected = False
        self.assertFalse(handle.is_connected())
        with self.assertRaises(DeviceDisconnectedError):
            handle.poll()

    def test_handle_hat_directions(self) -> None:
        api = FakeMacApi()
        info = DeviceInfo("iokit:2dc8:9020", "Micro", "2dc8", "9020")
        handle = MacBackend(api).open_device(info)
        api.session.updates = [(GENERIC_DESKTOP_PAGE, HAT_USAGE, 4, 0, 7)]
        self.assertEqual(handle.poll(), [DirectionEvent("down", True)])
        api.session.updates = [(GENERIC_DESKTOP_PAGE, HAT_USAGE, 8, 0, 7)]
        self.assertEqual(handle.poll(), [DirectionEvent("down", False)])
        handle.close()


class MacIOKitApiTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "macOS IOKit only")
    def test_create_and_release_manager(self) -> None:
        api = MacIOKitApi()
        manager = api.create_manager(0x2DC8, 0x9020)
        self.assertNotEqual(manager, 0)
        api.close_manager(manager, scheduled=False, opened=False)

    @unittest.skipUnless(sys.platform == "darwin", "macOS IOKit only")
    def test_find_or_open_without_controller(self) -> None:
        api = MacIOKitApi()
        found = api.find_device(0x2DC8, 0x9020)
        if found is not None:
            self.skipTest("8BitDo Micro HID device is attached")
        with self.assertRaises(DeviceConnectionError):
            api.open_session(0x2DC8, 0x9020)

    @unittest.skipIf(sys.platform == "darwin", "negative test for non-macOS")
    def test_unavailable_frameworks_raise(self) -> None:
        with self.assertRaises(UnsupportedPlatformError):
            MacIOKitApi()


if __name__ == "__main__":
    unittest.main()
