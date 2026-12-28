# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import errno
import json
import os
import sys
import traceback
from typing import Any

from aqt import gui_hooks, mw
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

from .deck_ui import deck_action_js
from .device import (
    ButtonEvent,
    DeviceInfo,
    DirectionEvent,
    EventDecoder,
    find_micro_device,
)

DEFAULT_CONFIG: dict[str, Any] = {
    "device_name": "8BitDo Micro gamepad",
    "vendor_id": "2dc8",
    "product_id": "9020",
    "show_connection_tooltip": True,
    "scroll_step": 220,
    "repeat_delay_ms": 380,
    "repeat_interval_ms": 95,
}

_DOWN = "down"
_UP = "up"
_LEFT = "left"
_RIGHT = "right"
_DIRECTIONS = (_UP, _DOWN, _LEFT, _RIGHT)


def _clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


def ease_for_grade(grade: str, button_count: int) -> int:
    """Maps a named grade to the ease available in the current deck mode."""
    if button_count >= 4:
        return {"again": 1, "hard": 2, "good": 3, "easy": 4}[grade]
    if button_count == 3:
        return {"again": 1, "hard": 2, "good": 2, "easy": 3}[grade]
    return {"again": 1, "hard": 2, "good": 2, "easy": 2}[grade]


class ControllerRuntime(QObject):
    def __init__(self) -> None:
        super().__init__(mw)
        self._config = self._load_config()
        self._decoder = EventDecoder()
        self._fd: int | None = None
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
        self._scan_timer.setInterval(1000)
        self._scan_timer.timeout.connect(self._scan)

        self._repeat_delay_timer = QTimer(self)
        self._repeat_delay_timer.setSingleShot(True)
        self._repeat_delay_timer.timeout.connect(self._begin_repeat)

        self._repeat_timer = QTimer(self)
        self._repeat_timer.timeout.connect(self._repeat_tick)

        self._menu_action = QAction("8BitDo Micro: status and controls", mw)
        qconnect(self._menu_action.triggered, self.show_status)
        mw.form.menuTools.addAction(self._menu_action)

        gui_hooks.profile_did_open.append(self.start)
        gui_hooks.profile_will_close.append(self.stop)
        gui_hooks.state_did_change.append(self._on_state_change)
        gui_hooks.deck_browser_did_render.append(self._on_deck_browser_render)
        if mw.col is not None:
            QTimer.singleShot(0, self.start)

    def _load_config(self) -> dict[str, Any]:
        config = dict(DEFAULT_CONFIG)
        try:
            loaded = mw.addonManager.getConfig(__name__) or {}
        except Exception:
            loaded = {}
        if isinstance(loaded, dict):
            config.update(loaded)
        env_name = os.environ.get("ANKI_8BITDO_DEVICE_NAME")
        if env_name:
            config["device_name"] = env_name
        config["scroll_step"] = _clamp_int(config.get("scroll_step"), 220, 40, 1200)
        config["repeat_delay_ms"] = _clamp_int(
            config.get("repeat_delay_ms"), 380, 80, 2000
        )
        config["repeat_interval_ms"] = _clamp_int(
            config.get("repeat_interval_ms"), 95, 25, 1000
        )
        config["show_connection_tooltip"] = bool(
            config.get("show_connection_tooltip", True)
        )
        return config

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._scan_timer.start(1000)
        self._scan()
        if mw.state == "deckBrowser":
            QTimer.singleShot(150, self._refresh_deck_selection)

    def stop(self) -> None:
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
            QTimer.singleShot(120, self._refresh_deck_selection)

    def _on_deck_browser_render(self, *_args: Any) -> None:
        if self._started:
            QTimer.singleShot(60, self._restore_deck_selection)

    def _scan(self) -> None:
        if not self._started:
            return
        if self._connected:
            if self._device and os.path.exists(self._device.path):
                return
            self._disconnect()
            return
        override = os.environ.get("ANKI_8BITDO_DEVICE")
        if override:
            info = DeviceInfo(
                path=override,
                name=os.environ.get(
                    "ANKI_8BITDO_DEVICE_NAME", self._config["device_name"]
                ),
                vendor=str(self._config["vendor_id"]),
                product=str(self._config["product_id"]),
            )
            if not os.path.exists(override):
                return
        else:
            info = find_micro_device(
                device_name=self._config["device_name"],
                vendor=self._config["vendor_id"],
                product=self._config["product_id"],
            )
        if info is None:
            return
        self._open_device(info)

    def _open_device(self, info: DeviceInfo) -> None:
        try:
            fd = os.open(info.path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            message = f"{info.path}: {exc}"
            if message != self._last_open_error:
                self._last_open_error = message
                print(f"8BitDo Micro: cannot open {message}", file=sys.stderr)
            return
        self._last_open_error = ""
        self._fd = fd
        self._device = info
        self._connected = True
        self._decoder.reset()
        self._directions_down.clear()
        self._deck_anchor = self._current_deck_id()
        self._notifier = QSocketNotifier(fd, QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self._on_readable)
        if self._config["show_connection_tooltip"]:
            self._tooltip_safe("8BitDo Micro connected")

    def _disconnect(self, silent: bool = False) -> None:
        was_connected = self._connected
        if self._notifier is not None:
            self._notifier.setEnabled(False)
            self._notifier.deleteLater()
            self._notifier = None
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None
        self._connected = False
        self._device = None
        self._decoder.reset()
        self._directions_down.clear()
        self._stop_repeat()
        if was_connected and not silent:
            self._tooltip_safe("8BitDo Micro disconnected")

    def _tooltip_safe(self, message: str) -> None:
        try:
            tooltip(message, parent=mw)
        except Exception:
            pass

    def _on_readable(self, *_args: Any) -> None:
        if self._fd is None:
            return
        try:
            while True:
                data = os.read(self._fd, 4096)
                if not data:
                    self._disconnect()
                    return
                for event in self._decoder.feed_bytes(data):
                    self._handle_event(event)
        except BlockingIOError:
            return
        except OSError as exc:
            if exc.errno in (errno.ENODEV, errno.EIO, errno.EBADF):
                self._disconnect()
            else:
                traceback.print_exc()

    def _handle_event(self, event: ButtonEvent | DirectionEvent) -> None:
        if isinstance(event, ButtonEvent):
            if event.pressed:
                self._stop_repeat()
                self._dispatch_safely(lambda: self._on_button_press(event.name))
        elif event.pressed:
            self._on_direction_press(event.name)
        else:
            self._on_direction_release(event.name)

    def _dispatch_safely(self, action: Any) -> Any:
        try:
            return action()
        except Exception:
            traceback.print_exc()
            return None

    def _current_deck_id(self) -> int | None:
        try:
            if mw.col is None:
                return None
            did = mw.col.decks.get_current_id()
            return int(did) if did is not None else None
        except Exception:
            return None

    @staticmethod
    def _active_window() -> QWidget | None:
        app = QApplication.instance()
        if app is None:
            return None
        # Qt on Wayland can report activeWindow() as None while isActiveWindow()
        # is true on the real top-level window.
        popup = app.activePopupWidget()
        if popup is not None and popup.isVisible():
            return popup
        modal = app.activeModalWidget()
        if modal is not None and modal.isVisible() and modal.isActiveWindow():
            return modal
        active = [
            window
            for window in app.topLevelWidgets()
            if window.isVisible() and window.isActiveWindow()
        ]
        for window in active:
            if window is not mw:
                return window
        if active:
            return active[0]
        if mw.isVisible() and mw.isActiveWindow():
            return mw
        return None

    def _active_context(self) -> tuple[str, Any] | None:
        app = QApplication.instance()
        if app is None:
            return None
        popup = app.activePopupWidget()
        if popup is not None and popup.isVisible():
            return ("dialog", popup)
        window = self._active_window()
        if window is None or not window.isVisible():
            return None
        if window is mw:
            state = mw.state
            if state == "deckBrowser":
                return ("deckbrowser", window)
            if state == "overview":
                return ("overview", window)
            if state == "review":
                reviewer = mw.reviewer
                if reviewer is None or reviewer.card is None:
                    return None
                return ("review", reviewer.state)
            return None
        try:
            from aqt.browser import Browser

            if isinstance(window, Browser):
                return ("browser", window)
        except Exception:
            pass
        return ("dialog", window)

    def _on_button_press(self, name: str) -> None:
        context = self._active_context()
        if context is None:
            return
        kind, payload = context
        if kind == "deckbrowser":
            self._deck_button(name)
        elif kind == "overview":
            self._overview_button(name)
        elif kind == "review":
            self._review_button(name, str(payload))
        elif kind == "browser":
            self._browser_button(name, payload)
        elif kind == "dialog":
            self._dialog_button(name, payload)

    def _deck_button(self, name: str) -> None:
        if name == "A":
            self._deck_eval("open")
        elif name == "B":
            self._deck_eval("toggle")
        elif name == "X":
            mw.onBrowse()
        elif name == "Y":
            mw.onStats()
        elif name == "L1":
            self._undo()
        elif name == "R1":
            self._redo()
        elif name == "L2":
            self._sync()
        elif name == "R2":
            self._toggle_fullscreen()
        elif name == "minus":
            self._deck_options()
        elif name == "plus":
            self._sync()
        elif name == "home":
            self._refresh_deck_selection()

    def _overview_button(self, name: str) -> None:
        if name == "A":
            self._study_now()
        elif name in ("B", "minus", "home"):
            mw.moveToState("deckBrowser")
        elif name == "X":
            mw.onBrowse()
        elif name == "Y":
            mw.onStats()
        elif name == "L1":
            self._undo()
        elif name == "R1":
            self._redo()
        elif name in ("L2", "plus"):
            self._sync()
        elif name == "R2":
            self._deck_options()

    def _review_button(self, name: str, state: str) -> None:
        if state == "question" and name in ("A", "B", "X", "Y"):
            self._show_answer()
            return
        if state == "answer" and name in ("A", "B", "X", "Y"):
            ease = {"A": "good", "B": "again", "X": "easy", "Y": "hard"}[name]
            self._grade(ease)
            return
        if name == "L1":
            self._undo()
        elif name == "R1":
            self._card_info()
        elif name == "L2":
            self._replay_audio()
        elif name == "R2":
            self._toggle_io_masks()
        elif name in ("minus", "B"):
            self._back_to_overview()
        elif name == "plus":
            self._sync()
        elif name == "home":
            self._go_decks()

    def _browser_button(self, name: str, browser: Any) -> None:
        if name == "A":
            self._browser_toggle_preview(browser)
        elif name in ("B", "minus"):
            browser.close()
        elif name == "X":
            mw.onAddCard()
        elif name == "Y":
            mw.onStats()
        elif name == "L1":
            self._browser_history(browser, "undo")
        elif name == "R1":
            self._browser_history(browser, "redo")
        elif name in ("L2", "plus"):
            self._sync()
        elif name == "R2":
            self._toggle_fullscreen(browser)
        elif name == "home":
            self._focus_main()

    def _dialog_button(self, name: str, window: QWidget) -> None:
        if type(window).__name__ == "BrowserPreviewer" and name in (
            "A",
            "B",
            "minus",
            "L2",
        ):
            window.close()
            return
        target = self._active_window() or window
        if name in ("A", "plus", "R2"):
            self._dialog_activate(target)
        elif name in ("B", "minus", "L2"):
            self._dialog_escape(target)
        elif name in ("X", "R1"):
            self._dialog_focus_step(target, forward=True)
        elif name in ("Y", "L1"):
            self._dialog_focus_step(target, forward=False)
        elif name == "home":
            self._focus_main()

    def _direction_action(self, direction: str, repeat: bool) -> bool:
        context = self._active_context()
        if context is None:
            return False
        kind, payload = context
        if kind == "deckbrowser":
            if direction in (_UP, _DOWN):
                self._deck_eval(direction)
                return True
            if not repeat:
                self._deck_eval("collapse" if direction == _LEFT else "expand")
            return False
        if kind == "overview":
            if not repeat:
                if direction == _RIGHT:
                    self._study_now()
                elif direction == _LEFT:
                    mw.moveToState("deckBrowser")
            return False
        if kind == "review":
            if direction in (_UP, _DOWN):
                step = int(self._config["scroll_step"])
                self._scroll_review(-step if direction == _UP else step)
                return True
            if not repeat:
                if direction == _LEFT:
                    self._undo()
                elif direction == _RIGHT:
                    self._redo()
            return False
        if kind == "browser":
            delta = {
                _UP: -1,
                _DOWN: 1,
                _LEFT: -10,
                _RIGHT: 10,
            }[direction]
            return self._browser_move(payload, delta)
        if kind == "dialog":
            self._dialog_direction(payload, direction)
            return True
        return False

    def _on_direction_press(self, name: str) -> None:
        self._directions_down.add(name)
        context = self._active_context()
        if context is None:
            return
        self._stop_repeat()
        repeatable = bool(
            self._dispatch_safely(lambda: self._direction_action(name, False))
        )
        if repeatable:
            self._repeat_direction = name
            self._repeat_kind = context[0]
            self._repeat_delay_timer.start(int(self._config["repeat_delay_ms"]))

    def _on_direction_release(self, name: str) -> None:
        self._directions_down.discard(name)
        if name == self._repeat_direction:
            self._stop_repeat()

    def _begin_repeat(self) -> None:
        if self._repeat_direction is None:
            return
        context = self._active_context()
        if context is None or context[0] != self._repeat_kind:
            self._stop_repeat()
            return
        repeatable = bool(
            self._dispatch_safely(
                lambda: self._direction_action(self._repeat_direction or "", True)
            )
        )
        if repeatable:
            self._repeat_timer.start(int(self._config["repeat_interval_ms"]))
        else:
            self._stop_repeat()

    def _repeat_tick(self) -> None:
        if (
            self._repeat_direction is None
            or self._repeat_direction not in self._directions_down
        ):
            self._stop_repeat()
            return
        context = self._active_context()
        if context is None or context[0] != self._repeat_kind:
            self._stop_repeat()
            return
        repeatable = bool(
            self._dispatch_safely(
                lambda: self._direction_action(self._repeat_direction or "", True)
            )
        )
        if not repeatable:
            self._stop_repeat()

    def _stop_repeat(self) -> None:
        self._repeat_delay_timer.stop()
        self._repeat_timer.stop()
        self._repeat_direction = None
        self._repeat_kind = None

    def _restore_deck_selection(self) -> None:
        if not self._started or mw.state != "deckBrowser":
            return
        anchor = self._deck_anchor or self._current_deck_id()
        self._ensure_deck(anchor, retries=5, action="ensure")

    def _refresh_deck_selection(self) -> None:
        if not self._started or mw.state != "deckBrowser":
            return
        self._deck_anchor = self._current_deck_id()
        self._ensure_deck(self._deck_anchor, retries=7, action="current")

    def _ensure_deck(
        self, anchor: int | None, retries: int, action: str = "ensure"
    ) -> None:
        if not self._started or mw.state != "deckBrowser":
            return
        self._anchor_seq += 1
        seq = self._anchor_seq
        js = deck_action_js(action, anchor)

        def callback(result: Any) -> None:
            data = self._parse_js_result(result)
            if data:
                if seq == self._anchor_seq:
                    try:
                        self._deck_anchor = int(data.get("id"))
                    except (TypeError, ValueError):
                        pass
                return
            if (
                retries > 0
                and seq == self._anchor_seq
                and self._started
                and mw.state == "deckBrowser"
            ):
                QTimer.singleShot(
                    220,
                    lambda: self._ensure_deck(anchor, retries - 1, action=action),
                )

        try:
            page = mw.web.page()
            if page is not None:
                page.runJavaScript(js, callback)
        except RuntimeError:
            return
        except Exception:
            traceback.print_exc()

    def _deck_eval(self, action: str, refresh_after: bool = True) -> None:
        if not self._started or mw.state != "deckBrowser":
            return
        self._anchor_seq += 1
        anchor = self._deck_anchor
        js = deck_action_js(action, anchor)

        def callback(result: Any) -> None:
            data = self._parse_js_result(result)
            if not data:
                return
            try:
                did = int(data.get("id"))
            except (TypeError, ValueError):
                return
            self._deck_anchor = did
            if action in ("toggle", "collapse", "expand") and refresh_after:
                QTimer.singleShot(260, lambda: self._ensure_deck(did, 6))

        try:
            page = mw.web.page()
            if page is not None:
                page.runJavaScript(js, callback)
        except RuntimeError:
            return
        except Exception:
            traceback.print_exc()

    @staticmethod
    def _parse_js_result(result: Any) -> dict[str, Any] | None:
        if isinstance(result, dict):
            return result
        if isinstance(result, str) and result:
            try:
                parsed = json.loads(result)
            except json.JSONDecodeError:
                return None
            return parsed if isinstance(parsed, dict) else None
        return None

    def _deck_options(self) -> None:
        try:
            from aqt.deckoptions import display_options_for_deck_id

            did = self._deck_anchor if mw.state == "deckBrowser" else None
            did = did or self._current_deck_id()
            if did is not None:
                display_options_for_deck_id(int(did))
        except Exception:
            traceback.print_exc()

    def _study_now(self) -> None:
        if mw.state != "overview":
            return
        try:
            mw.overview._linkHandler("study")
        except Exception:
            traceback.print_exc()

    def _show_answer(self) -> None:
        reviewer = mw.reviewer
        if (
            mw.state == "review"
            and reviewer is not None
            and reviewer.state == "question"
        ):
            reviewer._showAnswer()

    def _grade(self, grade: str) -> None:
        reviewer = mw.reviewer
        if mw.state != "review" or reviewer is None or reviewer.state != "answer":
            return
        try:
            count = int(mw.col.sched.answerButtons(reviewer.card))
        except Exception:
            count = 4
        reviewer._answerCard(ease_for_grade(grade, count))

    def _back_to_overview(self) -> None:
        if mw.state == "review":
            mw.moveToState("overview")

    def _go_decks(self) -> None:
        if mw.state != "deckBrowser":
            mw.moveToState("deckBrowser")

    def _scroll_review(self, delta: int) -> None:
        if mw.state != "review":
            return
        mw.web.eval(f"window.scrollBy({{top:{delta}, left:0, behavior:'auto'}});")

    def _undo(self) -> None:
        try:
            if mw.undo_actions_info().can_undo:
                mw.undo()
        except Exception:
            traceback.print_exc()

    def _redo(self) -> None:
        try:
            if mw.undo_actions_info().can_redo:
                mw.redo()
        except Exception:
            traceback.print_exc()

    def _card_info(self) -> None:
        if mw.state == "review" and mw.reviewer is not None:
            mw.reviewer.on_card_info()

    def _replay_audio(self) -> None:
        if mw.state == "review" and mw.reviewer is not None:
            mw.reviewer.replayAudio()

    def _toggle_io_masks(self) -> None:
        if mw.state == "review":
            mw.web.eval("if (typeof toggle === 'function') toggle();")

    def _sync(self) -> None:
        try:
            mw.onSync()
        except Exception:
            traceback.print_exc()

    def _toggle_fullscreen(self, window: QWidget | None = None) -> None:
        target = window or self._active_window() or mw
        if target is None:
            return
        if target.isFullScreen():
            target.showNormal()
        else:
            target.showFullScreen()

    def _focus_main(self) -> None:
        mw.activateWindow()
        mw.raise_()

    def _browser_move(self, browser: Any, delta: int) -> bool:
        try:
            view = browser.table._view
        except Exception:
            return False
        if view is None:
            return False
        view.setFocus()
        if delta == 1:
            QTest.keyClick(view, Qt.Key.Key_Down)
        elif delta == -1:
            QTest.keyClick(view, Qt.Key.Key_Up)
        elif delta == 10:
            QTest.keyClick(view, Qt.Key.Key_PageDown)
        elif delta == -10:
            QTest.keyClick(view, Qt.Key.Key_PageUp)
        return True

    def _browser_toggle_preview(self, browser: Any) -> None:
        try:
            browser.onTogglePreview()
        except Exception:
            traceback.print_exc()

    def _browser_history(self, browser: Any, method: str) -> None:
        try:
            action = getattr(browser, method, None)
            if callable(action):
                action()
        except Exception:
            traceback.print_exc()

    def _dialog_direction(self, window: QWidget, direction: str) -> None:
        app = QApplication.instance()
        popup = app.activePopupWidget() if app is not None else None
        target = self._active_window() or window
        key = Qt.Key.Key_Up if direction in (_UP, _LEFT) else Qt.Key.Key_Down
        focused = QApplication.focusWidget()
        if popup is not None:
            QTest.keyClick(popup, key)
            return
        if isinstance(focused, QAbstractItemView):
            QTest.keyClick(focused, key)
            return
        self._dialog_focus_step(target, forward=direction in (_DOWN, _RIGHT))

    def _dialog_focus_step(self, window: QWidget, forward: bool) -> None:
        if forward:
            moved = window.focusNextChild()
        else:
            moved = window.focusPreviousChild()
        if not moved:
            window.focusNextChild()

    def _dialog_activate(self, window: QWidget) -> None:
        focused = QApplication.focusWidget()
        if isinstance(focused, QAbstractButton):
            focused.click()
            return
        target = focused or window
        QTest.keyClick(target, Qt.Key.Key_Return)

    def _dialog_escape(self, window: QWidget) -> None:
        app = QApplication.instance()
        popup = app.activePopupWidget() if app is not None else None
        focused = QApplication.focusWidget()
        target = popup or focused or window
        QTest.keyClick(target, Qt.Key.Key_Escape)
        owner = popup or window
        if isinstance(owner, QDialog) and owner.isVisible():
            try:
                owner.reject()
            except Exception:
                pass

    def show_status(self) -> None:
        if self._connected and self._device is not None:
            status = (
                f"Connected on {self._device.path} "
                f"({self._device.vendor}:{self._device.product})."
            )
        else:
            status = (
                "Disconnected. Check that the switch is on D and that the "
                "8BitDo Micro is paired over Bluetooth (2dc8:9020)."
            )
        if self._last_open_error:
            status += f"<br>Could not open the device: {self._last_open_error}"
        html = f"""
        <h3>8BitDo Micro in Anki</h3>
        <p>{status}</p>
        <p>The add-on reads the controller directly from Linux evdev without
        capturing the keyboard. The D-pad works as a stick or as a hat.</p>
        <table cellspacing="6">
        <tr><th align="left" colspan="2">Review</th></tr>
        <tr><td>A / B / X / Y</td><td>Show answer; then A=Good, B=Again,
        Y=Hard, X=Easy</td></tr>
        <tr><td>D-pad up/down</td><td>Scroll the card (hold to repeat)</td></tr>
        <tr><td>D-pad left/right</td><td>Undo / redo</td></tr>
        <tr><td>L1 / R1</td><td>Undo / card info</td></tr>
        <tr><td>L2 / R2</td><td>Replay audio / toggle image occlusion masks</td></tr>
        <tr><td>Minus</td><td>Back to deck overview</td></tr>
        <tr><td>Home</td><td>Go to deck list</td></tr>
        <tr><td>Plus</td><td>Sync</td></tr>
        <tr><th align="left" colspan="2">Deck list</th></tr>
        <tr><td>D-pad up/down</td><td>Previous / next deck (hold to repeat)</td></tr>
        <tr><td>D-pad left/right</td><td>Collapse / expand selected deck</td></tr>
        <tr><td>A / B</td><td>Open selected deck / expand or collapse it</td></tr>
        <tr><td>X / Y</td><td>Open browser / statistics</td></tr>
        <tr><td>L1 / R1</td><td>Undo / redo</td></tr>
        <tr><td>L2 / R2</td><td>Sync / fullscreen</td></tr>
        <tr><td>Minus</td><td>Options for the selected deck</td></tr>
        <tr><td>Plus</td><td>Sync</td></tr>
        <tr><td>Home</td><td>Highlight the current deck</td></tr>
        <tr><th align="left" colspan="2">Overview</th></tr>
        <tr><td>A / D-pad right</td><td>Study now</td></tr>
        <tr><td>B / Minus / D-pad left</td><td>Back to deck list</td></tr>
        <tr><td>X / Y</td><td>Open browser / statistics</td></tr>
        <tr><td>L1 / R1</td><td>Undo / redo</td></tr>
        <tr><td>L2 / R2</td><td>Sync / deck options</td></tr>
        <tr><th align="left" colspan="2">Browser</th></tr>
        <tr><td>D-pad up/down</td><td>Previous / next card (hold to repeat)</td></tr>
        <tr><td>D-pad left/right</td><td>Page up / page down</td></tr>
        <tr><td>A / B</td><td>Open preview / close preview or browser</td></tr>
        <tr><td>X / Y</td><td>Add note / statistics</td></tr>
        <tr><td>L1 / R1</td><td>Undo / redo</td></tr>
        <tr><td>L2 / R2</td><td>Sync / fullscreen</td></tr>
        <tr><td>Home</td><td>Focus the main window</td></tr>
        <tr><th align="left" colspan="2">Dialogs</th></tr>
        <tr><td>D-pad</td><td>Move focus</td></tr>
        <tr><td>A / R2 / Plus</td><td>Confirm</td></tr>
        <tr><td>B / L2 / Minus</td><td>Cancel or close</td></tr>
        <tr><td>X / R1</td><td>Next field</td></tr>
        <tr><td>Y / L1</td><td>Previous field</td></tr>
        <tr><td>Home</td><td>Focus the main window</td></tr>
        </table>
        <p>Tip: to use the D-pad as a hat, hold Minus + D-pad left for 5
        seconds on the controller. The add-on accepts both modes.</p>
        """
        dialog = QDialog(mw)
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
        screen = QApplication.primaryScreen()
        height = 640
        if screen is not None:
            height = min(height, max(420, screen.availableGeometry().height() - 120))
        dialog.resize(680, height)
        dialog.exec()
