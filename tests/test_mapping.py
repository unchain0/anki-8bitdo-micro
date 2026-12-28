# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.controller import ease_for_grade  # noqa: E402
from anki_8bitdo_micro.deck_ui import deck_action_js  # noqa: E402


class GradeMappingTests(unittest.TestCase):
    def test_four_button_mode(self) -> None:
        self.assertEqual(
            {
                name: ease_for_grade(name, 4)
                for name in ("again", "hard", "good", "easy")
            },
            {"again": 1, "hard": 2, "good": 3, "easy": 4},
        )

    def test_three_button_mode_has_no_hard_grade(self) -> None:
        self.assertEqual(ease_for_grade("again", 3), 1)
        self.assertEqual(ease_for_grade("hard", 3), 2)
        self.assertEqual(ease_for_grade("good", 3), 2)
        self.assertEqual(ease_for_grade("easy", 3), 3)

    def test_two_button_mode_maps_everything_to_again_or_good(self) -> None:
        self.assertEqual(ease_for_grade("again", 2), 1)
        self.assertEqual(ease_for_grade("hard", 2), 2)
        self.assertEqual(ease_for_grade("good", 2), 2)
        self.assertEqual(ease_for_grade("easy", 2), 2)


class DeckScriptTests(unittest.TestCase):
    def test_script_serializes_action_and_anchor_safely(self) -> None:
        js = deck_action_js("ensure", 123)
        self.assertIn('const action = "ensure";', js)
        self.assertIn('const anchor = "123";', js)
        quoted = deck_action_js("'</script>", None)
        self.assertNotIn("</script>", quoted)
        self.assertIn("const anchor = null;", quoted)


if __name__ == "__main__":
    unittest.main()
