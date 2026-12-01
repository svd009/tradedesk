"""
ui/html.py
──────────
Small HTML builders used across pages. Everything here returns a string
for st.markdown(..., unsafe_allow_html=True), styled by ui/theme.py.

Model and data text is always escaped first, so a stray "<" in a news
headline can never break the page layout.
"""

from __future__ import annotations

import html as _html

_BULL_WORDS = ("BULLISH", "STRONG", "FAVORABLE", "ACCELERATING", "CHEAP", "EXCELLENT",
               "GOOD", "OUTPERFORM", "BUY", "UPTREND", "POSITIVE", "HEALTHY", "LOW_RISK")
_BEAR_WORDS = ("BEARISH", "WEAK", "UNFAVORABLE", "DECELERATING", "EXPENSIVE", "POOR",
               "UNDERPERFORM", "SELL", "DOWNTREND", "NEGATIVE", "HIGH_RISK")


def esc(value) -> str:
    return _html.escape("" if value is None else str(value))


def tone(value) -> str:
    """bullish / bearish / neutral / na, from a label like 'BULLISH' or 'WEAK'."""
    if value is None or str(value).strip() == "":
        return "na"
    v = str(value).upper()
    if any(w in v for w in _BEAR_WORDS):
        return "bearish"
    if any(w in v for w in _BULL_WORDS):
        return "bullish"
    return "neutral"


def pretty(value) -> str:
    """'STRONG_BUY' -> 'Strong buy', 'bullish' -> 'Bullish'."""
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    text = str(value).replace("_", " ").strip()
    return text[:1].upper() + text[1:].lower() if text.isupper() or text.islower() else text


def rec_pill(rec: str) -> str:
    rec = (rec or "HOLD").upper()
    css = "buy" if "BUY" in rec else "sell" if "SELL" in rec else "hold"
    return f'<span class="td-pill {css}"><span class="dot"></span>{esc(rec.replace("_", " "))}</span>'


def tag(value) -> str:
    return f'<span class="td-tag {tone(value)}">{esc(pretty(value))}</span>'


def bullet_list(items, variant: str = "") -> str:
    if isinstance(items, str):
        items = [items]
    items = [i for i in (items or []) if i]
    if not items:
        return '<div class="td-muted" style="font-size:14px">Nothing flagged.</div>'
    return f'<ul class="td-list {variant}">' + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>"


def stats_grid(pairs, columns: int = 4) -> str:
    """pairs: [(label, value) or (label, value, note)]."""
    cells = []
    for p in pairs:
        label, value = p[0], p[1]
        note = p[2] if len(p) > 2 and p[2] else ""
        note_html = f'<div class="d">{esc(note)}</div>' if note else ""
        cells.append(f'<div><div class="k">{esc(label)}</div><div class="v">{esc(value)}</div>{note_html}</div>')
    style = f' style="grid-template-columns: repeat({columns}, minmax(0,1fr))"' if columns != 4 else ""
    return f'<div class="td-stats"{style}>' + "".join(cells) + "</div>"


def table(rows: list, columns: list, numeric=(), raw=(), scroll: bool = False, subject_key: str = None) -> str:
    """
    A themed HTML table (Streamlit's own data grid can't follow a custom
    dark theme). columns: list of keys in display order.
    numeric: right-aligned columns. raw: columns whose value is trusted HTML.
    """
    head = "".join(f'<th class="{"num" if c in numeric else ""}">{esc(c)}</th>' for c in columns)
    body = []
    for row in rows:
        cls = ' class="subject"' if subject_key and row.get(subject_key) else ""
        cells = []
        for c in columns:
            v = row.get(c, "")
            v = v if c in raw else esc(v)
            cells.append(f'<td class="{"num" if c in numeric else ""}">{v}</td>')
        body.append(f"<tr{cls}>" + "".join(cells) + "</tr>")
    wrap = "td-table-wrap scroll" if scroll else "td-table-wrap"
    return (f'<div class="{wrap}"><table class="td-table"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def stat_card(label: str, value: str, note: str = "") -> str:
    note_html = f'<div class="td-muted" style="font-size:12.5px;margin-top:4px">{esc(note)}</div>' if note else ""
    return (f'<div class="td-card" style="padding:16px 18px">'
            f'<div class="td-eyebrow" style="margin-bottom:4px">{esc(label)}</div>'
            f'<div style="font-family:\'Instrument Serif\',serif;font-size:32px;line-height:1.1">{esc(value)}</div>'
            f'{note_html}</div>')


def money(value, currency: str = "$", decimals: int = 2) -> str:
    if not isinstance(value, (int, float)):
        return "N/A"
    return f"{currency}{value:,.{decimals}f}"


def big_money_from_billions(value_b, currency: str = "$") -> str:
    if not isinstance(value_b, (int, float)) or value_b <= 0:
        return "N/A"
    if value_b >= 1000:
        return f"{currency}{value_b / 1000:,.2f}T"
    if value_b >= 1:
        return f"{currency}{value_b:,.2f}B"
    return f"{currency}{value_b * 1000:,.0f}M"


def big_number(value) -> str:
    if not isinstance(value, (int, float)):
        return "N/A"
    a = abs(value)
    if a >= 1e9:
        return f"{value / 1e9:.2f}B"
    if a >= 1e6:
        return f"{value / 1e6:.2f}M"
    if a >= 1e3:
        return f"{value / 1e3:.1f}K"
    return f"{value:,.0f}"
