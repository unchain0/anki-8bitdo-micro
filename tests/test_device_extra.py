# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.device import (  # noqa: E402
    BTN_A,
    EV_ABS,
    EV_KEY,
    ButtonEvent,
    EventDecoder,
    find_micro_device,
)


class DeviceEdgeTests(unittest.TestCase):
    def test_missing_sysfs_root_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist"
            self.assertIsNone(find_micro_device(sysfs_root=missing))

    def test_invalid_event_name_and_unreadable_device(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root / "eventX" / "device"
            device.mkdir(parents=True)
            self.assertIsNone(
                find_micro_device(
                    sysfs_root=root,
                    dev_root=root / "dev",
                    device_name="8BitDo Micro gamepad",
                )
            )

    def test_unknown_absolute_event_and_reset(self) -> None:
        decoder = EventDecoder()
        self.assertEqual(decoder.feed_event(EV_ABS, 999, 0), [])
        self.assertEqual(decoder.feed_event(EV_KEY, BTN_A, 1), [ButtonEvent("A", True)])
        decoder.reset()
        self.assertEqual(decoder.feed_event(EV_KEY, BTN_A, 1), [ButtonEvent("A", True)])


if __name__ == "__main__":
    unittest.main()
