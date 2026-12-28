# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: BLE001, S102
from __future__ import annotations

import atexit
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import TypedDict

from aqt import mw
from aqt.qt import QTimer
from PyQt6.QtWidgets import QApplication

STATUS_PATH = Path(os.environ.get("ANKI_E2E_STATUS", "/tmp/anki_8bitdo_e2e_status.json"))
CMD_PATH = Path(os.environ.get("ANKI_E2E_CMD", "/tmp/anki_8bitdo_e2e_cmd.py"))
RESULT_PATH = Path(os.environ.get("ANKI_E2E_RESULT", "/tmp/anki_8bitdo_e2e_result.txt"))
ERR_PATH = Path(os.environ.get("ANKI_E2E_ERR", "/tmp/anki_8bitdo_e2e_err.txt"))
COVERAGE_PATH = os.environ.get("ANKI_E2E_COVERAGE", "")


class _State(TypedDict):
    mtime: float
    scroll: float | None
    ticks: int
    coverage_dirty: bool


_state: _State = {
    "mtime": 0.0,
    "scroll": None,
    "ticks": 0,
    "coverage_dirty": False,
}
_coverage: dict[str, set[int]] = {}
_trace_enabled = bool(COVERAGE_PATH)


def _trace(frame, event, _arg):
    if event == "line":
        filename = frame.f_code.co_filename
        if "/anki_8bitdo_micro/" in filename:
            _coverage.setdefault(Path(filename).name, set()).add(frame.f_lineno)
            _state["coverage_dirty"] = True
    return _trace


def _flush_coverage() -> None:
    if not COVERAGE_PATH:
        return
    payload = {name: sorted(lines) for name, lines in _coverage.items()}
    temp = Path(COVERAGE_PATH + ".tmp")
    temp.write_text(json.dumps(payload))
    temp.replace(COVERAGE_PATH)
    _state["coverage_dirty"] = False


def _runtime():
    mod = sys.modules.get("anki_8bitdo_micro")
    return getattr(mod, "_runtime", None)


def _find_window(name: str):
    if name == "AnkiQt":
        return mw
    return next(
        (
            window
            for window in QApplication.topLevelWidgets()
            if window.isVisible() and type(window).__name__ == name
        ),
        None,
    )


def _activate_window(name: str) -> bool:
    target = _find_window(name)
    if target is None:
        return False
    QApplication.setActiveWindow(target)
    target.activateWindow()
    target.raise_()
    return bool(target.isActiveWindow())


def _browser_row(browser) -> int | None:
    try:
        view = browser.table._view
        idx = view.currentIndex()
        return int(idx.row()) if idx.isValid() else None
    except Exception:
        return None


def _browser_window(active):
    if active is not None and type(active).__name__ == "Browser":
        return active
    return None


def _runtime_fields(runtime) -> dict[str, object]:
    if runtime is None:
        return {"connected": False, "device": None, "anchor": None}
    return {
        "connected": bool(getattr(runtime, "_connected", False)),
        "device": getattr(getattr(runtime, "_device", None), "path", None),
        "anchor": getattr(runtime, "_deck_anchor", None),
    }


def _collection_fields() -> dict[str, object]:
    col = mw.col
    if col is None:
        return {"deck": None, "did": None, "cards": None}
    return {
        "deck": col.decks.current().get("name"),
        "did": col.decks.get_current_id(),
        "cards": col.card_count(),
    }


def _card_fields(card) -> dict[str, object]:
    if card is None:
        return {"card_id": None, "question": None, "answer": None}
    return {
        "card_id": card.id,
        "question": card.question(),
        "answer": card.answer(),
    }


def _browser_fields(browser) -> dict[str, object]:
    if browser is None:
        return {
            "browser_row": None,
            "browser_rows": None,
            "browser_filter": None,
            "browser_has_preview": False,
        }
    return {
        "browser_row": _browser_row(browser),
        "browser_rows": browser.table.len(),
        "browser_filter": browser.current_search(),
        "browser_has_preview": getattr(browser, "_previewer", None) is not None,
    }


def _window_fields(active, modal) -> dict[str, object]:
    return {
        "active_window": type(active).__name__ if active else None,
        "active_title": active.windowTitle() if active else None,
        "modal": type(modal).__name__ if modal else None,
    }


def _snap() -> None:
    runtime = _runtime()
    modal = QApplication.activeModalWidget()
    active = runtime._active_window() if runtime is not None else None
    browser = _browser_window(active)
    reviewer = getattr(mw, "reviewer", None)
    card = getattr(reviewer, "card", None)
    data: dict[str, object] = {
        "ts": time.time(),
        "state": getattr(mw, "state", None),
        "review": getattr(reviewer, "state", None),
        "visible": bool(mw.isVisible()),
        "active": bool(mw.isActiveWindow()),
        "scroll": _state["scroll"],
    }
    data.update(_runtime_fields(runtime))
    data.update(_collection_fields())
    data.update(_card_fields(card))
    data.update(_window_fields(active, modal))
    data.update(_browser_fields(browser))
    temp = STATUS_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False))
    temp.replace(STATUS_PATH)


def _request_scroll() -> None:
    if mw.state == "review":
        mw.web.page().runJavaScript(
            "window.scrollY",
            lambda value: _state.__setitem__("scroll", value),
        )


def _exec_control(code: str, runtime) -> None:
    exec(
        compile(code, str(CMD_PATH), "exec"),
        {
            "mw": mw,
            "runtime": runtime,
            "json": json,
            "time": time,
            "Path": Path,
            "flush_coverage": _flush_coverage,
            "activate_window": _activate_window,
        },
    )


def _run_control_file(runtime) -> None:
    if not CMD_PATH.exists():
        return
    mtime = CMD_PATH.stat().st_mtime_ns
    if mtime == _state["mtime"]:
        return
    _state["mtime"] = mtime
    code = CMD_PATH.read_text()
    if not code.strip():
        return
    try:
        _exec_control(code, runtime)
        RESULT_PATH.write_text("OK " + str(time.time()))
    except Exception:
        RESULT_PATH.write_text(traceback.format_exc())


def _maybe_flush_coverage() -> None:
    if _trace_enabled and _state["ticks"] % 10 == 0 and _state["coverage_dirty"]:
        _flush_coverage()


def _tick() -> None:
    _state["ticks"] += 1
    try:
        _snap()
        _request_scroll()
        _run_control_file(_runtime())
        _maybe_flush_coverage()
    except Exception:
        ERR_PATH.write_text(traceback.format_exc())
    QTimer.singleShot(150, _tick)


if _trace_enabled:
    atexit.register(_flush_coverage)
    sys.settrace(_trace)

QTimer.singleShot(1000, _tick)
