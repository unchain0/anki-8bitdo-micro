# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.device import (  # noqa: E402
    ABS_HAT0X,
    ABS_HAT0Y,
    ABS_X,
    ABS_Y,
    BTN_A,
    BTN_B,
    EV_ABS,
    EV_KEY,
    ButtonEvent,
    DirectionEvent,
    EventDecoder,
    find_micro_device,
)

_PACK = struct.Struct("llHHi")


def ev(event_type: int, code: int, value: int) -> bytes:
    return _PACK.pack(0, 0, event_type, code, value)


class EventDecoderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.decoder = EventDecoder()

    def feed(self, event_type: int, code: int, value: int):
        return self.decoder.feed_bytes(ev(event_type, code, value))

    def test_button_press_release_and_autorepeat(self) -> None:
        self.assertEqual(self.feed(EV_KEY, BTN_A, 1), [ButtonEvent("A", True)])
        self.assertEqual(self.feed(EV_KEY, BTN_A, 2), [])
        self.assertEqual(self.feed(EV_KEY, BTN_A, 0), [ButtonEvent("A", False)])
        self.assertEqual(self.feed(EV_KEY, BTN_A, 0), [])
        self.assertEqual(self.feed(EV_KEY, BTN_B, 1), [ButtonEvent("B", True)])

    def test_unknown_key_is_ignored(self) -> None:
        self.assertEqual(self.feed(EV_KEY, 0x13F, 1), [])
        self.assertEqual(self.feed(EV_KEY, 30, 1), [])

    def test_stick_dpad_left_right_up_down(self) -> None:
        self.assertEqual(self.feed(EV_ABS, ABS_X, 0), [DirectionEvent("left", True)])
        self.assertEqual(self.feed(EV_ABS, ABS_X, 0), [])
        self.assertEqual(self.feed(EV_ABS, ABS_X, 127), [DirectionEvent("left", False)])
        self.assertEqual(self.feed(EV_ABS, ABS_X, 255), [DirectionEvent("right", True)])
        self.assertEqual(
            self.feed(EV_ABS, ABS_X, 127), [DirectionEvent("right", False)]
        )
        self.assertEqual(self.feed(EV_ABS, ABS_Y, 0), [DirectionEvent("up", True)])
        self.assertEqual(self.feed(EV_ABS, ABS_Y, 127), [DirectionEvent("up", False)])
        self.assertEqual(self.feed(EV_ABS, ABS_Y, 255), [DirectionEvent("down", True)])
        self.assertEqual(self.feed(EV_ABS, ABS_Y, 127), [DirectionEvent("down", False)])

    def test_thresholds_ignore_small_axis_noise(self) -> None:
        self.assertEqual(self.feed(EV_ABS, ABS_X, 100), [])
        self.assertEqual(self.feed(EV_ABS, ABS_X, 155), [])
        self.assertEqual(self.feed(EV_ABS, ABS_X, 160), [DirectionEvent("right", True)])

    def test_hat_dpad(self) -> None:
        self.assertEqual(
            self.feed(EV_ABS, ABS_HAT0X, -1), [DirectionEvent("left", True)]
        )
        self.assertEqual(
            self.feed(EV_ABS, ABS_HAT0X, 0), [DirectionEvent("left", False)]
        )
        self.assertEqual(
            self.feed(EV_ABS, ABS_HAT0X, 1), [DirectionEvent("right", True)]
        )
        self.assertEqual(
            self.feed(EV_ABS, ABS_HAT0X, 0), [DirectionEvent("right", False)]
        )
        self.assertEqual(self.feed(EV_ABS, ABS_HAT0Y, -1), [DirectionEvent("up", True)])
        self.assertEqual(self.feed(EV_ABS, ABS_HAT0Y, 0), [DirectionEvent("up", False)])
        self.assertEqual(
            self.feed(EV_ABS, ABS_HAT0Y, 1), [DirectionEvent("down", True)]
        )
        self.assertEqual(
            self.feed(EV_ABS, ABS_HAT0Y, 0), [DirectionEvent("down", False)]
        )

    def test_stick_and_hat_sources_merge_without_duplicate_edges(self) -> None:
        self.assertEqual(self.feed(EV_ABS, ABS_X, 0), [DirectionEvent("left", True)])
        self.assertEqual(self.feed(EV_ABS, ABS_HAT0X, -1), [])
        self.assertEqual(self.feed(EV_ABS, ABS_X, 127), [])
        self.assertEqual(
            self.feed(EV_ABS, ABS_HAT0X, 0), [DirectionEvent("left", False)]
        )

    def test_diagonal_press_and_release(self) -> None:
        self.assertEqual(self.feed(EV_ABS, ABS_X, 0), [DirectionEvent("left", True)])
        self.assertEqual(self.feed(EV_ABS, ABS_Y, 0), [DirectionEvent("up", True)])
        self.assertEqual(self.feed(EV_ABS, ABS_X, 127), [DirectionEvent("left", False)])
        self.assertEqual(self.feed(EV_ABS, ABS_Y, 127), [DirectionEvent("up", False)])

    def test_partial_packets_are_buffered(self) -> None:
        raw = ev(EV_KEY, BTN_A, 1) + ev(EV_KEY, BTN_A, 0)
        self.assertEqual(self.decoder.feed_bytes(raw[:10]), [])
        self.assertEqual(
            self.decoder.feed_bytes(raw[10:]),
            [ButtonEvent("A", True), ButtonEvent("A", False)],
        )
        self.assertEqual(self.decoder.feed_bytes(raw[3:]), [])
        self.assertEqual(self.decoder.feed_bytes(b""), [])


class DeviceFinderTests(unittest.TestCase):
    def _make_device(
        self, root: Path, event: str, name: str, vendor: str, product: str
    ) -> None:
        dev = root / "sys" / event / "device"
        (dev / "id").mkdir(parents=True)
        (dev / "name").write_text(name + "\n", encoding="utf-8")
        (dev / "id" / "vendor").write_text(vendor + "\n", encoding="utf-8")
        (dev / "id" / "product").write_text(product + "\n", encoding="utf-8")

    def test_finds_matching_device_and_builds_dev_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_device(base, "event7", "8BitDo Micro gamepad", "2dc8", "9020")
            info = find_micro_device(
                sysfs_root=base / "sys",
                dev_root=base / "dev",
            )
            self.assertIsNotNone(info)
            assert info is not None
            self.assertEqual(info.path, str(base / "dev" / "event7"))
            self.assertEqual(info.vendor, "2dc8")
            self.assertEqual(info.product, "9020")

    def test_ignores_keyboard_mode_and_other_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_device(base, "event1", "8BitDo Micro gamepad", "2dc8", "9021")
            self._make_device(base, "event2", "Other gamepad", "2dc8", "9020")
            self.assertIsNone(
                find_micro_device(sysfs_root=base / "sys", dev_root=base / "dev")
            )

    def test_accepts_uppercase_hex_and_sorts_event_numbers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_device(base, "event10", "8BitDo Micro gamepad", "2DC8", "9020")
            self._make_device(
                base, "event2", "8BitDo Micro gamepad E2E", "2dc8", "9020"
            )
            info = find_micro_device(
                sysfs_root=base / "sys",
                dev_root=base / "dev",
                device_name="8BitDo Micro gamepad E2E",
            )
            assert info is not None
            self.assertEqual(info.path, str(base / "dev" / "event2"))


if __name__ == "__main__":
    unittest.main()
