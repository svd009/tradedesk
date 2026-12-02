"""
app.py
───────
TradeDesk Streamlit Web Application.

Single stock mode:  Enter a ticker → get a full research report
Portfolio mode:     Enter holdings → analyze all positions
Screener:           Filter the ticker universe, then analyze any result
Track Record:       Usage and how past calls have held up

Run with: streamlit run app.py

Look and feel lives in ui/: theme.py (colors, fonts, light and dark),
chart.py (the price chart), indicators.py (chart math), html.py (cards,
tables, pills).
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["PYTHONPATH"] = os.path.dirname(os.path.abspath(__file__))

import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from src.orchestrator.tradedesk_orchestrator import TradeDesk
from src.orchestrator import analysis_cache
from src.orchestrator import screener
from src.orchestrator.concurrency_limiter import ConcurrencyLimitExceeded
from src.orchestrator import accuracy_tracker
from src.orchestrator import storage
from src.orchestrator import budget_guard
from src.orchestrator.rate_limiter import get_user_bucket
from src.data.market_data import get_price_history, get_fundamentals, get_intraday_history
from src.data.scorecard import compute_scorecard, compute_reverse_fair_value
from src.data.peer_comparison import build_peer_comparison
from src.data.ticker_directory import COMPANY_TO_TICKER, resolve_company_name
from src.data.technical_indicators import run_full_technical_analysis
from config import SHOW_UPDATED_TIME
from config import DEMO_PORTFOLIO, PRICE_HISTORY_DAYS, RATE_LIMIT_BUCKET_CAPACITY, RATE_LIMIT_REFILL_SECONDS_PER_TOKEN

from ui import theme
from ui.chart import render_price_chart
from ui.html import (
    esc, tone, pretty, rec_pill, tag, bullet_list, stats_grid, table, stat_card,
    money, big_money_from_billions, big_number,
)

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="TradeDesk",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.session_state.setdefault("dark_mode", False)
if "last_result" not in st.session_state:
    st.session_state.last_result = None
    st.session_state.last_mode = None

T = theme.current()
theme.inject_css(T)

MODE_STOCK, MODE_PORTFOLIO, MODE_SCREENER, MODE_TRACK = "Stock research", "Portfolio", "Screener", "Track record"
MODES = [MODE_STOCK, MODE_PORTFOLIO, MODE_SCREENER, MODE_TRACK]
if st.session_state.get("mode") not in MODES:
    st.session_state["mode"] = MODE_STOCK

POPULAR = [
    ("NVDA", "NVIDIA"), ("AAPL", "Apple"), ("MSFT", "Microsoft"), ("TSLA", "Tesla"),
    ("AMZN", "Amazon"), ("GOOGL", "Alphabet"), ("META", "Meta"), ("JPM", "JPMorgan Chase"),
]

AGENT_LABELS = {
    "SA1 NewsAgent": "News", "SA2 FundamentalsAgent": "Fundamentals",
    "SA3 TechnicalAgent": "Technical", "SA4 MacroAgent": "Macro", "SA5 RiskAgent": "Risk",
}

DISCLAIMER = ("Research and educational tool, not investment advice. AI analysis can be wrong; "
              "please talk to a licensed financial adviser before investing.")


def start_analysis(ticker: str):
    """Button callback: jump to Stock research and run the ticker right away."""
    st.session_state["mode"] = MODE_STOCK
    st.session_state["ticker_symbol_input"] = ticker
    st.session_state["auto_run_requested"] = True


# ── Sidebar ───────────────────────────────────────────────────────────────────
_BRAND_SVG = (
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2.4" '
    'stroke-linecap="round" stroke-linejoin="round"><polyline points="3 17 9 11 13 15 21 7"/>'
    '<polyline points="15 7 21 7 21 13"/></svg>'
)

with st.sidebar:
    st.markdown(
        f'<div class="td-brand"><div class="td-brand-mark">{_BRAND_SVG.format(c=T["accent_text"])}</div>'
        f'<div class="td-brand-name">TradeDesk</div></div>',
        unsafe_allow_html=True,
    )

    mode = st.radio("Navigate", MODES, key="mode", label_visibility="collapsed")

    run_button = False  # only set for real in the forms below

    if mode == MODE_STOCK:
        st.markdown('<div class="td-side-label">Research a stock</div>', unsafe_allow_html=True)
        # Outside the form on purpose: widgets inside st.form don't fire
        # on_change until submit, and picking a company should run at once.
        company_options = sorted(COMPANY_TO_TICKER.keys())

        def _apply_company_selection():
            selected = st.session_state.get("_company_search_select")
            if selected:
                st.session_state["ticker_symbol_input"] = COMPANY_TO_TICKER[selected]
                st.session_state["auto_run_requested"] = True

        st.selectbox(
            "Search by company name",
            options=company_options,
            index=None,
            placeholder="Search by company name",
            key="_company_search_select",
            on_change=_apply_company_selection,
            label_visibility="collapsed",
            # "contains" instead of the default fuzzy match: fuzzy let "Joby"
            # match "Jacobs Solutions" (J-o-b-s) and rank it first.
            filter_mode="contains",
            # Show the ticker too, so the pick is visible before pressing Enter
            # and typing a ticker ("JOBY") also finds the company.
            format_func=lambda name: f"{name} ({COMPANY_TO_TICKER[name]})",
        )

        # A form so pressing Enter in the ticker field submits.
        with st.form("analysis_form", border=False):
            ticker_input = st.text_input(
                "Ticker",
                value="",
                key="ticker_symbol_input",
                placeholder="Or type a ticker: NVDA, RELIANCE.NS",
                label_visibility="collapsed",
            ).upper().strip()
            include_portfolio_context = st.checkbox(
                "Include portfolio context",
                value=False,
                help="Also checks how this stock fits the demo portfolio.",
            )
            portfolio_for_analysis = DEMO_PORTFOLIO if include_portfolio_context else None
            force_refresh = st.checkbox(
                "Force fresh analysis",
                value=False,
                help="Run a brand-new analysis now instead of using a recent result.",
            )
            run_button = st.form_submit_button("Run analysis", type="primary", use_container_width=True)

    elif mode == MODE_PORTFOLIO:
        st.markdown('<div class="td-side-label">Holdings and weight (%)</div>', unsafe_allow_html=True)
        with st.form("portfolio_form", border=False):
            portfolio_input = {}
            default_tickers = list(DEMO_PORTFOLIO.keys())
            default_weights = [int(w * 100) for w in DEMO_PORTFOLIO.values()]
            for i in range(5):
                col1, col2 = st.columns([2, 1])
                with col1:
                    t = st.text_input(
                        f"Ticker {i+1}",
                        value=default_tickers[i] if i < len(default_tickers) else "",
                        key=f"ticker_{i}",
                        label_visibility="collapsed",
                        placeholder=f"Ticker {i+1}",
                    )
                with col2:
                    w = st.number_input(
                        f"Weight {i+1}",
                        min_value=0, max_value=100,
                        value=default_weights[i] if i < len(default_weights) else 0,
                        key=f"weight_{i}",
                        label_visibility="collapsed",
                    )
                if t and w > 0:
                    portfolio_input[t.upper()] = w / 100
            run_button = st.form_submit_button("Analyze portfolio", type="primary", use_container_width=True)

    elif mode == MODE_SCREENER:
        st.caption("Filter the whole ticker universe by real metrics, then analyze any result in one click.")
    else:
        st.caption("How much TradeDesk has been used, and how its calls have held up.")

    st.markdown('<div class="td-side-label">Appearance</div>', unsafe_allow_html=True)
    st.toggle("Dark mode", key="dark_mode")


# ── Helper functions ──────────────────────────────────────────────────────────

_CURRENCY_SYMBOLS = {
    "USD": "$", "INR": "₹", "GBP": "£", "EUR": "€", "JPY": "¥",
    "CNY": "¥", "HKD": "HK$", "KRW": "₩", "CAD": "C$", "AUD": "A$",
    "SGD": "S$", "CHF": "CHF ", "BRL": "R$",
}

_EMOJI = re.compile(r"[^\w\s/&()%.,+'-]", flags=re.UNICODE)


def strip_emoji(text: str) -> str:
    return _EMOJI.sub("", text or "").strip()


def is_supported_ticker(ticker: str) -> bool:
    """US tickers (no suffix) and Indian NSE/BSE tickers (.NS / .BO) only."""
    ticker = ticker.upper().strip()
    if "." not in ticker:
        return True
    return ticker.endswith(".NS") or ticker.endswith(".BO")


def currency_symbol(currency_code: str) -> str:
    return _CURRENCY_SYMBOLS.get(currency_code, f"{currency_code} " if currency_code else "$")


def html(markup: str):
    st.markdown(markup, unsafe_allow_html=True)


def _pct(value):
    """Format a decimal (0.63) as a percentage string (63.0%), handling None."""
    return f"{value * 100:.1f}%" if isinstance(value, (int, float)) else "N/A"


def _yield(value):
    """Dividend yield with enough decimals that 0.02% doesn't show as 0.0%."""
    if not isinstance(value, (int, float)):
        return "N/A"
    if value == 0:
        return "None"
    return f"{value * 100:.2f}%" if value < 0.01 else f"{value * 100:.1f}%"


def _num(value, decimals=2):
    return f"{value:.{decimals}f}" if isinstance(value, (int, float)) else "N/A"


def _quarter_label(period) -> str:
    """'2026-07-26' -> 'Jul 26, 2026'. Anything unparseable is shown as-is."""
    text = str(period or "").strip().split(" ")[0]
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%b %d, %Y").replace(" 0", " ")
    except ValueError:
        return text or "N/A"


def _market_tz(ticker: str) -> ZoneInfo:
    return ZoneInfo("Asia/Kolkata") if ticker.upper().endswith((".NS", ".BO")) else ZoneInfo("America/New_York")


# Fields that hold the plain-English writeup for a subagent finding.
_SUMMARY_FIELDS = ("summary", "rationale", "exit_signal_notes")
# Fields that are just bookkeeping, not shown to the user.
_HIDDEN_FIELDS = ("agent", "parse_error", "raw_output", "ticker", "company_name")
# Fields that read best as bullet lists (they're lists of short strings).
_LIST_FIELDS = ("key_events", "key_strengths", "key_risks", "tailwinds",
                "headwinds", "key_macro_risks", "recent_catalysts")


def render_subagent_finding(data: dict, currency: str = "$"):
    """One agent's finding as readable prose, tags and lists, not raw JSON."""
    if data.get("error") or data.get("_timed_out"):
        st.caption("This research area didn't return data for this analysis.")
        return

    for field in _SUMMARY_FIELDS:
        if data.get(field):
            html(f'<div class="td-prose" style="margin-bottom:16px">{esc(data[field])}</div>')

    status_fields = {
        k: v for k, v in data.items()
        if k not in _HIDDEN_FIELDS and k not in _SUMMARY_FIELDS and not k.startswith("_")
        and k not in _LIST_FIELDS and k not in ("confidence", "key_levels", "error")
        and isinstance(v, (str, bool)) and v is not None and str(v).strip()
    }
    if status_fields:
        html("".join(
            f'<span style="display:inline-block;margin:0 14px 8px 0"><span class="td-kv-label">'
            f'{esc(k.replace("_", " ").capitalize())}</span>{tag(v)}</span>'
            for k, v in status_fields.items()
        ))

    _NON_CURRENCY_LEVELS = {"rsi"}
    _LEVEL_LABELS = {"sma_200": "200-day SMA", "sma_50": "50-day SMA", "sma_20": "20-day SMA",
                     "rsi": "RSI", "current_price": "Price"}
    if isinstance(data.get("key_levels"), dict) and data["key_levels"]:
        pairs = []
        for label, val in data["key_levels"].items():
            name = _LEVEL_LABELS.get(label, label.replace("_", " ").capitalize())
            if isinstance(val, (int, float)):
                val = f"{val:,.2f}" if label in _NON_CURRENCY_LEVELS else f"{currency}{val:,.2f}"
            pairs.append((name, val))
        html('<div style="margin:14px 0 18px 0">' + stats_grid(pairs, columns=min(len(pairs), 5)) + "</div>")

    for field in _LIST_FIELDS:
        items = data.get(field)
        if not items:
            continue
        lines = []
        for item in items:
            if isinstance(item, dict):
                label = item.get("event") or item.get("headline") or str(item)
                extra = " · ".join(str(v) for k, v in item.items() if k not in ("event", "headline") and v)
                lines.append(f"{label} ({extra})" if extra else label)
            else:
                lines.append(item)
        html(f'<div class="td-subtitle">{esc(field.replace("_", " ").capitalize())}</div>' + bullet_list(lines))

    if isinstance(data.get("confidence"), (int, float)):
        c = min(max(data["confidence"], 0.0), 1.0)
        html(f'<div style="max-width:320px;margin-top:8px"><div class="td-kv-label">Agent confidence '
             f'<b style="color:inherit">{c:.0%}</b></div><div class="td-bar"><div style="width:{c*100:.0f}%"></div></div></div>')


def render_quarterly_and_fundamentals(ticker: str, currency: str = "$"):
    """
    Real quarterly earnings and ratios, straight from Yahoo Finance, so the
    numbers never depend on a model transcribing them correctly.
    """
    fund = get_fundamentals(ticker)
    if fund.get("error"):
        st.caption("Fundamental data is unavailable for this ticker right now.")
        return

    # Scorecard: 4 rule-based 0-10 scores. Deterministic, not AI-generated.
    price_data = get_price_history(ticker, days=PRICE_HISTORY_DAYS)
    scorecard = compute_scorecard(fund, price_data)
    html('<div class="td-section-title">Scorecard</div>')
    score_cols = st.columns(4)
    for col, (category, data) in zip(score_cols, scorecard.items()):
        score_display = f"{data['score']:.1f}" if data["score"] is not None else "N/A"
        with col:
            html(stat_card(category.capitalize(), score_display + (" / 10" if data["score"] is not None else ""), data["label"]))
    st.caption("Rule-based scores from the data below, not AI, and always reproducible. "
               "Performance: 1-year price return. Valuation: PEG ratio (P/E divided by growth), or P/E if PEG "
               "is missing. Growth: revenue and earnings growth, earnings counted double. "
               "Profitability: profit margin and return on equity.")

    # What-if: since the scorecard is a plain formula, this recomputes instantly.
    with st.expander("What if growth were different?"):
        default_growth_pct = round((fund.get("earnings_growth_yoy") or fund.get("revenue_growth_yoy") or 0.10) * 100, 1)
        assumed_growth_pct = st.slider(
            "Assumed earnings growth rate (%)",
            min_value=-30.0, max_value=80.0, value=float(min(max(default_growth_pct, -30.0), 80.0)), step=1.0,
            key=f"whatif_growth_{ticker}",
        )
        hypothetical_fund = dict(fund)
        hypothetical_fund["earnings_growth_yoy"] = assumed_growth_pct / 100
        pe = fund.get("pe_ratio")
        # PEG is unstable near zero growth, so only compute it above 5%.
        hypothetical_fund["peg_ratio"] = (pe / assumed_growth_pct) if (pe and assumed_growth_pct > 5) else None
        whatif_scorecard = compute_scorecard(hypothetical_fund, price_data)
        pairs = []
        for category in ("growth", "valuation"):
            real, whatif = scorecard[category], whatif_scorecard[category]
            real_display = f"{real['score']:.1f}" if real["score"] is not None else "N/A"
            whatif_display = f"{whatif['score']:.1f}" if whatif["score"] is not None else "N/A"
            pairs.append((f"{category.capitalize()} at {assumed_growth_pct:.0f}% growth", whatif_display,
                          f"vs {real_display} today"))
        html(stats_grid(pairs, columns=2))
        st.caption("Only Growth and Valuation depend on the growth assumption.")

    rfv = compute_reverse_fair_value(fund)
    if rfv["implied_growth_pct"] is not None:
        html('<div class="td-section-title" style="margin-top:28px">What growth does the price imply?</div>')
        pairs = [("Price implies (PEG = 1)", f"{rfv['implied_growth_pct']:.0f}% growth")]
        if rfv["actual_growth_pct"] is not None:
            pairs.append(("Actually delivering", f"{rfv['actual_growth_pct']:.0f}% growth"))
        html(stats_grid(pairs, columns=2))
        st.caption(rfv["interpretation"])

    peer_comparison = build_peer_comparison(ticker, fund, get_fundamentals)
    if peer_comparison:
        html('<div class="td-section-title" style="margin-top:28px">Peer comparison</div>')
        rows = []
        cols = ["Ticker"] + [label for _, label, _ in peer_comparison["metrics"]]
        for row in peer_comparison["rows"]:
            r = {"Ticker": row["ticker"], "_subject": row["is_subject"]}
            for key, label, is_pct in peer_comparison["metrics"]:
                val = row.get(key)
                r[label] = "N/A" if val is None else (f"{val * 100:.1f}%" if is_pct else f"{val:.2f}")
            rows.append(r)
        html(table(rows, cols, numeric=cols[1:], subject_key="_subject"))
        st.caption("Named, real competitors from a small curated list. This stock is in bold.")

    html('<div class="td-section-title" style="margin-top:28px">Recent quarterly earnings</div>')
    earnings = fund.get("recent_earnings_surprises", [])
    if earnings:
        rows = []
        for e in earnings:
            est, act, surprise = e.get("eps_estimate"), e.get("eps_actual"), e.get("surprise_pct")
            sur = _pct(surprise / 100) if isinstance(surprise, (int, float)) else "N/A"
            sur_html = (f'<span class="{"td-up" if surprise >= 0 else "td-down"}">{esc(sur)}</span>'
                        if isinstance(surprise, (int, float)) else "N/A")
            rows.append({"Quarter ended": _quarter_label(e.get("period")),
                         "EPS estimate": _num(est), "EPS actual": _num(act), "Surprise": sur_html})
        html(table(rows, ["Quarter ended", "EPS estimate", "EPS actual", "Surprise"],
                   numeric=("EPS estimate", "EPS actual", "Surprise"), raw=("Surprise",)))
    else:
        st.caption("No recent quarterly earnings data for this ticker.")

    html('<div class="td-section-title" style="margin-top:28px">Key metrics</div>')
    metrics = [
        ("P/E ratio", _num(fund.get("pe_ratio"))),
        ("Forward P/E", _num(fund.get("forward_pe"))),
        ("PEG ratio", _num(fund.get("peg_ratio"))),
        ("Price / book", _num(fund.get("price_to_book"))),
        ("Price / sales", _num(fund.get("price_to_sales"))),
        ("Revenue growth (YoY)", _pct(fund.get("revenue_growth_yoy"))),
        ("Earnings growth (YoY)", _pct(fund.get("earnings_growth_yoy"))),
        ("Gross margin", _pct(fund.get("gross_margin"))),
        ("Operating margin", _pct(fund.get("operating_margin"))),
        ("Profit margin", _pct(fund.get("profit_margin"))),
        ("Return on equity", _pct(fund.get("return_on_equity"))),
        ("Return on assets", _pct(fund.get("return_on_assets"))),
        # Yahoo reports debt/equity as a percent (10.6 = 0.106x), so convert to a ratio.
        ("Debt / equity", f"{fund['debt_to_equity'] / 100:.2f}x" if isinstance(fund.get("debt_to_equity"), (int, float)) else "N/A"),
        ("Current ratio", _num(fund.get("current_ratio"))),
        ("Free cash flow", f"{currency}{fund['free_cash_flow_b']}B" if fund.get("free_cash_flow_b") else "N/A"),
        ("Dividend yield", _yield(fund.get("dividend_yield"))),
    ]
    html(stats_grid(metrics, columns=4))
    st.caption("N/A means the data source has no figure for this company. Forward P/E needs analyst "
               "estimates, which many smaller companies don't have. Where Yahoo's summary was blank, "
               "TradeDesk computes ratios from the company's reported financial statements.")


_AGENT_KEYS = ["news", "fundamentals", "technical", "macro", "risk"]


def _count_failed_subagents(subagent_findings: dict) -> tuple:
    """
    How many of the 5 real subagents errored or hit the time budget. Only
    the 5 known keys are checked: the raw findings dict also carries
    metadata (elapsed_seconds, errors, agent_timings) that isn't an agent.
    """
    failed = 0
    for key in _AGENT_KEYS:
        finding = subagent_findings.get(key)
        if not isinstance(finding, dict):
            failed += 1
            continue
        if finding.get("error") or finding.get("_timed_out"):
            failed += 1
    return failed, len(_AGENT_KEYS)


def _latest_key_levels(ticker, fallback):
    """Support, resistance, price, 200-day SMA and RSI from the latest price data (same as the chart)."""
    try:
        price_data = get_price_history(ticker)
        if price_data.get("error") or not price_data.get("closes"):
            return fallback
        tech = run_full_technical_analysis(price_data)
        sr = tech.get("support_resistance") or {}
        latest = {
            "support": sr.get("support"),
            "resistance": sr.get("resistance"),
            "current_price": tech.get("current_price"),
            "sma_200": (tech.get("moving_averages") or {}).get("sma200"),
            "rsi": tech.get("rsi"),
        }
        latest = {k: v for k, v in latest.items() if v is not None}
        return latest or fallback
    except Exception:
        return fallback


def _quote_header(company, ticker, sector, price_data, curr):
    """Name, live price and the day's move: the first thing anyone looks at."""
    meta = f"<b>{esc(ticker)}</b>" + (f" &nbsp;·&nbsp; {esc(sector)}" if sector and sector != "Unknown" else "")
    out = f'<div class="td-quote-name">{esc(company)}</div><div class="td-quote-meta">{meta}</div>'

    closes = price_data.get("closes") or []
    if price_data.get("error") or len(closes) < 2:
        return out + '<div class="td-price" style="font-size:1.6rem;color:inherit">Price unavailable right now</div>'

    last, prev = closes[-1], closes[-2]
    change = last - prev
    change_pct = (change / prev * 100) if prev else 0.0
    css = "td-up" if change >= 0 else "td-down"
    sign = "+" if change >= 0 else "-"

    tz = _market_tz(ticker)
    last_date = price_data["dates"][-1]
    today = datetime.now(tz).strftime("%Y-%m-%d")
    when = "Today" if last_date == today else "Last close, " + datetime.strptime(last_date, "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")

    out += (f'<div class="td-price">{esc(curr)}{last:,.2f}</div>'
            f'<div class="td-change {css}">{sign}{esc(curr)}{abs(change):,.2f} ({sign}{abs(change_pct):.2f}%)'
            f'<span class="when">{esc(when)}</span></div>')
    return out


def _verdict_card(rec_data, failed_count, total_subagents):
    rec = rec_data.get("recommendation", "HOLD")
    confidence = rec_data.get("confidence", 0) or 0
    score = rec_data.get("composite_score", 5)
    try:
        score_num = float(score)
    except (TypeError, ValueError):
        score_num = 5.0

    ss = rec_data.get("signal_summary", {}) or {}
    signals = [
        ("News", ss.get("news_sentiment")),
        ("Fundamentals", ss.get("fundamental_health")),
        ("Technical", ss.get("technical_signal")),
        ("Macro", ss.get("macro_environment")),
        ("Portfolio fit", ss.get("portfolio_fit")),
    ]
    signal_rows = "".join(
        f'<div class="td-signal"><span class="k">{esc(label)}</span>'
        f'<span class="v {tone(val)}"><span class="dot"></span>{esc(pretty(val))}</span></div>'
        for label, val in signals
    )

    updated = ""
    updated_at = st.session_state.get("last_cached_at")
    if SHOW_UPDATED_TIME and updated_at is not None:
        try:
            updated = "Updated " + updated_at.strftime("%b %d, %I:%M %p ET").replace(" 0", " ")
        except Exception:
            updated = ""
    note = ""
    if failed_count >= 3:
        note = (f'<div class="td-disclaimer" style="color:inherit">{failed_count} of {total_subagents} research '
                f'areas had no data this time. Details are in Agent research.</div>')

    return f"""
<div class="td-card td-verdict">
  <div class="td-verdict-row">
    <div class="td-eyebrow" style="margin:0;white-space:nowrap">Verdict</div>
    {rec_pill(rec)}
  </div>
  <div class="td-stat-pair">
    <div style="flex:1"><div class="k">Confidence</div><div class="v">{confidence:.0%}</div>
      <div class="td-bar"><div style="width:{min(max(confidence, 0), 1) * 100:.0f}%"></div></div></div>
    <div style="flex:1"><div class="k">Score</div><div class="v">{esc(score)}<span style="font-size:16px" class="td-muted"> / 10</span></div>
      <div class="td-bar"><div style="width:{min(max(score_num / 10, 0), 1) * 100:.0f}%"></div></div></div>
  </div>
  <div class="td-signals">{signal_rows}</div>
  {note}
  {f'<div class="td-disclaimer" style="margin-bottom:-6px">{esc(updated)}</div>' if updated else ''}
  <div class="td-disclaimer">{esc(DISCLAIMER)}</div>
</div>"""


def _key_stats(fund, price_data, curr):
    f = fund if not fund.get("error") else {}
    pairs = [
        ("Market cap", big_money_from_billions(f.get("market_cap_b"), curr)),
        ("P/E ratio", _num(f.get("pe_ratio"))),
        ("Dividend yield", _yield(f.get("dividend_yield"))),
        ("Beta", _num(f.get("beta"))),
        ("52-week high", money(price_data.get("high_52w"), curr)),
        ("52-week low", money(price_data.get("low_52w"), curr)),
        ("Average volume", big_number(price_data.get("avg_volume"))),
        ("Analyst target", money(f.get("analyst_target_price"), curr)),
    ]
    return stats_grid(pairs, columns=4)


def render_single_stock_result(result, nested: bool = False):
    rec_data = result["synthesis"]["recommendation"]
    ticker = result["ticker"]
    company = result.get("company_name", ticker)
    rec = rec_data.get("recommendation", "HOLD")
    price_data = get_price_history(ticker, days=PRICE_HISTORY_DAYS)
    curr = currency_symbol(price_data.get("currency", "USD"))
    fund = get_fundamentals(ticker)
    failed_count, total_subagents = _count_failed_subagents(result["subagent_findings"])

    # ── Quote, chart and verdict ─────────────────────────────────────
    left, right = st.columns([2.75, 1], gap="medium")
    with left:
        html(_quote_header(company, ticker, result.get("sector", ""), price_data, curr))
        st.write("")
        if price_data.get("closes") and not price_data.get("error"):
            intraday = {span: get_intraday_history(ticker, span) for span in ("1D", "1W")}
            render_price_chart(price_data, T, currency=curr, key=f"chart_{ticker}", intraday=intraday)
        else:
            st.caption("The price chart is unavailable right now.")
        html('<div class="td-section-title" style="margin-top:6px">Key statistics</div>')
        html(_key_stats(fund, price_data, curr))
    with right:
        html('<div style="height:10px"></div>')
        html(_verdict_card(rec_data, failed_count, total_subagents))

    st.write("")
    tab_overview, tab_fund, tab_research = st.tabs(["Overview", "Fundamentals", "Agent research"])

    with tab_overview:
        html('<div class="td-section-title">Summary</div>')
        html(f'<div class="td-prose" style="max-width:860px">{esc(rec_data.get("executive_summary", ""))}</div>')
        st.write("")
        col_bull, col_bear = st.columns(2, gap="medium")
        with col_bull:
            html('<div class="td-card" style="height:100%"><div class="td-case-head td-up">'
                 '<span class="td-pill buy" style="padding:3px 8px"><span class="dot"></span></span>Bull case</div>'
                 + bullet_list(_as_list(rec_data.get("bull_case")), "up") + "</div>")
        with col_bear:
            html('<div class="td-card" style="height:100%"><div class="td-case-head td-down">'
                 '<span class="td-pill sell" style="padding:3px 8px"><span class="dot"></span></span>Bear case</div>'
                 + bullet_list(_as_list(rec_data.get("bear_case")), "down") + "</div>")
        st.write("")
        col_risk, col_cat = st.columns(2, gap="medium")
        with col_risk:
            html('<div class="td-section-title">Key risks</div>' + bullet_list(rec_data.get("key_risks", [])))
        with col_cat:
            html('<div class="td-section-title">Catalysts to watch</div>' + bullet_list(rec_data.get("catalysts_to_watch", [])))
        if not fund.get("error") and fund.get("business_summary"):
            html(f'<div class="td-section-title" style="margin-top:12px">About {esc(company)}</div>'
                 f'<div class="td-prose td-muted" style="font-size:14.5px;max-width:860px">{esc(fund["business_summary"])}</div>')

    with tab_fund:
        render_quarterly_and_fundamentals(ticker, currency=curr)

    with tab_research:
        conflicts = rec_data.get("key_conflicts", [])
        if conflicts:
            html('<div class="td-section-title">Where the signals disagreed</div>' + bullet_list(conflicts))
            st.write("")
        findings = result["subagent_findings"]
        agent_tabs = st.tabs(["News", "Fundamentals", "Technical", "Macro", "Risk"])
        for agent_tab, key in zip(agent_tabs, _AGENT_KEYS):
            with agent_tab:
                data = findings.get(key, {})
                if key == "technical" and isinstance(data, dict) and not data.get("error"):
                    data = {**data, "key_levels": _latest_key_levels(ticker, data.get("key_levels"))}
                if data:
                    render_subagent_finding(data, currency=curr)
                elif key == "risk":
                    st.caption("Risk looks at how a stock fits a portfolio. Tick \"Include portfolio context\" to run it.")
                else:
                    st.caption("No data available.")

    if not nested:
        st.write("")
        render_feedback_box(ticker, rec, result["synthesis"].get("generated_at", ""))


def _as_list(items):
    """bull_case/bear_case are lists now; older cached results may hold a paragraph."""
    if isinstance(items, str):
        return [items]
    return items or []


_MAX_FEEDBACK_PER_SESSION = 5


def render_feedback_box(ticker, recommendation, analysis_time):
    """'Something look wrong?' form: the human check on the system."""
    sent = st.session_state.setdefault("feedback_sent", [])
    result_key = f"{ticker}|{analysis_time}"

    with st.expander("Something look wrong? Let us know"):
        if result_key in sent:
            st.caption("Thanks, your report was received.")
            return
        if len(sent) >= _MAX_FEEDBACK_PER_SESSION:
            st.caption("Thanks for the reports. You've reached the limit for this visit.")
            return
        with st.form(key=f"feedback_form_{ticker}", clear_on_submit=True, border=False):
            reason = st.radio("What looks wrong?", storage._FEEDBACK_REASONS,
                              key=f"feedback_reason_{ticker}")
            comment = st.text_area("Details (optional)", max_chars=500,
                                   key=f"feedback_comment_{ticker}",
                                   placeholder="For example: the price shown is 210 but it is trading at 245.")
            if st.form_submit_button("Send report"):
                if storage.save_feedback(ticker, reason, comment, recommendation, analysis_time):
                    sent.append(result_key)
                    st.rerun()
                else:
                    st.caption("Couldn't save that just now. Please try again later.")


def render_portfolio_result(result):
    recs = result["recommendations"]
    avg = result["portfolio_avg_score"]

    html('<div class="td-hero"><h1 style="font-size:3rem !important">Portfolio analysis</h1></div>')
    counts = {"BUY": 0, "HOLD": 0, "SELL": 0}
    for r in recs.values():
        counts["BUY" if "BUY" in r else "SELL" if "SELL" in r else "HOLD"] += 1
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        html(stat_card("Average score", f"{avg} / 10"))
    with c2:
        html(stat_card("Buy calls", str(counts["BUY"])))
    with c3:
        html(stat_card("Hold calls", str(counts["HOLD"])))
    with c4:
        html(stat_card("Sell calls", str(counts["SELL"])))
    st.write("")

    rows = []
    for ticker, rec in recs.items():
        ind = result["individual_results"][ticker]
        rd = ind["synthesis"]["recommendation"]
        rows.append({
            "Ticker": ticker,
            "Company": ind.get("company_name", ""),
            "Verdict": rec_pill(rec),
            "Score": f"{rd.get('composite_score', 5)} / 10",
            "Confidence": f"{rd.get('confidence', 0):.0%}",
            "Sector": ind.get("sector", ""),
        })
    html(table(rows, ["Ticker", "Company", "Verdict", "Score", "Confidence", "Sector"],
               numeric=("Score", "Confidence"), raw=("Verdict",)))
    html(f'<div class="td-disclaimer">{esc(DISCLAIMER)}</div>')
    st.write("")

    html('<div class="td-section-title">Each holding</div>')
    for ticker in recs:
        with st.expander(f"{ticker}  ·  {recs[ticker].replace('_', ' ')}"):
            render_single_stock_result(result["individual_results"][ticker], nested=True)


def render_landing():
    html("""
<div class="td-hero" style="margin-top:28px">
  <div class="td-eyebrow">AI equity research</div>
  <h1>Research a stock<br><em>in seconds.</em></h1>
  <p class="lead">Five AI analysts cover the news, fundamentals, technicals, macro picture and risk at the same
  time. A lead analyst weighs it all into one clear call: buy, hold or sell.</p>
</div>""")
    st.write("")
    html('<div class="td-eyebrow" style="margin-top:22px">Start with a popular stock</div>')
    with st.container(key="td_chips"):
        for row_start in (0, 4):
            cols = st.columns(4, gap="small")
            for col, (t, name) in zip(cols, POPULAR[row_start:row_start + 4]):
                with col:
                    st.button(f"**{t}**  {name}", key=f"chip_{t}", on_click=start_analysis, args=(t,),
                              use_container_width=True)
    st.caption("Or search any US or Indian (NSE / BSE) stock from the sidebar.")

    st.write("")
    html('<div class="td-section-title" style="margin-top:34px">How it works</div>')
    steps = [
        ("01", "Five specialists, in parallel",
         "News, fundamentals, technicals, macro and risk agents each research the stock with their own live data sources."),
        ("02", "One lead analyst decides",
         "A stronger model weighs every finding, resolves conflicts between them and makes a single call with a confidence level."),
        ("03", "Checked before you see it",
         "Every number is computed in code and verified against the data. A result that fails the checks is never shown."),
    ]
    cols = st.columns(3, gap="medium")
    for col, (num, title, body) in zip(cols, steps):
        with col:
            html(f'<div class="td-card td-step"><div class="num">{num}</div><div class="title">{esc(title)}</div>'
                 f'<div class="body">{esc(body)}</div></div>')

    st.write("")
    html(stats_grid([("Coverage", "5 research areas"), ("Markets", "US and India"),
                     ("Cost to try", "Free, no signup"), ("Charts", "14 indicators")], columns=4))


def render_progress(container, ticker, statuses):
    rows = []
    for agent, label in AGENT_LABELS.items():
        s = statuses.get(agent)
        if s is None:
            state, css = "Waiting", ""
        elif "✓" in str(s):
            state, css = "Done", "done"
        elif "✗" in str(s) or "fail" in str(s).lower() or "error" in str(s).lower():
            state, css = "No data", ""
        else:
            state, css = "Researching", "run"
        rows.append(f'<div class="td-agent-row"><span>{esc(label)}</span><span class="s {css}">{state}</span></div>')
    container.markdown(
        f'<div class="td-card" style="max-width:520px"><div class="td-eyebrow">Researching {esc(ticker)}</div>'
        + "".join(rows) + "</div>", unsafe_allow_html=True)


def render_footer():
    html(f'<div class="td-footer">TradeDesk &nbsp;·&nbsp; {esc(DISCLAIMER)}</div>')


# ── Run an analysis ───────────────────────────────────────────────────────────
# st.button only returns True for the click's own rerun, so the result is kept
# in session state. Chart and tab interactions then redraw from that stored
# result instead of re-running (or losing) the analysis.
if run_button or st.session_state.pop("auto_run_requested", False):
    analysis_just_finished = False
    bucket = get_user_bucket(
        st.session_state,
        capacity=RATE_LIMIT_BUCKET_CAPACITY,
        refill_seconds_per_token=RATE_LIMIT_REFILL_SECONDS_PER_TOKEN,
    )
    if not bucket.try_consume():
        wait_minutes = max(1, int(bucket.seconds_until_next_token() / 60) + 1)
        st.error(
            f"You've reached the limit for now ({RATE_LIMIT_BUCKET_CAPACITY} analyses). "
            f"Try again in about {wait_minutes} minute(s). It resets gradually, not all at once."
        )
        st.stop()

    if mode == MODE_STOCK:
        if not ticker_input:
            st.error("Please enter a ticker symbol.")
            st.stop()
        # A company name typed into the ticker box ("Tata Power", "Anthropic")
        # is turned into its ticker; real tickers are left untouched.
        _resolved = resolve_company_name(ticker_input)
        if _resolved:
            st.caption(f"Showing {_resolved[0]} ({_resolved[1]})")
            ticker_input = _resolved[1]
        if not is_supported_ticker(ticker_input):
            st.error(
                "TradeDesk supports **US** stocks (e.g. `AAPL`, `NVDA`) and **Indian** stocks on "
                "NSE / BSE (e.g. `RELIANCE.NS`, `TCS.BO`). Other exchanges aren't supported yet."
            )
            st.stop()

        # Confirm this is a real, tradeable ticker before spending any AI
        # calls on it. One cheap Yahoo Finance lookup, not an AI call.
        with st.spinner(f"Checking {ticker_input}..."):
            precheck = get_price_history(ticker_input, days=5)
        if precheck.get("error") or not precheck.get("closes"):
            genuinely_invalid = not precheck.get("_transient_fetch_failure")
            if precheck.get("_transient_fetch_failure"):
                # If a definitely-real ticker works, the failure was this ticker.
                reference_check = get_price_history("AAPL", days=5)
                if reference_check.get("closes"):
                    genuinely_invalid = True
            if genuinely_invalid:
                st.error(
                    f"**{ticker_input}** doesn't match a real, tradeable stock. Double-check the symbol. "
                    "For Indian stocks, add `.NS` or `.BO`, e.g. `RELIANCE.NS`."
                )
            else:
                st.error(
                    f"Couldn't fetch data for **{ticker_input}** right now. This is likely a temporary issue "
                    "with the market data source, not the ticker. Please try again in a moment."
                )
            st.stop()

        status_container = st.empty()
        agent_statuses = {}
        render_progress(status_container, ticker_input, agent_statuses)

        def update_status(agent_name, status):
            agent_statuses[agent_name] = status
            render_progress(status_container, ticker_input, agent_statuses)

        def _run_real_analysis():
            td = TradeDesk()
            return td.analyze(
                ticker=ticker_input,
                portfolio=portfolio_for_analysis,
                verbose=False,
                status_callback=update_status,
            )

        try:
            with st.spinner(f"Getting the analysis for {ticker_input}..."):
                result, was_cached, cached_at = analysis_cache.get_or_compute(
                    ticker_input, _run_real_analysis,
                    portfolio=portfolio_for_analysis,
                    force_refresh=force_refresh,
                    current_price=precheck.get("current_price"),
                )
            status_container.empty()
            st.session_state.last_result = result
            st.session_state.last_mode = "single"
            st.session_state.last_was_cached = was_cached
            st.session_state.last_cached_at = cached_at
            analysis_just_finished = True
        except ConcurrencyLimitExceeded:
            status_container.empty()
            st.error("TradeDesk is busy right now (too many analyses running at once). "
                     "Please try again in about 30 minutes.")
        except budget_guard.BudgetExceeded:
            status_container.empty()
            st.error(budget_guard.USER_MESSAGE)
        except Exception as e:
            status_container.empty()
            print(f"  [app] Analysis failed for {ticker_input}: {type(e).__name__}: {e}")
            if isinstance(e, RuntimeError) and "could not be completed reliably" in str(e):
                st.error(str(e))
            else:
                st.error("Something went wrong while analysing this stock. Please try again in a moment.")

    elif mode == MODE_PORTFOLIO:
        if not portfolio_input:
            st.error("Please enter at least one holding.")
            st.stop()
        unsupported = [t for t in portfolio_input if not is_supported_ticker(t)]
        if unsupported:
            st.error(
                f"These tickers aren't from a supported market: {', '.join(unsupported)}. "
                "TradeDesk supports US stocks and Indian NSE / BSE stocks (`.NS` / `.BO`)."
            )
            st.stop()

        with st.spinner("Checking that all tickers are real..."):
            precheck_results = {t: get_price_history(t, days=5) for t in portfolio_input}
            invalid = [t for t, data in precheck_results.items() if data.get("error") or not data.get("closes")]
        if invalid:
            st.error(f"These don't match real, tradeable stocks: {', '.join(invalid)}. "
                     "Double-check them before running the analysis.")
            st.stop()

        try:
            budget_guard.reserve(len(portfolio_input))
        except budget_guard.BudgetExceeded:
            st.error(budget_guard.USER_MESSAGE)
            st.stop()

        with st.spinner("Analyzing your portfolio..."):
            if not analysis_cache.try_acquire_concurrency_slot():
                st.error("TradeDesk is busy right now (too many analyses running at once). "
                         "Please try again in about 30 minutes.")
            else:
                try:
                    td = TradeDesk()
                    result = td.analyze_portfolio(portfolio=portfolio_input, verbose=False)
                    st.session_state.last_result = result
                    st.session_state.last_mode = "portfolio"
                    analysis_just_finished = True
                except Exception as e:
                    print(f"  [app] Portfolio analysis failed: {type(e).__name__}: {e}")
                    st.error("Something went wrong while analysing this portfolio. Please try again in a moment.")
                finally:
                    analysis_cache.release_concurrency_slot()

    # Rerun once so the result is always drawn from session state, in the
    # same position, and the selected tab survives later interactions.
    if analysis_just_finished:
        st.rerun()


# ── Screener ──────────────────────────────────────────────────────────────────
if mode == MODE_SCREENER:
    html('<div class="td-hero"><h1 style="font-size:3rem !important">Screener</h1>'
         '<p class="lead" style="font-size:16px">Filter the whole ticker universe by real fundamental and '
         'technical metrics, then run the full analysis on any result.</p></div>')
    st.write("")

    snapshot = screener.get_or_build_snapshot()

    if not snapshot:
        st.info("Today's screener data isn't ready yet. It updates automatically every morning, "
                "so please check back shortly.")
    else:
        _SCREENER_FILTER_DEFAULTS = {
            "screener_pe": 300, "screener_growth": -30, "screener_rsi": (0, 100),
            "screener_pricechg": (-80, 200), "screener_dividend": 0,
        }

        def _apply_screener_preset(preset_name):
            preset = screener.SCREENER_PRESETS[preset_name]
            for key, default in _SCREENER_FILTER_DEFAULTS.items():
                st.session_state[key] = preset.get(key, default)

        html('<div class="td-eyebrow">Quick filters</div>')
        preset_cols = st.columns(len(screener.SCREENER_PRESETS))
        for col, preset_name in zip(preset_cols, screener.SCREENER_PRESETS.keys()):
            with col:
                st.button(strip_emoji(preset_name), on_click=_apply_screener_preset,
                          args=(preset_name,), use_container_width=True, key=f"preset_{strip_emoji(preset_name)}")

        st.write("")
        with st.container(border=True):
            col1, col2, col3 = st.columns(3, gap="large")
            with col1:
                market_filter = st.selectbox("Market", ["All", "US", "India"], key="screener_market")
                pe_max = st.slider("Max P/E ratio", 0, 300, 300, key="screener_pe")
            with col2:
                sector_options = ["All"] + screener.get_sectors(snapshot)
                sector_filter = st.selectbox("Sector", sector_options, key="screener_sector")
                min_growth_pct = st.slider("Min revenue growth (%)", -30, 100, -30, key="screener_growth")
            with col3:
                min_dividend_pct = st.slider("Min dividend yield (%)", 0, 10, 0, key="screener_dividend")
                rsi_range = st.slider("RSI range", 0, 100, (0, 100), key="screener_rsi")
            price_change_range = st.slider("Price change range (%)", -80, 200, (-80, 200), key="screener_pricechg")

        filtered = screener.filter_snapshot(
            snapshot,
            market=market_filter if market_filter != "All" else None,
            sector=sector_filter if sector_filter != "All" else None,
            pe_max=pe_max if pe_max < 300 else None,
            min_revenue_growth=(min_growth_pct / 100) if min_growth_pct > -30 else None,
            rsi_min=rsi_range[0] if rsi_range[0] > 0 else None,
            rsi_max=rsi_range[1] if rsi_range[1] < 100 else None,
            min_price_change=price_change_range[0] if price_change_range[0] > -80 else None,
            max_price_change=price_change_range[1] if price_change_range[1] < 200 else None,
            min_dividend_yield=(min_dividend_pct / 100) if min_dividend_pct > 0 else None,
        )

        st.write("")
        html(f'<div class="td-section-title">{len(filtered)} {"match" if len(filtered) == 1 else "matches"}</div>')
        if filtered:
            price_lookup = {row["ticker"]: row["current_price"] for row in snapshot
                            if row.get("current_price") is not None}
            per_ticker_accuracy = accuracy_tracker.compute_per_ticker_accuracy(price_lookup)

            display_rows = []
            for row in filtered:
                curr = currency_symbol(row.get("currency", "USD"))
                acc = per_ticker_accuracy.get(row["ticker"])
                if acc and acc["accuracy_pct"] is not None:
                    track = f"{acc['accuracy_pct']:.0f}% ({acc['judged_count']} calls)"
                elif acc:
                    track = f"Analyzed {acc['times_analyzed']}x, too new to judge"
                else:
                    track = "Not yet analyzed"
                chg = row.get("price_change_pct")
                chg_html = (f'<span class="{"td-up" if chg >= 0 else "td-down"}">{chg:+.1f}%</span>'
                            if chg is not None else "N/A")
                display_rows.append({
                    "Ticker": row["ticker"],
                    "Company": row.get("company_name", ""),
                    "Sector": row.get("sector", ""),
                    "Price": f"{curr}{row['current_price']:,.2f}" if row.get("current_price") is not None else "N/A",
                    "P/E": f"{row['pe_ratio']:.1f}" if row.get("pe_ratio") is not None else "N/A",
                    "RSI": f"{row['rsi']:.1f}" if row.get("rsi") is not None else "N/A",
                    "Rev growth": f"{row['revenue_growth_yoy'] * 100:.1f}%" if row.get("revenue_growth_yoy") is not None else "N/A",
                    "Price chg": chg_html,
                    "Track record": track,
                })
            html(table(display_rows,
                       ["Ticker", "Company", "Sector", "Price", "P/E", "RSI", "Rev growth", "Price chg", "Track record"],
                       numeric=("Price", "P/E", "RSI", "Rev growth", "Price chg"), raw=("Price chg",), scroll=True))

            st.write("")
            pick_col, btn_col, _ = st.columns([1.3, 1, 1.7], vertical_alignment="bottom")
            with pick_col:
                selected_ticker = st.selectbox("Analyze a result", [r["ticker"] for r in filtered], key="screener_pick")
            with btn_col:
                st.button(f"Analyze {selected_ticker}", type="primary", on_click=start_analysis,
                          args=(selected_ticker,), use_container_width=True)
        else:
            st.caption("No stocks match these filters. Try loosening them.")

        st.caption("This data refreshes automatically every morning. Manual refresh is off on purpose: "
                   "rebuilding the list makes thousands of market data requests, which is only safe on a schedule.")
    render_footer()

# ── Track record ──────────────────────────────────────────────────────────────
elif mode == MODE_TRACK:
    html('<div class="td-hero"><h1 style="font-size:3rem !important">Track record</h1>'
         '<p class="lead" style="font-size:16px">How much TradeDesk has been used, and how its calls have '
         'actually held up so far.</p></div>')
    st.write("")

    usage = analysis_cache.cache_stats()
    with st.spinner("Checking recommendations against real price history..."):
        report = accuracy_tracker.compute_track_record()

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        html(stat_card("Analyses run", f"{usage['total_analyses']:,}"))
    with c2:
        acc = report.get("accuracy_pct")
        html(stat_card("Directional accuracy", f"{acc}%" if acc is not None else "N/A",
                       f"{report['total_checked']} calls checked"))
    with c3:
        html(stat_card("Correct calls", str(report.get("correct", 0))))
    with c4:
        html(stat_card("Incorrect calls", str(report.get("incorrect", 0))))

    st.write("")
    left, right = st.columns([1, 1.6], gap="large")
    with left:
        html('<div class="td-section-title">Most analyzed</div>')
        if usage["most_popular"]:
            html(table([{"Ticker": t, "Analyses": c} for t, c in usage["most_popular"]],
                       ["Ticker", "Analyses"], numeric=("Analyses",)))
        else:
            st.caption("No analyses recorded yet.")
    with right:
        html('<div class="td-section-title">How calls are judged</div>')
        html('<div class="td-prose td-muted" style="font-size:14.5px">A recommendation is only checked once it has '
             'had at least a week to play out. Buy and sell calls need at least a 2% move in the right direction to '
             'count as correct. A hold counts as correct if the price stayed within 5%. It is a simple, transparent '
             'directional check, not a full backtest.</div>')
        if report.get("inconclusive"):
            st.caption(f"{report['inconclusive']} call(s) were too close to judge and aren't counted in the accuracy.")

    if report["total_checked"] == 0:
        st.info("Nothing is old enough to check yet. Recommendations need at least 7 days of market history.")
    else:
        st.write("")
        html('<div class="td-section-title">Checked recommendations</div>')
        verdict_css = {"correct": "bullish", "incorrect": "bearish", "inconclusive": "na"}
        rows = []
        for e in report["details"]:
            curr = "₹" if e["ticker"].upper().endswith((".NS", ".BO")) else "$"
            rows.append({
                "Date": e["cached_at"][:10],
                "Ticker": e["ticker"],
                "Call": rec_pill(e["recommendation"]),
                "Then": f"{curr}{e['baseline_price']:,.2f}",
                "Now": f"{curr}{e['current_price']:,.2f}",
                "Move": f'<span class="{"td-up" if e["pct_change"] >= 0 else "td-down"}">{e["pct_change"]:+.1f}%</span>',
                "Result": f'<span class="td-tag {verdict_css[e["verdict"]]}">{e["verdict"].capitalize()}</span>',
            })
        html(table(rows, ["Date", "Ticker", "Call", "Then", "Now", "Move", "Result"],
                   numeric=("Then", "Now", "Move"), raw=("Call", "Move", "Result"), scroll=True))

        st.write("")
        html('<div class="td-section-title">Does the confidence number mean anything?</div>')
        st.caption("The AI states a confidence with every call. That is the model's own judgment, not a calibrated "
                   "statistic, so this checks it against real outcomes.")
        calibration = accuracy_tracker.compute_calibration_report()
        if not calibration["buckets"]:
            st.caption("Not enough judged calls yet to check calibration.")
        else:
            rows = []
            for b in calibration["buckets"]:
                gap = b["gap"]
                verdict = ('<span class="td-tag bearish">Overconfident</span>' if gap < -10 else
                           '<span class="td-tag neutral">Underconfident</span>' if gap > 10 else
                           '<span class="td-tag bullish">Well calibrated</span>')
                rows.append({"Stated confidence": b["confidence_bucket"], "Calls": b["sample_size"],
                             "Actually correct": f"{b['actual_accuracy_pct']}%", "Verdict": verdict})
            html(table(rows, ["Stated confidence", "Calls", "Actually correct", "Verdict"],
                       numeric=("Calls", "Actually correct"), raw=("Verdict",)))
    render_footer()

# ── Stock research and portfolio results, or the landing page ─────────────────
elif st.session_state.last_result is not None and (
        (mode == MODE_STOCK and st.session_state.last_mode == "single")
        or (mode == MODE_PORTFOLIO and st.session_state.last_mode == "portfolio")):
    if st.session_state.last_mode == "single":
        render_single_stock_result(st.session_state.last_result)
    else:
        render_portfolio_result(st.session_state.last_result)
    render_footer()
elif mode == MODE_PORTFOLIO:
    html('<div class="td-hero" style="margin-top:28px"><div class="td-eyebrow">Portfolio</div>'
         '<h1>See every holding<br><em>at once.</em></h1>'
         '<p class="lead">Enter up to five tickers and their weights in the sidebar. Each one gets the full '
         'five-agent analysis, plus a read on how it fits the rest of your portfolio.</p></div>')
    render_footer()
else:
    render_landing()
    render_footer()
