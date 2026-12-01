"""
ui/chart.py
───────────
The price chart, built on TradingView Lightweight Charts (Apache 2.0).

Why this instead of Plotly:
  Lightweight Charts is a canvas library made only for financial charts.
  Candles stay sharp at any zoom, the crosshair and price scale behave
  like a real trading app, and everything interactive (range buttons,
  Candles/Line, indicators) runs inside the chart. So clicking around the
  chart never re-runs the Streamlit script.

The library file is vendored in ui/vendor/ and inlined into the page, so
the chart does not depend on a CDN being reachable during a demo.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import streamlit as st

from ui.indicators import build_chart_payload

_VENDOR = Path(__file__).parent / "vendor" / "lightweight-charts.standalone.production.js"


@lru_cache(maxsize=1)
def _library_js() -> str:
    return _VENDOR.read_text(encoding="utf-8")


def render_price_chart(price_data: dict, theme: dict, currency: str = "$",
                       key: str = "chart", height: int = 520, intraday: dict = None) -> None:
    """
    Draw the interactive chart for one ticker.

    intraday: optional {"1D": bars, "1W": bars} from get_intraday_history().
    A span whose fetch failed is simply left out, and its button is hidden.
    """
    daily = build_chart_payload(price_data)
    payload = {"daily": daily}
    closes = price_data.get("closes") or []
    for span, bars in (intraday or {}).items():
        if bars and not bars.get("error") and len(bars.get("closes") or []) >= 2:
            p = build_chart_payload(bars)
            p["levels"] = daily["levels"]  # support/resistance and 52W stay on daily data
            payload[span] = p
    if "1D" in payload and len(closes) >= 2:
        # Previous session's close: the baseline for the 1D line and its colour.
        first_1d = payload["1D"]["time"][0]
        last_daily = price_data["dates"][-1]
        from datetime import datetime, timezone
        day_1d = datetime.fromtimestamp(first_1d, tz=timezone.utc).strftime("%Y-%m-%d")
        payload["1D"]["prevClose"] = closes[-2] if last_daily == day_1d else closes[-1]
    config = {
        "key": key,
        "currency": currency,
        "height": height,
        "theme": {k: theme[k] for k in (
            "name", "bg", "surface", "surface2", "border", "border_strong", "text", "muted",
            "faint", "accent", "accent_soft", "up", "down", "candle_up", "candle_down", "grid",
        )},
    }
    html = (
        _TEMPLATE
        .replace("__DATA__", json.dumps(payload, separators=(",", ":")).replace("</", "<\\/"))
        .replace("__CONFIG__", json.dumps(config, separators=(",", ":")).replace("</", "<\\/"))
        .replace("/*__LIB__*/", _library_js())
    )
    # st.iframe replaces the deprecated components.v1.html in newer Streamlit.
    # The HTML is this module's own template plus numeric market data only.
    if hasattr(st, "iframe"):
        st.iframe(html, height=height)
    else:
        import streamlit.components.v1 as components
        components.html(html, height=height, scrolling=False)


_TEMPLATE = r"""<!doctype html>
<html><head><meta charset="utf-8">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
  :root { --bg:#fff; --text:#111; --muted:#666; --faint:#999; --border:#eee; --surface:#fff; --surface2:#f5f5f5; --accent:#0F5C5C; --accent-soft:rgba(0,0,0,.05); }
  * { box-sizing: border-box; }
  html, body { margin:0; padding:0; background: transparent; color: var(--text); min-height: 100%;
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    font-feature-settings: "tnum" 1; -webkit-font-smoothing: antialiased; overflow: hidden; }
  .bar { display:flex; align-items:center; justify-content:space-between; gap:12px; height:44px; padding: 0 2px; }
  .group { display:flex; align-items:center; gap:2px; }
  .seg { display:flex; background: var(--surface2); border-radius: 999px; padding: 3px; }
  button.r, button.t {
    border:none; background:transparent; color: var(--muted); font: 600 12.5px Inter, sans-serif;
    padding: 6px 11px; border-radius: 999px; cursor:pointer; letter-spacing:.02em; transition: all .15s ease;
  }
  button.r:hover, button.t:hover { color: var(--text); }
  button.r.on { color: var(--accent); background: var(--accent-soft); }
  button.t.on { color: var(--text); background: var(--surface); box-shadow: 0 1px 2px rgba(0,0,0,.08); }
  .ind-wrap { position: relative; }
  button.ind {
    display:flex; align-items:center; gap:7px; border: 1px solid var(--border); background: var(--surface);
    color: var(--text); font: 600 12.5px Inter, sans-serif; padding: 6px 12px; border-radius: 999px; cursor: pointer;
  }
  button.ind:hover { border-color: var(--accent); }
  button.ind .count { background: var(--accent); color: var(--surface); border-radius: 999px; font-size: 11px; padding: 0 6px; line-height: 17px; display:none; }
  button.ind .count.show { display:inline-block; }
  .menu {
    position:absolute; right:0; top: 38px; width: 248px; max-height: 360px; overflow:auto; z-index: 20;
    background: var(--surface); border:1px solid var(--border); border-radius: 14px; padding: 8px;
    box-shadow: 0 10px 30px rgba(0,0,0,.18); display:none;
  }
  .menu.open { display:block; }
  .menu .h { font-size: 10.5px; font-weight: 600; letter-spacing: .09em; text-transform: uppercase; color: var(--faint); padding: 8px 8px 4px; }
  .menu label { display:flex; align-items:center; gap: 9px; padding: 7px 8px; border-radius: 8px; font-size: 13px; cursor:pointer; color: var(--text); }
  .menu label:hover { background: var(--accent-soft); }
  .menu input { accent-color: var(--accent); width: 15px; height: 15px; margin:0; }
  .menu .sw { width: 10px; height: 3px; border-radius: 2px; margin-left:auto; }
  .menu .clear { display:block; width: calc(100% - 8px); margin: 6px 4px 2px; border: none; background: transparent; color: var(--muted); font: 500 12px Inter, sans-serif; padding: 6px; border-radius: 8px; cursor:pointer; }
  .menu .clear:hover { background: var(--accent-soft); color: var(--text); }
  #chart { position: relative; width: 100%; }
  .credit { position:absolute; left: 2px; bottom: 26px; z-index: 5; font-size: 10.5px; color: var(--faint); text-decoration: none; opacity: .8; }
  .credit:hover { color: var(--muted); opacity: 1; }
  .legend { position:absolute; left: 4px; top: 4px; z-index: 5; pointer-events:none; font-size: 12px; line-height: 1.6; color: var(--muted); }
  .legend b { color: var(--text); font-weight: 600; margin-right: 10px; }
  .legend .i { margin-right: 12px; white-space: nowrap; }
  .legend .i i { display:inline-block; width:8px; height:2px; border-radius: 2px; vertical-align: middle; margin-right: 5px; }
</style></head>
<body>
<div class="bar">
  <div class="group seg" id="ranges"></div>
  <div class="group" style="gap:8px">
    <div class="seg" id="types">
      <button class="t" data-type="candles">Candles</button>
      <button class="t" data-type="line">Line</button>
    </div>
    <div class="ind-wrap">
      <button class="ind" id="indBtn">Indicators <span class="count" id="indCount"></span></button>
      <div class="menu" id="menu"></div>
    </div>
  </div>
</div>
<div id="chart"><div class="legend" id="legend"></div>
  <a class="credit" href="https://www.tradingview.com/" target="_blank" rel="noopener">Chart by TradingView</a></div>
<script>/*__LIB__*/</script>
<script>
(function () {
  const ALL = __DATA__;
  let D = ALL.daily;
  const C = __CONFIG__;
  const T = C.theme;
  const LW = LightweightCharts;
  const root = document.documentElement.style;
  root.setProperty('--text', T.text); root.setProperty('--muted', T.muted); root.setProperty('--faint', T.faint);
  root.setProperty('--border', T.border); root.setProperty('--surface', T.surface); root.setProperty('--surface2', T.surface2);
  root.setProperty('--accent', T.accent); root.setProperty('--accent-soft', T.accent_soft);

  const COLORS = { sma20:'#8B7CF6', sma50:'#E0A030', sma200:'#4F8EF7', ema9:'#E25C9C', ema21:'#1FB5C9',
                   bb: T.faint, rsi:'#8B7CF6', macd:'#4F8EF7', macd_signal:'#E0A030', stoch_k:'#4F8EF7',
                   stoch_d:'#E0A030', atr:'#EA7A3A', obv:'#1FB5C9', volume: T.faint, sr: T.muted, hl52: T.faint };
  const PANES = ['volume','rsi','macd','stoch','atr','obv'];
  const RANGES = [['1D','1D'],['1W','1W'],['1M',30],['3M',91],['6M',182],['YTD','ytd'],['1Y',365],['All','all']]
    .filter(r => typeof r[1] !== 'string' || !/^1[DW]$/.test(r[1]) || ALL[r[1]]);

  // Remember the visitor's choices across Streamlit reruns and theme switches.
  const STORE = 'td-chart-v1';
  let state = { range: '6M', type: 'candles', on: [] };
  try { Object.assign(state, JSON.parse(localStorage.getItem(STORE) || '{}')); } catch (e) {}
  if (!RANGES.some(r => r[0] === state.range)) state.range = '6M';
  const save = () => { try { localStorage.setItem(STORE, JSON.stringify(state)); } catch (e) {} };

  let n = D.time.length;
  const isIntraday = () => state.range === '1D' || state.range === '1W';
  function pickData() { D = isIntraday() ? ALL[state.range] : ALL.daily; n = D.time.length; }
  const fmt = (v, d = 2) => v == null ? '–' : Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
  const fmtBig = v => { if (v == null) return '–'; const a = Math.abs(v);
    if (a >= 1e9) return (v / 1e9).toFixed(2) + 'B'; if (a >= 1e6) return (v / 1e6).toFixed(2) + 'M';
    if (a >= 1e3) return (v / 1e3).toFixed(1) + 'K'; return String(Math.round(v)); };
  const line = (key, i) => D.series[key][i];
  const pts = key => { const out = []; const s = D.series[key];
    for (let i = 0; i < n; i++) if (s[i] != null) out.push({ time: D.time[i], value: s[i] }); return out; };
  const alpha = (hex, a) => { const h = hex.replace('#', ''); const r = parseInt(h.substr(0,2),16), g = parseInt(h.substr(2,2),16), b = parseInt(h.substr(4,2),16); return `rgba(${r},${g},${b},${a})`; };

  // ── Toolbar ─────────────────────────────────────────────────────────
  const rangesEl = document.getElementById('ranges');
  RANGES.forEach(([label]) => { const b = document.createElement('button'); b.className = 'r'; b.textContent = label;
    b.onclick = () => {
      const wasIntra = isIntraday(); state.range = label; save(); syncButtons();
      if (wasIntra || isIntraday() || state.type === 'line') build(); else applyRange();
    }; rangesEl.appendChild(b); });
  document.querySelectorAll('button.t').forEach(b => b.onclick = () => { state.type = b.dataset.type; save(); syncButtons(); build(); });

  const menu = document.getElementById('menu');
  let lastGroup = '';
  ALL.daily.indicators.forEach(ind => {
    if (ind.group !== lastGroup) { const h = document.createElement('div'); h.className = 'h'; h.textContent = ind.group; menu.appendChild(h); lastGroup = ind.group; }
    const l = document.createElement('label');
    const sw = COLORS[ind.key] || T.faint;
    l.innerHTML = `<input type="checkbox" data-k="${ind.key}"> ${ind.label} <span class="sw" style="background:${sw}"></span>`;
    menu.appendChild(l);
  });
  const clear = document.createElement('button'); clear.className = 'clear'; clear.textContent = 'Clear all';
  clear.onclick = () => { state.on = []; save(); syncButtons(); build(); }; menu.appendChild(clear);
  menu.querySelectorAll('input').forEach(cb => cb.onchange = () => {
    const k = cb.dataset.k; state.on = cb.checked ? [...new Set([...state.on, k])] : state.on.filter(x => x !== k);
    save(); syncButtons(); build(); });
  document.getElementById('indBtn').onclick = e => { e.stopPropagation(); menu.classList.toggle('open'); };
  menu.onclick = e => e.stopPropagation();
  document.addEventListener('click', () => menu.classList.remove('open'));
  try { window.parent.document.addEventListener('click', () => menu.classList.remove('open')); } catch (e) {}

  function syncButtons() {
    rangesEl.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.textContent === state.range));
    document.querySelectorAll('button.t').forEach(b => b.classList.toggle('on', b.dataset.type === state.type));
    menu.querySelectorAll('input').forEach(cb => cb.checked = state.on.includes(cb.dataset.k));
    const c = document.getElementById('indCount'); c.textContent = state.on.length; c.classList.toggle('show', state.on.length > 0);
  }

  // ── Range helpers ───────────────────────────────────────────────────
  function rangeStartIndex() {
    const r = RANGES.find(x => x[0] === state.range) || RANGES[2];
    if (r[1] === 'all' || r[1] === '1D' || r[1] === '1W') return 0;
    const last = new Date(ALL.daily.time[ALL.daily.time.length - 1] + 'T00:00:00');
    let start;
    if (r[1] === 'ytd') start = new Date(last.getFullYear(), 0, 1);
    else { start = new Date(last); start.setDate(start.getDate() - r[1]); }
    const iso = start.toISOString().slice(0, 10);
    let i = D.time.findIndex(t => t >= iso);
    return i < 0 ? 0 : i;
  }

  // ── Chart build (rebuilt on every toggle: simple and always consistent) ──
  const holder = document.getElementById('chart');
  const legend = document.getElementById('legend');
  let chart = null, main = null, refs = {};
  const PANEL_H = 110;

  function build() {
    if (chart) { chart.remove(); chart = null; }
    refs = {};
    pickData();
    // Each lower panel adds height (instead of squeezing the price area).
    const panelCount = PANES.filter(p => state.on.includes(p)).length;
    const total = C.height + panelCount * PANEL_H;
    try {
      const f = window.frameElement;
      if (f) {
        f.style.height = total + 'px';
        // Streamlit's wrapper keeps a fixed height; grow it too so the page reflows.
        const wrap = f.closest('[data-testid="stElementContainer"]');
        if (wrap) { wrap.style.height = total + 'px'; wrap.style.minHeight = total + 'px'; }
      }
    } catch (e) {}
    const height = total - 44;
    holder.style.height = height + 'px';
    chart = LW.createChart(holder, {
      autoSize: true,
      layout: { background: { type: 'solid', color: 'transparent' }, textColor: T.muted, fontSize: 11.5,
                attributionLogo: false,  // replaced by the "Chart by TradingView" credit link
                fontFamily: "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
                panes: { separatorColor: T.border, separatorHoverColor: T.accent_soft, enableResize: true } },
      grid: { vertLines: { visible: false }, horzLines: { color: T.grid } },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.14, bottom: 0.08 } },
      timeScale: { borderVisible: false, rightOffset: 4, barSpacing: 7, minBarSpacing: 0.5, fixLeftEdge: true,
                   timeVisible: isIntraday(), secondsVisible: false },
      crosshair: { mode: LW.CrosshairMode.Normal,
        vertLine: { color: T.faint, width: 1, style: LW.LineStyle.Dashed, labelBackgroundColor: T.text },
        horzLine: { color: T.faint, width: 1, style: LW.LineStyle.Dashed, labelBackgroundColor: T.text } },
      localization: { priceFormatter: p => Math.abs(p) >= 100000 ? fmtBig(p) : fmt(p) },
      handleScale: { axisPressedMouseMove: true }, handleScroll: true,
    });

    const s0 = rangeStartIndex();
    if (state.type === 'candles') {
      main = chart.addSeries(LW.CandlestickSeries, {
        upColor: T.candle_up, downColor: T.candle_down, borderUpColor: T.candle_up, borderDownColor: T.candle_down,
        wickUpColor: T.candle_up, wickDownColor: T.candle_down, priceLineColor: T.faint, priceLineStyle: LW.LineStyle.Dotted,
      });
      const bars = []; for (let i = 0; i < n; i++) bars.push({ time: D.time[i], open: D.open[i], high: D.high[i], low: D.low[i], close: D.close[i] });
      main.setData(bars);
    } else {
      const base = (state.range === '1D' && D.prevClose) ? D.prevClose : D.close[s0];
      const upish = D.close[n - 1] >= base;
      const col = upish ? T.up : T.down;
      main = chart.addSeries(LW.AreaSeries, {
        lineColor: col, lineWidth: 2, topColor: alpha(col, T.name === 'dark' ? 0.22 : 0.16), bottomColor: alpha(col, 0),
        priceLineColor: T.faint, priceLineStyle: LW.LineStyle.Dotted, crosshairMarkerRadius: 4,
        crosshairMarkerBorderColor: T.surface, crosshairMarkerBackgroundColor: col,
      });
      const pts0 = []; for (let i = 0; i < n; i++) pts0.push({ time: D.time[i], value: D.close[i] });
      main.setData(pts0);
      if (state.range === '1D' && D.prevClose) main.createPriceLine({ price: D.prevClose, color: T.faint, lineWidth: 1,
        lineStyle: LW.LineStyle.Dotted, axisLabelVisible: false, title: 'Prev close' });
    }

    const on = k => state.on.includes(k);
    const overlay = (key, color, opts = {}) => {
      const s = chart.addSeries(LW.LineSeries, Object.assign({ color, lineWidth: 1.5, priceLineVisible: false,
        lastValueVisible: false, crosshairMarkerVisible: false }, opts));
      s.setData(pts(key)); return s;
    };
    ['sma20','sma50','sma200','ema9','ema21'].forEach(k => { if (on(k)) refs[k] = overlay(k, COLORS[k]); });
    if (on('bb')) {
      refs.bb_upper = overlay('bb_upper', alpha(T.faint.startsWith('#') ? T.faint : '#999999', 0.9), { lineStyle: LW.LineStyle.Dotted, lineWidth: 1 });
      refs.bb_mid = overlay('bb_mid', alpha(T.faint.startsWith('#') ? T.faint : '#999999', 0.6), { lineWidth: 1 });
      refs.bb_lower = overlay('bb_lower', alpha(T.faint.startsWith('#') ? T.faint : '#999999', 0.9), { lineStyle: LW.LineStyle.Dotted, lineWidth: 1 });
    }
    const pl = (price, title, color, style) => { if (price != null) main.createPriceLine({ price, title, color, lineWidth: 1,
      lineStyle: style, axisLabelVisible: true, axisLabelColor: color, axisLabelTextColor: T.surface }); };
    if (on('sr')) { pl(D.levels.support, 'Support', T.up, LW.LineStyle.Dashed); pl(D.levels.resistance, 'Resistance', T.down, LW.LineStyle.Dashed); }
    if (on('hl52')) { pl(D.levels.high52, '52W high', T.muted, LW.LineStyle.SparseDotted); pl(D.levels.low52, '52W low', T.muted, LW.LineStyle.SparseDotted); }

    // Lower panels, in a fixed order
    let pane = 0;
    const guide = (s, v) => s.createPriceLine({ price: v, color: T.border_strong, lineWidth: 1, lineStyle: LW.LineStyle.Dashed, axisLabelVisible: false });
    PANES.forEach(p => {
      if (!on(p)) return;
      pane += 1;
      if (p === 'volume') {
        const s = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: 'volume' }, priceLineVisible: false, lastValueVisible: false }, pane);
        const v = []; for (let i = 0; i < n; i++) v.push({ time: D.time[i], value: D.volume[i],
          color: alpha(D.close[i] >= D.open[i] ? T.candle_up : T.candle_down, 0.45) });
        s.setData(v); refs.volume = s;
      } else if (p === 'rsi') {
        const s = chart.addSeries(LW.LineSeries, { color: COLORS.rsi, lineWidth: 1.5, priceLineVisible: false, crosshairMarkerVisible: false }, pane);
        s.setData(pts('rsi')); guide(s, 70); guide(s, 30); refs.rsi = s;
      } else if (p === 'macd') {
        const h = chart.addSeries(LW.HistogramSeries, { priceLineVisible: false, lastValueVisible: false }, pane);
        const hv = []; const hs = D.series.macd_hist;
        for (let i = 0; i < n; i++) if (hs[i] != null) hv.push({ time: D.time[i], value: hs[i], color: alpha(hs[i] >= 0 ? T.candle_up : T.candle_down, 0.5) });
        h.setData(hv);
        refs.macd = chart.addSeries(LW.LineSeries, { color: COLORS.macd, lineWidth: 1.5, priceLineVisible: false, crosshairMarkerVisible: false }, pane);
        refs.macd.setData(pts('macd'));
        refs.macd_signal = chart.addSeries(LW.LineSeries, { color: COLORS.macd_signal, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, pane);
        refs.macd_signal.setData(pts('macd_signal'));
      } else if (p === 'stoch') {
        refs.stoch_k = chart.addSeries(LW.LineSeries, { color: COLORS.stoch_k, lineWidth: 1.5, priceLineVisible: false, crosshairMarkerVisible: false }, pane);
        refs.stoch_k.setData(pts('stoch_k')); guide(refs.stoch_k, 80); guide(refs.stoch_k, 20);
        refs.stoch_d = chart.addSeries(LW.LineSeries, { color: COLORS.stoch_d, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, pane);
        refs.stoch_d.setData(pts('stoch_d'));
      } else {
        refs[p] = chart.addSeries(LW.LineSeries, { color: COLORS[p], lineWidth: 1.5, priceLineVisible: false, crosshairMarkerVisible: false,
          priceFormat: p === 'obv' ? { type: 'volume' } : undefined }, pane);
        refs[p].setData(pts(p));
      }
    });
    const panes = chart.panes();
    if (panes.length > 1) {
      panes[0].setStretchFactor(C.height - 44);
      for (let i = 1; i < panes.length; i++) panes[i].setStretchFactor(PANEL_H);
    }

    // autoSize sizes the canvas after layout; re-apply the range once it has.
    requestAnimationFrame(() => applyRange());
    chart.subscribeCrosshairMove(param => {
      let i = n - 1;
      if (param && param.time !== undefined) {
        const t = typeof param.time === 'object'
          ? `${param.time.year}-${String(param.time.month).padStart(2,'0')}-${String(param.time.day).padStart(2,'0')}` : param.time;
        const idx = D.time.indexOf(t); if (idx >= 0) i = idx; }
      renderLegend(i);
    });
    renderLegend(n - 1);
    applyRange();
  }

  function renderLegend(i) {
    const prev = (state.range === '1D' && D.prevClose) ? D.prevClose : (i > 0 ? D.close[i - 1] : D.close[i]);
    const ch = prev ? (D.close[i] - prev) / prev * 100 : 0;
    const col = ch >= 0 ? T.up : T.down;
    const d = typeof D.time[i] === 'number'
      ? new Date(D.time[i] * 1000).toLocaleString(undefined, { timeZone: 'UTC', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
      : new Date(D.time[i] + 'T00:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
    let h = `<span class="i"><b>${d}</b></span>`;
    h += `<span class="i">O <b>${fmt(D.open[i])}</b></span><span class="i">H <b>${fmt(D.high[i])}</b></span>`;
    h += `<span class="i">L <b>${fmt(D.low[i])}</b></span><span class="i">C <b>${fmt(D.close[i])}</b></span>`;
    h += `<span class="i" style="color:${col};font-weight:600">${ch >= 0 ? '+' : ''}${ch.toFixed(2)}%</span>`;
    const extra = [];
    const labels = { sma20:'SMA 20', sma50:'SMA 50', sma200:'SMA 200', ema9:'EMA 9', ema21:'EMA 21' };
    Object.keys(labels).forEach(k => { if (state.on.includes(k)) extra.push([labels[k], fmt(line(k, i)), COLORS[k]]); });
    if (state.on.includes('bb')) extra.push(['BB', `${fmt(line('bb_lower', i))} / ${fmt(line('bb_upper', i))}`, T.faint]);
    if (state.on.includes('volume')) extra.push(['Vol', fmtBig(D.volume[i]), T.faint]);
    if (state.on.includes('rsi')) extra.push(['RSI', fmt(line('rsi', i), 1), COLORS.rsi]);
    if (state.on.includes('macd')) extra.push(['MACD', `${fmt(line('macd', i))} / ${fmt(line('macd_signal', i))}`, COLORS.macd]);
    if (state.on.includes('stoch')) extra.push(['Stoch', `${fmt(line('stoch_k', i), 1)} / ${fmt(line('stoch_d', i), 1)}`, COLORS.stoch_k]);
    if (state.on.includes('atr')) extra.push(['ATR', fmt(line('atr', i)), COLORS.atr]);
    if (state.on.includes('obv')) extra.push(['OBV', fmtBig(line('obv', i)), COLORS.obv]);
    if (extra.length) h += '<br>' + extra.map(([k, v, c]) => `<span class="i"><i style="background:${c}"></i>${k} <b>${v}</b></span>`).join('');
    legend.innerHTML = h;
  }

  function applyRange() {
    if (!chart) return;
    if (state.range === 'All' || isIntraday()) { chart.timeScale().fitContent(); return; }
    const s = rangeStartIndex();
    chart.timeScale().setVisibleLogicalRange({ from: s - 0.5, to: n - 1 + 3 });
  }

  syncButtons();
  build();
})();
</script>
</body></html>
"""
