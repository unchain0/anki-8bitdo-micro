# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.backends.gamepad_state import (  # noqa: E402
    BUTTON_USAGE_NAMES,
    BUTTON_USAGE_PAGE,
    GENERIC_DESKTOP_PAGE,
    HAT_USAGE,
    GamepadState,
    HidStateTracker,
    StateDecoder,
    WinmmValues,
    axis_direction,
    axis_thresholds,
    buttons_from_mask,
    directions_for_axis,
    hat_directions,
    pov_directions,
    winmm_state,
)
from anki_8bitdo_micro.device import ButtonEvent, DirectionEvent  # noqa: E402


class StateDecoderTests(unittest.TestCase):
    def test_button_edges_and_repeats(self) -> None:
        decoder = StateDecoder()
        state = GamepadState(frozenset({"A"}), frozenset())
        self.assertEqual(decoder.feed(state), [ButtonEvent("A", True)])
        self.assertEqual(decoder.feed(state), [])
        self.assertEqual(
            decoder.feed(GamepadState(frozenset(), frozenset())),
            [ButtonEvent("A", False)],
        )

    def test_direction_edges_and_diagonals(self) -> None:
        decoder = StateDecoder()
        state = GamepadState(frozenset(), frozenset({"up", "left"}))
        self.assertEqual(
            decoder.feed(state),
            [DirectionEvent("up", True), DirectionEvent("left", True)],
        )
        self.assertEqual(
            decoder.feed(GamepadState(frozenset(), frozenset({"up"}))),
            [DirectionEvent("left", False)],
        )
        decoder.reset()
        self.assertEqual(decoder.feed(GamepadState(frozenset(), frozenset())), [])
        self.assertEqual(
            decoder.feed(state),
            [DirectionEvent("up", True), DirectionEvent("left", True)],
        )


class ButtonMappingTests(unittest.TestCase):
    def test_all_known_buttons_and_unused_bits(self) -> None:
        mask = sum(1 << (usage - 1) for usage in BUTTON_USAGE_NAMES)
        self.assertEqual(
            buttons_from_mask(mask),
            frozenset(BUTTON_USAGE_NAMES.values()),
        )
        self.assertEqual(buttons_from_mask((1 << 2) | (1 << 5)), frozenset())

    def test_face_and_shoulder_bits(self) -> None:
        self.assertEqual(buttons_from_mask(1 << 0), frozenset({"A"}))
        self.assertEqual(buttons_from_mask(1 << 1), frozenset({"B"}))
        self.assertEqual(buttons_from_mask(1 << 3), frozenset({"X"}))
        self.assertEqual(buttons_from_mask(1 << 4), frozenset({"Y"}))
        self.assertEqual(buttons_from_mask(1 << 6), frozenset({"L1"}))
        self.assertEqual(buttons_from_mask(1 << 12), frozenset({"home"}))


class WinmmStateTests(unittest.TestCase):
    def test_axis_pairs_and_deadzone(self) -> None:
        center = 32767
        left = winmm_state(WinmmValues(0, 0, center, center, center))
        self.assertEqual(left.directions, frozenset({"left"}))
        up = winmm_state(WinmmValues(0, center, 0, center, center))
        self.assertEqual(up.directions, frozenset({"up"}))
        right_stick = winmm_state(WinmmValues(0, center, center, 65535, center))
        self.assertEqual(right_stick.directions, frozenset({"right"}))
        neutral = winmm_state(WinmmValues(0, center, center, center, center))
        self.assertEqual(neutral.directions, frozenset())
        self.assertEqual(
            winmm_state(WinmmValues(0, 24577, 32767, 32767, 32767)).directions,
            frozenset(),
        )

    def test_pov_angles(self) -> None:
        self.assertEqual(pov_directions(0), frozenset({"up"}))
        self.assertEqual(pov_directions(4500), frozenset({"up", "right"}))
        self.assertEqual(pov_directions(9000), frozenset({"right"}))
        self.assertEqual(pov_directions(18000), frozenset({"down"}))
        self.assertEqual(pov_directions(27000), frozenset({"left"}))
        self.assertEqual(pov_directions(65535), frozenset())
        self.assertEqual(pov_directions(40000), frozenset())
        self.assertEqual(
            winmm_state(WinmmValues(0, 32767, 32767, 32767, 32767, 18000)).directions,
            frozenset({"down"}),
        )

    def test_axis_thresholds_and_directions(self) -> None:
        self.assertEqual(axis_thresholds(5, 5), (0, 0))
        self.assertEqual(directions_for_axis(-1, -1), frozenset({"up", "left"}))
        self.assertEqual(directions_for_axis(1, 1), frozenset({"down", "right"}))
        self.assertEqual(directions_for_axis(0, 0), frozenset())
        self.assertEqual(axis_direction(0, 10, 20), -1)
        self.assertEqual(axis_direction(15, 10, 20), 0)
        self.assertEqual(axis_direction(20, 10, 20), 1)

    def test_hat_directions(self) -> None:
        self.assertEqual(hat_directions(0, 7), frozenset({"up"}))
        self.assertEqual(hat_directions(1, 7), frozenset({"up", "right"}))
        self.assertEqual(hat_directions(4, 7), frozenset({"down"}))
        self.assertEqual(hat_directions(8, 7), frozenset())
        self.assertEqual(hat_directions(2, 3), frozenset({"down"}))
        self.assertEqual(hat_directions(7, 3), frozenset())


class HidStateTrackerTests(unittest.TestCase):
    def test_button_usages_map_and_ignore_unused(self) -> None:
        tracker = HidStateTracker()
        state = tracker.update(BUTTON_USAGE_PAGE, 1, 1, 0, 1)
        self.assertEqual(state.buttons, frozenset({"A"}))
        state = tracker.update(BUTTON_USAGE_PAGE, 4, 1, 0, 1)
        self.assertEqual(state.buttons, frozenset({"A", "X"}))
        state = tracker.update(BUTTON_USAGE_PAGE, 3, 1, 0, 1)
        self.assertEqual(state.buttons, frozenset({"A", "X"}))
        state = tracker.update(BUTTON_USAGE_PAGE, 1, 0, 0, 1)
        self.assertEqual(state.buttons, frozenset({"X"}))

    def test_stick_axes_and_hat_merge(self) -> None:
        tracker = HidStateTracker()
        tracker.update(GENERIC_DESKTOP_PAGE, 0x30, -127, -127, 127)
        tracker.update(GENERIC_DESKTOP_PAGE, 0x31, 0, -127, 127)
        self.assertEqual(tracker.snapshot().directions, frozenset({"left"}))
        state = tracker.update(GENERIC_DESKTOP_PAGE, HAT_USAGE, 1, 0, 7)
        self.assertEqual(state.directions, frozenset({"up", "left", "right"}))
        state = tracker.update(GENERIC_DESKTOP_PAGE, 0x30, 0, -127, 127)
        self.assertEqual(state.directions, frozenset({"up", "right"}))
        tracker.update(GENERIC_DESKTOP_PAGE, HAT_USAGE, 8, 0, 7)
        state = tracker.update(GENERIC_DESKTOP_PAGE, 0x32, 127, -127, 127)
        self.assertEqual(state.directions, frozenset({"right"}))

    def test_right_stick_and_unknown_elements(self) -> None:
        tracker = HidStateTracker()
        tracker.update(GENERIC_DESKTOP_PAGE, 0x32, 255, 0, 255)
        tracker.update(GENERIC_DESKTOP_PAGE, 0x35, 128, 0, 255)
        self.assertEqual(tracker.snapshot().directions, frozenset({"right"}))
        state = tracker.update(0x0C, 0x30, 5, 0, 10)
        self.assertEqual(state.directions, frozenset({"right"}))


if __name__ == "__main__":
    unittest.main()
