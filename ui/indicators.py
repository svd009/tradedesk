"""
ui/indicators.py
────────────────
Chart indicator series, computed once in Python and handed to the chart.

The chart itself only shows or hides these series, so turning an
indicator on or off never re-runs the Streamlit script.

Every formula here is the standard textbook one:
  - RSI uses Wilder's smoothing (alpha = 1/14), same as the Technical agent.
  - MACD is EMA(12) - EMA(26), signal is EMA(9) of MACD.
  - Stochastic is %K(14) smoothed by 3, with %D as SMA(3) of %K.
  - ATR uses Wilder's smoothing of the true range.
  - Support / Resistance reuse the app's existing 20-day rolling levels,
    so the lines always agree with the numbers in the research tabs.
"""

from __future__ import annotations

import math

import pandas as pd

from src.data.technical_indicators import compute_support_resistance


# The full menu of indicators the chart offers. Kept at 14 on purpose:
# the commonly used set, without turning the menu into a wall of options.
# "pane": "price" draws on top of the candles, anything else gets its own
# small panel under the price.
INDICATORS = [
    # key,        label,                     group,       pane
    ("sma20",   "SMA 20",                    "Overlays", "price"),
    ("sma50",   "SMA 50",                    "Overlays", "price"),
    ("sma200",  "SMA 200",                   "Overlays", "price"),
    ("ema9",    "EMA 9",                     "Overlays", "price"),
    ("ema21",   "EMA 21",                    "Overlays", "price"),
    ("bb",      "Bollinger Bands (20, 2)",   "Overlays", "price"),
    ("sr",      "Support / Resistance",      "Overlays", "price"),
    ("hl52",    "52-week high / low",        "Overlays", "price"),
    ("volume",  "Volume",                    "Panels",   "volume"),
    ("rsi",     "RSI (14)",                  "Panels",   "rsi"),
    ("macd",    "MACD (12, 26, 9)",          "Panels",   "macd"),
    ("stoch",   "Stochastic (14, 3)",        "Panels",   "stoch"),
    ("atr",     "ATR (14)",                  "Panels",   "atr"),
    ("obv",     "On-Balance Volume",         "Panels",   "obv"),
]


def _clean(values, decimals: int = 2) -> list:
    """Floats rounded for a small payload; NaN becomes None (a gap)."""
    out = []
    for v in values:
        if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
            out.append(None)
        else:
            out.append(round(float(v), decimals))
    return out


def _wilder(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def build_chart_payload(price_data: dict) -> dict:
    """
    Turn get_price_history() output into everything the chart needs:
    OHLCV bars plus every indicator series, aligned to the same dates.
    """
    df = pd.DataFrame({
        "time": price_data["dates"],
        "open": price_data.get("opens") or price_data["closes"],
        "high": price_data.get("highs") or price_data["closes"],
        "low": price_data.get("lows") or price_data["closes"],
        "close": price_data["closes"],
        "volume": price_data.get("volumes") or [0] * len(price_data["closes"]),
    })
    close, high, low, vol = df["close"], df["high"], df["low"], df["volume"].astype(float)

    s = {}
    s["sma20"] = close.rolling(20).mean()
    s["sma50"] = close.rolling(50).mean()
    s["sma200"] = close.rolling(200).mean()
    s["ema9"] = close.ewm(span=9, adjust=False, min_periods=9).mean()
    s["ema21"] = close.ewm(span=21, adjust=False, min_periods=21).mean()

    mid = close.rolling(20).mean()
    std = close.rolling(20).std(ddof=0)
    s["bb_upper"] = mid + 2 * std
    s["bb_mid"] = mid
    s["bb_lower"] = mid - 2 * std

    delta = close.diff()
    gain = _wilder(delta.clip(lower=0), 14)
    loss = _wilder(-delta.clip(upper=0), 14)
    rs = gain / loss.replace(0, float("nan"))
    rsi = 100 - 100 / (1 + rs)
    rsi = rsi.where(loss != 0, 100.0)  # no losses in the window means RSI 100
    rsi.iloc[:14] = float("nan")
    s["rsi"] = rsi

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    signal = macd.ewm(span=9, adjust=False).mean()
    macd.iloc[:25] = float("nan")
    signal.iloc[:33] = float("nan")
    s["macd"] = macd
    s["macd_signal"] = signal
    s["macd_hist"] = macd - signal

    lowest = low.rolling(14).min()
    highest = high.rolling(14).max()
    raw_k = 100 * (close - lowest) / (highest - lowest).replace(0, float("nan"))
    k = raw_k.rolling(3).mean()
    s["stoch_k"] = k
    s["stoch_d"] = k.rolling(3).mean()

    prev_close = close.shift(1)
    true_range = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    s["atr"] = _wilder(true_range, 14)

    direction = close.diff().fillna(0).apply(lambda d: 1 if d > 0 else (-1 if d < 0 else 0))
    s["obv"] = (direction * vol).cumsum()

    series = {key: _clean(values.tolist(), 0 if key == "obv" else 2) for key, values in s.items()}

    sr = compute_support_resistance(price_data["closes"])
    levels = {
        "support": sr.get("support"),
        "resistance": sr.get("resistance"),
        "high52": price_data.get("high_52w"),
        "low52": price_data.get("low_52w"),
    }

    return {
        "time": df["time"].tolist(),
        "open": _clean(df["open"].tolist()),
        "high": _clean(df["high"].tolist()),
        "low": _clean(df["low"].tolist()),
        "close": _clean(df["close"].tolist()),
        "volume": [int(v) for v in df["volume"].tolist()],
        "series": series,
        "levels": levels,
        "indicators": [
            {"key": k, "label": label, "group": group, "pane": pane}
            for k, label, group, pane in INDICATORS
        ],
    }
