# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: F821, BLE001, S102
from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

from aqt.qt import QTimer
from PyQt6.QtWidgets import QApplication

OUT = Path("/tmp/mini_status.json")
CTL = Path("/tmp/mini_cmd.py")
RESULT = Path("/tmp/mini_cmd_result.txt")
ERR = Path("/tmp/mini_agent_err.txt")
_state = {"mtime": 0.0, "scroll": None}


def _browser_row(browser) -> int | None:
    try:
        view = browser.table._view
        idx = view.currentIndex()
        return int(idx.row()) if idx.isValid() else None
    except Exception:
        return None


def _snap() -> None:
    mod = sys.modules.get("anki_8bitdo_micro")
    runtime = getattr(mod, "_runtime", None)
    modal = QApplication.activeModalWidget()
    active = runtime._active_window() if runtime is not None else None
    browser = (
        active if active is not None and type(active).__name__ == "Browser" else None
    )
    r = getattr(mw, "reviewer", None)
    card = getattr(r, "card", None)
    data = {
        "ts": time.time(),
        "connected": bool(getattr(runtime, "_connected", False)),
        "device": getattr(getattr(runtime, "_device", None), "path", None),
        "anchor": getattr(runtime, "_deck_anchor", None),
        "state": getattr(mw, "state", None),
        "review": getattr(r, "state", None),
        "deck": mw.col.decks.current().get("name") if mw.col else None,
        "did": mw.col.decks.get_current_id() if mw.col else None,
        "card_id": getattr(card, "id", None),
        "question": card.question() if card else None,
        "answer": card.answer() if card else None,
        "cards": mw.col.card_count() if mw.col else None,
        "visible": bool(mw.isVisible()),
        "active": bool(mw.isActiveWindow()),
        "active_window": type(active).__name__ if active else None,
        "active_title": active.windowTitle() if active else None,
        "modal": type(modal).__name__ if modal else None,
        "scroll": _state["scroll"],
        "browser_row": _browser_row(browser),
        "browser_rows": browser.table.len() if browser is not None else None,
        "browser_filter": browser.current_search() if browser is not None else None,
        "browser_has_preview": bool(
            browser is not None and getattr(browser, "_previewer", None) is not None
        ),
    }
    temp = OUT.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False))
    temp.replace(OUT)


def _tick() -> None:
    try:
        _snap()
        if mw.state == "review":
            mw.web.page().runJavaScript(
                "window.scrollY",
                lambda value: _state.__setitem__("scroll", value),
            )
        if CTL.exists():
            mtime = CTL.stat().st_mtime_ns
            if mtime != _state["mtime"]:
                _state["mtime"] = mtime
                code = CTL.read_text()
                if code.strip():
                    try:
                        mod = sys.modules.get("anki_8bitdo_micro")
                        runtime = getattr(mod, "_runtime", None)
                        exec(
                            compile(code, str(CTL), "exec"),
                            {
                                "mw": mw,
                                "runtime": runtime,
                                "json": json,
                                "time": time,
                                "Path": Path,
                            },
                        )
                        RESULT.write_text("OK " + str(time.time()))
                    except Exception:
                        RESULT.write_text(traceback.format_exc())
    except Exception:
        ERR.write_text(traceback.format_exc())
    QTimer.singleShot(150, _tick)


QTimer.singleShot(1000, _tick)
