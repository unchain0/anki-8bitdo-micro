# SPDX-License-Identifier: AGPL-3.0-or-later
"""User-facing status dialog text for the controller add-on."""

from __future__ import annotations

import html

_CONTROLS_HTML = """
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
<p>Tip: hold Minus + D-pad up for 5 seconds for D-pad control, Minus + D-pad
left for left-stick control, or Minus + D-pad right for right-stick control.
The add-on accepts all layouts.</p>
"""


def status_html(
    *,
    connected: bool,
    device_path: str | None,
    vendor: str,
    product: str,
    last_error: str,
) -> str:
    """Build the status dialog HTML for connected and disconnected states."""
    if connected and device_path is not None:
        status = f"Connected on {html.escape(device_path)} ({vendor}:{product})."
    else:
        status = (
            "Disconnected. Check that the switch is on D and that the "
            "8BitDo Micro is paired over Bluetooth (2dc8:9020)."
        )
    error = f"<br>Could not open the device: {html.escape(last_error)}" if last_error else ""
    return f"""
<h3>8BitDo Micro in Anki</h3>
<p>{status}</p>
<p>The add-on reads the controller through the platform input API without
capturing the keyboard. The D-pad works as a stick or as a hat.</p>
{_CONTROLS_HTML}
{error}
"""
