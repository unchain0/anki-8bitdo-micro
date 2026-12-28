# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anki runtime that maps 8BitDo Micro input to Anki actions."""

from __future__ import annotations

import json
import os
import sys
import traceback
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, cast

from aqt import gui_hooks, mw
from aqt.browser.browser import Browser
from aqt.deckoptions import display_options_for_deck_id
from aqt.qt import QAction, qconnect
from aqt.utils import tooltip
from PyQt6.QtCore import QObject, QSocketNotifier, Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .backends import (
    DeviceConnectionError,
    DeviceDisconnectedError,
    InputBackend,
    InputHandle,
    create_backend,
)
from .deck_ui import deck_action_js
from .device import ButtonEvent, DeviceInfo, DirectionEvent
from .help_text import status_html
from .mapping import GRADE_BY_BUTTON, QUESTION_BUTTONS, ease_for_grade

if TYPE_CHECKING:
    from collections.abc import Callable

    from anki.cards import Card
    from anki.decks import DeckId
    from PyQt6 import sip
    from PyQt6.QtWebEngineCore import QWebEnginePage

_MISSING_WINDOW_ERROR = "8BitDo Micro controller requires a running Anki window"
if mw is None:
    raise RuntimeError(_MISSING_WINDOW_ERROR)
MAIN_WINDOW = mw

DEFAULT_CONFIG = {
    "device_name": "8BitDo Micro gamepad",
    "vendor_id": "2dc8",
    "product_id": "9020",
    "show_connection_tooltip": True,
    "scroll_step": 220,
    "repeat_delay_ms": 380,
    "repeat_interval_ms": 95,
}

_KEY_CLICK = cast(
    "Callable[[QWidget, Qt.Key], None]",
    QTest.keyClick,
)

_UP = "up"
_DOWN = "down"
_LEFT = "left"
_RIGHT = "right"
_PREVIEW_CLOSE_BUTTONS = frozenset({"A", "B", "minus", "L2"})
_REFRESH_DECK_ACTIONS = frozenset({"toggle", "collapse", "expand"})
_SCAN_INTERVAL_MS = 1000
_POLL_INTERVAL_MS = 16
_DECK_RETRY_DELAY_MS = 220
_DECK_REFRESH_DELAY_MS = 260
_STARTUP_DECK_DELAY_MS = 150
_STATE_CHANGE_DECK_DELAY_MS = 120
_RENDER_DECK_DELAY_MS = 60
_DECK_START_RETRIES = 7
_DECK_CHANGE_RETRIES = 6
_DECK_RENDER_RETRIES = 5

_SIMPLE_STATES = {
    "deckBrowser": "deckbrowser",
    "overview": "overview",
}
_POPUP_KEYS = {
    _UP: Qt.Key.Key_Up,
    _DOWN: Qt.Key.Key_Down,
    _LEFT: Qt.Key.Key_Up,
    _RIGHT: Qt.Key.Key_Down,
}
_ITEM_KEYS = {
    _UP: Qt.Key.Key_Up,
    _DOWN: Qt.Key.Key_Down,
    _LEFT: Qt.Key.Key_Left,
    _RIGHT: Qt.Key.Key_Right,
}
_BROWSER_DELTAS = {_UP: -1, _DOWN: 1, _LEFT: -10, _RIGHT: 10}
_BROWSER_KEYS = {
    -1: Qt.Key.Key_Up,
    1: Qt.Key.Key_Down,
    -10: Qt.Key.Key_PageUp,
    10: Qt.Key.Key_PageDown,
}
_DECK_BUTTON_METHODS = {
    "A": "_deck_open",
    "B": "_deck_toggle",
    "X": "_open_browser",
    "Y": "_open_stats",
    "L1": "_undo",
    "R1": "_redo",
    "L2": "_sync",
    "R2": "_toggle_fullscreen",
    "minus": "_deck_options",
    "plus": "_sync",
    "home": "_refresh_deck_selection",
}
_OVERVIEW_BUTTON_METHODS = {
    "A": "_study_now",
    "B": "_go_decks",
    "X": "_open_browser",
    "Y": "_open_stats",
    "L1": "_undo",
    "R1": "_redo",
    "L2": "_sync",
    "R2": "_deck_options",
    "minus": "_go_decks",
    "plus": "_sync",
    "home": "_go_decks",
}
_REVIEW_BUTTON_METHODS = {
    "L1": "_undo",
    "R1": "_card_info",
    "L2": "_replay_audio",
    "R2": "_toggle_io_masks",
    "minus": "_back_to_overview",
    "B": "_back_to_overview",
    "plus": "_sync",
    "home": "_go_decks",
}
_BROWSER_BUTTON_METHODS = {
    "A": ("_browser_toggle_preview", True),
    "B": ("_browser_close", True),
    "X": ("_open_add", False),
    "Y": ("_open_stats", False),
    "L1": ("_browser_undo", True),
    "R1": ("_browser_redo", True),
    "L2": ("_sync", False),
    "R2": ("_browser_fullscreen", True),
    "minus": ("_browser_close", True),
    "plus": ("_sync", False),
    "home": ("_focus_main", False),
}
_DIALOG_BUTTON_METHODS = {
    "A": ("_dialog_activate", True),
    "B": ("_dialog_escape", True),
    "X": ("_dialog_focus_next", True),
    "Y": ("_dialog_focus_previous", True),
    "L1": ("_dialog_focus_previous", True),
    "L2": ("_dialog_escape", True),
    "R1": ("_dialog_focus_next", True),
    "R2": ("_dialog_activate", True),
    "minus": ("_dialog_escape", True),
    "plus": ("_dialog_activate", True),
    "home": ("_focus_main", False),
}


def _clamp_int(value: object, default: int, low: int, high: int) -> int:
    try:
        parsed = int(str(value))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


class ControllerRuntime(QObject):
    """Qt runtime that reads evdev and dispatches actions into Anki."""

    def __init__(self) -> None:
        """Initialize runtime state, timers, menu action, and hooks."""
        super().__init__()
        self.mw = MAIN_WINDOW
        self._config = self._load_config()
        self._backend: InputBackend = create_backend()
        self._handle: InputHandle | None = None
        self._notifier: QSocketNotifier | None = None
        self._device: DeviceInfo | None = None
        self._connected = False
        self._started = False
        self._last_open_error = ""
        self._deck_anchor: int | None = None
        self._anchor_seq = 0
        self._directions_down: set[str] = set()
        self._repeat_direction: str | None = None
        self._repeat_kind: str | None = None

        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(_SCAN_INTERVAL_MS)
        self._scan_timer.timeout.connect(self._scan)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(_POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self._poll_device)

        self._repeat_delay_timer = QTimer(self)
        self._repeat_delay_timer.setSingleShot(True)
        self._repeat_delay_timer.timeout.connect(self._begin_repeat)

        self._repeat_timer = QTimer(self)
        self._repeat_timer.timeout.connect(self._repeat_tick)

        self._menu_action = QAction("8BitDo Micro: status and controls", self.mw)
        qconnect(self._menu_action.triggered, self.show_status)
        self.mw.form.menuTools.addAction(self._menu_action)

        gui_hooks.profile_did_open.append(self.start)
        gui_hooks.profile_will_close.append(self.stop)
        gui_hooks.state_did_change.append(self._on_state_change)
        gui_hooks.deck_browser_did_render.append(self._on_deck_browser_render)
        if self.mw.col is not None:
            QTimer.singleShot(0, self.start)

    def _load_config(self) -> dict[str, object]:
        config: dict[str, object] = dict(DEFAULT_CONFIG)
        try:
            loaded = self.mw.addonManager.getConfig(__name__) or {}
        except Exception:  # noqa: BLE001 - add-on manager may be unavailable during startup
            loaded = {}
        if isinstance(loaded, dict):
            config.update(loaded)
        env_name = os.environ.get("ANKI_8BITDO_DEVICE_NAME")
        if env_name:
            config["device_name"] = env_name
        config["scroll_step"] = _clamp_int(config.get("scroll_step"), 220, 40, 1200)
        config["repeat_delay_ms"] = _clamp_int(config.get("repeat_delay_ms"), 380, 80, 2000)
        config["repeat_interval_ms"] = _clamp_int(config.get("repeat_interval_ms"), 95, 25, 1000)
        config["show_connection_tooltip"] = bool(config.get("show_connection_tooltip", True))
        return config

    def start(self) -> None:
        """Start scanning and selecting the current deck after profile open."""
        if self._started:
            return
        self._started = True
        self._scan_timer.start(_SCAN_INTERVAL_MS)
        self._scan()
        if self.mw.state == "deckBrowser":
            QTimer.singleShot(_STARTUP_DECK_DELAY_MS, self._refresh_deck_selection)

    def stop(self) -> None:
        """Stop timers, close the device, and invalidate deck callbacks."""
        if not self._started:
            return
        self._started = False
        self._anchor_seq += 1
        self._scan_timer.stop()
        self._stop_repeat()
        self._disconnect(silent=True)
        self._deck_anchor = None

    def _on_state_change(self, new_state: str, _old_state: str) -> None:
        self._stop_repeat()
        if new_state == "deckBrowser" and self._started:
            QTimer.singleShot(_STATE_CHANGE_DECK_DELAY_MS, self._refresh_deck_selection)

    def _on_deck_browser_render(self, *_args: object) -> None:
        if self._started:
            QTimer.singleShot(_RENDER_DECK_DELAY_MS, self._restore_deck_selection)

    def _scan(self) -> None:
        if not self._started:
            return
        if self._connected:
            self._check_existing_device()
            return
        info = self._discover_device()
        if info is not None:
            self._open_device(info)

    def _check_existing_device(self) -> None:
        handle = self._handle
        if handle is not None and handle.is_connected():
            return
        self._disconnect()

    def _discover_device(self) -> DeviceInfo | None:
        override = os.environ.get("ANKI_8BITDO_DEVICE")
        if override and self._backend.name == "linux":
            return self._override_device(override)
        return self._backend.find_device(
            device_name=str(self._config["device_name"]),
            vendor=str(self._config["vendor_id"]),
            product=str(self._config["product_id"]),
        )

    def _override_device(self, path: str) -> DeviceInfo | None:
        if not Path(path).exists():
            return None
        return DeviceInfo(
            path=path,
            name=os.environ.get("ANKI_8BITDO_DEVICE_NAME", str(self._config["device_name"])),
            vendor=str(self._config["vendor_id"]),
            product=str(self._config["product_id"]),
        )

    def _open_device(self, info: DeviceInfo) -> None:
        try:
            handle = self._backend.open_device(info)
        except (OSError, DeviceConnectionError) as exc:
            self._report_open_error(info.path, exc)
            return
        self._last_open_error = ""
        self._handle = handle
        self._device = info
        self._connected = True
        self._reset_input_state()
        self._deck_anchor = self._current_deck_id()
        fd = handle.file_descriptor()
        if fd is not None:
            self._notifier = QSocketNotifier(
                cast("sip.voidptr", fd), QSocketNotifier.Type.Read, self
            )
            self._notifier.activated.connect(self._on_readable)
        else:
            self._poll_timer.start(_POLL_INTERVAL_MS)
        if self._config["show_connection_tooltip"]:
            self._tooltip_safe("8BitDo Micro connected")

    def _report_open_error(self, path: str, error: object) -> None:
        message = f"{path}: {error}"
        if message != self._last_open_error:
            self._last_open_error = message
            sys.stderr.write(f"8BitDo Micro: cannot open {message}\n")

    def _disconnect(self, *, silent: bool = False) -> None:
        was_connected = self._connected
        self._close_transport()
        self._connected = False
        self._device = None
        self._reset_input_state()
        if was_connected and not silent:
            self._tooltip_safe("8BitDo Micro disconnected")

    def _close_transport(self) -> None:
        if self._notifier is not None:
            self._notifier.setEnabled(False)
            self._notifier.deleteLater()
            self._notifier = None
        self._poll_timer.stop()
        handle = self._handle
        self._handle = None
        if handle is not None:
            with suppress(Exception):
                handle.close()

    def _reset_input_state(self) -> None:
        self._directions_down.clear()
        self._stop_repeat()

    def _tooltip_safe(self, message: str) -> None:
        with suppress(Exception):
            tooltip(message, parent=self.mw)

    def _on_readable(self, *_args: object) -> None:
        self._poll_device()

    def _poll_device(self) -> None:
        handle = self._handle
        if handle is None:
            return
        try:
            events = handle.poll()
        except DeviceDisconnectedError:
            self._disconnect()
            return
        except Exception:  # noqa: BLE001 - backend boundary must not crash Anki
            traceback.print_exc()
            return
        for event in events:
            self._handle_event(event)

    def _handle_event(self, event: ButtonEvent | DirectionEvent) -> None:
        if isinstance(event, ButtonEvent):
            if event.pressed:
                self._stop_repeat()
                self._dispatch_safely(lambda: self._on_button_press(event.name))
            return
        if event.pressed:
            self._on_direction_press(event.name)
        else:
            self._on_direction_release(event.name)

    def _dispatch_safely(self, action: Callable[[], object]) -> object | None:
        try:
            return action()
        except Exception:  # noqa: BLE001 - input handler must not crash Anki
            traceback.print_exc()
            return None

    def _current_deck_id(self) -> int | None:
        col = self.mw.col
        if col is None:
            return None
        did = col.decks.get_current_id()
        if did is None:
            return None
        return int(did)

    @staticmethod
    def _is_active_visible(widget: QWidget) -> bool:
        return bool(widget.isVisible() and widget.isActiveWindow())

    def _active_popup_or_modal(self, app: QApplication) -> QWidget | None:
        popup = app.activePopupWidget()
        if popup is not None and popup.isVisible():
            return popup
        modal = app.activeModalWidget()
        if modal is not None and self._is_active_visible(modal):
            return modal
        return None

    def _active_top_levels(self, app: QApplication) -> list[QWidget]:
        return [window for window in app.topLevelWidgets() if self._is_active_visible(window)]

    def _pick_active_window(self, active: list[QWidget]) -> QWidget | None:
        for window in active:
            if window is not self.mw:
                return window
        if active:
            return active[0]
        if self._is_active_visible(self.mw):
            return self.mw
        return None

    def _active_window(self) -> QWidget | None:
        app = QApplication.instance()
        if app is None:
            return None
        # Qt on Wayland can report activeWindow() as None while isActiveWindow()
        # is true on the real top-level window.
        overlay = self._active_popup_or_modal(app)
        if overlay is not None:
            return overlay
        return self._pick_active_window(self._active_top_levels(app))

    def _active_popup(self) -> QWidget | None:
        app = QApplication.instance()
        if app is None:
            return None
        popup = app.activePopupWidget()
        if popup is not None and popup.isVisible():
            return popup
        return None

    def _active_context(self) -> tuple[str, object] | None:
        popup = self._active_popup()
        if popup is not None:
            return ("dialog", popup)
        window = self._active_window()
        if window is None:
            return None
        if not window.isVisible():
            return None
        if window is self.mw:
            return self._main_context()
        return self._other_window_context(window)

    def _main_context(self) -> tuple[str, object] | None:
        simple = _SIMPLE_STATES.get(self.mw.state)
        if simple is not None:
            return (simple, self.mw)
        return self._review_context()

    def _review_context(self) -> tuple[str, object] | None:
        if self.mw.state != "review":
            return None
        reviewer = self.mw.reviewer
        if reviewer is None:
            return None
        if reviewer.card is None:
            return None
        return ("review", reviewer.state)

    @staticmethod
    def _other_window_context(window: QWidget) -> tuple[str, object]:
        if isinstance(window, Browser):
            return ("browser", window)
        return ("dialog", window)

    def _on_button_press(self, name: str) -> None:
        context = self._active_context()
        if context is None:
            return
        kind, payload = context
        handlers: dict[str, Callable[[], None]] = {
            "deckbrowser": lambda: self._deck_button(name),
            "overview": lambda: self._overview_button(name),
            "review": lambda: self._review_button(name, str(payload)),
            "browser": lambda: self._browser_button(name, cast("Browser", payload)),
            "dialog": lambda: self._dialog_button(name, cast("QWidget", payload)),
        }
        handler = handlers.get(kind)
        if handler is not None:
            handler()

    def _call_button_method(self, mapping: dict[str, str], name: str) -> None:
        method_name = mapping.get(name)
        if method_name is None:
            return
        method = getattr(self, method_name)
        method()

    def _deck_button(self, name: str) -> None:
        self._call_button_method(_DECK_BUTTON_METHODS, name)

    def _overview_button(self, name: str) -> None:
        self._call_button_method(_OVERVIEW_BUTTON_METHODS, name)

    def _review_button(self, name: str, state: str) -> None:
        if name in QUESTION_BUTTONS:
            if state == "question":
                self._show_answer()
            elif state == "answer":
                self._grade(GRADE_BY_BUTTON[name])
            return
        self._call_button_method(_REVIEW_BUTTON_METHODS, name)

    def _browser_button(self, name: str, browser: Browser) -> None:
        entry = _BROWSER_BUTTON_METHODS.get(name)
        if entry is None:
            return
        method_name, takes_browser = entry
        method = getattr(self, method_name)
        if takes_browser:
            method(browser)
        else:
            method()

    def _dialog_button(self, name: str, window: QWidget) -> None:
        if self._handle_preview_button(name, window):
            return
        entry = _DIALOG_BUTTON_METHODS.get(name)
        if entry is None:
            return
        method_name, takes_window = entry
        method = getattr(self, method_name)
        if takes_window:
            method(window)
        else:
            method()

    @staticmethod
    def _handle_preview_button(name: str, window: QWidget) -> bool:
        if type(window).__name__ != "BrowserPreviewer":
            return False
        if name not in _PREVIEW_CLOSE_BUTTONS:
            return False
        window.close()
        return True

    def _deck_open(self) -> None:
        self._deck_eval("open")

    def _deck_toggle(self) -> None:
        self._deck_eval("toggle")

    def _deck_collapse(self) -> None:
        self._deck_eval("collapse")

    def _deck_expand(self) -> None:
        self._deck_eval("expand")

    def _deck_direction(self, direction: str, *, repeat: bool) -> bool:
        if direction in (_UP, _DOWN):
            self._deck_eval(direction)
            return True
        if not repeat:
            self._deck_eval("collapse" if direction == _LEFT else "expand")
        return False

    def _overview_direction(self, direction: str, *, repeat: bool) -> bool:
        if repeat:
            return False
        actions = {_RIGHT: self._study_now, _LEFT: self._go_decks}
        action = actions.get(direction)
        if action is not None:
            action()
        return False

    def _review_direction(self, direction: str, *, repeat: bool) -> bool:
        if direction in (_UP, _DOWN):
            step = int(str(self._config["scroll_step"]))
            self._scroll_review(-step if direction == _UP else step)
            return True
        if not repeat:
            actions = {_LEFT: self._undo, _RIGHT: self._redo}
            action = actions.get(direction)
            if action is not None:
                action()
        return False

    def _browser_direction(self, payload: object, direction: str) -> bool:
        delta = _BROWSER_DELTAS.get(direction)
        if delta is None:
            return False
        return self._browser_move(cast("Browser", payload), delta)

    def _dialog_direction_action(self, payload: object, direction: str) -> bool:
        self._dialog_direction(cast("QWidget", payload), direction)
        return True

    def _direction_action(self, direction: str, *, repeat: bool) -> bool:
        context = self._active_context()
        if context is None:
            return False
        kind, payload = context
        handlers: dict[str, Callable[[], bool]] = {
            "deckbrowser": lambda: self._deck_direction(direction, repeat=repeat),
            "overview": lambda: self._overview_direction(direction, repeat=repeat),
            "review": lambda: self._review_direction(direction, repeat=repeat),
            "browser": lambda: self._browser_direction(payload, direction),
            "dialog": lambda: self._dialog_direction_action(payload, direction),
        }
        handler = handlers.get(kind)
        if handler is None:
            return False
        return bool(handler())

    def _on_direction_press(self, name: str) -> None:
        self._directions_down.add(name)
        context = self._active_context()
        if context is None:
            return
        self._stop_repeat()
        repeatable = bool(self._dispatch_safely(lambda: self._direction_action(name, repeat=False)))
        if repeatable:
            self._repeat_direction = name
            self._repeat_kind = context[0]
            self._repeat_delay_timer.start(int(str(self._config["repeat_delay_ms"])))

    def _on_direction_release(self, name: str) -> None:
        self._directions_down.discard(name)
        if name == self._repeat_direction:
            self._stop_repeat()

    def _repeat_ready(self) -> bool:
        if self._repeat_direction is None:
            return False
        context = self._active_context()
        return context is not None and context[0] == self._repeat_kind

    def _run_repeat(self) -> bool:
        direction = self._repeat_direction
        if direction is None:
            return False
        return bool(self._dispatch_safely(lambda: self._direction_action(direction, repeat=True)))

    def _begin_repeat(self) -> None:
        if not self._repeat_ready():
            self._stop_repeat()
            return
        if self._run_repeat():
            self._repeat_timer.start(int(str(self._config["repeat_interval_ms"])))
        else:
            self._stop_repeat()

    def _repeat_tick(self) -> None:
        direction = self._repeat_direction
        if direction is None or direction not in self._directions_down:
            self._stop_repeat()
            return
        if not self._repeat_ready() or not self._run_repeat():
            self._stop_repeat()

    def _stop_repeat(self) -> None:
        self._repeat_delay_timer.stop()
        self._repeat_timer.stop()
        self._repeat_direction = None
        self._repeat_kind = None

    def _restore_deck_selection(self) -> None:
        if not self._started or self.mw.state != "deckBrowser":
            return
        anchor = self._deck_anchor or self._current_deck_id()
        self._ensure_deck(anchor, retries=_DECK_RENDER_RETRIES, action="ensure")

    def _refresh_deck_selection(self) -> None:
        if not self._started or self.mw.state != "deckBrowser":
            return
        self._deck_anchor = self._current_deck_id()
        self._ensure_deck(self._deck_anchor, retries=_DECK_START_RETRIES, action="current")

    def _web_page(self) -> QWebEnginePage | None:
        page = getattr(self.mw.web, "page", lambda: None)()
        return cast("QWebEnginePage | None", page)

    def _run_deck_js(self, js: str, callback: Callable[[object], None]) -> None:
        try:
            page = self._web_page()
        except RuntimeError:
            return
        except Exception:  # noqa: BLE001 - Anki teardown may delete the webview
            traceback.print_exc()
            return
        if page is not None:
            page.runJavaScript(js, callback)

    def _ensure_deck(self, anchor: int | None, *, retries: int, action: str = "ensure") -> None:
        if not self._started or self.mw.state != "deckBrowser":
            return
        self._anchor_seq += 1
        seq = self._anchor_seq
        js = deck_action_js(action, anchor)
        self._run_deck_js(
            js,
            lambda result: self._handle_ensure_result(result, seq, anchor, retries, action),
        )

    def _handle_ensure_result(
        self,
        result: object,
        seq: int,
        anchor: int | None,
        retries: int,
        action: str,
    ) -> None:
        data = self._parse_js_result(result)
        if data is not None:
            self._set_anchor_if_current(data, seq)
            return
        if self._should_retry_deck(seq, retries):
            QTimer.singleShot(
                _DECK_RETRY_DELAY_MS,
                lambda: self._ensure_deck(anchor, retries=retries - 1, action=action),
            )

    def _set_anchor_if_current(self, data: dict[str, object], seq: int) -> None:
        if seq != self._anchor_seq:
            return
        did = self._coerce_int(data.get("id"))
        if did is not None:
            self._deck_anchor = did

    def _should_retry_deck(self, seq: int, retries: int) -> bool:
        return (
            retries > 0
            and seq == self._anchor_seq
            and self._started
            and self.mw.state == "deckBrowser"
        )

    def _deck_eval(self, action: str, *, refresh_after: bool = True) -> None:
        if not self._started or self.mw.state != "deckBrowser":
            return
        self._anchor_seq += 1
        anchor = self._deck_anchor
        js = deck_action_js(action, anchor)
        self._run_deck_js(
            js,
            lambda result: self._handle_deck_eval_result(
                result, action, refresh_after=refresh_after
            ),
        )

    def _handle_deck_eval_result(self, result: object, action: str, *, refresh_after: bool) -> None:
        data = self._parse_js_result(result)
        if data is None:
            return
        did = self._coerce_int(data.get("id"))
        if did is None:
            return
        self._deck_anchor = did
        if action in _REFRESH_DECK_ACTIONS and refresh_after:
            QTimer.singleShot(
                _DECK_REFRESH_DELAY_MS,
                lambda: self._ensure_deck(did, retries=_DECK_CHANGE_RETRIES, action="ensure"),
            )

    @staticmethod
    def _coerce_int(value: object) -> int | None:
        try:
            return int(str(value))
        except (TypeError, ValueError):
            return None

    @classmethod
    def _parse_js_result(cls, result: object) -> dict[str, object] | None:
        if isinstance(result, str):
            return cls._parse_js_string(result)
        if isinstance(result, dict):
            return cast("dict[str, object]", result)
        return None

    @classmethod
    def _parse_js_string(cls, result: str) -> dict[str, object] | None:
        if not result:
            return None
        try:
            parsed = json.loads(result)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, dict):
            return cast("dict[str, object]", parsed)
        return None

    def _deck_options(self) -> None:
        did = self._deck_anchor if self.mw.state == "deckBrowser" else None
        did = did or self._current_deck_id()
        if did is not None:
            display_options_for_deck_id(cast("DeckId", did))

    def _study_now(self) -> None:
        if self.mw.state == "overview":
            self.mw.overview._linkHandler("study")  # noqa: SLF001

    def _show_answer(self) -> None:
        reviewer = self.mw.reviewer
        if self.mw.state != "review" or reviewer is None:
            return
        if reviewer.state == "question":
            reviewer._showAnswer()  # noqa: SLF001

    def _answer_button_count(self, card: Card) -> int:
        col = self.mw.col
        if col is None:
            return 4
        try:
            return int(col.sched.answerButtons(card))
        except Exception:  # noqa: BLE001 - scheduler details vary across Anki versions
            return 4

    def _grade(self, grade: str) -> None:
        reviewer = self.mw.reviewer
        if self.mw.state != "review" or reviewer is None:
            return
        if reviewer.state != "answer" or reviewer.card is None:
            return
        count = self._answer_button_count(reviewer.card)
        reviewer._answerCard(ease_for_grade(grade, count))  # noqa: SLF001

    def _back_to_overview(self) -> None:
        if self.mw.state == "review":
            self.mw.moveToState("overview")

    def _go_decks(self) -> None:
        if self.mw.state != "deckBrowser":
            self.mw.moveToState("deckBrowser")

    def _scroll_review(self, delta: int) -> None:
        if self.mw.state == "review":
            self.mw.web.eval(f"window.scrollBy({{top:{delta}, left:0, behavior:'auto'}});")

    def _undo(self) -> None:
        if self.mw.undo_actions_info().can_undo:
            self.mw.undo()

    def _redo(self) -> None:
        if self.mw.undo_actions_info().can_redo:
            self.mw.redo()

    def _card_info(self) -> None:
        reviewer = self.mw.reviewer
        if self.mw.state == "review" and reviewer is not None:
            reviewer.on_card_info()

    def _replay_audio(self) -> None:
        reviewer = self.mw.reviewer
        if self.mw.state == "review" and reviewer is not None:
            reviewer.replayAudio()

    def _toggle_io_masks(self) -> None:
        if self.mw.state == "review":
            self.mw.web.eval("if (typeof toggle === 'function') toggle();")

    def _sync(self) -> None:
        self.mw.onSync()

    def _open_browser(self) -> None:
        self.mw.onBrowse()

    def _open_stats(self) -> None:
        self.mw.onStats()

    def _open_add(self) -> None:
        self.mw.onAddCard()

    def _toggle_fullscreen(self, window: QWidget | None = None) -> None:
        target = window or self._active_window() or self.mw
        if target.isFullScreen():
            target.showNormal()
        else:
            target.showFullScreen()

    def _focus_main(self) -> None:
        self.mw.activateWindow()
        self.mw.raise_()

    def _browser_toggle_preview(self, browser: Browser) -> None:
        browser.onTogglePreview()

    def _browser_close(self, browser: Browser) -> None:
        browser.close()

    def _browser_undo(self, browser: Browser) -> None:
        browser.undo()

    def _browser_redo(self, browser: Browser) -> None:
        browser.redo()

    def _browser_fullscreen(self, browser: Browser) -> None:
        self._toggle_fullscreen(browser)

    def _browser_move(self, browser: Browser, delta: int) -> bool:
        key = _BROWSER_KEYS.get(delta)
        if key is None:
            return False
        table = getattr(browser, "table", None)
        view = getattr(table, "_view", None)
        if view is None:
            return False
        view.setFocus()
        _KEY_CLICK(view, key)
        return True

    def _dialog_direction(self, window: QWidget, direction: str) -> None:
        popup = self._active_popup()
        if popup is not None:
            _KEY_CLICK(popup, _POPUP_KEYS[direction])
            return
        focused = QApplication.focusWidget()
        if isinstance(focused, QAbstractItemView):
            _KEY_CLICK(focused, _ITEM_KEYS[direction])
            return
        target = self._active_window() or window
        self._dialog_focus_step(target, forward=direction in (_DOWN, _RIGHT))

    def _dialog_focus_next(self, window: QWidget) -> None:
        self._dialog_focus_step(window, forward=True)

    def _dialog_focus_previous(self, window: QWidget) -> None:
        self._dialog_focus_step(window, forward=False)

    @staticmethod
    def _dialog_focus_step(window: QWidget, *, forward: bool) -> None:
        moved = window.focusNextChild() if forward else window.focusPreviousChild()
        if not moved:
            window.focusNextChild()

    @staticmethod
    def _dialog_activate(window: QWidget) -> None:
        focused = QApplication.focusWidget()
        if isinstance(focused, QAbstractButton):
            focused.click()
            return
        target = focused or window
        _KEY_CLICK(target, Qt.Key.Key_Return)

    def _dialog_escape(self, window: QWidget) -> None:
        target = self._active_popup() or QApplication.focusWidget() or window
        _KEY_CLICK(target, Qt.Key.Key_Escape)
        owner = self._active_popup() or window
        self._reject_dialog(owner)

    @staticmethod
    def _reject_dialog(owner: QWidget) -> None:
        if isinstance(owner, QDialog) and owner.isVisible():
            owner.reject()

    def _status_fields(self) -> tuple[bool, str | None, str, str, str]:
        device = self._device
        if not self._connected or device is None:
            return (
                False,
                None,
                str(self._config["vendor_id"]),
                str(self._config["product_id"]),
                self._last_open_error,
            )
        return (
            True,
            device.path,
            device.vendor,
            device.product,
            self._last_open_error,
        )

    def _create_status_dialog(self, html: str) -> QDialog:
        dialog = QDialog(self.mw)
        dialog.setWindowTitle("8BitDo Micro")
        dialog.setModal(True)
        layout = QVBoxLayout(dialog)
        view = QTextBrowser(dialog)
        view.setHtml(html)
        view.setOpenExternalLinks(False)
        layout.addWidget(view)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, dialog)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
        if close_button is not None:
            close_button.setDefault(True)
            close_button.setFocus()
        self._resize_status_dialog(dialog)
        return dialog

    @staticmethod
    def _resize_status_dialog(dialog: QDialog) -> None:
        screen = QApplication.primaryScreen()
        height = 640
        if screen is not None:
            screen_height = screen.availableGeometry().height()
            height = min(height, max(420, screen_height - 120))
        dialog.resize(680, height)

    def show_status(self) -> None:
        """Show the connection status and control reference dialog."""
        connected, device_path, vendor, product, last_error = self._status_fields()
        html = status_html(
            connected=connected,
            device_path=device_path,
            vendor=vendor,
            product=product,
            last_error=last_error,
        )
        self._create_status_dialog(html).exec()
