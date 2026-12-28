# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import argparse
import json
import os
import pickle
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import suppress
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ADDON_SRC = ROOT / "anki_8bitdo_micro"
E2E_DIR = Path(__file__).resolve().parent
AGENT = E2E_DIR / "agent.py"
VIRTUAL_SOURCE = E2E_DIR / "virtual_gamepad.c"
DEVICE_NAME = "8BitDo Micro gamepad E2E"
DECK_NAME = "8BitDo E2E Test"
PARENT_CARDS = 6
TOTAL_CARDS = 7

PASS = 0
FAIL = 0
SKIP = 0
FAILURES: list[str] = []


def log(message: str = "") -> None:
    print(message, flush=True)


def check(condition: bool, message: str) -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        log(f"PASS: {message}")
    else:
        FAIL += 1
        FAILURES.append(message)
        log(f"FAIL: {message}")


def skip(message: str) -> None:
    global SKIP
    SKIP += 1
    log(f"SKIP: {message}")


def _browser_row(status: dict[str, Any]) -> int:
    row = status.get("browser_row")
    return row if isinstance(row, int) else 0


def _find_tools() -> tuple[str | None, str | None]:
    anki = shutil.which(os.environ.get("ANKI_BIN", "anki"))
    compiler = shutil.which("cc") or shutil.which("gcc")
    return anki, compiler


def _uinput_problem() -> str | None:
    if not Path("/dev/uinput").exists():
        return "/dev/uinput not available"
    if not os.access("/dev/uinput", os.W_OK):
        return "/dev/uinput is not writable"
    return None


def ensure_prerequisites() -> tuple[str, str] | None:
    anki, compiler = _find_tools()
    if not anki:
        skip("Anki executable not found")
        return None
    if not compiler:
        skip("C compiler not found")
        return None
    problem = _uinput_problem()
    if problem:
        skip(problem)
        return None
    return anki, compiler


def _profile_names(prefs_src: Path) -> list[str]:
    con = sqlite3.connect(f"file:{prefs_src}?mode=ro", uri=True)
    try:
        return [
            row[0]
            for row in con.execute(
                "select name from profiles where name != '_global' order by name"
            )
        ]
    finally:
        con.close()


def _has_collection(source_base: Path, name: str) -> bool:
    return (source_base / name / "collection.anki2").exists()


def _first_usable_profile(source_base: Path, profiles: list[str]) -> str | None:
    for name in profiles:
        if _has_collection(source_base, name):
            return name
    return None


def _choose_profile(source_base: Path, profiles: list[str]) -> str:
    preferred = os.environ.get("ANKI_E2E_PROFILE", "User 1")
    if preferred in profiles:
        profile: str | None = preferred
    else:
        profile = _first_usable_profile(source_base, profiles)
    if profile is None or not _has_collection(source_base, profile):
        raise RuntimeError("No usable Anki profile found")
    return profile


def _copy_profile_files(
    source_base: Path,
    profile: str,
    prefs_src: Path,
    dest_base: Path,
    profile_dir: Path,
) -> None:
    src_dir = source_base / profile
    shutil.copy2(src_dir / "collection.anki2", profile_dir / "collection.anki2")
    for name in ("collection.anki2-wal", "collection.media.db2"):
        if (src_dir / name).exists():
            shutil.copy2(src_dir / name, profile_dir / name)
    shutil.copy2(prefs_src, dest_base / "prefs21.db")


def _strip_sync_settings(dst_prefs: Path, profile: str) -> None:
    con = sqlite3.connect(str(dst_prefs))
    try:
        row = con.execute("select data from profiles where name = ?", (profile,)).fetchone()
        if row is None:
            raise RuntimeError(f"Profile row missing: {profile}")
        data = pickle.loads(row[0])
        data["syncKey"] = ""
        data["autoSync"] = False
        data["syncMedia"] = False
        con.execute(
            "update profiles set data = ? where name = ?",
            (pickle.dumps(data, protocol=4), profile),
        )
        con.commit()
    finally:
        con.close()


def _count_cards(collection: Path) -> int:
    check_db = sqlite3.connect(str(collection))
    try:
        card_count = check_db.execute("select count(*) from cards").fetchone()[0]
    finally:
        check_db.close()
    return int(card_count)


def copy_profile(source_base: Path, dest_base: Path) -> tuple[str, Path, int]:
    prefs_src = source_base / "prefs21.db"
    if not prefs_src.exists():
        raise RuntimeError(f"Anki profile database missing: {prefs_src}")
    profiles = _profile_names(prefs_src)
    profile = _choose_profile(source_base, profiles)
    profile_dir = dest_base / profile
    profile_dir.mkdir(parents=True)
    (profile_dir / "collection.media").mkdir()
    _copy_profile_files(source_base, profile, prefs_src, dest_base, profile_dir)
    _strip_sync_settings(dest_base / "prefs21.db", profile)
    card_count = _count_cards(profile_dir / "collection.anki2")
    return profile, profile_dir, card_count


def write_agent_addon(addons_dir: Path) -> None:
    agent_dir = addons_dir / "e2e_agent"
    agent_dir.mkdir(parents=True, exist_ok=True)
    (agent_dir / "__init__.py").write_text(
        """import os
import runpy

from aqt import mw
from aqt.qt import QTimer

_path = os.environ.get("ANKI_E2E_AGENT")
if _path:
    QTimer.singleShot(1500, lambda: runpy.run_path(_path, init_globals={"mw": mw}))
""",
        encoding="utf-8",
    )
    mod = int(time.time())
    for name, package, title in (
        ("anki_8bitdo_micro", "anki_8bitdo_micro", "8BitDo Micro Controller"),
        ("e2e_agent", "e2e_agent", "Anki 8BitDo E2E Agent"),
    ):
        (addons_dir / name / "meta.json").write_text(
            json.dumps(
                {
                    "name": title,
                    "mod": mod,
                    "min_point_version": 50,
                    "max_point_version": 260904,
                    "branch_index": 0,
                    "disabled": False,
                    "conflicts": [],
                    "update_enabled": False,
                }
            ),
            encoding="utf-8",
        )


class VirtualGamepad:
    def __init__(self, binary: Path) -> None:
        self.binary = binary
        self.process: subprocess.Popen[str] | None = None

    def start(self) -> None:
        self.process = subprocess.Popen(
            [str(self.binary), DEVICE_NAME],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert self.process.stdout is not None
        line = self.process.stdout.readline().strip()
        if line != "READY":
            raise RuntimeError(f"virtual gamepad failed: {line!r}")

    def send(self, line: str) -> None:
        if self.process is None or self.process.stdin is None:
            raise RuntimeError("virtual gamepad is not running")
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def _request_stop(self, process: subprocess.Popen[str]) -> None:
        if process.stdin is None:
            return
        with suppress(OSError):
            process.stdin.write("q\n")
            process.stdin.flush()

    @staticmethod
    def _terminate_process(process: subprocess.Popen[str]) -> None:
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()

    def stop(self) -> None:
        process = self.process
        if process is None:
            return
        self._request_stop(process)
        self._terminate_process(process)
        self.process = None


class E2ERun:
    def __init__(
        self,
        anki: str,
        compiler: str,
        coverage_out: Path | None,
        keep_tmp: bool,
    ) -> None:
        self.anki = anki
        self.compiler = compiler
        self.coverage_out = coverage_out
        self.keep_tmp = keep_tmp
        self.tmp = Path(tempfile.mkdtemp(prefix="anki8bitdo-e2e-"))
        self.base = self.tmp / "base"
        self.profile = ""
        self.anki_process: subprocess.Popen[str] | None = None
        self.anki_pid = 0
        self.log_path = self.tmp / "anki.log"
        self.agent_log = self.log_path.open("w", encoding="utf-8")
        self.status_path = self.tmp / "status.json"
        self.cmd_path = self.tmp / "cmd.py"
        self.result_path = self.tmp / "result.txt"
        self.err_path = self.tmp / "agent_err.txt"
        self.virtual_binary = self.tmp / "virtual_gamepad"
        self.virtual = VirtualGamepad(self.virtual_binary)
        self.initial_cards = 0
        self.deck_id = 0
        self.first_card: int | None = None
        self.browser_row0 = 0
        self._ctl_counter = 0

    def _ask_anki_close(self) -> None:
        code = "from aqt.qt import QTimer\nflush_coverage()\nQTimer.singleShot(50, mw.close)\n"
        with suppress(Exception):
            self.send_control(code, expect_result=False)

    def _terminate_anki(self) -> None:
        process = self.anki_process
        if process is None or process.poll() is not None:
            return
        with suppress(OSError):
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            with suppress(OSError):
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)

    def _wait_for_anki_exit(self) -> None:
        process = self.anki_process
        if process is None:
            return
        deadline = time.time() + 8
        while time.time() < deadline:
            if process.poll() is not None:
                return
            time.sleep(0.2)
        self._terminate_anki()

    def _stop_anki(self) -> None:
        if not self.anki_pid:
            return
        self._ask_anki_close()
        self._wait_for_anki_exit()

    def _save_coverage(self) -> None:
        if self.coverage_out and (self.tmp / "coverage.json").exists():
            shutil.copy2(self.tmp / "coverage.json", self.coverage_out)

    def close(self) -> None:
        self.virtual.stop()
        self._stop_anki()
        with suppress(Exception):
            self.agent_log.close()
        self._save_coverage()
        if self.keep_tmp:
            log(f"Kept temp directory: {self.tmp}")
        else:
            shutil.rmtree(self.tmp, ignore_errors=True)

    def compile_virtual(self) -> None:
        subprocess.run(
            [
                self.compiler,
                "-O2",
                "-Wall",
                "-Wextra",
                "-o",
                str(self.virtual_binary),
                str(VIRTUAL_SOURCE),
            ],
            check=True,
        )

    def prepare(self) -> None:
        source_base = Path(
            os.environ.get(
                "ANKI_E2E_SOURCE_BASE",
                Path.home() / ".local" / "share" / "Anki2",
            )
        )
        self.base.mkdir()
        self.profile, _profile_dir, self.initial_cards = copy_profile(source_base, self.base)
        addons = self.base / "addons21"
        addons.mkdir()
        shutil.copytree(
            ADDON_SRC,
            addons / "anki_8bitdo_micro",
            ignore=shutil.ignore_patterns("__pycache__", "meta.json", "*.pyc"),
        )
        write_agent_addon(addons)
        self.compile_virtual()

    def start_anki(self) -> None:
        self.virtual.start()
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu"
        env["ANKI_SINGLE_INSTANCE_KEY"] = f"anki8bitdo-e2e-{os.getpid()}"
        env["ANKI_8BITDO_DEVICE_NAME"] = DEVICE_NAME
        env["ANKI_E2E_AGENT"] = str(AGENT)
        env["ANKI_E2E_STATUS"] = str(self.status_path)
        env["ANKI_E2E_CMD"] = str(self.cmd_path)
        env["ANKI_E2E_RESULT"] = str(self.result_path)
        env["ANKI_E2E_ERR"] = str(self.err_path)
        if self.coverage_out:
            env["ANKI_E2E_COVERAGE"] = str(self.tmp / "coverage.json")
        self.anki_process = subprocess.Popen(
            [self.anki, "-b", str(self.base), "-p", self.profile],
            env=env,
            stdout=self.agent_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            text=True,
        )
        self.anki_pid = self.anki_process.pid
        self.wait_for(lambda s: bool(s.get("connected")), 25, "controller connected")
        self.wait_for(
            lambda s: s.get("active_window") == "AnkiQt" and s.get("active"),
            12,
            "Anki main window ready",
        )

    def status(self) -> dict[str, Any]:
        for _ in range(20):
            try:
                return json.loads(self.status_path.read_text())
            except (OSError, json.JSONDecodeError):
                time.sleep(0.05)
        raise RuntimeError("Anki status file unavailable")

    def wait_for(self, predicate, timeout: float, what: str) -> dict[str, Any]:
        deadline = time.time() + timeout
        last: dict[str, Any] = {}
        while time.time() < deadline:
            try:
                last = json.loads(self.status_path.read_text())
            except (OSError, json.JSONDecodeError):
                time.sleep(0.1)
                continue
            if predicate(last):
                return last
            time.sleep(0.1)
        raise AssertionError(f"timeout waiting for {what}: {last}")

    def _next_control_marker(self) -> str:
        self._ctl_counter += 1
        return f"# {time.time_ns()} {self._ctl_counter}\n"

    def _wait_control_result(self, deadline: float) -> str:
        while time.time() < deadline:
            if self.result_path.exists():
                result = self.result_path.read_text()
                if result.startswith("OK "):
                    return result
                raise AssertionError(f"control command failed:\n{result}")
            time.sleep(0.05)
        raise AssertionError("control command timed out")

    def send_control(self, code: str, *, expect_result: bool = True) -> str:
        marker = self._next_control_marker()
        if expect_result:
            self.result_path.unlink(missing_ok=True)
        self.cmd_path.write_text(marker + code)
        if not expect_result:
            return ""
        return self._wait_control_result(time.time() + 5)

    def js(self, expression: str, timeout: float = 4) -> str:
        out = self.tmp / f"js_{time.time_ns()}.txt"
        self.send_control(
            "from aqt.qt import QTimer\n"
            f"QTimer.singleShot(0, lambda: mw.web.page().runJavaScript("
            f"{expression!r}, lambda r: Path({str(out)!r}).write_text(str(r))))\n"
        )
        deadline = time.time() + timeout
        while time.time() < deadline:
            if out.exists():
                return out.read_text()
            time.sleep(0.05)
        raise AssertionError("JS evaluation timed out")

    def focus_name(self) -> str:
        out = self.tmp / f"focus_{time.time_ns()}.txt"
        self.send_control(
            "from aqt.qt import QApplication\n"
            "f = QApplication.focusWidget()\n"
            f"Path({str(out)!r}).write_text(type(f).__name__ if f else '')\n"
        )
        return out.read_text()

    def refocus(self, name: str = "AnkiQt") -> None:
        self.send_control(f"activate_window({name!r})\n")

    def last_revlog(self) -> str:
        out = self.tmp / f"rev_{time.time_ns()}.txt"
        self.send_control(
            "row = mw.col.db.first('select ease, cid from revlog order by id desc limit 1')\n"
            f"Path({str(out)!r}).write_text(str(row))\n"
        )
        return out.read_text()

    def button(self, code: int, hold: float = 0.12, settle: float = 0.4) -> None:
        self.virtual.send(f"p {code} {hold}")
        time.sleep(settle)

    def axis(self, axis: int, value: int, hold: float = 0.12, settle: float = 0.42) -> None:
        self.virtual.send(f"a {axis} {value}")
        time.sleep(hold)
        self.virtual.send(f"a {axis} 127")
        time.sleep(settle)

    def axis_hold(self, axis: int, value: int, hold: float, settle: float = 0.4) -> None:
        self.virtual.send(f"a {axis} {value}")
        time.sleep(hold)
        self.virtual.send(f"a {axis} 127")
        time.sleep(settle)

    def seed_deck(self) -> None:
        seed_path = self.tmp / "seed.txt"
        code = f"""
from aqt.qt import QTimer
col = mw.col
did = col.decks.id({DECK_NAME!r})
child_did = col.decks.id({DECK_NAME + "::Child"!r})
model = col.models.by_name("Basic") or next(iter(col.models.all()))
names = [field["name"] for field in model["flds"]]
existing_parent = col.find_cards("deck:\\"{DECK_NAME}\\" -deck:\\"{DECK_NAME}::Child\\"")
for index in range({PARENT_CARDS} - len(existing_parent)):
    note = col.new_note(model)
    note[names[0]] = f"E2E question {{index + 1}}"
    note[names[1]] = f"E2E answer {{index + 1}}"
    note.tags = ["8bitdo-e2e"]
    col.add_note(note, did)
if not col.find_cards("deck:\\"{DECK_NAME}::Child\\""):
    note = col.new_note(model)
    note[names[0]] = "E2E child question"
    note[names[1]] = "E2E child answer"
    note.tags = ["8bitdo-e2e"]
    col.add_note(note, child_did)
parent = col.decks.get(did)
parent["collapsed"] = True
col.decks.save(parent)
col.decks.select(did)
Path({str(seed_path)!r}).write_text(str(did))
QTimer.singleShot(100, mw.deckBrowser.refresh)
"""
        self.send_control(code)
        self.deck_id = int(seed_path.read_text())
        self.wait_for(
            lambda s: s.get("deck") == DECK_NAME and s.get("state") == "deckBrowser",
            8,
            "test deck rendered",
        )
        self.button(316)
        self.wait_for(
            lambda s: s.get("anchor") == self.deck_id,
            6,
            "test deck highlighted",
        )

    def row_count(self) -> int:
        value = self.js(
            "(() => Array.from(document.querySelectorAll('tr.deck'))"
            ".filter(r => r.offsetParent !== null && r.querySelector('a.deck')).length)()"
        )
        return int(float(value))

    def run(self) -> None:
        self.prepare()
        self.start_anki()
        self._phase_startup()
        self._phase_decks()
        self._phase_review_start()
        self._phase_review_flips()
        self._phase_review_grades()
        self._phase_review_undo_redo()
        self._phase_scroll()
        self._phase_card_info()
        self._phase_navigation()
        self._phase_browser_open()
        self._phase_browser_navigation()
        self._phase_browser_previews()
        self._phase_browser_actions()
        self._phase_browser_close()
        self._phase_deck_stats()
        self._phase_dialog_focus()
        self._phase_status_dialog()
        self._phase_reconnect()
        self._phase_logs()

    def _phase_startup(self) -> None:
        status = self.wait_for(
            lambda s: s.get("connected") and s.get("device"),
            8,
            "device open",
        )
        check(status["state"] == "deckBrowser", "starts in deck browser")
        self.seed_deck()
        status = self.status()
        check(status.get("deck") == DECK_NAME, f"test deck seeded ({DECK_NAME})")

    def _phase_decks(self) -> None:
        # Deck list navigation and collapse/expand.
        start_anchor = self.deck_id
        self.axis(1, 255)
        moved = self.wait_for(lambda s: s.get("anchor") != start_anchor, 4, "deck down")
        check(moved["anchor"] != start_anchor, "D-pad down moves to next deck")
        self.axis(1, 0)
        self.wait_for(lambda s: s.get("anchor") == start_anchor, 4, "deck up")
        check(self.status()["anchor"] == start_anchor, "D-pad up returns to test deck")

        collapsed_count = self.row_count()
        self.axis(0, 255)
        time.sleep(0.5)
        expanded_count = self.row_count()
        check(expanded_count == collapsed_count + 1, "D-pad right expands child deck")
        self.axis(0, 0)
        time.sleep(0.5)
        check(self.row_count() == collapsed_count, "D-pad left collapses child deck")

        self.button(305, settle=0.8)
        check(self.row_count() == expanded_count, "B expands child deck")
        self.button(305, settle=0.8)
        check(self.row_count() == collapsed_count, "B collapses child deck")

        self.button(314, settle=1.0)
        status = self.wait_for(
            lambda s: s.get("active_window") == "DeckOptionsDialog",
            4,
            "deck options",
        )
        check(status["active_window"] == "DeckOptionsDialog", "Minus opens deck options")
        self.button(305, settle=0.7)
        self.refocus("AnkiQt")
        self.wait_for(lambda s: s.get("active_window") == "AnkiQt", 4, "options closed")

    def _phase_review_start(self) -> None:
        # Overview and review.
        self.button(304, settle=0.8)
        self.wait_for(lambda s: s.get("state") == "overview", 4, "overview")
        check(self.status().get("state") == "overview", "A opens deck overview")
        self.button(304, settle=0.9)
        status = self.wait_for(
            lambda s: s.get("state") == "review" and s.get("review") == "question",
            5,
            "review started",
        )
        self.first_card = status["card_id"]
        question_text = (status["question"] or "").lower()
        check(
            self.first_card is not None and "e2e" in question_text and "question" in question_text,
            "A starts review on a test card",
        )

    def _phase_review_flips(self) -> None:
        first_card = self.first_card
        for code, label in ((304, "A"), (305, "B"), (307, "X"), (308, "Y")):
            self._flip_and_reopen(code, label, first_card)
        check(self.status().get("card_id") == first_card, "reentering keeps same card")

    def _flip_and_reopen(self, code: int, label: str, first_card: int | None) -> None:
        self.button(code, settle=0.6)
        self.wait_for(lambda s: s.get("review") == "answer", 4, f"flip {label}")
        check(self.status().get("review") == "answer", f"{label} reveals answer")
        self.button(314, settle=0.7)
        self.wait_for(lambda s: s.get("state") == "overview", 4, "overview back")
        self.button(304, settle=0.7)
        self.wait_for(
            lambda s: (
                s.get("state") == "review"
                and s.get("review") == "question"
                and s.get("card_id") == first_card
            ),
            5,
            "review reentered",
        )

    def _phase_review_grades(self) -> None:
        first_card = self.first_card
        for code, name, expected in (
            (304, "A/Good", 3),
            (305, "B/Again", 1),
            (307, "X/Easy", 4),
            (308, "Y/Hard", 2),
        ):
            self._grade_and_undo(code, name, expected, first_card)

    def _grade_and_undo(self, code: int, name: str, expected: int, first_card: int | None) -> None:
        self.button(code, settle=0.6)
        self.wait_for(lambda s: s.get("review") == "answer", 4, "answer state")
        self.button(code, settle=0.8)
        self.wait_for(
            lambda s: s.get("review") == "question" and s.get("card_id") != first_card,
            5,
            f"grade {name}",
        )
        revlog = self.last_revlog()
        check(revlog.startswith(f"[{expected},"), f"{name} records ease {expected}")
        self.button(310, settle=0.9)
        self.wait_for(
            lambda s: s.get("review") == "question" and s.get("card_id") == first_card,
            5,
            f"undo {name}",
        )
        check(self.status().get("card_id") == first_card, f"L1 undoes {name}")

    def _phase_review_undo_redo(self) -> None:
        first_card = self.first_card
        self.button(304, settle=0.5)
        self.button(304, settle=0.9)
        status = self.wait_for(
            lambda s: s.get("review") == "question" and s.get("card_id") != first_card,
            5,
            "next card",
        )
        second_card = status["card_id"]
        self.axis(0, 0)
        self.wait_for(lambda s: s.get("card_id") == first_card, 4, "dpad undo")
        check(self.status()["card_id"] == first_card, "D-pad left undoes")
        self.axis(0, 255)
        self.wait_for(lambda s: s.get("card_id") == second_card, 4, "dpad redo")
        check(self.status()["card_id"] == second_card, "D-pad right redoes")
        self.axis(0, 0)
        self.wait_for(lambda s: s.get("card_id") == first_card, 4, "undo again")
        self.axis(0, 255)
        self.wait_for(lambda s: s.get("card_id") == second_card, 4, "redo again")
        self.axis(0, 0)
        self.wait_for(lambda s: s.get("card_id") == first_card, 4, "final undo")

    def _phase_scroll(self) -> None:
        # Scrolling with hold-repeat.
        self.js(
            "(() => { const q = document.getElementById('qa'); "
            "if (q) q.style.minHeight = '4000px'; window.scrollTo(0, 0); return true; })()"
        )
        time.sleep(0.3)
        self.virtual.send("a 1 255")
        time.sleep(1.05)
        scrolled = self.status().get("scroll")
        self.virtual.send("a 1 127")
        time.sleep(0.5)
        after_scroll = self.status().get("scroll")
        time.sleep(0.3)
        check(
            isinstance(scrolled, (int, float)) and scrolled > 0,
            "D-pad down scrolls long card with hold-repeat",
        )
        check(
            self.status().get("scroll") == after_scroll,
            "scrolling stops after release",
        )
        self.virtual.send("a 1 0")
        time.sleep(0.8)
        self.virtual.send("a 1 127")
        time.sleep(0.4)
        check(
            self.status().get("scroll", 0) < after_scroll,
            "D-pad up scrolls back",
        )
        self.js("window.scrollTo(0, 0); true")
        time.sleep(0.2)

    def _phase_card_info(self) -> None:
        self.button(311, settle=0.9)
        status = self.wait_for(
            lambda s: s.get("active_window") == "CardInfoDialog",
            4,
            "card info",
        )
        check(status["active_window"] == "CardInfoDialog", "R1 opens card info")
        self.button(305, settle=0.7)
        self.refocus("AnkiQt")
        self.wait_for(lambda s: s.get("active_window") == "AnkiQt", 4, "card info closed")

        self.button(312, settle=0.3)
        self.button(313, settle=0.3)
        status = self.status()
        check(
            status.get("state") == "review" and status.get("review") == "question",
            "L2 and R2 do not break review",
        )

        self.button(316, settle=0.8)
        status = self.wait_for(lambda s: s.get("state") == "deckBrowser", 4, "home")
        check(
            status.get("state") == "deckBrowser" and status.get("anchor") == self.deck_id,
            "Home returns to deck list and highlights current deck",
        )

    def _phase_navigation(self) -> None:
        self.button(304, settle=0.7)
        self.wait_for(lambda s: s.get("state") == "overview", 4, "overview again")
        self.axis(0, 0, settle=0.6)
        self.wait_for(lambda s: s.get("state") == "deckBrowser", 4, "overview left")
        check(self.status()["state"] == "deckBrowser", "D-pad left in overview goes back")
        self.button(304, settle=0.7)
        self.wait_for(lambda s: s.get("state") == "overview", 4, "overview third")
        self.axis(0, 255, settle=0.8)
        self.wait_for(lambda s: s.get("state") == "review", 4, "overview right")
        check(self.status()["state"] == "review", "D-pad right in overview starts review")
        self.button(316, settle=0.8)
        self.wait_for(lambda s: s.get("state") == "deckBrowser", 4, "home second")

    def _phase_browser_open(self) -> None:
        # Browser.
        self.button(307, settle=1.0)
        status = self.wait_for(lambda s: s.get("active_window") == "Browser", 5, "browser open")
        check(status.get("browser_rows") == TOTAL_CARDS, "browser lists test cards")
        self.browser_row0 = _browser_row(status)

    def _phase_browser_navigation(self) -> None:
        row0 = self.browser_row0
        self.axis(1, 255, settle=0.3)
        status = self.wait_for(
            lambda s: _browser_row(s) == row0 + 1,
            4,
            "browser down",
        )
        check(_browser_row(status) == row0 + 1, "D-pad down moves browser row")
        self.axis(1, 0, settle=0.3)
        status = self.wait_for(
            lambda s: _browser_row(s) == row0,
            4,
            "browser up",
        )
        check(_browser_row(status) == row0, "D-pad up moves browser row back")
        self.axis(0, 255, settle=0.3)
        status = self.wait_for(
            lambda s: _browser_row(s) > row0,
            4,
            "browser page down",
        )
        check(_browser_row(status) > row0, "D-pad right pages down")
        self.axis(0, 0, settle=0.3)
        status = self.wait_for(
            lambda s: _browser_row(s) == 0,
            4,
            "browser page up",
        )
        check(_browser_row(status) == 0, "D-pad left pages up")

    def _phase_browser_previews(self) -> None:
        self.button(304, settle=1.0)
        self.wait_for(
            lambda s: s.get("active_window") == "BrowserPreviewer",
            5,
            "preview open A",
        )
        check(self.status().get("active_window") == "BrowserPreviewer", "A opens preview")
        self.button(304, settle=0.8)
        self.refocus("Browser")
        self.wait_for(lambda s: s.get("active_window") == "Browser", 5, "preview close A")
        check(self.status().get("active_window") == "Browser", "A closes preview")
        self.button(304, settle=1.0)
        self.wait_for(
            lambda s: s.get("active_window") == "BrowserPreviewer",
            5,
            "preview open B",
        )
        self.button(305, settle=0.8)
        self.refocus("Browser")
        self.wait_for(lambda s: s.get("active_window") == "Browser", 5, "preview close B")
        check(self.status().get("active_window") == "Browser", "B closes preview")

    def _phase_browser_actions(self) -> None:
        self.button(307, settle=1.0)
        self.wait_for(lambda s: s.get("active_window") == "AddCards", 5, "add from browser")
        check(self.status().get("active_window") == "AddCards", "X in browser opens Add")
        self.button(305, settle=0.8)
        self.refocus("Browser")
        self.wait_for(lambda s: s.get("active_window") == "Browser", 5, "add closed")
        check(self.status().get("active_window") == "Browser", "B closes Add")

        self.button(308, settle=1.0)
        self.wait_for(
            lambda s: s.get("active_window") == "NewDeckStats",
            5,
            "browser stats",
        )
        check(
            self.status().get("active_window") == "NewDeckStats",
            "Y in browser opens statistics",
        )
        self.button(305, settle=0.8)
        self.refocus("Browser")
        self.wait_for(lambda s: s.get("active_window") == "Browser", 5, "browser stats closed")

    def _phase_browser_close(self) -> None:
        self.button(305, settle=0.8)
        self.refocus("AnkiQt")
        self.wait_for(
            lambda s: s.get("active_window") == "AnkiQt" and s.get("state") == "deckBrowser",
            5,
            "browser closed",
        )
        check(self.status()["active_window"] == "AnkiQt", "B closes browser")

    def _phase_deck_stats(self) -> None:
        self.button(308, settle=1.0)
        self.wait_for(
            lambda s: s.get("active_window") == "NewDeckStats",
            5,
            "deck list stats",
        )
        check(
            self.status().get("active_window") == "NewDeckStats",
            "Y in deck list opens statistics",
        )
        self.button(305, settle=0.8)
        self.refocus("AnkiQt")
        self.wait_for(lambda s: s.get("active_window") == "AnkiQt", 5, "deck list stats closed")

    def _phase_dialog_focus(self) -> None:
        # Dialog focus and status dialog.
        self.send_control("from aqt.qt import QTimer\nQTimer.singleShot(50, mw.onAddCard)\n")
        self.wait_for(lambda s: s.get("active_window") == "AddCards", 4, "add dialog")
        check(self.status().get("active_window") == "AddCards", "Add dialog opens")
        focus0 = self.focus_name()
        self.axis(1, 255)
        focus1 = self.focus_name()
        self.axis(1, 0)
        focus2 = self.focus_name()
        check(
            focus0 != focus1 or focus1 != focus2,
            f"D-pad moves focus in dialog ({focus0}->{focus1}->{focus2})",
        )
        self.button(305, settle=0.8)
        self.refocus("AnkiQt")
        self.wait_for(lambda s: s.get("active_window") == "AnkiQt", 4, "add closed")

    def _phase_status_dialog(self) -> None:
        self.send_control("from aqt.qt import QTimer\nQTimer.singleShot(50, runtime.show_status)\n")
        status = self.wait_for(lambda s: s.get("active_title") == "8BitDo Micro", 4, "status open")
        time.sleep(0.4)
        check(
            status.get("active_window") in {"QDialog", "QtClassProxy"}
            and status.get("active_title") == "8BitDo Micro",
            "status dialog opens",
        )
        geom_path = self.tmp / f"geom_{time.time_ns()}.json"
        self.send_control(
            "from aqt.qt import QApplication\n"
            "w = runtime._active_window()\n"
            "s = QApplication.primaryScreen().availableGeometry()\n"
            f"Path({str(geom_path)!r}).write_text(json.dumps({{"
            "'width': w.width(), 'height': w.height(), "
            "'screen_width': s.width(), 'screen_height': s.height(), "
            "'class_name': type(w).__name__, 'title': w.windowTitle()}))\n"
        )
        geom = json.loads(geom_path.read_text())
        check(
            geom["class_name"] in {"QDialog", "QtClassProxy"}
            and geom["title"] == "8BitDo Micro"
            and geom["width"] <= geom["screen_width"]
            and geom["height"] <= geom["screen_height"],
            f"status dialog fits on screen ({geom['width']}x{geom['height']} in "
            f"{geom['screen_width']}x{geom['screen_height']})",
        )
        self.button(304, settle=0.7)
        self.refocus("AnkiQt")
        self.wait_for(lambda s: s.get("active_window") == "AnkiQt", 4, "status A close")
        check(self.status()["active_window"] == "AnkiQt", "A closes status dialog")
        self.send_control("from aqt.qt import QTimer\nQTimer.singleShot(50, runtime.show_status)\n")
        self.wait_for(lambda s: s.get("active_title") == "8BitDo Micro", 4, "status open B")
        time.sleep(0.4)
        self.button(305, settle=0.7)
        self.refocus("AnkiQt")
        self.wait_for(lambda s: s.get("active_window") == "AnkiQt", 4, "status B close")
        check(self.status()["active_window"] == "AnkiQt", "B closes status dialog")

        skip("focus gating requires a desktop session")

    def _phase_reconnect(self) -> None:
        # Disconnect and reconnect.
        self.virtual.stop()
        self.wait_for(lambda s: not s.get("connected"), 5, "disconnect")
        check(not self.status()["connected"], "disconnect updates state")
        self.virtual.start()
        self.wait_for(lambda s: s.get("connected") and s.get("device"), 6, "reconnect")
        check(self.status()["connected"], "controller reconnects automatically")
        self.axis(1, 255, settle=0.5)
        check(self.status()["connected"], "reconnected controller still receives events")
        self.button(316, settle=0.8)
        self.wait_for(lambda s: s.get("anchor") == self.deck_id, 5, "home after reconnect")
        check(
            self.status()["anchor"] == self.deck_id,
            "Home highlights current deck after reconnect",
        )

    def _phase_logs(self) -> None:
        # Log and agent error checks.
        self.agent_log.flush()
        log_text = self.log_path.read_text(errors="replace")
        check("Traceback (most recent call last)" not in log_text, "Anki log has no traceback")
        check(not self.err_path.exists(), "in-Anki test agent has no errors")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage-out", type=Path, default=None)
    parser.add_argument("--keep-tmp", action="store_true")
    args = parser.parse_args()

    prerequisites = ensure_prerequisites()
    if prerequisites is None:
        log(f"RESULT: skipped ({SKIP} skipped)")
        return 0
    anki, compiler = prerequisites
    run = E2ERun(anki, compiler, args.coverage_out, args.keep_tmp)
    try:
        run.run()
    except Exception as exc:  # noqa: BLE001 - runner reports failure and exits
        traceback.print_exc()
        FAILURES.append(str(exc))
        global FAIL
        FAIL += 1
    finally:
        run.close()
    log("")
    log(f"RESULT: {PASS} passed, {FAIL} failed, {SKIP} skipped")
    for failure in FAILURES:
        log(f"  - {failure}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
