# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anki add-on package for the 8BitDo Micro controller."""

from __future__ import annotations

try:
    from aqt import mw as _mw
except ImportError:
    _mw = None

_runtime: object | None = None

if _mw is not None:
    from .controller import ControllerRuntime

    _runtime = ControllerRuntime()
