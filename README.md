# Anki 8BitDo Micro

Native cross-platform add-on for the 8BitDo Micro controller in D mode
(`2dc8:9020`). It reads the controller directly through the operating system
input API, so it works without keyboard capture, Karabiner, or the Qt WebEngine
Gamepad API.

| Platform | Input backend | Matching |
|---|---|---|
| Linux | evdev (`/dev/input/event*`) | Product name, vendor and product IDs in sysfs |
| Windows | winmm joystick API | Product name from `JOYCAPSW.szPname` |
| macOS | IOKit HID Manager | Vendor and product IDs through CoreFoundation |

The D-pad is accepted in all three D-mode layouts: left-stick axes, right-stick
axes, and hat/D-pad control. Hold Minus + D-pad up for 5 seconds for D-pad
control, Minus + D-pad left for left-stick control, or Minus + D-pad right for
right-stick control. The add-on accepts all layouts.

## Controls

| Button | Action |
|---|---|
| D-pad up/down | Previous/next deck or card; scroll the review card; move focus in dialogs; hold to repeat |
| D-pad left/right | Undo/redo in review; collapse/expand deck; back/study in overview; page up/down in browser; move focus in dialogs |
| A | Open deck; study; reveal answer; Good on answer; open preview; confirm in dialogs |
| B | Expand/collapse deck; back to deck list; Again on answer; close preview/browser; cancel in dialogs |
| X | Reveal answer; Easy on answer; open browser; add note; next field in dialogs |
| Y | Reveal answer; Hard on answer; open statistics; previous field in dialogs |
| L1 / R1 | Undo / card info in review; undo/redo in lists and browser; previous/next field in dialogs |
| L2 / R2 | Replay audio / toggle image occlusion masks in review; sync / fullscreen or deck options; cancel/confirm in dialogs |
| Minus | Review: deck overview; overview: back to deck list; deck list: options; dialogs: cancel/close |
| Plus | Sync; dialogs: confirm |
| Home | Go to deck list / highlight current deck; focus main window from browser or dialogs |

Screen-specific tables are in
[anki_8bitdo_micro/config.md](anki_8bitdo_micro/config.md).

## Install

The add-on requires Anki 2.1.50 or newer with Qt6. Anki builds that use Qt5
are not supported because the add-on imports PyQt6. The minimum tested
runtime is Anki 2.1.50 (Qt6); Anki 2.1.66, 23.10, and 26.09.4 (Qt6) also pass
the Linux end-to-end suite.

### From AnkiWeb

Install from <https://ankiweb.net/shared/info/1198839853> or enter add-on code
`1198839853` in **Tools > Add-ons > Get Add-ons**. Restart Anki after the
install.

### From a release package

Download `anki_8bitdo_micro-1.1.1.ankiaddon` from GitHub Releases, then open
Anki and use **Tools > Add-ons > Install from file**. Restart Anki after the
install.

### From source

Copy the add-on folder into Anki's `addons21` directory as
`anki_8bitdo_micro`, then restart Anki. Typical locations:

- Linux: `~/.local/share/Anki2/addons21/`
- macOS: `~/Library/Application Support/Anki2/addons21/`
- Windows: `%APPDATA%\Anki2\addons21\`

The controller can stay paired over Bluetooth with the switch on D. The
add-on opens the platform input source, reconnects when the controller returns,
and ignores input while another window has focus.

The complete control table is in
[anki_8bitdo_micro/config.md](anki_8bitdo_micro/config.md).
`Tools > 8BitDo Micro: status and controls` shows the connection state and the
same table inside Anki.

## Platform notes

- Linux uses evdev directly. `ANKI_8BITDO_DEVICE` can point to an explicit
  `/dev/input/event*` node for testing.
- Windows uses the legacy joystick API, which reads the controller as a HID
  gamepad without a driver. The controller must be in D mode and connected
  before Anki starts or before the one-second scan finds it. If Windows
  exposes a different product name, set `device_name` in `config.json`.
- macOS uses IOKit HID Manager and matches the vendor and product IDs
  (`2dc8:9020`). No kernel extension or extra package is required.
- The physical Star button is not reported by the controller in D mode; the
  controller uses it for its internal turbo function.
- `config.json` controls the device match, scroll step, repeat delay, and
  connection tooltip. Restart Anki after editing it.
- Input is ignored when Anki is not the active application.
- No network calls, telemetry, or runtime dependencies beyond Anki itself.

## Development

The project uses `uv` for tools and `pytest`, `ruff`, `radon`, and `ty` for
checks. Python 3.11 or newer is required for the development tooling. The
add-on code itself runs on Anki's bundled Python 3.9 or newer.

```sh
uv sync
uv run pytest -q          # unit and backend tests
uv run ruff check .        # full Ruff ruleset with documented exemptions
uv run ruff format --check .
uv run radon cc -s -n B anki_8bitdo_micro tests
uv run ty check --python /usr anki_8bitdo_micro tests
uv run python tools/build_package.py
```

`make` wraps the same commands:

```sh
make test
make lint
make types       # uses system Python with Anki and PyQt6 installed
make complexity
make coverage    # pytest coverage gate at 100 percent line coverage
make e2e         # Linux only, headless Anki end-to-end
make package
make check
```

### Linux end-to-end test

`tests/e2e/test_e2e.py` launches Anki with `QT_QPA_PLATFORM=offscreen`, clones
an existing profile into a temporary base, strips sync credentials, installs
the add-on and a test agent, creates a virtual 8BitDo Micro uinput device, and
drives the real Anki UI. It needs Linux, `/dev/uinput`, a C compiler, Anki
installed as `anki` or via `ANKI_BIN`, and an existing Anki profile. It never
opens the real Anki collection. The latest local runs completed 59 checks with
0 failures and 1 skipped focus-gating check (headless offscreen has no second
desktop window) on Anki 2.1.50, 2.1.66, 23.10, and 26.09.4 with Qt6.

### Cross-platform CI

`.github/workflows/ci.yml` runs a single Linux quality job for lint, formatting,
complexity, type checking, the 100 percent line coverage gate, and package
verification. Windows and macOS run in parallel test-only jobs. Dependency
downloads are cached, superseded runs are cancelled, and documentation-only
changes skip CI. `.github/workflows/release.yml` builds and publishes the
package automatically on version tags matching `manifest.json`. The full Anki
GUI end-to-end suite is Linux-only because it depends on a virtual uinput
device and a cloned local Anki profile. Physical controller validation still
requires an 8BitDo Micro in D mode attached to the target operating system.

## Distribution

The add-on is published on AnkiWeb at
<https://ankiweb.net/shared/info/1198839853> (add-on code `1198839853`). GitHub
Releases hosts the same `.ankiaddon` package. The package follows AnkiWeb's
add-on documentation and sharing layout: files are at the zip root,
`manifest.json` contains `package` and `name`, and build-only files such as
`meta.json` and `__pycache__` are not included. `tools/build_package.py`
builds and verifies the package on every operating system.

The AnkiWeb compatibility metadata covers Anki 2.1.50 through 26.11+ and
requires a Qt6 build of Anki. The tested minimum is Anki 2.1.50 (Qt6).

## License

Copyright (C) 2026 Felippe Menezes.

Licensed under the GNU Affero General Public License, version 3 or any later
version. See [LICENSE](LICENSE).
