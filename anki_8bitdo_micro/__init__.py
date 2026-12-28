# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from aqt import mw

_runtime = None

if mw is not None:
    from .controller import ControllerRuntime

    _runtime = ControllerRuntime()
