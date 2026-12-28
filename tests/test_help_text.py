# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.help_text import status_html  # noqa: E402


class StatusHtmlTests(unittest.TestCase):
    def test_connected_status(self) -> None:
        html = status_html(
            connected=True,
            device_path="/dev/input/event0",
            vendor="2dc8",
            product="9020",
            last_error="",
        )
        self.assertIn("Connected on /dev/input/event0", html)

    def test_disconnected_status_with_error(self) -> None:
        html = status_html(
            connected=False,
            device_path=None,
            vendor="2dc8",
            product="9020",
            last_error="permission denied",
        )
        self.assertIn("Disconnected.", html)
        self.assertIn("permission denied", html)


if __name__ == "__main__":
    unittest.main()
