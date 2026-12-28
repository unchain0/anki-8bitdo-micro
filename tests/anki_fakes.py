# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: N802
"""Minimal PyQt6 and Anki stubs for controller unit tests."""

from __future__ import annotations

import sys
import types
from enum import IntEnum
from typing import Any, ClassVar


class FakeSignal:
    def __init__(self) -> None:
        self.callbacks: list[Any] = []

    def connect(self, callback: Any) -> None:
        self.callbacks.append(callback)

    def emit(self, *args: object) -> None:
        for callback in list(self.callbacks):
            callback(*args)


class FakeKey(IntEnum):
    Key_Up = 1
    Key_Down = 2
    Key_Left = 3
    Key_Right = 4
    Key_Return = 5
    Key_Escape = 6
    Key_PageUp = 7
    Key_PageDown = 8


class Qt:
    Key = FakeKey


class QObject:
    def __init__(self, *args: object, **kwargs: object) -> None:
        del args, kwargs


class QTimer(QObject):
    scheduled: ClassVar[list[tuple[int, Any]]] = []

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        self.interval = 0
        self.single_shot = False
        self.active = False
        self.timeout = FakeSignal()

    def setInterval(self, value: int) -> None:
        self.interval = value

    def setSingleShot(self, value: bool) -> None:
        self.single_shot = value

    def start(self, interval: int | None = None) -> None:
        if interval is not None:
            self.interval = interval
        self.active = True

    def stop(self) -> None:
        self.active = False

    @classmethod
    def singleShot(cls, ms: int, callback: Any) -> None:
        cls.scheduled.append((ms, callback))


class QSocketNotifier(QObject):
    class Type(IntEnum):
        """Socket notifier event kinds."""

        Read = 1

    def __init__(self, fd: object, kind: int, parent: object = None) -> None:
        super().__init__(parent)
        self.fd = fd
        self.kind = kind
        self.activated = FakeSignal()
        self.enabled = True
        self.deleted = False

    def setEnabled(self, value: bool) -> None:
        self.enabled = value

    def deleteLater(self) -> None:
        self.deleted = True


class QWidget(QObject):
    def __init__(self, parent: object = None) -> None:
        super().__init__(parent)
        self.parent = parent
        self.visible = True
        self.active = True
        self.title = ""
        self.fullscreen = False
        self.closed = False
        self.focused = False
        self.activated = False
        self.raised = False
        self.focus_next_calls = 0
        self.focus_previous_calls = 0
        self.focus_next_result = True
        self.focus_previous_result = True
        self.size = (0, 0)

    def isVisible(self) -> bool:
        return self.visible

    def isActiveWindow(self) -> bool:
        return self.active

    def windowTitle(self) -> str:
        return self.title

    def setWindowTitle(self, title: str) -> None:
        self.title = title

    def close(self) -> None:
        self.closed = True

    def showNormal(self) -> None:
        self.fullscreen = False

    def showFullScreen(self) -> None:
        self.fullscreen = True

    def isFullScreen(self) -> bool:
        return self.fullscreen

    def focusNextChild(self) -> bool:
        self.focus_next_calls += 1
        return self.focus_next_result

    def focusPreviousChild(self) -> bool:
        self.focus_previous_calls += 1
        return self.focus_previous_result

    def setFocus(self) -> None:
        self.focused = True

    def activateWindow(self) -> None:
        self.activated = True

    def raise_(self) -> None:
        self.raised = True

    def resize(self, width: int, height: int) -> None:
        self.size = (width, height)

    def width(self) -> int:
        return self.size[0]

    def height(self) -> int:
        return self.size[1]


class QAbstractButton(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.clicks = 0
        self.default = False

    def click(self) -> None:
        self.clicks += 1

    def setDefault(self, value: bool) -> None:
        self.default = value


class QAbstractItemView(QWidget):
    pass


class QDialog(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.modal = False
        self.accepted = False
        self.rejected = False
        self.executed = False

    def setModal(self, value: bool) -> None:
        self.modal = value

    def accept(self) -> None:
        self.accepted = True

    def reject(self) -> None:
        self.rejected = True

    def exec(self) -> int:
        self.executed = True
        return 0


class QDialogButtonBox(QWidget):
    class StandardButton(IntEnum):
        """Dialog button box standard button kinds."""

        Close = 1

    def __init__(self, standard: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.standard = standard
        self.accepted = FakeSignal()
        self.rejected = FakeSignal()
        self.close_button = QAbstractButton(self)

    def button(self, standard: int) -> QAbstractButton:
        del standard
        return self.close_button


class QTextBrowser(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.html = ""
        self.open_links = True

    def setHtml(self, html: str) -> None:
        self.html = html

    def setOpenExternalLinks(self, value: bool) -> None:
        self.open_links = value


class QVBoxLayout(QObject):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.widgets: list[QWidget] = []

    def addWidget(self, widget: QWidget) -> None:
        self.widgets.append(widget)


class FakeGeometry:
    def __init__(self, height: int = 800, width: int = 800) -> None:
        self.height_value = height
        self.width_value = width

    def height(self) -> int:
        return self.height_value

    def width(self) -> int:
        return self.width_value


class FakeScreen:
    def __init__(self, height: int = 800, width: int = 800) -> None:
        self.geometry = FakeGeometry(height, width)

    def availableGeometry(self) -> FakeGeometry:
        return self.geometry


class FakeApplication:
    def __init__(self) -> None:
        self.popup: object = None
        self.modal: object = None
        self.top_levels: list[object] = []

    def activePopupWidget(self) -> object:
        return self.popup

    def activeModalWidget(self) -> object:
        return self.modal

    def topLevelWidgets(self) -> list[object]:
        return self.top_levels


class QApplication:
    instance_obj: FakeApplication | None = None
    focus_widget: object = None
    primary_screen: object = None

    @classmethod
    def instance(cls) -> FakeApplication | None:
        return cls.instance_obj

    @classmethod
    def focusWidget(cls) -> object:
        return cls.focus_widget

    @classmethod
    def primaryScreen(cls) -> object:
        return cls.primary_screen


class QTest:
    key_clicks: ClassVar[list[tuple[object, object]]] = []

    @staticmethod
    def keyClick(widget: object, key: object) -> None:
        QTest.key_clicks.append((widget, key))


class FakePage:
    def __init__(self) -> None:
        self.scripts: list[str] = []
        self.callbacks: list[Any] = []

    def runJavaScript(self, script: str, callback: Any) -> None:
        self.scripts.append(script)
        self.callbacks.append(callback)


class FakeWeb:
    def __init__(self) -> None:
        self._page = FakePage()
        self.evals: list[str] = []
        self.focus_calls = 0

    def page(self) -> FakePage:
        return self._page

    def eval(self, script: str) -> None:
        self.evals.append(script)

    def setFocus(self) -> None:
        self.focus_calls += 1


class FakeAction:
    def __init__(self, title: str, parent: object = None) -> None:
        self.title = title
        self.parent = parent
        self.triggered = FakeSignal()


class FakeMenuTools:
    def __init__(self) -> None:
        self.actions: list[FakeAction] = []

    def addAction(self, action: FakeAction) -> None:
        self.actions.append(action)


class FakeForm:
    def __init__(self) -> None:
        self.menuTools = FakeMenuTools()


class FakeAddonManager:
    def __init__(self) -> None:
        self.config: object = {}

    def getConfig(self, name: str) -> object:
        del name
        if isinstance(self.config, Exception):
            raise self.config
        return self.config


class FakeDecks:
    def __init__(self) -> None:
        self.current_id: int | None = 42

    def get_current_id(self) -> int | None:
        return self.current_id


class FakeScheduler:
    def __init__(self) -> None:
        self.button_count = 4
        self.error: Exception | None = None

    def answerButtons(self, card: object) -> int:
        del card
        if self.error is not None:
            raise self.error
        return self.button_count


class FakeCol:
    def __init__(self) -> None:
        self.decks = FakeDecks()
        self.sched = FakeScheduler()


class FakeCard:
    def __init__(self) -> None:
        self.id = 77


class FakeReviewer:
    def __init__(self) -> None:
        self.state = "question"
        self.card: FakeCard | None = FakeCard()
        self.shown = 0
        self.answers: list[int] = []
        self.card_info_calls = 0
        self.audio_calls = 0

    def _showAnswer(self) -> None:
        self.shown += 1
        self.state = "answer"

    def _answerCard(self, ease: int) -> None:
        self.answers.append(ease)
        self.state = "question"

    def on_card_info(self) -> None:
        self.card_info_calls += 1

    def replayAudio(self) -> None:
        self.audio_calls += 1


class FakeOverview:
    def __init__(self) -> None:
        self.links: list[str] = []

    def _linkHandler(self, action: str) -> None:
        self.links.append(action)


class FakeUndoInfo:
    def __init__(self) -> None:
        self.can_undo = True
        self.can_redo = True


class FakeMainWindow(QWidget):
    def __init__(self) -> None:
        super().__init__(None)
        self.state = "deckBrowser"
        self.form = FakeForm()
        self.addonManager = FakeAddonManager()
        self.col: FakeCol | None = FakeCol()
        self.reviewer: FakeReviewer | None = FakeReviewer()
        self.overview = FakeOverview()
        self.web = FakeWeb()
        self.undo_info = FakeUndoInfo()
        self.undo_calls = 0
        self.redo_calls = 0
        self.sync_calls = 0
        self.browse_calls = 0
        self.stats_calls = 0
        self.add_calls = 0
        self.states: list[str] = []

    def undo_actions_info(self) -> FakeUndoInfo:
        return self.undo_info

    def undo(self) -> None:
        self.undo_calls += 1

    def redo(self) -> None:
        self.redo_calls += 1

    def onSync(self) -> None:
        self.sync_calls += 1

    def onBrowse(self) -> None:
        self.browse_calls += 1

    def onStats(self) -> None:
        self.stats_calls += 1

    def onAddCard(self) -> None:
        self.add_calls += 1

    def moveToState(self, state: str) -> None:
        self.state = state
        self.states.append(state)

    def activateWindow(self) -> None:
        self.activated = True

    def raise_(self) -> None:
        self.raised = True


class FakeTable:
    def __init__(self) -> None:
        self.count = 7
        self._view = FakeView()

    def len(self) -> int:
        return self.count


class FakeView(QWidget):
    pass


class FakeBrowser(QWidget):
    def __init__(self) -> None:
        super().__init__(None)
        self.table = FakeTable()
        self.preview_calls = 0
        self.undo_calls = 0
        self.redo_calls = 0
        self.closed = False

    def onTogglePreview(self) -> None:
        self.preview_calls += 1

    def close(self) -> None:
        self.closed = True

    def undo(self) -> None:
        self.undo_calls += 1

    def redo(self) -> None:
        self.redo_calls += 1


class FakeGuiHooks:
    def __init__(self) -> None:
        self.profile_did_open: list[Any] = []
        self.profile_will_close: list[Any] = []
        self.state_did_change: list[Any] = []
        self.deck_browser_did_render: list[Any] = []


class FakeQAction(FakeAction):
    pass


display_calls: list[int] = []
tooltip_calls: list[tuple[str, object]] = []
gui_hooks = FakeGuiHooks()
MW = FakeMainWindow()
APP = FakeApplication()
QApplication.instance_obj = APP


def qconnect(signal: FakeSignal, callback: Any) -> None:
    signal.connect(callback)


def display_options_for_deck_id(deck_id: int) -> None:
    display_calls.append(deck_id)


def tooltip(message: str, parent: object = None) -> None:
    tooltip_calls.append((message, parent))


def _module(name: str) -> types.ModuleType:
    module = types.ModuleType(name)
    sys.modules[name] = module
    return module


def _export(module: types.ModuleType, **values: object) -> None:
    module.__dict__.update(values)


def _install_qt_modules() -> None:
    pyqt6 = _module("PyQt6")
    qtcore = _module("PyQt6.QtCore")
    qttest = _module("PyQt6.QtTest")
    qtwidgets = _module("PyQt6.QtWidgets")
    _export(
        qtcore,
        QObject=QObject,
        QSocketNotifier=QSocketNotifier,
        Qt=Qt,
        QTimer=QTimer,
    )
    _export(qttest, QTest=QTest)
    _export(
        qtwidgets,
        QAbstractButton=QAbstractButton,
        QAbstractItemView=QAbstractItemView,
        QApplication=QApplication,
        QDialog=QDialog,
        QDialogButtonBox=QDialogButtonBox,
        QTextBrowser=QTextBrowser,
        QVBoxLayout=QVBoxLayout,
        QWidget=QWidget,
    )
    _export(pyqt6, QtCore=qtcore, QtTest=qttest, QtWidgets=qtwidgets)


def _install_aqt_modules() -> None:
    aqt = _module("aqt")
    browser_pkg = _module("aqt.browser")
    browser_mod = _module("aqt.browser.browser")
    deckoptions = _module("aqt.deckoptions")
    aqt_qt = _module("aqt.qt")
    aqt_utils = _module("aqt.utils")
    _export(browser_mod, Browser=FakeBrowser)
    _export(deckoptions, display_options_for_deck_id=display_options_for_deck_id)
    _export(aqt_qt, QAction=FakeQAction, qconnect=qconnect)
    _export(aqt_utils, tooltip=tooltip)
    _export(browser_pkg, browser=browser_mod)
    _export(
        aqt,
        browser=browser_pkg,
        deckoptions=deckoptions,
        qt=aqt_qt,
        utils=aqt_utils,
        mw=MW,
        gui_hooks=gui_hooks,
    )


def install_fake_modules() -> None:
    _install_qt_modules()
    _install_aqt_modules()


def reset_fakes() -> None:
    QTimer.scheduled.clear()
    QTest.key_clicks.clear()
    display_calls.clear()
    tooltip_calls.clear()
    QApplication.instance_obj = APP
    QApplication.focus_widget = None
    QApplication.primary_screen = None
    APP.popup = None
    APP.modal = None
    APP.top_levels = []
    MW.state = "deckBrowser"
    MW.col = FakeCol()
    MW.reviewer = FakeReviewer()
    MW.overview = FakeOverview()
    MW.web = FakeWeb()
    MW.undo_info = FakeUndoInfo()
    MW.form = FakeForm()
    MW.addonManager = FakeAddonManager()
    MW.visible = True
    MW.active = True
    MW.fullscreen = False
    MW.closed = False
    MW.activated = False
    MW.raised = False
    MW.undo_calls = 0
    MW.redo_calls = 0
    MW.sync_calls = 0
    MW.browse_calls = 0
    MW.stats_calls = 0
    MW.add_calls = 0
    MW.states = []
    gui_hooks.profile_did_open.clear()
    gui_hooks.profile_will_close.clear()
    gui_hooks.state_did_change.clear()
    gui_hooks.deck_browser_did_render.clear()
