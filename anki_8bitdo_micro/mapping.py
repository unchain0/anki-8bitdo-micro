# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure controller mapping helpers shared by the runtime and tests."""

from __future__ import annotations

from typing import Literal

Grade = Literal["again", "hard", "good", "easy"]
Ease = Literal[1, 2, 3, 4]

GRADE_BY_BUTTON: dict[str, Grade] = {
    "A": "good",
    "B": "again",
    "X": "easy",
    "Y": "hard",
}
QUESTION_BUTTONS = frozenset(GRADE_BY_BUTTON)

_EASE_TABLES: dict[int, dict[str, Ease]] = {
    2: {"again": 1, "hard": 2, "good": 2, "easy": 2},
    3: {"again": 1, "hard": 2, "good": 2, "easy": 3},
    4: {"again": 1, "hard": 2, "good": 3, "easy": 4},
}


def ease_for_grade(grade: str, button_count: int) -> Ease:
    """Map a named grade to the ease supported by the current deck mode."""
    mode = min(max(button_count, 2), 4)
    return _EASE_TABLES[mode][grade]
