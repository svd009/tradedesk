"""
build_ticker_directory.py
─────────────────────────
Rebuilds data/ticker_directory.csv: every listed stock TradeDesk can
search by company name, from the exchanges' own official lists.

    python scripts/build_ticker_directory.py

Sources (downloaded fresh each run, nothing typed by hand):
  - NSE main board   EQUITY_L.csv        -> SYMBOL.NS
  - NSE SME (Emerge) SME_EQUITY_L.csv    -> SYMBOL.NS
  - BSE              active equity list  -> SCRIPCODE.BO (only companies
                                            not already listed on NSE)
  - US               NASDAQ, NYSE, AMEX  -> SYMBOL (common stock and ADRs;
                                            SPACs, warrants, rights, units,
                                            preferred shares and notes
                                            are left out)

If one source fails (NSE and BSE sometimes block automated requests),
the script keeps that exchange's rows from the existing file instead of
dropping them, and says so. Run it from a normal home or office
connection; cloud servers are often blocked by NSE.

Re-run it every month or so: listings change as companies IPO and delist.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "ticker_directory.csv")
FIELDS = ["name", "ticker", "exchange", "isin"]

BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}


def _get(url: str, headers: dict = None, session: requests.Session = None, tries: int = 3) -> requests.Response:
    s = session or requests.Session()
    last = None
    for attempt in range(tries):
        try:
            r = s.get(url, headers={**BROWSER, **(headers or {})}, timeout=30)
            if r.status_code == 200 and r.content:
                return r
            last = RuntimeError(f"HTTP {r.status_code}")
        except requests.RequestException as e:
            last = e
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{url}: {last}")


def _tidy(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip())


# ── India: NSE ────────────────────────────────────────────────────────────
NSE_MAIN = ["https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
            "https://archives.nseindia.com/content/equities/EQUITY_L.csv"]
NSE_SME = ["https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv",
           "https://archives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv"]


def _nse_csv(urls: list) -> list:
    session = requests.Session()
    try:  # a first visit sets the cookies NSE expects
        session.get("https://www.nseindia.com/", headers=BROWSER, timeout=20)
    except requests.RequestException:
        pass
    last = None
    for url in urls:
        try:
            text = _get(url, {"Referer": "https://www.nseindia.com/"}, session).content.decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(text)))
            if rows:
                return rows
        except Exception as e:
            last = e
    raise RuntimeError(last or "empty file")


def _pick(row: dict, *names) -> str:
    """Column names differ between NSE files (e.g. 'NAME OF COMPANY' vs 'NAME_OF_COMPANY')."""
    norm = {re.sub(r"[\s_]+", "", k or "").upper(): v for k, v in row.items()}
    for n in names:
        v = norm.get(re.sub(r"[\s_]+", "", n).upper())
        if v:
            return v.strip()
    return ""


def fetch_nse() -> list:
    out = []
    for label, urls in (("main board", NSE_MAIN), ("SME", NSE_SME)):
        rows = _nse_csv(urls)
        n = 0
        for r in rows:
            sym = _pick(r, "SYMBOL")
            name = _pick(r, "NAME OF COMPANY")
            if not sym or not name:
                continue
            out.append({"name": _tidy(name), "ticker": f"{sym}.NS",
                        "exchange": "NSE" if label == "main board" else "NSE SME",
                        "isin": _pick(r, "ISIN NUMBER")})
            n += 1
        print(f"  NSE {label}: {n} companies")
    return out


# ── India: BSE ────────────────────────────────────────────────────────────
BSE_URL = ("https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"
           "?Group=&Scripcode=&industry=&segment=Equity&status=Active")


def fetch_bse() -> list:
    r = _get(BSE_URL, {"Referer": "https://www.bseindia.com/", "Origin": "https://www.bseindia.com"})
    data = r.json()
    if isinstance(data, dict):  # some responses wrap the list
        data = next((v for v in data.values() if isinstance(v, list)), [])
    out = []
    for d in data:
        code = str(d.get("SCRIP_CD") or "").strip()
        name = (d.get("Issuer_Name") or d.get("Scrip_Name") or "").strip()
        if not code.isdigit() or not name:
            continue
        # The numeric scrip code is what Yahoo Finance uses reliably for BSE.
        out.append({"name": _tidy(name), "ticker": f"{code}.BO", "exchange": "BSE",
                    "isin": (d.get("ISIN_NUMBER") or "").strip()})
    print(f"  BSE: {len(out)} active equities")
    return out


# ── US: NASDAQ, NYSE, AMEX ────────────────────────────────────────────────
US_URL = "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/{x}/{x}_full_tickers.json"
# "right" only as a security type, not "the right to receive" inside an ADR name
_US_SKIP = re.compile(r"\b(warrants?|(?<!the )rights?(?! to receive)|units?|preferred|notes?|debentures?|"
                      r"subordinated|perpetual)\b|\d% ", re.I)


def fetch_us() -> list:
    out = []
    for x in ("nasdaq", "nyse", "amex"):
        rows = _get(US_URL.format(x=x)).json()
        n = 0
        for d in rows:
            sym, name = (d.get("symbol") or "").strip(), (d.get("name") or "").strip()
            if not sym or not name or "^" in sym:
                continue
            if (d.get("industry") or "").lower() == "blank checks" or _US_SKIP.search(name):
                continue
            name = re.sub(r"\s+Common Stock$", "", name).replace(",", "")
            out.append({"name": name, "ticker": sym.replace("/", "-"), "exchange": x.upper(), "isin": ""})
            n += 1
        print(f"  {x.upper()}: {n} common stocks")
    return out


# ── Build ─────────────────────────────────────────────────────────────────
def _existing(exchanges: set) -> list:
    if os.path.exists(OUT):
        with open(OUT, newline="", encoding="utf-8") as f:
            return [r for r in csv.DictReader(f) if r["exchange"] in exchanges]
    # First run: start from the list that used to be built into the code.
    sys.path.insert(0, ROOT)
    from src.data.ticker_directory import _LEGACY_COMPANY_TO_TICKER as legacy
    out = []
    for name, t in legacy.items():
        if "^" in t:
            continue
        exch = "NSE" if t.endswith(".NS") else "BSE" if t.endswith(".BO") else "NASDAQ"
        if exch in exchanges or (exch == "NASDAQ" and exchanges & {"NASDAQ", "NYSE", "AMEX"}):
            out.append({"name": name, "ticker": t, "exchange": exch, "isin": ""})
    return out


def main() -> int:
    print("Downloading official listings...")
    rows, notes = [], []
    for label, fn, exch in (("NSE", fetch_nse, {"NSE", "NSE SME"}), ("BSE", fetch_bse, {"BSE"})):
        try:
            rows += fn()
        except Exception as e:
            kept = _existing(exch)
            rows += kept
            notes.append(f"{label} download failed ({str(e)[:120]}); kept {len(kept)} rows from the existing file.")

    # US: the public snapshot sometimes misses real companies, so new
    # listings are ADDED to the existing US rows rather than replacing them.
    # A delisted ticker left behind is harmless: the app's ticker check
    # rejects it before any AI call.
    us_exch = {"NASDAQ", "NYSE", "AMEX"}
    us_rows = _existing(us_exch)
    try:
        fresh = fetch_us()
        fresh_exch = {r["ticker"]: r["exchange"] for r in fresh}
        for r in us_rows:  # correct the exchange label where the fresh data knows it
            r["exchange"] = fresh_exch.get(r["ticker"], r["exchange"])
        known = {r["ticker"] for r in us_rows}
        added = [r for r in fresh if r["ticker"] not in known]
        us_rows += added
        print(f"  US: {len(added)} new listings added to {len(known):,} existing")
    except Exception as e:
        notes.append(f"US download failed ({str(e)[:120]}); kept {len(us_rows)} existing rows.")
    rows += us_rows

    # BSE: only companies not already on NSE (matched by ISIN), so each
    # company appears once and NSE, the more liquid listing, wins.
    nse_isins = {r["isin"] for r in rows if r["exchange"].startswith("NSE") and r["isin"]}
    rows = [r for r in rows if not (r["exchange"] == "BSE" and r["isin"] and r["isin"] in nse_isins)]

    seen, final = set(), []
    for r in sorted(rows, key=lambda r: (r["name"].lower(), r["exchange"])):
        key = (r["name"].lower(), r["ticker"])
        if key in seen:
            continue
        seen.add(key)
        final.append(r)

    if len(final) < 1000:
        print("Refusing to write: fewer than 1,000 rows means something went wrong.")
        return 1
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(final)

    counts = {}
    for r in final:
        counts[r["exchange"]] = counts.get(r["exchange"], 0) + 1
    print(f"\nWrote {len(final):,} companies to data/ticker_directory.csv")
    for k in sorted(counts):
        print(f"  {k:8s} {counts[k]:,}")
    for n in notes:
        print("NOTE:", n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
