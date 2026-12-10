"""Single source of truth for every series the cockpit tracks.

FRED's fredgraph.csv endpoint needs NO API key. Series are grouped by native
frequency because fredgraph aggregates a multi-series request down to the
lowest frequency present, which would silently destroy daily data.
"""

# ---------------------------------------------------------------- FRED, daily
FRED_DAILY = {
    # Policy and the short end
    "DFF":            "fed_funds_effective",
    "DFEDTARU":       "fed_funds_target_upper",
    "DGS3MO":         "ust_3m",
    # The curve
    "DGS2":           "ust_2y",
    "DGS10":          "ust_10y",
    "DGS30":          "ust_30y",
    "T10Y3M":         "curve_10y_3m",      # Indranil's definition
    "T10Y2Y":         "curve_10y_2y",
    # Real yields and inflation expectations
    "DFII10":         "ust_10y_real",
    "T10YIE":         "breakeven_10y",
    # Credit, the rating ladder
    "BAMLH0A0HYM2":   "hy_oas",            # overall junk
    "BAMLH0A1HYBB":   "bb_oas",
    "BAMLH0A2HYB":    "b_oas",
    "BAMLH0A3HYC":    "ccc_oas",           # the key signal
    "BAMLC0A0CM":     "ig_oas",
    "BAMLC0A4CBBB":   "bbb_oas",
    "BAMLEMCBPIOAS":  "em_corp_oas",
    # Liquidity
    "RRPONTSYD":      "rrp",
    # Equity vol
    "VIXCLS":         "vix",
    # FX
    "DTWEXBGS":       "dxy_broad",
    "DEXINUS":        "inr_per_usd",
    # Energy (FRED is reliable for oil, not for metals)
    "DCOILWTICO":     "wti",
    "DCOILBRENTEU":   "brent",
    # Stress composite
    "STLFSI4":        "stl_financial_stress",
}

# --------------------------------------------------------------- FRED, weekly
FRED_WEEKLY = {
    "WALCL":    "fed_assets",       # balance sheet
    "WTREGEN":  "tga",              # Treasury General Account
    "WRESBAL":  "bank_reserves",
    "ICSA":     "initial_claims",
}

# -------------------------------------------------------------- FRED, monthly
FRED_MONTHLY = {
    "USREC":      "recession_flag",   # NBER, for chart shading
    "UNRATE":     "unemployment",
    "PAYEMS":     "nonfarm_payrolls",
    "CPIAUCSL":   "cpi_index",
    "PCOPPUSDM":  "copper_monthly",
}

FRED_GROUPS = [
    ("d", FRED_DAILY),
    ("w", FRED_WEEKLY),
    ("m", FRED_MONTHLY),
]

# ------------------------------------------------- Stooq, daily (not on FRED)
# FRED has no reliable daily precious metals series: GOLDAMGBD228NLBM and its
# siblings were discontinued. Stooq is free, no key, reachable from Actions.
STOOQ_DAILY = {
    "xauusd": "gold",
    "xagusd": "silver",
    "hg.f":   "copper",
    "dx.f":   "dxy_futures",
}

# Long-history Nifty, for the pre-2019 overlay only. The breadth repo is
# authoritative from 2019-01-02 onward (it is what the other dashboard uses);
# Stooq backfills the 2006-08 cycle so the base-rate tab can show it.
STOOQ_NIFTY = {"^nsei": "nifty_close"}

# ------------------------------------- Long-run credit reference anchors
# FRED truncated the ENTIRE ICE BofA OAS family to a rolling 3-year window in
# April 2026, not just CCC. Percentiles computed on 3 years are meaningless:
# investment grade at 0.95% ranks in the 79th percentile of 2023-2026 while
# being historically tight. These absolute anchors describe where each rung
# sits across a full credit cycle. They are NOT derived from the data in this
# repo, and they are used only while the available history is short.
LONG_RUN_CREDIT = {
    "ig_oas":  {"tight": 1.20, "normal": 1.50, "wide": 2.00},
    "bbb_oas": {"tight": 1.40, "normal": 1.80, "wide": 2.50},
    "bb_oas":  {"tight": 2.50, "normal": 3.20, "wide": 4.50},
    "b_oas":   {"tight": 4.00, "normal": 5.00, "wide": 6.50},
    "ccc_oas": {"tight": 8.00, "normal": 10.00, "wide": 13.00},
    "hy_oas":  {"tight": 3.50, "normal": 4.50, "wide": 6.00},
}

# Below this many years of history, percentile ranks are not reported or used.
MIN_YEARS_FOR_PCTILE = 10


# ------------------------------------------------------- Indranil thresholds
# Every number below is traceable to the source document. Nothing invented.
THRESHOLDS = {
    "ccc_oas": {
        "label": "CCC & lower OAS",
        "danger_low": 9.7, "danger_high": 10.0,
        "direction": "above_is_risk",
        "source": "Video 4: '3 of 4 times a major crash started only after "
                  "CCC spreads hit ~9.7 to 10%'",
    },
    "hy_oas": {
        "label": "Overall HY OAS",
        "danger_low": 5.0, "danger_high": 6.5,
        "rerisk": 3.5, "rerisk_strong": 3.0,
        "recession_historic": 10.0,
        "direction": "above_is_risk",
        "source": "Video 4 danger band; Video 2 re-risk below 3.5 / 3.0; "
                  "Video 2 'recessions only after HY went above 10%'",
    },
    "move": {
        "label": "MOVE index",
        "high": 100.0, "danger": 120.0, "rerisk": 100.0,
        "direction": "above_is_risk",
        "source": "Videos 2 and 3: above 100 high, above 120 dangerously "
                  "high and cut equity, below 100 add equity",
    },
    "curve_10y_3m": {
        "label": "10Y minus 3M",
        "invert": 0.0,
        "direction": "below_is_inverted",
        "source": "Videos 1 and 5: inversion below zero, un-inversion above",
    },
}

# ------------------------------------------- Historical base rates (explicit n)
# Stated plainly so the page can never imply more confidence than n allows.
BASE_RATES = {
    "long_inversions_over_500_days": {
        "n": 4,
        "cases": [
            {"year": "1929",      "outcome": "Great Depression",  "drawdown": "Dow -89%"},
            {"year": "1972-73",   "outcome": "1973-74 recession", "drawdown": "S&P -48%"},
            {"year": "2006-07",   "outcome": "2008 GFC",          "drawdown": "S&P -52%, Nifty -60%"},
            {"year": "2022-24",   "outcome": "pending",           "drawdown": "780 days, longest on record"},
        ],
        "caveat": "n=4 across 100 years. Directional prior, not a statistic.",
    },
    "lag_last_gate_to_nifty_top_months": {
        "n": 2,
        "cases": [
            {"cycle": "2007-08", "uninvert_to_top": 5, "first_cut_to_top": 4},
            {"cycle": "2019-20", "uninvert_to_top": 3, "first_cut_to_top": 5},
        ],
        "caveat": "n=2 for India. The 2019-20 case was cut short by COVID, "
                  "so the lag is arguably censored, not observed.",
    },
    "nifty_rally_after_inversion": {
        "n": 3,
        "cases": [
            {"from": "Jul 2006", "to": "Jan 2008", "nifty": "+109%", "months": 17},
            {"from": "May 2019", "to": "Jan 2020", "nifty": "+13%",  "months": 8},
            {"from": "Oct 2022", "to": "ongoing",  "nifty": "+29% and counting", "months": None},
        ],
        "caveat": "Transcript audio garbles these as 133%. The NotebookLM "
                  "summary tables carry the corrected figures, used here.",
    },
}
