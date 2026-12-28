# 8BitDo Micro for Anki

The add-on reads the `8BitDo Micro gamepad` (vendor `2dc8`, product `9020`,
switch set to D) through the native input API of the running operating
system and performs actions directly in the Anki interface. It does not
capture the keyboard and needs no external software.

Supported platforms:

- Linux: evdev (`/dev/input/event*`)
- Windows: winmm joystick API
- macOS: IOKit HID Manager

The D-pad is accepted in all three D-mode layouts: left-stick axes, right-stick
axes, and hat/D-pad control. Hold Minus + D-pad up for 5 seconds for D-pad
control, Minus + D-pad left for left-stick control, or Minus + D-pad right for
right-stick control. The add-on accepts all layouts.

## Review

| Control | Action |
|---|---|
| A, B, X, Y on the question | Show the answer |
| A on the answer | Good |
| B on the answer | Again |
| Y on the answer | Hard |
| X on the answer | Easy |
| D-pad up/down | Scroll the card; hold to repeat |
| D-pad left/right | Undo / redo |
| L1 / R1 | Undo / card info |
| L2 / R2 | Replay audio / toggle image occlusion masks |
| Minus | Back to deck overview |
| Home | Go to deck list |
| Plus | Sync |

## Deck list

| Control | Action |
|---|---|
| D-pad up/down | Previous / next deck; hold to repeat |
| D-pad left/right | Collapse / expand the selected deck |
| A / B | Open the selected deck / expand or collapse it |
| X / Y | Open browser / statistics |
| L1 / R1 | Undo / redo |
| L2 / R2 | Sync / fullscreen |
| Minus | Options for the selected deck |
| Plus | Sync |
| Home | Highlight the current deck |

## Overview

| Control | Action |
|---|---|
| A or D-pad right | Study now |
| B, Minus or D-pad left | Back to deck list |
| X / Y | Open browser / statistics |
| L1 / R1 | Undo / redo |
| L2 / R2 | Sync / deck options |
| Home / Plus | Deck list / sync |

## Browser

| Control | Action |
|---|---|
| D-pad up/down | Previous / next card; hold to repeat |
| D-pad left/right | Page up / page down |
| A / B | Open preview / close the preview or browser |
| X / Y | Add note / statistics |
| L1 / R1 | Undo / redo |
| L2 / Plus | Sync |
| R2 | Fullscreen |
| Home | Focus the main window |

In the preview window, A or B closes the preview and returns to the browser.
Another B closes the browser.

## Dialogs

| Control | Action |
|---|---|
| D-pad | Move focus |
| A, R2 or Plus | Confirm |
| B, L2 or Minus | Cancel or close |
| X / R1 | Next field |
| Y / L1 | Previous field |
| Home | Focus the main window |

## Configuration

Keys in `config.json`:

- `device_name`: product name matched on Linux sysfs and Windows winmm.
- `vendor_id`, `product_id`: hex USB identifiers used on Linux sysfs and
  macOS IOKit HID matching.
- `show_connection_tooltip`: show a short notice on connection.
- `scroll_step`: pixels per scroll step in the card.
- `repeat_delay_ms`: wait before repeating a held D-pad direction.
- `repeat_interval_ms`: delay between repeats.

Restart Anki after editing `config.json`. The menu
`Tools > 8BitDo Micro: status and controls` shows the connection state and
the control list.
