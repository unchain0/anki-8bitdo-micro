# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import errno
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.backends import create_backend  # noqa: E402
from anki_8bitdo_micro.backends import linux as linux_backend  # noqa: E402
from anki_8bitdo_micro.backends.base import (  # noqa: E402
    DeviceConnectionError,
    DeviceDisconnectedError,
    UnsupportedPlatformError,
    format_hex_id,
    parse_hex_id,
)
from anki_8bitdo_micro.backends.linux import LinuxBackend, LinuxHandle  # noqa: E402
from anki_8bitdo_micro.device import (  # noqa: E402
    BTN_A,
    BTN_B,
    EV_KEY,
    ButtonEvent,
    DeviceInfo,
)

_PACK = struct.Struct("llHHi")


def ev(code: int, value: int) -> bytes:
    return _PACK.pack(0, 0, EV_KEY, code, value)


class FactoryTests(unittest.TestCase):
    def test_selects_backend_by_platform(self) -> None:
        self.assertEqual(create_backend("linux").name, "linux")
        self.assertEqual(create_backend("linux2").name, "linux")
        self.assertEqual(create_backend("win32").name, "windows")
        self.assertEqual(create_backend("darwin").name, "macos")

    def test_rejects_unknown_platform(self) -> None:
        with self.assertRaises(UnsupportedPlatformError):
            create_backend("freebsd")

    def test_parses_and_formats_hex_ids(self) -> None:
        self.assertEqual(parse_hex_id("2DC8", "0"), 0x2DC8)
        self.assertEqual(parse_hex_id("0x9020", "0"), 0x9020)
        self.assertEqual(parse_hex_id("invalid", "2dc8"), 0x2DC8)
        self.assertEqual(parse_hex_id("", "9020"), 0x9020)
        self.assertEqual(format_hex_id(0x2DC8), "2dc8")
        self.assertEqual(format_hex_id(0x9020), "9020")


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux evdev only")
class LinuxBackendTests(unittest.TestCase):
    def test_find_device_delegates_to_sysfs(self) -> None:
        info = LinuxBackend().find_device(
            device_name="No Such 8BitDo Device",
            vendor="ffff",
            product="ffff",
        )
        self.assertIsNone(info)

    def test_open_missing_device_raises(self) -> None:
        backend = LinuxBackend()
        info = DeviceInfo("/dev/input/event-missing", "Micro", "2dc8", "9020")
        with self.assertRaises(DeviceConnectionError):
            backend.open_device(info)

    def test_closed_handle_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "event-closed"
            path.write_bytes(b"")
            info = DeviceInfo(str(path), "Micro", "2dc8", "9020")
            handle = LinuxHandle(info)
            handle.close()
            self.assertFalse(handle.is_connected())
            with self.assertRaises(DeviceDisconnectedError):
                handle.poll()

    def test_read_os_error_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "event-error"
            path.write_bytes(b"")
            info = DeviceInfo(str(path), "Micro", "2dc8", "9020")
            handle = LinuxHandle(info)
            disconnect = OSError(errno.EIO, "io")
            with (
                mock.patch.object(linux_backend.os, "read", side_effect=disconnect),
                self.assertRaises(DeviceDisconnectedError),
            ):
                handle.poll()
            other = OSError(errno.EINVAL, "invalid")
            with (
                mock.patch.object(linux_backend.os, "read", side_effect=other),
                self.assertRaises(OSError),
            ):
                handle.poll()
            handle.close()

    def test_handle_polls_events_and_detects_disconnect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "event-fifo"
            os.mkfifo(path)
            info = DeviceInfo(str(path), "Micro", "2dc8", "9020")
            handle = LinuxBackend().open_device(info)
            writer = os.open(path, os.O_WRONLY)
            try:
                os.write(writer, ev(BTN_A, 1) + ev(BTN_A, 0) + ev(BTN_B, 1))
                self.assertIsNotNone(handle.file_descriptor())
                self.assertTrue(handle.is_connected())
                self.assertEqual(
                    handle.poll(),
                    [
                        ButtonEvent("A", True),
                        ButtonEvent("A", False),
                        ButtonEvent("B", True),
                    ],
                )
                os.close(writer)
                writer = -1
                with self.assertRaises(DeviceDisconnectedError):
                    handle.poll()
            finally:
                if writer >= 0:
                    os.close(writer)
                path.unlink()
                self.assertFalse(handle.is_connected())
                handle.close()
                self.assertIsNone(handle.file_descriptor())
                handle.close()


if __name__ == "__main__":
    unittest.main()
