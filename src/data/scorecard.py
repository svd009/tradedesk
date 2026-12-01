"""
scorecard.py
─────────────
A four-category, 0-10 scorecard (Performance, Valuation, Growth,
Profitability), inspired directly by Tickertape's own "Scorecard"
feature. Distills the 17-metric fundamentals grid into something
glanceable, the way Tickertape's four cards let someone size up a
stock before reading the full detail.

Deliberately NOT another AI call:
  Every score here is a plain, transparent, rule-based calculation from
  data TradeDesk already fetches (Yahoo Finance fundamentals, price
  history). No new API cost, no new latency, and — unlike the AI
  synthesis's own recommendation — these scores are fully reproducible:
  the same inputs always produce the same score, and the exact
  thresholds are documented right here, not hidden in a model's
  reasoning. This is intentionally a different kind of signal than the
  AI's "Composite Score" badge elsewhere in the app: that one reflects
  the synthesis agent's judgment across all 5 subagents; this one is a
  simple, deterministic read of the raw fundamentals and price data
  alone.

Why these four categories specifically:
  They mirror Tickertape's own Scorecard categories directly. Growth
  and Profitability come from the income statement, Valuation from
  price-to-fundamentals ratios, and Performance from actual price
  return — the same split real screening tools use because it
  separates "is this a good business" (growth, profitability) from
  "is it a good price" (valuation) from "has it actually been working"
  (performance), three genuinely different questions.
"""


def _clamp(score: float) -> float:
    return max(0.0, min(10.0, score))


def _score_valuation(fundamentals: dict) -> tuple:
    """
    Lower PEG (P/E adjusted for growth) = more attractively valued.
    PEG is used as the primary signal since it's the most complete
    single valuation metric — a "cheap" P/E on a shrinking company
    isn't actually cheap, PEG accounts for that. Falls back to raw P/E
    if PEG isn't available (e.g. negative/no earnings growth).

    PEG < 1.0   → 9-10  (attractively priced relative to growth)
    PEG 1.0-1.5 → 7-8   (fair)
    PEG 1.5-2.5 → 5-6   (getting expensive)
    PEG 2.5-4.0 → 3-4   (expensive)
    PEG > 4.0   → 0-2   (very expensive)
    """
    peg = fundamentals.get("peg_ratio")
    if isinstance(peg, (int, float)) and peg > 0:
        if peg < 1.0:
            return _clamp(10 - peg), "Attractively valued relative to growth"
        if peg < 1.5:
            return _clamp(8 - (peg - 1.0) * 2), "Fairly valued"
        if peg < 2.5:
            return _clamp(6 - (peg - 1.5) * 1.0), "Getting expensive"
        if peg < 4.0:
            return _clamp(4 - (peg - 2.5) * 0.67), "Expensive"
        return _clamp(max(0, 2 - (peg - 4.0) * 0.3)), "Very expensive"

    # Fallback: raw P/E, less informative without a growth adjustment
    pe = fundamentals.get("pe_ratio")
    if isinstance(pe, (int, float)) and pe > 0:
        if pe < 15:
            return 8.0, "Low P/E (PEG unavailable)"
        if pe < 25:
            return 6.0, "Moderate P/E (PEG unavailable)"
        if pe < 40:
            return 4.0, "High P/E (PEG unavailable)"
        return 2.0, "Very high P/E (PEG unavailable)"

    return None, "Valuation data unavailable"


def _score_growth(fundamentals: dict) -> tuple:
    """
    Blends revenue and earnings YoY growth, weighted toward earnings
    growth since that's what ultimately matters to a shareholder, but
    revenue growth still counts since earnings growth alone can be
    driven by one-time cost cuts rather than real business expansion.

    >30% blended growth → 9-10
    15-30%              → 7-8
    5-15%               → 5-6
    0-5%                → 3-4
    negative            → 0-2
    """
    revenue_growth = fundamentals.get("revenue_growth_yoy")
    earnings_growth = fundamentals.get("earnings_growth_yoy")

    values, weights = [], []
    if isinstance(revenue_growth, (int, float)):
        values.append(revenue_growth * 100)
        weights.append(1)
    if isinstance(earnings_growth, (int, float)):
        values.append(earnings_growth * 100)
        weights.append(2)  # weighted higher

    if not values:
        return None, "Growth data unavailable"

    blended = sum(v * w for v, w in zip(values, weights)) / sum(weights)

    if blended > 30:
        return _clamp(9 + min(1, (blended - 30) / 30)), "Strong growth"
    if blended > 15:
        return _clamp(7 + (blended - 15) / 15), "Solid growth"
    if blended > 5:
        return _clamp(5 + (blended - 5) / 10), "Moderate growth"
    if blended > 0:
        return _clamp(3 + blended / 5), "Slow growth"
    return _clamp(max(0, 2 + blended / 10)), "Declining"


def _score_profitability(fundamentals: dict) -> tuple:
    """
    Blends net profit margin (the bottom-line measure of profitability)
    with return on equity (how efficiently the company turns
    shareholder capital into profit) — margin alone doesn't capture
    capital efficiency, ROE alone doesn't capture whether the core
    business itself is actually profitable.

    >20% blended → 9-10  (excellent)
    10-20%       → 7-8   (good)
    5-10%        → 5-6   (moderate)
    0-5%         → 3-4   (thin)
    negative     → 0-2   (unprofitable)
    """
    margin = fundamentals.get("profit_margin")
    roe = fundamentals.get("return_on_equity")

    values = []
    if isinstance(margin, (int, float)):
        values.append(margin * 100)
    if isinstance(roe, (int, float)):
        values.append(min(roe * 100, 50))  # cap ROE's influence — very
                                            # high ROE is often leverage-
                                            # driven, not pure efficiency

    if not values:
        return None, "Profitability data unavailable"

    blended = sum(values) / len(values)

    if blended > 20:
        return _clamp(9 + min(1, (blended - 20) / 20)), "Excellent profitability"
    if blended > 10:
        return _clamp(7 + (blended - 10) / 10), "Good profitability"
    if blended > 5:
        return _clamp(5 + (blended - 5) / 5), "Moderate profitability"
    if blended > 0:
        return _clamp(3 + blended / 5), "Thin margins"
    return _clamp(max(0, 2 + blended / 5)), "Unprofitable"


def _score_performance(price_data: dict) -> tuple:
    """
    Based on real price return over the fetched history window — the
    most literal read of "has this stock actually been working,"
    separate from whether the business itself looks good on paper.
    Deliberately just price return, not a technical signal, that's
    what the Technical subagent already covers elsewhere.

    >40% return → 9-10
    15-40%      → 7-8
    0-15%       → 5-6
    -15-0%      → 3-4
    <-15%       → 0-2
    """
    # 1-year return (252 trading days). price_change_pct covers the whole
    # fetched window (~20 months), which overstated or understated
    # "performance" depending on where that window happened to start.
    closes = [c for c in (price_data.get("closes") or []) if isinstance(c, (int, float))]
    if len(closes) >= 200 and closes[-min(252, len(closes))] > 0:
        base = closes[-min(252, len(closes))]
        pct_change = (closes[-1] - base) / base * 100
    else:
        pct_change = price_data.get("price_change_pct")
    if not isinstance(pct_change, (int, float)):
        return None, "Price history unavailable"

    r = f"{pct_change:+.0f}% over 1 year"
    if pct_change > 40:
        return _clamp(9 + min(1, (pct_change - 40) / 40)), f"Strong, {r}"
    if pct_change > 15:
        return _clamp(7 + (pct_change - 15) / 25), f"Good, {r}"
    if pct_change > 0:
        return _clamp(5 + pct_change / 15), f"Modest gains, {r}"
    if pct_change > -15:
        return _clamp(3 + (pct_change + 15) / 15), f"Modest decline, {r}"
    return _clamp(max(0, 2 + (pct_change + 15) / 15)), f"Significant decline, {r}"


def compute_scorecard(fundamentals: dict, price_data: dict) -> dict:
    """
    Returns the four Tickertape-style scores, each as
    {"score": float 0-10 or None, "label": short description}.
    A None score means the underlying data wasn't available for that
    category — shown as "N/A" in the UI rather than a misleading 0.
    """
    valuation_score, valuation_label = _score_valuation(fundamentals)
    growth_score, growth_label = _score_growth(fundamentals)
    profitability_score, profitability_label = _score_profitability(fundamentals)
    performance_score, performance_label = _score_performance(price_data)

    return {
        "performance":   {"score": performance_score, "label": performance_label},
        "valuation":     {"score": valuation_score, "label": valuation_label},
        "growth":        {"score": growth_score, "label": growth_label},
        "profitability": {"score": profitability_score, "label": profitability_label},
    }


def compute_reverse_fair_value(fundamentals: dict) -> dict:
    """
    TickerWorth's reverse-DCF idea, adapted to what TradeDesk can
    actually compute: instead of asking "is this stock cheap," ask
    "what growth rate does the CURRENT PRICE already assume, and is
    the company actually delivering that?"

    The math: PEG = P/E ÷ growth%. A PEG of 1.0 is the commonly-cited
    "fairly valued" threshold, so solving for growth% at PEG=1 gives
    growth% = P/E. That's the growth rate already priced in. Compare
    it to the company's actual blended growth (same weighting as
    _score_growth: earnings growth weighted higher than revenue
    growth) to see the gap.

    A large positive gap (implied >> actual) means the price assumes
    more growth than the business is currently proving — the market
    is betting on an acceleration that hasn't shown up in the numbers
    yet. A negative gap means the reverse: the business is growing
    faster than the current price gives it credit for.
    """
    pe = fundamentals.get("pe_ratio")
    if not isinstance(pe, (int, float)) or pe <= 0:
        return {"implied_growth_pct": None, "actual_growth_pct": None,
                "gap_pct": None, "interpretation": "Not enough data (no valid P/E)"}

    implied_growth_pct = pe  # PEG=1 → growth% = P/E

    revenue_growth = fundamentals.get("revenue_growth_yoy")
    earnings_growth = fundamentals.get("earnings_growth_yoy")
    values, weights = [], []
    if isinstance(revenue_growth, (int, float)):
        values.append(revenue_growth * 100)
        weights.append(1)
    if isinstance(earnings_growth, (int, float)):
        values.append(earnings_growth * 100)
        weights.append(2)

    if not values:
        return {"implied_growth_pct": round(implied_growth_pct, 1), "actual_growth_pct": None,
                "gap_pct": None, "interpretation": "Not enough data (no growth figures)"}

    actual_growth_pct = sum(v * w for v, w in zip(values, weights)) / sum(weights)
    gap_pct = implied_growth_pct - actual_growth_pct

    if gap_pct > 15:
        interpretation = (
            f"By the PEG = 1 rule of thumb, the price assumes ~{implied_growth_pct:.0f}% growth, well above the "
            f"~{actual_growth_pct:.0f}% the company is currently delivering — the market is "
            f"betting on an acceleration that hasn't shown up in the numbers yet."
        )
    elif gap_pct < -15:
        interpretation = (
            f"The company is growing at ~{actual_growth_pct:.0f}%, well above the ~{implied_growth_pct:.0f}% "
            f"the current price implies by the PEG = 1 rule of thumb, so the price may not be giving the business "
            f"full credit for its actual growth."
        )
    else:
        interpretation = (
            f"By the PEG = 1 rule of thumb, the price assumes ~{implied_growth_pct:.0f}% growth, roughly in line with the "
            f"~{actual_growth_pct:.0f}% the company is actually delivering."
        )

    return {
        "implied_growth_pct": round(implied_growth_pct, 1),
        "actual_growth_pct": round(actual_growth_pct, 1),
        "gap_pct": round(gap_pct, 1),
        "interpretation": interpretation,
    }
