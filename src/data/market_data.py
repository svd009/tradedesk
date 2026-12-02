"""
market_data.py
───────────────
Fetches price history and fundamental data from Yahoo Finance via yfinance.

Why Yahoo Finance?
  Free, no API key required, covers 99% of publicly traded stocks,
  real-time delayed quotes, and includes fundamentals like P/E ratio,
  revenue, margins, and earnings history. The standard choice for
  portfolio projects and many production fintech tools.

What each subagent uses from here:
  Technical Analyst (SA3) → get_price_history() for OHLCV data
  Fundamentals Analyst (SA2) → get_fundamentals() for financial ratios
  Risk Analyst (SA5) → get_price_history() for correlation calculation
"""

import time
import requests
import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta
from config import PRICE_HISTORY_DAYS, TWELVE_DATA_API_KEY

# Yahoo Finance rate-limits aggressively on shared/cloud IPs (Streamlit
# Community Cloud shares IP ranges across many apps), which shows up as a
# JSON decode error ("Expecting value: line 1 column 1") rather than a
# clear "too many requests" message. This is usually transient — a short
# retry often succeeds where the first attempt didn't.
_MAX_RETRIES = 3
_RETRY_DELAY_SECONDS = 2


def _with_retry(fetch_fn, ticker: str):
    """Retry a Yahoo Finance fetch a few times before giving up — but only
    for actual fetch failures (network errors, rate-limits), not for a
    ticker that yfinance successfully looked up and found nothing for.
    The latter is a genuine 'this isn't a real ticker' result; retrying
    it wastes time and the former needs the _transient_fetch_failure flag
    so the UI doesn't wrongly tell someone their real stock doesn't exist."""
    last_error = None
    for attempt in range(_MAX_RETRIES):
        try:
            result = fetch_fn()
            if not result.get("error"):
                return result
            if result["error"].startswith("No price data found") or "No data found" in result["error"]:
                return result  # genuine invalid ticker — don't retry, don't mislabel
            last_error = result["error"]
        except Exception as e:
            last_error = str(e)
        if attempt < _MAX_RETRIES - 1:
            time.sleep(_RETRY_DELAY_SECONDS)
    return {"ticker": ticker, "error": last_error, "_transient_fetch_failure": True}

# ── Lightweight TTL cache ──────────────────────────────────────────────────
# Multiple subagents (and repeat test runs on the same ticker) were each
# hitting Yahoo Finance / EDGAR from scratch, adding real seconds to every
# analysis. This is a plain in-memory cache with no Streamlit dependency,
# so it works the same whether called from the app or a subagent thread.
_CACHE_TTL_SECONDS = 300  # 5 minutes — long enough to cover one testing session
_cache: dict = {}


def _cached(key, fetch_fn):
    now = time.time()
    hit = _cache.get(key)
    if hit and (now - hit[0]) < _CACHE_TTL_SECONDS:
        return hit[1]
    value = fetch_fn()
    # Only cache real successes. Caching an error would mean a transient
    # Yahoo Finance rate-limit gets "frozen" and re-served to everyone for
    # the full TTL window, even after Yahoo's own block clears seconds later.
    if not value.get("error"):
        _cache[key] = (now, value)
    return value


def get_price_history(ticker: str, days: int = PRICE_HISTORY_DAYS) -> dict:
    """
    Fetch OHLCV price history for a ticker (cached for 5 minutes).

    Args:
        ticker: Stock ticker symbol e.g. "NVDA"
        days:   Number of calendar days of history

    Returns:
        {
          "ticker": str,
          "period_days": int,
          "current_price": float,
          "price_change_pct": float,   ← % change over the period
          "high_52w": float,
          "low_52w": float,
          "avg_volume": int,
          "dates": list[str],
          "opens": list[float],   ← added for candlestick charting
          "highs": list[float],   ← added for candlestick charting
          "lows": list[float],    ← added for candlestick charting
          "closes": list[float],
          "volumes": list[int],
          "error": str or None,
        }
    """
    return _cached(f"price:{ticker}:{days}", lambda: _fetch_with_fallback(ticker, days))


def _fetch_with_fallback(ticker: str, days: int) -> dict:
    """
    Try Yahoo Finance first (with its own retries). If Yahoo is genuinely
    unreachable (not just "this ticker doesn't exist"), fall back to
    Twelve Data before giving up entirely. This is a circuit-breaker-style
    pattern: primary source first, secondary source only on real failure,
    the caller never needs to know which one actually answered.
    """
    result = _with_retry(lambda: _fetch_price_history(ticker, days), ticker)
    if not result.get("_transient_fetch_failure"):
        return result  # success, or a genuine "no such ticker" — either way, done

    if not TWELVE_DATA_API_KEY:
        return result  # no fallback configured — return Yahoo's honest failure

    fallback_result = _fetch_price_history_twelvedata(ticker, days)
    if fallback_result.get("closes"):
        fallback_result["_served_by"] = "twelvedata"  # for debugging/logs only
        return fallback_result

    return result  # fallback also failed — return Yahoo's original failure info


def _twelvedata_symbol(ticker: str) -> tuple:
    """
    Translate our yfinance-style ticker (e.g. RELIANCE.NS) into Twelve
    Data's format, which wants the base symbol and exchange separately
    (e.g. symbol=RELIANCE, exchange=NSE).
    """
    if ticker.endswith(".NS"):
        return ticker[:-3], "NSE"
    if ticker.endswith(".BO"):
        return ticker[:-3], "BSE"
    return ticker, None  # US ticker — no exchange param needed


def _fetch_price_history_twelvedata(ticker: str, days: int) -> dict:
    try:
        symbol, exchange = _twelvedata_symbol(ticker)
        params = {
            "symbol": symbol,
            "interval": "1day",
            "outputsize": min(days, 5000),
            "apikey": TWELVE_DATA_API_KEY,
        }
        if exchange:
            params["exchange"] = exchange

        resp = requests.get("https://api.twelvedata.com/time_series", params=params, timeout=15)
        data = resp.json()

        if data.get("status") == "error" or "values" not in data:
            return {"ticker": ticker, "error": data.get("message", "Twelve Data returned no data")}

        values = list(reversed(data["values"]))  # Twelve Data returns newest-first
        opens = [float(v["open"]) for v in values]
        highs = [float(v["high"]) for v in values]
        lows = [float(v["low"]) for v in values]
        closes = [float(v["close"]) for v in values]
        volumes = [int(float(v.get("volume", 0))) for v in values]
        dates = [v["datetime"] for v in values]

        current_price = closes[-1]
        start_price = closes[0]
        price_change_pct = ((current_price - start_price) / start_price) * 100 if start_price else 0.0

        return {
            "ticker": ticker,
            "period_days": days,
            "current_price": round(current_price, 2),
            "price_change_pct": round(price_change_pct, 2),
            "high_52w": round(max(highs[-252:]), 2),
            "low_52w": round(min(lows[-252:]), 2),
            "avg_volume": int(sum(volumes) / len(volumes)) if volumes else 0,
            "currency": data.get("meta", {}).get("currency", "USD"),
            "dates": dates,
            "opens": [round(o, 2) for o in opens],
            "highs": [round(h, 2) for h in highs],
            "lows": [round(l, 2) for l in lows],
            "closes": [round(c, 2) for c in closes],
            "volumes": volumes,
            "error": None,
        }
    except Exception as e:
        return {"ticker": ticker, "error": str(e)}


def _fetch_price_history(ticker: str, days: int) -> dict:
    try:
        stock = yf.Ticker(ticker)
        end = datetime.now()
        start = end - timedelta(days=days)
        # auto_adjust=False: prices are still adjusted for stock splits, but
        # NOT shifted down for past dividends. yfinance's default rewrites
        # history for every dividend paid, so older prices no longer match
        # what the stock actually traded at (or what any other site shows).
        hist = stock.history(start=start, end=end, auto_adjust=False)

        if hist.empty:
            return {"ticker": ticker, "error": f"No price data found for {ticker}"}

        # Yahoo occasionally returns a row with no close (a holiday, or
        # today's bar before the market opens). Left in, it would make the
        # "current price" NaN and poison every indicator.
        hist = hist.dropna(subset=["Close"])
        if hist.empty:
            return {"ticker": ticker, "error": f"No price data found for {ticker}"}

        opens = hist["Open"].tolist()
        highs = hist["High"].tolist()
        lows = hist["Low"].tolist()
        closes = hist["Close"].tolist()
        volumes = hist["Volume"].fillna(0).astype(int).tolist()
        dates = [d.strftime("%Y-%m-%d") for d in hist.index]

        current_price = closes[-1]
        start_price = closes[0]
        price_change_pct = ((current_price - start_price) / start_price) * 100

        info = stock.info
        # Fallback uses the last 252 trading days (one year), not the whole
        # ~20-month window that was fetched.
        high_52w = info.get("fiftyTwoWeekHigh") or max(highs[-252:])
        low_52w = info.get("fiftyTwoWeekLow") or min(lows[-252:])
        currency = info.get("currency", "USD")  # e.g. "INR" for .NS/.BO tickers

        return {
            "ticker": ticker,
            "period_days": days,
            "current_price": round(current_price, 2),
            "price_change_pct": round(price_change_pct, 2),
            "high_52w": round(high_52w, 2),
            "low_52w": round(low_52w, 2),
            "avg_volume": int(sum(volumes) / len(volumes)),
            "currency": currency,
            "dates": dates,
            "opens": [round(o, 2) for o in opens],
            "highs": [round(h, 2) for h in highs],
            "lows": [round(l, 2) for l in lows],
            "closes": [round(c, 2) for c in closes],
            "volumes": volumes,
            "error": None,
        }

    except Exception as e:
        return {"ticker": ticker, "error": str(e)}


def get_fundamentals(ticker: str) -> dict:
    """
    Fetch key fundamental metrics for a ticker (cached for 5 minutes).

    Returns the most important valuation and financial health metrics
    that an equity analyst would review — in a format the fundamentals
    subagent can reason over directly.
    """
    return _cached(f"fundamentals:{ticker}", lambda: _with_retry(lambda: _fetch_fundamentals(ticker), ticker))


def _truncate_at_word(text: str, max_length: int) -> str:
    """
    Truncate at the last full word before max_length, with an ellipsis.
    A hard character cutoff (e.g. "...It also provides sed") reads as
    broken; this makes it clear the summary was intentionally shortened.
    """
    if not text or len(text) <= max_length:
        return text
    truncated = text[:max_length].rsplit(" ", 1)[0]
    return truncated.rstrip(".,;: ") + "…"


# ── Indian stocks and the financial-statement fallback ─────────────────────
def is_indian_ticker(ticker: str) -> bool:
    return (ticker or "").upper().endswith((".NS", ".BO"))


_NAME_BY_TICKER = None


def _directory_name(ticker: str):
    """Company name from the stock directory, for tickers Yahoo has no name for."""
    global _NAME_BY_TICKER
    if _NAME_BY_TICKER is None:
        try:
            from src.data.ticker_directory import COMPANY_TO_TICKER
            _NAME_BY_TICKER = {t: n for n, t in COMPANY_TO_TICKER.items()}
        except Exception:
            _NAME_BY_TICKER = {}
    return _NAME_BY_TICKER.get(ticker)


_CORE_FIELDS = ("pe_ratio", "price_to_book", "price_to_sales", "revenue_growth_yoy",
                "earnings_growth_yoy", "gross_margin", "operating_margin", "profit_margin",
                "return_on_equity", "return_on_assets", "debt_to_equity", "current_ratio",
                "free_cash_flow_b", "market_cap_b")


def _stmt(df, names, col: int = 0):
    """One value from a yfinance statement table (rows = line items, columns = periods, newest first)."""
    if df is None or getattr(df, "empty", True) or col >= len(df.columns):
        return None
    for name in names:
        if name in df.index:
            v = df.loc[name]
            v = v.iloc[0] if isinstance(v, pd.DataFrame) else v
            v = v.iloc[col]
            if v is not None and not pd.isna(v):
                return float(v)
    return None


def _ttm(qdf, names):
    """Sum of the last 4 quarters, or None if any quarter is missing."""
    vals = [_stmt(qdf, names, c) for c in range(4)]
    return sum(vals) if all(v is not None for v in vals) else None


def _fill_from_statements(stock, info: dict, out: dict) -> None:
    """
    Yahoo's summary data (stock.info) is often empty for smaller companies,
    especially Indian small and micro caps, while their annual and quarterly
    financial statements are still there. This fills any missing core
    metrics from those statements, using the same definitions Yahoo uses
    (debt/equity as a percent, margins and growth as fractions).
    Only fields that are still missing are filled; nothing is overwritten.
    """
    if not any(out.get(f) is None for f in _CORE_FIELDS):
        return
    try:
        inc, qinc = stock.income_stmt, stock.quarterly_income_stmt
        bal, cf = stock.balance_sheet, stock.cashflow
    except Exception:
        return
    REV, NI = ["Total Revenue", "Operating Revenue"], ["Net Income", "Net Income Common Stockholders"]
    EQ = ["Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"]

    rev0, rev1 = _stmt(inc, REV, 0), _stmt(inc, REV, 1)
    ni0, ni1 = _stmt(inc, NI, 0), _stmt(inc, NI, 1)
    rev_ttm, ni_ttm = _ttm(qinc, REV) or rev0, _ttm(qinc, NI) or ni0
    gp, oi = _stmt(inc, ["Gross Profit"]), _stmt(inc, ["Operating Income", "EBIT"])
    equity, assets = _stmt(bal, EQ), _stmt(bal, ["Total Assets"])
    debt = _stmt(bal, ["Total Debt"])
    ca, cl = _stmt(bal, ["Current Assets"]), _stmt(bal, ["Current Liabilities"])
    fcf = _stmt(cf, ["Free Cash Flow"])
    if fcf is None:
        ocf, capex = _stmt(cf, ["Operating Cash Flow"]), _stmt(cf, ["Capital Expenditure"])
        fcf = ocf + capex if ocf is not None and capex is not None else None

    mcap = info.get("marketCap")
    if not mcap:
        try:
            mcap = stock.fast_info.get("market_cap") or stock.fast_info.get("marketCap")
        except Exception:
            mcap = None
    if not mcap:
        shares = _stmt(bal, ["Ordinary Shares Number", "Share Issued"])
        price = info.get("currentPrice") or info.get("regularMarketPrice")
        mcap = shares * price if shares and price else None
    # Price ratios need the statements and the share price in the same
    # currency (true for Indian stocks; some US-listed ADRs report in another).
    same_ccy = info.get("financialCurrency") in (None, info.get("currency"))

    calc = {
        "market_cap_b": round(mcap / 1e9, 4) if mcap else None,
        "revenue_growth_yoy": (rev0 / rev1 - 1) if rev0 and rev1 and rev1 > 0 else None,
        "earnings_growth_yoy": ((ni0 - ni1) / abs(ni1)) if ni0 is not None and ni1 else None,
        "gross_margin": (gp / rev0) if gp is not None and rev0 else None,
        "operating_margin": (oi / rev0) if oi is not None and rev0 else None,
        "profit_margin": (ni_ttm / rev_ttm) if ni_ttm is not None and rev_ttm else None,
        "return_on_equity": (ni_ttm / equity) if ni_ttm is not None and equity and equity > 0 else None,
        "return_on_assets": (ni_ttm / assets) if ni_ttm is not None and assets else None,
        "debt_to_equity": (debt / equity * 100) if debt is not None and equity and equity > 0 else None,
        "current_ratio": (ca / cl) if ca and cl else None,
        "free_cash_flow_b": round(fcf / 1e9, 2) if fcf is not None else None,
        "pe_ratio": (mcap / ni_ttm) if same_ccy and mcap and ni_ttm and ni_ttm > 0 else None,
        "price_to_book": (mcap / equity) if same_ccy and mcap and equity and equity > 0 else None,
        "price_to_sales": (mcap / rev_ttm) if same_ccy and mcap and rev_ttm else None,
    }
    filled = []
    for key, value in calc.items():
        if out.get(key) is None and value is not None:
            out[key] = round(value, 4) if isinstance(value, float) and key != "market_cap_b" else value
            filled.append(key)
    if filled:
        out["data_note"] = ("Yahoo's summary ratios were missing, so these were computed from the "
                            "company's reported financial statements: " + ", ".join(filled))


def _price_now(stock, info: dict):
    p = info.get("currentPrice") or info.get("regularMarketPrice")
    if not p:
        try:
            p = stock.fast_info.get("last_price") or stock.fast_info.get("lastPrice")
        except Exception:
            p = None
    return float(p) if p else None


def _fill_valuation_extras(stock, info: dict, out: dict) -> None:
    """
    Forward P/E, PEG and dividend yield, computed when Yahoo's summary
    leaves them empty. Yahoo no longer publishes "pegRatio", and the
    summary is often partial for Indian stocks and on cloud servers, so
    these are worked out from more dependable Yahoo data instead:
      - forward P/E = price / analysts' EPS estimate (next year, else this year)
      - PEG         = P/E / expected EPS growth in % (analysts' next-year
                      growth, else trailing earnings growth); only when
                      growth is above 5%, where the ratio means something
      - dividend    = dividends paid in the last 12 months / price
                      (a company that paid none gets 0, shown as "None")
    """
    filled = []
    price = None

    if out.get("forward_pe") is None or out.get("peg_ratio") is None:
        est = None
        try:
            est = stock.earnings_estimate
        except Exception:
            est = None
        eps_fwd, growth_fwd = None, None
        if est is not None and not getattr(est, "empty", True):
            for period in ("+1y", "0y"):
                if period in est.index and "avg" in est.columns and pd.notna(est.loc[period, "avg"]):
                    eps_fwd = float(est.loc[period, "avg"])
                    if "growth" in est.columns and pd.notna(est.loc[period, "growth"]):
                        growth_fwd = float(est.loc[period, "growth"])
                    break
        if eps_fwd is None and info.get("forwardEps"):
            eps_fwd = float(info["forwardEps"])

        if out.get("forward_pe") is None and eps_fwd and eps_fwd > 0:
            price = price or _price_now(stock, info)
            if price:
                out["forward_pe"] = round(price / eps_fwd, 2)
                filled.append("forward P/E (price / analyst EPS estimate)")

        if out.get("peg_ratio") is None:
            pe = out.get("pe_ratio")
            growth = growth_fwd if growth_fwd is not None else out.get("earnings_growth_yoy")
            if isinstance(pe, (int, float)) and pe > 0 and isinstance(growth, (int, float)) and growth > 0.05:
                out["peg_ratio"] = round(pe / (growth * 100), 2)
                filled.append("PEG (P/E / " + ("expected" if growth_fwd is not None else "past") + " EPS growth)")

    if out.get("dividend_yield") is None:
        try:
            divs = stock.get_dividends(period="1y")
            price = price or _price_now(stock, info)
            if price and divs is not None:
                out["dividend_yield"] = round(float(divs.sum()) / price, 6) if len(divs) else 0.0
                filled.append("dividend yield (last 12 months of dividends)")
        except Exception:
            pass

    if filled:
        note = "Computed by TradeDesk: " + "; ".join(filled)
        out["data_note"] = (out["data_note"] + " | " + note) if out.get("data_note") else note


def _fetch_fundamentals(ticker: str) -> dict:
    try:
        stock = yf.Ticker(ticker)
        info = stock.info

        # Pull earnings history if available. Newer yfinance keeps the
        # quarter-end date in the index (not a "period" column), and Yahoo's
        # surprisePercent is a fraction (0.039 = 3.9%), so the surprise is
        # computed here from actual vs. estimate, as a plain percent.
        earnings_df = stock.earnings_history
        recent_earnings = []
        if earnings_df is not None and not earnings_df.empty:
            earnings_df = earnings_df.sort_index(ascending=False)  # newest first
            for idx, row in earnings_df.head(4).iterrows():
                est = row.get("epsEstimate")
                act = row.get("epsActual")
                est = None if est is None or pd.isna(est) else float(est)
                act = None if act is None or pd.isna(act) else float(act)
                surprise = (round((act - est) / abs(est) * 100, 2)
                            if est not in (None, 0) and act is not None else None)
                period = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(row.get("period", idx))
                recent_earnings.append({
                    "period": period,
                    "eps_estimate": est,
                    "eps_actual": act,
                    "surprise_pct": surprise,
                })

        result = {
            "ticker": ticker,
            "market": "India" if is_indian_ticker(ticker) else "US",
            "currency": info.get("currency") or ("INR" if is_indian_ticker(ticker) else "USD"),
            "company_name": info.get("longName") or info.get("shortName") or _directory_name(ticker) or ticker,
            "sector": info.get("sector", "Unknown"),
            "industry": info.get("industry", "Unknown"),
            "market_cap_b": round(info["marketCap"] / 1e9, 4) if info.get("marketCap") else None,
            "pe_ratio": info.get("trailingPE"),
            "forward_pe": info.get("forwardPE"),
            "peg_ratio": info.get("pegRatio") or info.get("trailingPegRatio"),
            "price_to_book": info.get("priceToBook"),
            "price_to_sales": info.get("priceToSalesTrailing12Months"),
            "revenue_growth_yoy": info.get("revenueGrowth"),
            "earnings_growth_yoy": info.get("earningsGrowth"),
            "gross_margin": info.get("grossMargins"),
            "operating_margin": info.get("operatingMargins"),
            "profit_margin": info.get("profitMargins"),
            "return_on_equity": info.get("returnOnEquity"),
            "return_on_assets": info.get("returnOnAssets"),
            "debt_to_equity": info.get("debtToEquity"),
            "current_ratio": info.get("currentRatio"),
            "free_cash_flow_b": round(info.get("freeCashflow", 0) / 1e9, 2)
                                if info.get("freeCashflow") else None,
            "dividend_yield": (
                info["dividendRate"] / (info.get("currentPrice") or info.get("regularMarketPrice"))
                if info.get("dividendRate") and (info.get("currentPrice") or info.get("regularMarketPrice"))
                else info.get("trailingAnnualDividendYield")
            ),
            "beta": info.get("beta"),
            "analyst_target_price": info.get("targetMeanPrice"),
            "analyst_recommendation": info.get("recommendationKey"),
            "recent_earnings_surprises": recent_earnings,
            "business_summary": _truncate_at_word(info.get("longBusinessSummary", ""), 1200),
            "error": None,
        }
        _fill_from_statements(stock, info, result)
        _fill_valuation_extras(stock, info, result)
        return result

    except Exception as e:
        return {"ticker": ticker, "error": str(e)}


def get_sector_performance(ticker: str) -> dict:
    """
    Compare the stock with its sector benchmark and the broad market over
    90 days. US stocks use the SPDR sector ETFs and the S&P 500 (SPY);
    Indian stocks use the NIFTY sectoral indices and the NIFTY 50.
    """
    us_sectors = {
        "Technology": "XLK", "Financial Services": "XLF", "Healthcare": "XLV",
        "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP", "Energy": "XLE",
        "Industrials": "XLI", "Basic Materials": "XLB", "Real Estate": "XLRE",
        "Utilities": "XLU", "Communication Services": "XLC",
    }
    india_sectors = {
        "Technology": ("^CNXIT", "NIFTY IT"), "Financial Services": ("NIFTY_FIN_SERVICE.NS", "NIFTY Financial Services"),
        "Healthcare": ("^CNXPHARMA", "NIFTY Pharma"), "Consumer Cyclical": ("^CNXAUTO", "NIFTY Auto"),
        "Consumer Defensive": ("^CNXFMCG", "NIFTY FMCG"), "Energy": ("^CNXENERGY", "NIFTY Energy"),
        "Industrials": ("^CNXINFRA", "NIFTY Infrastructure"), "Basic Materials": ("^CNXMETAL", "NIFTY Metal"),
        "Real Estate": ("^CNXREALTY", "NIFTY Realty"), "Utilities": ("^CNXENERGY", "NIFTY Energy"),
        "Communication Services": ("^CNXMEDIA", "NIFTY Media"),
    }

    try:
        stock = yf.Ticker(ticker)
        sector = stock.info.get("sector", "") or ""
        india = is_indian_ticker(ticker)
        if india:
            market, market_name = "^NSEI", "NIFTY 50"
            etf, etf_name = india_sectors.get(sector, (market, market_name))
        else:
            market, market_name = "SPY", "S&P 500"
            etf = us_sectors.get(sector, "SPY")
            etf_name = f"{sector} sector ETF" if etf != "SPY" else market_name

        end = datetime.now()
        start = end - timedelta(days=90)
        results = {}
        for symbol in dict.fromkeys([ticker, etf, market]):  # no duplicate fetches
            try:
                hist = yf.Ticker(symbol).history(start=start, end=end)
            except Exception:
                continue
            if not hist.empty:
                perf = ((hist["Close"].iloc[-1] - hist["Close"].iloc[0]) / hist["Close"].iloc[0]) * 100
                results[symbol] = round(perf, 2)

        own = results.get(ticker)
        return {
            "ticker": ticker,
            "market": "India" if india else "US",
            "sector": sector,
            "sector_etf": etf,
            "sector_benchmark_name": etf_name,
            "market_benchmark": market,
            "market_benchmark_name": market_name,
            "performance_90d": results,
            "outperforming_sector": (own > results[etf]) if own is not None and etf in results else None,
            "outperforming_market": (own > results[market]) if own is not None and market in results else None,
            "error": None,
        }

    except Exception as e:
        return {"ticker": ticker, "error": str(e)}


# ── Intraday bars for the chart's 1D and 1W views ──────────────────────────
# Kept separate from get_price_history (daily bars) because the agents and
# indicators all work on daily data; intraday is only for the chart.
_INTRADAY = {
    "1D": {"period": "5d", "interval": "5m", "last_day_only": True},
    "1W": {"period": "5d", "interval": "30m", "last_day_only": False},
}
_INTRADAY_TTL_SECONDS = 120


def get_intraday_history(ticker: str, span: str) -> dict:
    """
    Intraday OHLCV bars for span "1D" (5-minute bars, latest session) or
    "1W" (30-minute bars, last 5 sessions). Times are UNIX seconds shifted
    to the exchange's local clock, so the chart's axis reads in market time
    (e.g. 9:30 to 16:00 for US stocks). Cached for 2 minutes.
    """
    key = f"intraday:{ticker}:{span}"
    now = time.time()
    hit = _cache.get(key)
    if hit and (now - hit[0]) < _INTRADAY_TTL_SECONDS:
        return hit[1]
    value = _with_retry(lambda: _fetch_intraday(ticker, span), ticker)
    if not value.get("error"):
        _cache[key] = (now, value)
    return value


def _fetch_intraday(ticker: str, span: str) -> dict:
    cfg = _INTRADAY.get(span)
    if not cfg:
        return {"ticker": ticker, "error": f"Unknown span {span}"}
    try:
        hist = yf.Ticker(ticker).history(period=cfg["period"], interval=cfg["interval"],
                                         auto_adjust=False, prepost=False)
        hist = hist.dropna(subset=["Close"]) if not hist.empty else hist
        if hist.empty:
            return {"ticker": ticker, "error": f"No data found (intraday) for {ticker}"}
        if cfg["last_day_only"]:
            last_day = hist.index[-1].date()
            hist = hist[[ts.date() == last_day for ts in hist.index]]
        times = []
        for ts in hist.index:
            offset = ts.utcoffset().total_seconds() if ts.utcoffset() is not None else 0
            times.append(int(ts.timestamp() + offset))
        return {
            "ticker": ticker,
            "dates": times,
            "opens": [round(float(v), 2) for v in hist["Open"]],
            "highs": [round(float(v), 2) for v in hist["High"]],
            "lows": [round(float(v), 2) for v in hist["Low"]],
            "closes": [round(float(v), 2) for v in hist["Close"]],
            "volumes": hist["Volume"].fillna(0).astype(int).tolist(),
            "error": None,
        }
    except Exception as e:
        return {"ticker": ticker, "error": str(e)}
