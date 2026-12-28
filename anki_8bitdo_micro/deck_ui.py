# SPDX-License-Identifier: AGPL-3.0-or-later
"""JavaScript helpers for deck list actions."""

from __future__ import annotations

import json


def _safe_json(value: object) -> str:
    return json.dumps(value).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def deck_action_js(action: str, anchor: int | None) -> str:
    """Build the JS call that selects or activates a deck in the deck browser."""
    action_json = _safe_json(action)
    anchor_json = _safe_json(str(anchor) if anchor is not None else None)
    return f"""(function () {{
  try {{
  const action = {action_json};
  const anchor = {anchor_json};
  const styleId = 'micro-deck-style';
  const styleRoot = document.head || document.documentElement;
  if (styleRoot && !document.getElementById(styleId)) {{
    const style = document.createElement('style');
    style.id = styleId;
    style.textContent =
      'tr.deck.micro-deck-selected > td {{ ' +
      'background-color: rgba(76,154,255,0.22) !important; }} ' +
      'tr.deck.micro-deck-selected > td:first-child {{ box-shadow: inset 4px 0 0 #4c9aff; }}';
    styleRoot.appendChild(style);
  }}
  function visible(el) {{
    const rect = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
  }}
  const rows = Array.from(document.querySelectorAll('tr.deck')).filter(function (row) {{
    return visible(row) && row.querySelector('a.deck');
  }});
  if (!rows.length) return JSON.stringify(null);
  let selected = rows.find(function (row) {{
    return row.classList.contains('micro-deck-selected');
  }}) || null;
  let idx = selected ? rows.indexOf(selected) : -1;
  const hadSelection = idx >= 0;
  if (idx < 0) {{
    idx = anchor == null ? -1 : rows.findIndex(function (row) {{
      return String(row.id) === anchor;
    }});
    if (idx < 0) idx = 0;
  }}
  if (action === 'current') {{
    idx = anchor == null ? -1 : rows.findIndex(function (row) {{
      return String(row.id) === anchor;
    }});
    if (idx < 0) idx = 0;
    selected = rows[idx];
  }} else if (action === 'up' || action === 'down') {{
    if (hadSelection) {{
      idx = (idx + (action === 'up' ? -1 : 1) + rows.length) % rows.length;
    }}
    selected = rows[idx];
  }} else {{
    selected = rows[idx];
  }}
  rows.forEach(function (row) {{ row.classList.remove('micro-deck-selected'); }});
  selected.classList.add('micro-deck-selected');
  selected.scrollIntoView({{block: 'nearest'}});
  const deckLink = selected.querySelector('a.deck');
  const collapseLink = selected.querySelector('a.collapse');
  const result = {{
    id: selected.id,
    name: (deckLink.innerText || '').replace(/\\s+/g, ' ').trim(),
  }};
  if (action === 'open') {{
    deckLink.click();
  }} else if (action === 'toggle' && collapseLink) {{
    collapseLink.click();
  }} else if (action === 'collapse' || action === 'expand') {{
    if (collapseLink) {{
      const expanded = collapseLink.innerText.trim() !== '+';
      if ((action === 'collapse' && expanded) || (action === 'expand' && !expanded)) {{
        collapseLink.click();
      }}
    }}
  }}
  return JSON.stringify(result);
  }} catch (err) {{
    return JSON.stringify(null);
  }}
}})()"""
