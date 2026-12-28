# Anki 8BitDo Micro

Native Linux evdev add-on for the 8BitDo Micro controller in D mode
(`2dc8:9020`). It reads the controller directly, so it works without keyboard
capture, Karabiner, or the Qt WebEngine Gamepad API.

**Platform:** Linux only. Tested on Anki 26.09.4 with Qt 6.12 on
Wayland/Hyprland. The code uses Qt APIs available on X11, but X11 was not
exercised in the live test environment. Windows and macOS are not supported by
this evdev backend.

## Install

### From a release package

Download `anki_8bitdo_micro-1.0.0.ankiaddon` from GitHub Releases, then open
Anki and use **Tools > Add-ons > Install from file**. Restart Anki after the
install.

### From source

Copy the add-on folder into the Anki add-ons directory:

```sh
rsync -a --exclude '__pycache__' --exclude 'meta.json' anki_8bitdo_micro/ ~/.local/share/Anki2/addons21/anki_8bitdo_micro/
```

Restart Anki. The controller can stay paired over Bluetooth with the switch on
D. The add-on opens `/dev/input/event*`, reconnects when the controller returns,
and ignores input while another window has focus.

The complete control table is in
[anki_8bitdo_micro/config.md](anki_8bitdo_micro/config.md).
`Tools > 8BitDo Micro: status and controls` shows the connection state and the
same table inside Anki.

## Notes

- D-mode D-pad layouts: stick axes (`ABS_X`/`ABS_Y`), right-stick axes
  (`ABS_Z`/`ABS_RZ`), and hat axes (`ABS_HAT0X`/`ABS_HAT0Y`) are all decoded.
- The physical Star button is not reported by the controller in D mode; the
  controller uses it for its internal turbo function.
- `config.json` controls the device match, scroll step, repeat delay, and
  connection tooltip. Restart Anki after editing it.
- Input is ignored when Anki is not the active application.
- No network calls, telemetry, or runtime dependencies beyond Anki itself.

## Distribution

GitHub Releases hosts the `.ankiaddon` package. The package follows Anki's
sharing layout: files are at the zip root, `manifest.json` contains `package`
and `name`, and build-only files such as `meta.json` and `__pycache__` are not
included.

To list the add-on on AnkiWeb as well, sign in at
<https://ankiweb.net/shared/addons> and upload the same `.ankiaddon` file with
the Upload button. AnkiWeb assigns the public add-on code and handles
compatibility metadata.

## Development

```sh
make test      # unit tests
make lint      # Ruff checks
make package   # dist/anki_8bitdo_micro-1.0.0.ankiaddon
```

`tests/live_agent.py` is the status/control helper used for the isolated live
verification against a clone of the Anki profile and a uinput controller that
reproduces the 8BitDo Micro D-mode capabilities. The live verification covered
deck navigation, collapse/expand, overview, review, all four grades with
revlog checks, undo/redo, scroll hold-repeat, browser preview/navigation, Add,
statistics, deck options, dialog focus, status dialog, focus gating, and
disconnect/reconnect (63 checks).

## License

Copyright (C) 2026 Felippe Menezes.

Licensed under the GNU Affero General Public License, version 3 or any later
version. See [LICENSE](LICENSE).
