# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import contextlib
import importlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests import anki_fakes as fakes  # noqa: E402

fakes.install_fake_modules()

import anki_8bitdo_micro  # noqa: E402
from anki_8bitdo_micro import controller  # noqa: E402
from anki_8bitdo_micro.backends.base import (  # noqa: E402
    DeviceConnectionError,
    DeviceDisconnectedError,
)
from anki_8bitdo_micro.device import (  # noqa: E402
    ButtonEvent,
    DeviceInfo,
    DirectionEvent,
)


class FakeHandle:
    def __init__(
        self,
        info: DeviceInfo,
        *,
        fd: int | None = None,
        connected: bool = True,
        events: list[object] | None = None,
        poll_error: Exception | None = None,
    ) -> None:
        self.info = info
        self._fd = fd
        self._connected = connected
        self._events = list(events or [])
        self._poll_error = poll_error
        self.closed = False
        self.polls = 0

    def file_descriptor(self) -> int | None:
        return self._fd

    def poll(self) -> list[object]:
        self.polls += 1
        if self._poll_error is not None:
            raise self._poll_error
        events, self._events = self._events, []
        return events

    def is_connected(self) -> bool:
        return self._connected

    def close(self) -> None:
        self.closed = True


class FakeBackend:
    def __init__(self) -> None:
        self.name = "fake"
        self.device: DeviceInfo | None = None
        self.handle: FakeHandle | None = None
        self.open_error: Exception | None = None
        self.find_calls = 0
        self.opened: list[DeviceInfo] = []

    def find_device(self, *, device_name: str, vendor: str, product: str) -> DeviceInfo | None:
        del device_name, vendor, product
        self.find_calls += 1
        return self.device

    def open_device(self, info: DeviceInfo) -> FakeHandle:
        if self.open_error is not None:
            raise self.open_error
        self.opened.append(info)
        if self.handle is not None:
            return self.handle
        return FakeHandle(info)


class ControllerTestBase(unittest.TestCase):
    def setUp(self) -> None:
        fakes.reset_fakes()
        fakes.QApplication.instance_obj = fakes.APP
        self.backend = FakeBackend()
        self.rt = controller.ControllerRuntime()
        self.rt._backend = self.backend
        fakes.QTimer.scheduled.clear()

    def _info(self, path: str = "/dev/input/event0") -> DeviceInfo:
        return DeviceInfo(path, "8BitDo Micro gamepad", "2dc8", "9020")

    def _set_active(self, window: object) -> None:
        fakes.APP.popup = None
        fakes.APP.modal = None
        fakes.APP.top_levels = [fakes.MW, window]
        fakes.MW.visible = True
        fakes.MW.active = window is fakes.MW
        window.visible = True
        window.active = True

    def _no_active(self) -> None:
        fakes.APP.popup = None
        fakes.APP.modal = None
        fakes.APP.top_levels = []
        fakes.MW.visible = False
        fakes.MW.active = False

    def _open_with_handle(self, handle: FakeHandle) -> FakeHandle:
        self.backend.handle = handle
        self.rt._open_device(handle.info)
        return handle

    def _started_deck_runtime(self) -> None:
        self.rt._started = True
        fakes.MW.state = "deckBrowser"


class ConfigAndLifecycleTests(ControllerTestBase):
    def test_load_config_reads_values_and_environment(self) -> None:
        fakes.MW.addonManager.config = {
            "scroll_step": 500,
            "repeat_delay_ms": "bad",
            "repeat_interval_ms": 5,
            "show_connection_tooltip": False,
        }
        old = os.environ.get("ANKI_8BITDO_DEVICE_NAME")
        os.environ["ANKI_8BITDO_DEVICE_NAME"] = "Custom Device"
        try:
            runtime = controller.ControllerRuntime()
        finally:
            if old is None:
                os.environ.pop("ANKI_8BITDO_DEVICE_NAME", None)
            else:
                os.environ["ANKI_8BITDO_DEVICE_NAME"] = old
        self.assertEqual(runtime._config["device_name"], "Custom Device")
        self.assertEqual(runtime._config["scroll_step"], 500)
        self.assertEqual(runtime._config["repeat_delay_ms"], 380)
        self.assertEqual(runtime._config["repeat_interval_ms"], 25)
        self.assertFalse(runtime._config["show_connection_tooltip"])

    def test_load_config_handles_addon_manager_error(self) -> None:
        fakes.MW.addonManager.config = RuntimeError("no config")
        runtime = controller.ControllerRuntime()
        self.assertEqual(runtime._config["scroll_step"], 220)
        self.assertTrue(runtime._config["show_connection_tooltip"])

    def test_start_stop_and_hooks(self) -> None:
        fakes.QTimer.scheduled.clear()
        self.rt.start()
        self.assertTrue(self.rt._started)
        self.assertTrue(self.rt._scan_timer.active)
        self.assertEqual(self.backend.find_calls, 1)
        self.assertEqual(len(fakes.QTimer.scheduled), 1)
        self.rt.start()
        self.assertEqual(self.backend.find_calls, 1)
        self.rt._on_state_change("deckBrowser", "review")
        self.assertEqual(len(fakes.QTimer.scheduled), 2)
        self.rt._on_state_change("review", "deckBrowser")
        self.rt._on_deck_browser_render()
        self.assertEqual(len(fakes.QTimer.scheduled), 3)
        self.rt.stop()
        self.assertFalse(self.rt._started)
        self.assertFalse(self.rt._scan_timer.active)
        self.rt.stop()
        self.rt._on_deck_browser_render()

    def test_package_reload_initializes_runtime(self) -> None:
        fakes.MW.col = None
        reloaded = importlib.reload(anki_8bitdo_micro)
        self.assertIsInstance(reloaded._runtime, controller.ControllerRuntime)


class DiscoveryAndDeviceTests(ControllerTestBase):
    def test_scan_state_machine(self) -> None:
        self.rt._scan()
        self.assertEqual(self.backend.find_calls, 0)
        self.rt._started = True
        self.rt._scan()
        self.assertEqual(self.backend.find_calls, 1)
        self.rt._connected = True
        self.backend.handle = FakeHandle(self._info(), connected=True)
        self.rt._handle = self.backend.handle
        self.rt._scan()
        self.assertTrue(self.rt._connected)
        self.backend.handle._connected = False
        self.rt._scan()
        self.assertFalse(self.rt._connected)

    def test_discovery_override_and_backend_paths(self) -> None:
        self.rt._backend.name = "linux"
        with mock.patch.dict(os.environ, {"ANKI_8BITDO_DEVICE": "/dev/input/event9"}):
            with mock.patch.object(Path, "exists", return_value=False):
                self.assertEqual(self.rt._discover_device(), None)
            with mock.patch.object(Path, "exists", return_value=True):
                info = self.rt._discover_device()
        assert info is not None
        self.assertEqual(info.path, "/dev/input/event9")
        self.rt._backend.name = "linux"
        self.backend.device = self._info("/custom")
        with (
            mock.patch.dict(os.environ, {"ANKI_8BITDO_DEVICE": "/custom"}),
            mock.patch.object(Path, "exists", return_value=False),
        ):
            self.assertIsNone(self.rt._discover_device())
        self.rt._backend.name = "fake"
        with mock.patch.dict(os.environ, {"ANKI_8BITDO_DEVICE": "/custom"}):
            found = self.rt._discover_device()
        assert found is not None
        self.assertEqual(found.path, "/custom")
        self.assertEqual(self.backend.find_calls, 1)

    def test_open_device_error_and_success_paths(self) -> None:
        info = self._info()
        self.backend.open_error = DeviceConnectionError("open failed")
        self.rt._open_device(info)
        self.assertFalse(self.rt._connected)
        self.assertIn("open failed", self.rt._last_open_error)
        self.backend.open_error = None
        handle = FakeHandle(info, fd=None)
        self._open_with_handle(handle)
        self.assertTrue(self.rt._connected)
        self.assertEqual(self.rt._device, info)
        self.assertEqual(self.rt._deck_anchor, 42)
        self.assertTrue(self.rt._poll_timer.active)
        self.assertIsNone(self.rt._notifier)
        self.assertTrue(fakes.tooltip_calls)
        self.rt._disconnect()
        self.assertTrue(handle.closed)
        self.assertFalse(self.rt._connected)
        handle2 = FakeHandle(info, fd=12)
        self._open_with_handle(handle2)
        self.assertIsNotNone(self.rt._notifier)
        self.assertFalse(self.rt._poll_timer.active)
        self.assertTrue(self.rt._notifier.enabled)
        self.rt._disconnect(silent=True)
        self.assertTrue(handle2.closed)

    def test_report_open_error_prints_once(self) -> None:
        error = OSError("bad path")
        stream = io.StringIO()
        with contextlib.redirect_stderr(stream):
            self.rt._report_open_error("dev", error)
            self.rt._report_open_error("dev", error)
        self.assertEqual(stream.getvalue().count("bad path"), 1)

    def test_polling_and_event_dispatch(self) -> None:
        info = self._info()
        handle = FakeHandle(
            info,
            events=[ButtonEvent("A", True), ButtonEvent("A", False)],
        )
        self._open_with_handle(handle)
        self.rt._on_readable()
        self.assertEqual(handle.polls, 1)
        self.rt._handle = None
        self.rt._poll_device()
        handle2 = FakeHandle(info, poll_error=DeviceDisconnectedError("gone"))
        self.rt._handle = handle2
        self.rt._connected = True
        self.rt._poll_device()
        self.assertFalse(self.rt._connected)
        handle3 = FakeHandle(info, poll_error=RuntimeError("boom"))
        self.rt._handle = handle3
        self.rt._connected = True
        stream = io.StringIO()
        with contextlib.redirect_stderr(stream):
            self.rt._poll_device()
        self.assertIn("boom", stream.getvalue())

    def test_dispatch_safely_and_handle_event(self) -> None:
        self.assertEqual(self.rt._dispatch_safely(lambda: 5), 5)
        stream = io.StringIO()
        with contextlib.redirect_stderr(stream):
            self.assertIsNone(
                self.rt._dispatch_safely(lambda: (_ for _ in ()).throw(RuntimeError("fail")))
            )
        self.assertIn("fail", stream.getvalue())
        self._started_deck_runtime()
        self._set_active(fakes.MW)
        self.rt._handle_event(ButtonEvent("A", True))
        self.rt._handle_event(ButtonEvent("A", False))
        self.rt._handle_event(DirectionEvent("left", True))
        self.assertIn("left", self.rt._directions_down)
        self.rt._handle_event(DirectionEvent("left", False))
        self.assertFalse(self.rt._directions_down)


class ActiveWindowTests(ControllerTestBase):
    def test_current_deck_id_variants(self) -> None:
        self.assertEqual(self.rt._current_deck_id(), 42)
        fakes.MW.col.decks.current_id = None
        self.assertIsNone(self.rt._current_deck_id())
        fakes.MW.col = None
        self.assertIsNone(self.rt._current_deck_id())

    def test_active_window_helpers(self) -> None:
        widget = fakes.QWidget()
        self.assertTrue(self.rt._is_active_visible(widget))
        widget.active = False
        self.assertFalse(self.rt._is_active_visible(widget))
        fakes.APP.popup = widget
        self.assertEqual(self.rt._active_popup_or_modal(fakes.APP), widget)
        fakes.APP.popup = None
        fakes.APP.modal = widget
        widget.visible = True
        widget.active = True
        self.assertEqual(self.rt._active_popup_or_modal(fakes.APP), widget)
        fakes.APP.modal = None
        self.assertIsNone(self.rt._active_popup_or_modal(fakes.APP))

    def test_active_window_returns_overlay_popup_or_window(self) -> None:
        popup = fakes.QWidget()
        fakes.APP.popup = popup
        self.assertEqual(self.rt._active_window(), popup)
        fakes.APP.popup = None
        fakes.APP.modal = popup
        self.assertEqual(self.rt._active_window(), popup)
        fakes.APP.modal = None
        fakes.APP.top_levels = []
        fakes.MW.visible = False
        fakes.MW.active = False
        self.assertIsNone(self.rt._active_window())
        fakes.QApplication.instance_obj = None
        self.assertIsNone(self.rt._active_window())

    def test_pick_active_window_and_pin(self) -> None:
        other = fakes.QWidget()
        self.assertEqual(self.rt._pick_active_window([other]), other)
        fakes.MW.active = True
        self.assertEqual(self.rt._pick_active_window([fakes.MW]), fakes.MW)
        fakes.MW.active = False
        self.assertIsNone(self.rt._pick_active_window([]))
        fakes.APP.popup = other
        self.assertEqual(self.rt._active_popup(), other)

    def test_active_context_and_states(self) -> None:
        popup = fakes.QWidget()
        fakes.APP.popup = popup
        self.assertEqual(self.rt._active_context(), ("dialog", popup))
        fakes.APP.popup = None
        self._set_active(fakes.MW)
        fakes.MW.state = "deckBrowser"
        self.assertEqual(self.rt._active_context()[0], "deckbrowser")
        fakes.MW.state = "overview"
        self.assertEqual(self.rt._active_context()[0], "overview")
        fakes.MW.state = "review"
        fakes.MW.reviewer.state = "question"
        fakes.MW.reviewer.card = fakes.FakeCard()
        self.assertEqual(self.rt._active_context(), ("review", "question"))
        fakes.MW.reviewer.card = None
        self.assertIsNone(self.rt._main_context())
        fakes.MW.reviewer = None
        self.assertIsNone(self.rt._main_context())
        fakes.MW.state = "other"
        self.assertIsNone(self.rt._main_context())

    def test_active_context_hidden_and_other_windows(self) -> None:
        self._set_active(fakes.MW)
        fakes.MW.visible = False
        self.assertIsNone(self.rt._active_context())
        browser = fakes.FakeBrowser()
        browser.visible = True
        browser.active = True
        fakes.APP.top_levels = [fakes.MW, browser]
        fakes.MW.visible = False
        self.assertEqual(self.rt._other_window_context(browser), ("browser", browser))
        dialog = fakes.QWidget()
        self.assertEqual(self.rt._other_window_context(dialog), ("dialog", dialog))
        fakes.MW.state = "deckBrowser"
        fakes.MW.visible = True
        fakes.MW.active = True
        fakes.APP.top_levels = [fakes.MW]
        self.assertEqual(self.rt._active_context()[0], "deckbrowser")


class ButtonDispatchTests(ControllerTestBase):
    def test_button_press_all_context_kinds(self) -> None:
        self.rt._on_button_press("unknown")
        self._set_active(fakes.MW)
        fakes.MW.state = "deckBrowser"
        self.rt._on_button_press("unknown")
        fakes.MW.state = "overview"
        self.rt._on_button_press("unknown")
        fakes.MW.state = "review"
        fakes.MW.reviewer.state = "question"
        self.rt._on_button_press("unknown")
        browser = fakes.FakeBrowser()
        self._set_active(browser)
        self.rt._on_button_press("unknown")
        dialog = fakes.QWidget()
        self._set_active(dialog)
        self.rt._on_button_press("unknown")

    def test_button_mapping_dispatch(self) -> None:
        self._started_deck_runtime()
        self.rt._deck_button("home")
        self._set_active(fakes.MW)
        fakes.MW.state = "overview"
        self.rt._overview_button("A")
        fakes.MW.state = "review"
        fakes.MW.reviewer.state = "question"
        self.rt._review_button("A", "question")
        self.rt._review_button("A", "answer")
        self.rt._review_button("A", "other")
        self.rt._review_button("home", "question")
        browser = fakes.FakeBrowser()
        self.rt._browser_button("A", browser)
        self.rt._browser_button("X", browser)
        self.rt._browser_button("unknown", browser)
        dialog = fakes.QWidget()
        self.rt._dialog_button("A", dialog)
        self.rt._dialog_button("home", dialog)
        self.rt._dialog_button("unknown", dialog)
        preview = type("BrowserPreviewer", (fakes.QWidget,), {})()
        self.rt._dialog_button("A", preview)
        self.rt._dialog_button("X", preview)
        self.assertTrue(preview.closed)

    def test_deck_direction_and_overview_direction(self) -> None:
        self.rt._deck_direction("up", repeat=False)
        self.rt._deck_direction("down", repeat=True)
        self.rt._deck_direction("left", repeat=False)
        self.rt._deck_direction("right", repeat=False)
        fakes.MW.state = "overview"
        self.rt._overview_direction("right", repeat=False)
        self.rt._overview_direction("left", repeat=True)
        self.rt._overview_direction("unknown", repeat=False)
        self.assertEqual(fakes.MW.overview.links, ["study"])

    def test_review_direction_and_scroll(self) -> None:
        self.rt._review_direction("up", repeat=False)
        self.rt._review_direction("down", repeat=True)
        self.rt._review_direction("left", repeat=False)
        self.rt._review_direction("right", repeat=False)
        self.rt._review_direction("unknown", repeat=False)
        fakes.MW.state = "review"
        self.rt._review_direction("up", repeat=False)
        self.assertTrue(fakes.MW.web.evals)

    def test_browser_and_dialog_direction(self) -> None:
        browser = fakes.FakeBrowser()
        self.assertFalse(self.rt._browser_direction(browser, "unknown"))
        self.assertTrue(self.rt._browser_direction(browser, "down"))
        browser.table._view = None
        self.assertFalse(self.rt._browser_direction(browser, "down"))
        dialog = fakes.QWidget()
        self.assertTrue(self.rt._dialog_direction_action(dialog, "up"))

    def test_direction_action_all_contexts(self) -> None:
        self._set_active(fakes.MW)
        fakes.MW.state = "deckBrowser"
        self.assertTrue(self.rt._direction_action("up", repeat=False))
        fakes.MW.state = "overview"
        self.rt._direction_action("unknown", repeat=False)
        fakes.MW.state = "review"
        fakes.MW.reviewer.state = "question"
        self.rt._direction_action("unknown", repeat=False)
        browser = fakes.FakeBrowser()
        self._set_active(browser)
        self.rt._direction_action("unknown", repeat=False)
        dialog = fakes.QWidget()
        self._set_active(dialog)
        self.rt._direction_action("up", repeat=False)
        self._no_active()
        self.assertFalse(self.rt._direction_action("up", repeat=False))
        object.__setattr__(self.rt, "_active_context", lambda: ("unknown", None))
        self.assertFalse(self.rt._direction_action("up", repeat=False))

    def test_direction_press_release_and_repeat_controls(self) -> None:
        self.rt._on_direction_press("up")
        self._set_active(fakes.MW)
        fakes.MW.state = "deckBrowser"
        self.rt._started = True
        self.rt._on_direction_press("up")
        self.assertTrue(self.rt._repeat_delay_timer.active)
        self.rt._on_direction_release("down")
        self.rt._on_direction_release("up")
        self.assertIsNone(self.rt._repeat_direction)
        self.rt._repeat_direction = "up"
        self.rt._repeat_kind = "deckbrowser"
        self.assertTrue(self.rt._repeat_ready())
        self.rt._repeat_direction = None
        self.assertFalse(self.rt._repeat_ready())
        self.assertFalse(self.rt._run_repeat())
        self.rt._repeat_direction = "up"
        self.assertTrue(self.rt._run_repeat())

    def test_repeat_timers_and_tick(self) -> None:
        self.rt._begin_repeat()
        self._set_active(fakes.MW)
        fakes.MW.state = "deckBrowser"
        self.rt._repeat_direction = "up"
        self.rt._repeat_kind = "deckbrowser"
        self.rt._begin_repeat()
        self.assertTrue(self.rt._repeat_timer.active)
        self.rt._directions_down.add("up")
        self.rt._repeat_tick()
        self.rt._directions_down.clear()
        self.rt._repeat_tick()
        self.rt._stop_repeat()
        fakes.MW.state = "overview"
        self.rt._repeat_direction = "up"
        self.rt._repeat_kind = "deckbrowser"
        self.rt._directions_down.add("up")
        self.rt._repeat_tick()
        fakes.MW.state = "deckBrowser"
        self.rt._repeat_direction = "left"
        self.rt._repeat_kind = "deckbrowser"
        self.rt._begin_repeat()
        self.assertIsNone(self.rt._repeat_direction)


class PageStub:
    def __init__(self, result: object = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error

    def page(self) -> object:
        if self.error is not None:
            raise self.error
        return self.result


class CoverageGapTests(ControllerTestBase):
    def test_scan_opens_discovered_device(self) -> None:
        self.rt._started = True
        device = self._info()
        self.backend.device = device
        self.backend.handle = FakeHandle(device)
        self.rt._scan()
        self.assertTrue(self.rt._connected)
        self.assertEqual(self.backend.opened, [device])
        self.rt._disconnect()

    def test_active_popup_none_app_and_invisible_window(self) -> None:
        fakes.QApplication.instance_obj = None
        self.assertIsNone(self.rt._active_popup())
        invisible = fakes.QWidget()
        invisible.visible = False
        object.__setattr__(self.rt, "_active_window", lambda: invisible)
        self.assertIsNone(self.rt._active_context())

    def test_button_press_without_context(self) -> None:
        self._no_active()
        self.rt._on_button_press("unknown")
        self.rt._on_direction_press("up")

    def test_deck_action_methods(self) -> None:
        self._started_deck_runtime()
        self.rt._deck_open()
        self.rt._deck_toggle()
        self.rt._deck_collapse()
        self.rt._deck_expand()
        self.assertEqual(len(fakes.MW.web._page.scripts), 4)

    def test_js_result_parsing_and_handlers(self) -> None:
        self._started_deck_runtime()
        self.rt._deck_anchor = 2
        self.assertEqual(self.rt._coerce_int("12"), 12)
        self.assertIsNone(self.rt._coerce_int("bad"))
        self.assertEqual(self.rt._parse_js_result({"id": 3}), {"id": 3})
        self.assertEqual(self.rt._parse_js_result('{"id": 4}'), {"id": 4})
        self.assertIsNone(self.rt._parse_js_result(""))
        self.assertIsNone(self.rt._parse_js_result("not-json"))
        self.assertIsNone(self.rt._parse_js_result("[1, 2]"))
        self.assertIsNone(self.rt._parse_js_result(7))
        self.rt._handle_deck_eval_result(None, "open", refresh_after=True)
        self.rt._handle_deck_eval_result('{"id": "bad"}', "open", refresh_after=True)
        self.rt._handle_deck_eval_result({"id": 8}, "open", refresh_after=False)
        self.assertEqual(self.rt._deck_anchor, 8)
        fakes.QTimer.scheduled.clear()
        self.rt._handle_deck_eval_result({"id": 9}, "toggle", refresh_after=True)
        self.assertEqual(len(fakes.QTimer.scheduled), 1)
        self.assertEqual(self.rt._deck_anchor, 9)

    def test_ensure_deck_and_retry_handlers(self) -> None:
        self._started_deck_runtime()
        self.rt._ensure_deck(None, retries=1)
        self.rt._anchor_seq = 5
        self.rt._handle_ensure_result(None, 4, None, 1, "ensure")
        self.rt._handle_ensure_result(None, 5, None, 1, "ensure")
        saved = list(fakes.QTimer.scheduled)
        fakes.QTimer.scheduled.clear()
        saved[-1][1]()
        self.assertIsNone(self.rt._deck_anchor)
        seq = self.rt._anchor_seq
        self.rt._handle_ensure_result({"id": 12}, seq, None, 0, "ensure")
        self.rt._handle_ensure_result({"id": 13}, seq + 1, None, 0, "ensure")
        self.rt._handle_ensure_result({"id": "bad"}, seq, None, 0, "ensure")
        self.assertEqual(self.rt._deck_anchor, 12)
        self.assertFalse(self.rt._should_retry_deck(99, 1))

    def test_deck_selection_restore_and_refresh(self) -> None:
        self.rt._restore_deck_selection()
        self.rt._refresh_deck_selection()
        self._started_deck_runtime()
        self.rt._deck_anchor = 5
        self.rt._restore_deck_selection()
        self.rt._deck_anchor = None
        fakes.MW.col.decks.current_id = 42
        self.rt._restore_deck_selection()
        self.rt._refresh_deck_selection()
        self.rt._started = False
        self.rt._ensure_deck(None, retries=1)

    def test_run_deck_js_error_paths(self) -> None:
        fakes.MW.web = PageStub(error=RuntimeError("closed"))
        self.rt._run_deck_js("x", lambda _result: None)
        fakes.MW.web = PageStub(error=ValueError("boom"))
        stream = io.StringIO()
        with contextlib.redirect_stderr(stream):
            self.rt._run_deck_js("x", lambda _result: None)
        self.assertIn("ValueError: boom", stream.getvalue())
        fakes.MW.web = PageStub(result=None)
        self.rt._run_deck_js("x", lambda _result: None)
        self._started_deck_runtime()
        self.rt._handle_deck_eval_result({"id": 77}, "toggle", refresh_after=True)
        scheduled = fakes.QTimer.scheduled[-1][1]
        scheduled()

    def test_deck_options_and_action_methods(self) -> None:
        self._started_deck_runtime()
        self.rt._deck_anchor = 7
        self.rt._deck_options()
        self.assertEqual(fakes.display_calls, [7])
        fakes.MW.state = "overview"
        self.rt._deck_anchor = None
        fakes.MW.col.decks.current_id = None
        self.rt._deck_options()
        fakes.MW.col.decks.current_id = 9
        self.rt._deck_options()
        self.assertEqual(fakes.display_calls, [7, 9])
        self.rt._show_answer()
        self.rt._back_to_overview()
        self.rt._card_info()
        self.rt._replay_audio()
        self.rt._toggle_io_masks()
        self.rt._sync()
        self.rt._open_browser()
        self.rt._open_stats()
        self.rt._open_add()
        self.assertEqual(fakes.MW.sync_calls, 1)
        self.assertEqual(fakes.MW.browse_calls, 1)
        self.assertEqual(fakes.MW.stats_calls, 1)
        self.assertEqual(fakes.MW.add_calls, 1)

    def test_answer_and_grade_paths(self) -> None:
        card = fakes.FakeCard()
        self.rt._answer_button_count(card)
        fakes.MW.col = None
        self.assertEqual(self.rt._answer_button_count(card), 4)
        fakes.MW.col = fakes.FakeCol()
        fakes.MW.col.sched.error = RuntimeError("sched")
        self.assertEqual(self.rt._answer_button_count(card), 4)
        fakes.MW.state = "deckBrowser"
        self.rt._grade("good")
        fakes.MW.state = "review"
        reviewer = fakes.MW.reviewer
        reviewer.state = "question"
        self.rt._grade("good")
        reviewer.state = "answer"
        reviewer.card = None
        self.rt._grade("good")
        reviewer.card = card
        fakes.MW.col.sched.error = None
        self.rt._grade("good")
        self.assertEqual(reviewer.answers, [3])
        reviewer.state = "question"
        self.rt._show_answer()
        self.assertEqual(reviewer.shown, 1)
        fakes.MW.reviewer = None
        self.rt._show_answer()
        self.rt._grade("good")
        self.rt._card_info()
        self.rt._replay_audio()
        fakes.MW.reviewer = reviewer
        fakes.MW.state = "review"
        self.rt._card_info()
        self.rt._replay_audio()
        self.rt._toggle_io_masks()
        self.rt._back_to_overview()
        self.assertEqual(fakes.MW.states, ["overview"])
        fakes.MW.undo_info.can_undo = False
        fakes.MW.undo_info.can_redo = False
        self.rt._undo()
        self.rt._redo()

    def test_fullscreen_focus_and_browser_methods(self) -> None:
        browser = fakes.FakeBrowser()
        browser.fullscreen = True
        self.rt._browser_fullscreen(browser)
        self.assertFalse(browser.fullscreen)
        browser.fullscreen = False
        self.rt._toggle_fullscreen(browser)
        self.assertTrue(browser.fullscreen)
        browser.fullscreen = False
        self.rt._toggle_fullscreen()
        self.rt._browser_close(browser)
        self.rt._browser_undo(browser)
        self.rt._browser_redo(browser)
        self.rt._focus_main()
        self.assertTrue(fakes.MW.activated)
        self.assertTrue(fakes.MW.raised)
        self.assertFalse(self.rt._browser_move(browser, 99))

    def test_dialog_helpers_and_escape(self) -> None:
        dialog = fakes.QDialog()
        dialog.visible = True
        popup = fakes.QWidget()
        fakes.APP.popup = popup
        self.rt._dialog_direction(dialog, "up")
        fakes.APP.popup = None
        item = fakes.QAbstractItemView()
        fakes.QApplication.focus_widget = item
        self.rt._dialog_direction(dialog, "down")
        fakes.QApplication.focus_widget = fakes.QWidget()
        self.rt._dialog_direction(dialog, "left")
        self.rt._dialog_focus_previous(dialog)
        dialog.focus_next_result = False
        self.rt._dialog_focus_step(dialog, forward=True)
        button = fakes.QAbstractButton()
        fakes.QApplication.focus_widget = button
        self.rt._dialog_activate(dialog)
        fakes.QApplication.focus_widget = None
        self.rt._dialog_activate(dialog)
        fakes.APP.popup = dialog
        self.rt._dialog_escape(dialog)
        self.assertTrue(dialog.rejected)
        self.rt._reject_dialog(fakes.QWidget())

    def test_status_fields_dialog_and_show_status(self) -> None:
        fields = self.rt._status_fields()
        self.assertFalse(fields[0])
        info = self._info()
        self.rt._connected = True
        self.rt._device = info
        self.assertTrue(self.rt._status_fields()[0])
        fakes.QApplication.primary_screen = fakes.FakeScreen(500, 800)
        dialog = self.rt._create_status_dialog("<p>status</p>")
        self.assertEqual(dialog.size, (680, 420))
        fakes.QApplication.primary_screen = None
        dialog2 = self.rt._create_status_dialog("<p>status</p>")
        self.assertEqual(dialog2.size, (680, 640))
        self.rt.show_status()


class ReloadErrorTests(unittest.TestCase):
    def test_missing_anki_window_raises_on_reload(self) -> None:
        aqt = sys.modules["aqt"]
        aqt.mw = None
        with self.assertRaises(RuntimeError):
            importlib.reload(controller)
        aqt.mw = fakes.MW
        importlib.reload(controller)
        fakes.reset_fakes()
