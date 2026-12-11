#!/usr/bin/env python3
"""Turn the panel into gates.json, triggers.json and regime.json.

Three ideas carry the weight here:

1. GATE STATE MACHINE. Indranil's three conditions are not binary lamps.
   Each carries a state (ARMED / FIRED / UN_FIRED / RE_ARMING), the date it
   last changed, days elapsed, and its distance to re-arming. A condition
   that fired two years ago and has since reversed must say so.

2. DISPERSION FILTER. His model reads CCC spreads as a recession proxy. When
   CCC is extreme while BB and IG sit tight, the stress is one sector's
   leverage, not an economy-wide default cycle. Run literally, his rules
   would have had you defensive through a large rally. The filter discounts
   an unconfirmed CCC signal instead of ignoring or obeying it.

3. NO PROBABILITIES. n is 2 for India and 3 to 4 for the US. The output is a
   posture and a size multiplier, never a percentage chance of a crash.
"""
import json
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from series_config import (BASE_RATES, LONG_RUN_CREDIT,
                           MIN_YEARS_FOR_PCTILE, THRESHOLDS)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

RRP_DRAINED_BN = 25.0        # below this the RRP is spent
RRP_FUNDED_BN = 250.0        # above this the facility was genuinely in use
# Re-arming is a level AND a momentum test. A curve sitting quietly at +0.60
# is not a warning; one that has shed 29bp in a month on its way there is.
CURVE_REARM_LEVEL = 0.75     # % cushion below which the level matters
CURVE_REARM_MOM_BP = -15.0   # 21-session flattening that counts as momentum
CURVE_REARM_MOM_BP_65 = -25.0  # or a slower, larger 65-session flattening


def _last(s):
    s = s.dropna()
    return (s.index[-1], float(s.iloc[-1])) if len(s) else (None, None)


def _days(d, today):
    return None if d is None else int((today - d).days)


# --------------------------------------------------------------------- gates
def gate_rrp(df, today):
    s = df.set_index("date")["rrp"].dropna()
    if s.empty:
        return {"id": "A1", "state": "UNKNOWN", "note": "no RRP data"}
    # The facility sat near zero for years before 2021 simply because nobody
    # used it. That is not "drained". Anchor on the last real funding peak
    # and only look for a drain after it.
    fire = None
    funded = s[s > RRP_FUNDED_BN]
    if not funded.empty:
        peak_date = s.loc[funded.index[0]:].idxmax()
        after = s.loc[peak_date:]
        # Quarter-end window dressing spikes the facility for a day or two.
        # Requiring 20 consecutive sub-threshold sessions pushed the fire date
        # more than a year late, so judge the 20-session MEAN instead.
        for d in after[after < RRP_DRAINED_BN].index:
            win = after.loc[d:].head(20)
            if len(win) >= 20 and win.mean() < RRP_DRAINED_BN:
                fire = d
                break
    d, v = _last(s)
    return {
        "id": "A1", "label": "RRP drained to zero",
        "state": "FIRED" if fire is not None else "ARMED",
        "fired_on": str(fire.date()) if fire is not None else None,
        "days_since": _days(fire, today),
        "value": round(v, 3) if v is not None else None,
        "unit": "$bn", "asof": str(d.date()) if d is not None else None,
        "dead_variable": bool(fire is not None),
        "note": ("Spent. Cannot carry new information; net liquidity "
                 "replaces it as the live gauge."
                 if fire is not None else "Still funded."),
        "rearm_at": f"RRP back above ${RRP_DRAINED_BN:.0f}bn",
    }


def gate_fed(df, today):
    s = df.set_index("date")["fed_funds_target_upper"].dropna()
    if s.empty:
        return {"id": "A2", "state": "UNKNOWN", "note": "no policy rate data"}
    chg = s.diff()
    moves = chg[chg.abs() > 1e-9]
    if moves.empty:
        return {"id": "A2", "state": "ARMED", "note": "no policy move on record"}

    # First cut that began the most recent easing run
    # The start of the MOST RECENT easing run. Walking forward and resetting
    # on every hike leaves run_start empty once the cycle flips, and the old
    # fallback to cuts.index[0] then reported the first cut in all history.
    first_cut, cuts = None, moves[moves < 0]
    if not cuts.empty:
        run_start, last_run = None, None
        for d, m in moves.items():
            if m < 0:
                if run_start is None:
                    run_start = d
                last_run = run_start
            elif m > 0:
                run_start = None
        first_cut = run_start if run_start is not None else last_run

    last_d, last_m = moves.index[-1], float(moves.iloc[-1])
    hiking = last_m > 0
    had_cut = not cuts.empty

    if hiking and had_cut:
        state = "UN_FIRED"
        note = (f"Reversed. Last move was a hike of {last_m * 100:.0f}bp on "
                f"{last_d.date()}. The condition required the Fed to be "
                f"cutting; it is tightening.")
    elif had_cut and not hiking:
        state = "FIRED"
        note = f"Cutting. Last move {last_m * 100:.0f}bp on {last_d.date()}."
    else:
        state = "ARMED"
        note = "No cut yet this cycle."

    d, v = _last(s)
    return {
        "id": "A2", "label": "Fed begins cutting",
        "state": state,
        "fired_on": str(first_cut.date()) if first_cut is not None else None,
        "days_since": _days(first_cut, today),
        "value": round(v, 2) if v is not None else None,
        "unit": "% target upper", "asof": str(d.date()) if d is not None else None,
        "last_move_bp": round(last_m * 100), "last_move_on": str(last_d.date()),
        "note": note, "rearm_at": "a fresh cut after the current hiking run",
    }


def gate_curve(df, today):
    s = df.set_index("date")["curve_10y_3m"].dropna()
    if s.empty:
        return {"id": "A3", "state": "UNKNOWN", "note": "no curve data"}
    inv = s < 0
    # Last un-inversion: inverted the prior session, positive now
    flip = s.index[(~inv) & inv.shift(1).fillna(False)]
    uninvert = flip[-1] if len(flip) else None
    # Longest inversion run, for the >500-day base rate
    runs, cur, start = [], 0, None
    for d, f in inv.items():
        if f:
            cur += 1
            start = start or d
        elif cur:
            runs.append((start, d, cur))
            cur, start = 0, None
    if cur:
        runs.append((start, inv.index[-1], cur))
    longest = max(runs, key=lambda r: r[2]) if runs else None

    d, v = _last(s)
    # A single 21-session window misses a slower grind: the curve shed 14bp
    # over 21 sessions but 41bp over 65. Test both horizons.
    mom = mom65 = None
    if "curve_21d_chg_bp" in df.columns and df["curve_21d_chg_bp"].notna().any():
        mom = float(df.set_index("date")["curve_21d_chg_bp"].dropna().iloc[-1])
    if len(s) > 65:
        mom65 = float(s.iloc[-1] - s.iloc[-66]) * 100

    flattening = ((mom is not None and mom <= CURVE_REARM_MOM_BP)
                  or (mom65 is not None and mom65 <= CURVE_REARM_MOM_BP_65))
    if v is None:
        state = "UNKNOWN"
    elif v < 0:
        state = "RE_INVERTED"
    elif v < CURVE_REARM_LEVEL and flattening:
        state = "RE_ARMING"
    else:
        state = "FIRED"

    return {
        "id": "A3", "label": "Yield curve un-inverts",
        "state": state,
        "fired_on": str(uninvert.date()) if uninvert is not None else None,
        "days_since": _days(uninvert, today),
        "value": round(v, 3) if v is not None else None,
        "unit": "% (10Y minus 3M)", "asof": str(d.date()) if d is not None else None,
        "distance_to_reinvert_bp": round(v * 100) if v is not None else None,
        "chg_21d_bp": round(mom) if mom is not None else None,
        "chg_65d_bp": round(mom65) if mom65 is not None else None,
        "longest_inversion_days": longest[2] if longest else None,
        "longest_inversion_from": str(longest[0].date()) if longest else None,
        "note": (f"Flattening back toward inversion: {round(mom)}bp over 21 "
                 f"sessions, {round(mom65) if mom65 is not None else '?'}bp "
                 f"over 65, {round(v * 100)}bp of cushion left."
                 if state == "RE_ARMING" else
                 "Re-inverted." if state == "RE_INVERTED" else
                 "Positive and clear of the re-arm band."),
        "rearm_at": "10Y minus 3M back below zero",
    }


# --------------------------------------------------------- dispersion filter
def _history_years(df, col):
    s = df[["date", col]].dropna() if col in df.columns else None
    if s is None or s.empty:
        return 0.0
    return (s["date"].max() - s["date"].min()).days / 365.25


def dispersion(df):
    """Is CCC stress confirmed by the rest of the credit ladder?

    Two modes. With a long history, rungs confirm on percentile rank. With a
    short one, percentiles are worthless (FRED's 3-year window puts
    historically tight IG in its 79th percentile), so confirmation falls back
    to absolute long-run reference levels. The mode used is always reported.
    """
    if "ccc_oas" not in df.columns or df["ccc_oas"].dropna().empty:
        return {"verdict": "UNKNOWN", "ccc_weight": 1.0,
                "note": "no CCC data", "mode": "none"}
    r = df.dropna(subset=["ccc_oas"]).iloc[-1]

    def g(c):
        v = r.get(c)
        return None if v is None or pd.isna(v) else float(v)

    years = _history_years(df, "ccc_oas")
    long_hist = years >= MIN_YEARS_FOR_PCTILE
    ccc, hy, ig, bb = g("ccc_oas"), g("hy_oas"), g("ig_oas"), g("bb_oas")

    if long_hist:
        mode = "percentile"
        ccc_p, bb_p, ig_p = (g("ccc_oas_pctile"), g("bb_oas_pctile"),
                             g("ig_oas_pctile"))
        confirmed = sum(1 for p in (bb_p, ig_p) if p is not None and p >= 70)
        ccc_hot = ccc is not None and ccc >= THRESHOLDS["ccc_oas"]["danger_low"]
        detail = (f"BB {bb_p:.0f}th, IG {ig_p:.0f}th percentile"
                  if bb_p is not None and ig_p is not None else "")
    else:
        mode = "absolute"
        ccc_p = bb_p = ig_p = None
        confirmed = 0
        for col, val in (("bb_oas", bb), ("ig_oas", ig)):
            lvl = LONG_RUN_CREDIT.get(col, {}).get("normal")
            if val is not None and lvl is not None and val >= lvl:
                confirmed += 1
        ccc_hot = ccc is not None and ccc >= THRESHOLDS["ccc_oas"]["danger_low"]
        detail = (f"BB {bb:.2f}% vs {LONG_RUN_CREDIT['bb_oas']['normal']}% "
                  f"normal, IG {ig:.2f}% vs "
                  f"{LONG_RUN_CREDIT['ig_oas']['normal']}% normal"
                  if bb is not None and ig is not None else "")

    if ccc_hot and confirmed == 0:
        verdict, mult = "IDIOSYNCRATIC", 0.35
        note = ("CCC is extreme while BB and IG sit tight. Characteristic of "
                "one sector repricing its own leverage, not a broad default "
                "cycle. CCC is discounted, not ignored.")
    elif ccc_hot and confirmed == 1:
        verdict, mult = "SPREADING", 0.70
        note = ("CCC is extreme and one higher rung has begun to follow. "
                "Stress is leaking up the ladder. Watch weekly.")
    elif ccc_hot and confirmed == 2:
        verdict, mult = "SYSTEMIC", 1.00
        note = ("CCC is extreme and both BB and IG confirm. This is the "
                "configuration his base rates were drawn from.")
    else:
        verdict, mult = "CALM", 1.00
        note = ("CCC is below his 9.7% trigger, so there is nothing for the "
                "ladder to confirm or deny.")
    if detail:
        note += " " + detail + "."
    if not long_hist:
        note += (f" History is only {years:.1f}y, so rungs are judged against "
                 "long-run reference levels, not percentiles.")

    return {
        "verdict": verdict, "ccc_weight": mult, "note": note,
        "mode": mode, "history_years": round(years, 1),
        "percentiles_trustworthy": bool(long_hist),
        "ccc_oas": ccc, "hy_oas": hy, "ig_oas": ig, "bb_oas": bb,
        "ccc_pctile": round(ccc_p, 1) if ccc_p is not None else None,
        "bb_pctile": round(bb_p, 1) if bb_p is not None else None,
        "ig_pctile": round(ig_p, 1) if ig_p is not None else None,
        "ratio_ccc_hy": (round(ccc / hy, 2)
                         if ccc is not None and hy else None),
        "rungs_confirming": confirmed,
    }


# ------------------------------------------------------------------ triggers
def triggers(df, disp):
    r = df.iloc[-1]
    out = []

    def add(key, col, value=None):
        t = THRESHOLDS[key]
        v = value if value is not None else (
            None if col not in df.columns or pd.isna(r.get(col))
            else float(r[col]))
        if v is None:
            s = df[col].dropna() if col in df.columns else pd.Series(dtype=float)
            v = float(s.iloc[-1]) if len(s) else None
        if v is None:
            out.append({"key": key, "label": t["label"], "state": "NO_DATA"})
            return
        lvl = t.get("danger_low") or t.get("danger") or t.get("high")
        hit = v >= lvl if lvl else False
        item = {
            "key": key, "label": t["label"], "value": round(v, 3),
            "threshold": lvl, "state": "TRIPPED" if hit else "CLEAR",
            "distance": round(lvl - v, 3) if lvl else None,
            "distance_pct_of_threshold": (round((lvl - v) / lvl * 100, 1)
                                          if lvl else None),
            "source": t["source"],
        }
        if key == "hy_oas":
            item["rerisk_at"] = t["rerisk"]
            item["rerisk_met"] = v <= t["rerisk"]
        if key == "move":
            item["rerisk_at"] = t["rerisk"]
            item["rerisk_met"] = v <= t["rerisk"]
        if key == "ccc_oas":
            item["dispersion_verdict"] = disp["verdict"]
            item["effective_weight"] = disp["ccc_weight"]
        out.append(item)

    add("ccc_oas", "ccc_oas")
    add("hy_oas", "hy_oas")
    add("move", "move")
    return out


# -------------------------------------------------------------------- regime
def regime(gates, trigs, disp, df):
    """Posture and a size multiplier. No probability is ever emitted."""
    tmap = {t["key"]: t for t in trigs}
    risk = 0.0
    drivers = []

    ccc = tmap.get("ccc_oas", {})
    if ccc.get("state") == "TRIPPED":
        risk += 40 * disp["ccc_weight"]
        drivers.append(f"CCC tripped at {ccc['value']}% vs {ccc['threshold']}%, "
                       f"weighted {disp['ccc_weight']:.2f} ({disp['verdict']})")
    # An extreme is an extreme. Idiosyncratic stress can still become systemic,
    # so a 95th-percentile CCC reading carries a floor the filter cannot remove.
    if disp.get("percentiles_trustworthy") and (disp.get("ccc_pctile") or 0) >= 95:
        risk += 10
        drivers.append(f"CCC at the {disp['ccc_pctile']:.0f}th percentile of "
                       "its own history, floor applied regardless of dispersion")
    elif not disp.get("percentiles_trustworthy"):
        drivers.append(f"Percentile floor suspended: only "
                       f"{disp.get('history_years')}y of credit history on "
                       "FRED, so a percentile would overstate extremity")

    hy = tmap.get("hy_oas", {})
    if hy.get("state") == "TRIPPED":
        risk += 25
        drivers.append(f"Broad HY tripped at {hy['value']}%")
    elif hy.get("value") is not None and not hy.get("rerisk_met"):
        risk += 8
        drivers.append(f"Broad HY at {hy['value']}%, above the "
                       f"{hy.get('rerisk_at')}% re-risk line but below danger")

    mv = tmap.get("move", {})
    if mv.get("state") == "TRIPPED":
        risk += 20
        drivers.append(f"MOVE tripped at {mv['value']}")
    elif mv.get("value") is not None and mv["value"] > THRESHOLDS["move"]["high"]:
        risk += 10
        drivers.append(f"MOVE at {mv['value']}, above 100 but below 120")

    g = {x["id"]: x for x in gates}
    a3 = g.get("A3", {}).get("state")
    if a3 == "RE_INVERTED":
        risk += 25
        drivers.append(f"Gate A3 re-inverted at {g['A3']['value']}%")
    elif a3 == "RE_ARMING":
        risk += 15
        drivers.append(f"Gate A3 re-arming at {g['A3']['value']}%, "
                       f"{g['A3'].get('chg_21d_bp')}bp over 21 sessions and "
                       f"{g['A3'].get('chg_65d_bp')}bp over 65")

    # His exit sequence being incomplete is context, not a reason to add risk.
    # It earns no credit either: a calm gate cannot cancel a live credit signal.
    if g.get("A2", {}).get("state") == "UN_FIRED":
        drivers.append("Gate A2 reversed: the Fed is hiking, so his three-gate "
                       "exit sequence is not complete. Noted, not scored.")

    nl = df["net_liquidity_13w_chg_bn"].dropna() if \
        "net_liquidity_13w_chg_bn" in df.columns else pd.Series(dtype=float)
    if len(nl) and float(nl.iloc[-1]) < 0:
        risk += 10
        drivers.append(f"Net liquidity down ${abs(float(nl.iloc[-1])):.0f}bn "
                       "over 13 weeks")

    risk = max(0.0, min(100.0, risk))
    if risk >= 70:
        posture, mult = "DEFENSIVE", 0.40
    elif risk >= 45:
        posture, mult = "CAUTIOUS", 0.60
    elif risk >= 25:
        posture, mult = "NEUTRAL", 0.85
    else:
        posture, mult = "RISK_ON", 1.00

    asof = str(df["date"].iloc[-1].date())
    return {
        "asof": asof,
        "posture": posture,
        "risk_score": round(risk, 1),
        "size_multiplier": mult,
        "band": (f"Macro regime: {posture.replace('_', ' ')} "
                 f"({risk:.0f}/100). Size longs at "
                 f"{int(mult * 100)}% of normal."),
        "dispersion": disp["verdict"],
        "drivers": drivers,
        "gate_summary": {k: v.get("state") for k, v in g.items()},
        "caveat": ("Posture, not a forecast. n=2 for India and 3 to 4 for the "
                   "US on every base rate behind these thresholds. No "
                   "probability of a crash is implied or emitted."),
    }


def backtest_ccc(df, months=12, cooldown_days=120):
    """Does a CCC trigger actually precede a US recession?

    His claim is that CCC crossing roughly 9.7 to 10% has preceded the major
    crashes. FRED's 3-year window made this uncheckable. With the restored
    history it is testable, so test it rather than repeat it.

    An episode is a cross up through the threshold, with a cooldown so one
    long stressed period is not counted as many signals. A hit is NBER
    recession = 1 at any point within `months` after the cross.
    """
    need = {"ccc_oas", "recession_flag"}
    if not need <= set(df.columns):
        return None
    d = df[["date", "ccc_oas", "recession_flag"]].dropna(subset=["ccc_oas"])
    if len(d) < 1000:
        return None
    thr = THRESHOLDS["ccc_oas"]["danger_low"]
    above = (d["ccc_oas"] >= thr).to_numpy()

    # A fixed cooldown turns one long stressed period into a fake signal every
    # year: an oscillating series re-crosses constantly and the filter just
    # takes the first cross after each anniversary. A real episode is an entry
    # into stress, so require the series to have sat BELOW the threshold for a
    # sustained stretch first.
    clear = int(cooldown_days)
    episodes, idx = [], d.index.to_numpy()
    for k in range(1, len(above)):
        if not (above[k] and not above[k - 1]):
            continue
        lo = max(0, k - clear)
        if above[lo:k].any():          # not a clean entry, still in the old run
            continue
        dt = d.loc[idx[k], "date"]
        win = d[(d["date"] > dt)
                & (d["date"] <= dt + pd.Timedelta(days=int(months * 30.44)))]
        hit = bool((win["recession_flag"] > 0.5).any())
        episodes.append({
            "crossed": str(dt.date()),
            "ccc_at_cross": round(float(d.loc[idx[k], "ccc_oas"]), 2),
            "recession_within_12m": "yes" if hit else "no",
        })
    if not episodes:
        return None
    resolved = [e for e in episodes
                if e["crossed"] < str((df["date"].max()
                                       - pd.Timedelta(days=400)).date())]
    hits = sum(1 for e in resolved if e["recession_within_12m"] == "yes")
    med = float(d["ccc_oas"].median())
    share = float((d["ccc_oas"] >= thr).mean() * 100)
    return {
        "n": len(resolved),
        "cases": episodes,
        "caveat": (f"{hits} of {len(resolved)} resolved crossings were followed "
                   f"by an NBER recession within 12 months. His {thr}% trigger "
                   f"sits almost exactly on the 30-year median of {med:.2f}%, "
                   f"and CCC has been above it {share:.0f}% of all days since "
                   f"1997, so it fires far more often than a crash arrives. "
                   f"Of the two hits, 2019 was followed by the COVID "
                   f"recession, an exogenous shock no credit spread predicted, "
                   f"so arguably one clean credit-led call in 30 years. "
                   f"An episode is an entry into stress: a cross up after at "
                   f"least {cooldown_days} clear days below. Episodes still "
                   f"open are listed but excluded from the count."),
    }


# --------------------------------------------------- the evidence-based model
# Built from what actually survived testing on this data, not from the video:
#
#   partial correlation vs Nifty weekly changes, controlling for all others
#     INR    -0.29  survives
#     VIX    -0.12  weak
#     UST10Y -0.10  weak
#     CCC    -0.03  vanishes   <- the model's headline signal adds nothing
#     BB/IG/MOVE/DXY/Copper    vanish
#
#   P(Nifty drawdown >15% in 12m), base rate 28.3%
#     UST10Y top quintile  65%   (+37pp)
#     CCC    top quintile  40%   (+13pp)
#     curve  top quintile  29%   (+1pp)  <- his headline gate carries nothing
#
# So: the rupee and equity vol price the risk; CCC is kept for DRAWDOWN
# variance only, not as a return signal; the curve is dropped entirely.
# Every input is a 5-YEAR ROLLING percentile, never a raw level: level bands
# on trending series sort the sample by era, not by regime.
EVIDENCE_WEIGHTS = [
    ("inr_per_usd_rpct", "INR", 30, "partial -0.29 vs Nifty, the only survivor"),
    ("ust_10y_rpct", "US 10Y", 25, "top quintile lifts drawdown odds to 65% vs 28% base"),
    ("vix_rpct", "VIX", 20, "partial -0.12"),
    ("ccc_oas_rpct", "CCC OAS", 15, "drawdown variance only: 40% vs 28% base"),
    ("net_liquidity_bn_rpct", "Net liquidity", 10, "inverted: low liquidity raises drawdown odds"),
]


def evidence_regime(df):
    """Score on what the data supports. Same 0-100 scale as his model."""
    r = df.iloc[-1]
    risk, drivers, missing = 0.0, [], []
    for col, label, weight, why in EVIDENCE_WEIGHTS:
        v = r.get(col)
        if v is None or pd.isna(v):
            missing.append(label)
            continue
        p = float(v)
        # Net liquidity runs the other way: a LOW percentile is the risk.
        pct = (100 - p) if col.startswith("net_liquidity") else p
        contrib = weight * (pct / 100.0)
        risk += contrib
        drivers.append(f"{label} at the {p:.0f}th percentile of its 5-year "
                       f"range, contributing {contrib:.0f} of {weight} ({why})")
    if missing:
        drivers.append(f"Missing inputs, weight not scored: {', '.join(missing)}")
    risk = max(0.0, min(100.0, risk))
    if risk >= 70:
        posture, mult = "DEFENSIVE", 0.40
    elif risk >= 45:
        posture, mult = "CAUTIOUS", 0.60
    elif risk >= 25:
        posture, mult = "NEUTRAL", 0.85
    else:
        posture, mult = "RISK_ON", 1.00
    return {
        "posture": posture, "risk_score": round(risk, 1),
        "size_multiplier": mult, "drivers": drivers,
        "basis": "5-year rolling percentiles of INR, US 10Y, VIX, CCC, net liquidity",
        "caveat": ("Built from this dataset, so it is fitted to it. It has no "
                   "out-of-sample record. Treat the divergence from the video "
                   "model as the thing worth watching, not either score alone."),
    }


def scoreboard(path, asof, his, ev, nifty):
    """Append both scores daily so which model called better becomes checkable.

    Neither has an out-of-sample record today. This is how one gets built.
    """
    row = {"date": asof, "nifty": nifty,
           "video_posture": his["posture"], "video_score": his["risk_score"],
           "video_size": his["size_multiplier"],
           "evidence_posture": ev["posture"], "evidence_score": ev["risk_score"],
           "evidence_size": ev["size_multiplier"],
           "agree": his["posture"] == ev["posture"]}
    if os.path.exists(path):
        prev = pd.read_csv(path)
        out = (pd.concat([prev, pd.DataFrame([row])])
                 .drop_duplicates(subset=["date"], keep="last")
                 .sort_values("date"))
    else:
        out = pd.DataFrame([row])
    out.to_csv(path, index=False)
    return len(out)


def main():
    p = os.path.join(DATA, "macro_history.csv")
    if not os.path.exists(p):
        print("FATAL macro_history.csv missing", file=sys.stderr)
        return 1
    df = pd.read_csv(p, parse_dates=["date"]).sort_values("date")
    today = df["date"].iloc[-1]

    gates = [gate_rrp(df, today), gate_fed(df, today), gate_curve(df, today)]
    disp = dispersion(df)
    trigs = triggers(df, disp)
    reg = regime(gates, trigs, disp, df)

    ev = evidence_regime(df)
    reg["evidence"] = ev
    reg["divergence"] = round(ev["risk_score"] - reg["risk_score"], 1)
    reg["agree"] = ev["posture"] == reg["posture"]
    nif = df["nifty_close"].dropna()
    n_days = scoreboard(os.path.join(DATA, "scoreboard.csv"), reg["asof"],
                        reg, ev, float(nif.iloc[-1]) if len(nif) else None)
    print(f"[evidence] {ev['posture']} score={ev['risk_score']} "
          f"size={ev['size_multiplier']}  divergence={reg['divergence']:+}")
    print(f"[scoreboard] {n_days} day(s) logged")

    br = dict(BASE_RATES)
    bt = backtest_ccc(df)
    if bt:
        br["ccc_trigger_vs_recession_backtest"] = bt
        print(f"[backtest] CCC trigger: {bt['n']} resolved crossings, "
              f"{sum(1 for e in bt['cases'] if e['recession_within_12m']=='yes')}"
              f" followed by recession")

    for name, obj in (("gates.json", {"asof": reg["asof"], "gates": gates,
                                      "base_rates": br}),
                      ("triggers.json", {"asof": reg["asof"],
                                         "triggers": trigs,
                                         "dispersion": disp}),
                      ("regime.json", reg)):
        with open(os.path.join(DATA, name), "w") as f:
            json.dump(obj, f, indent=2, default=str)
        print(f"[wrote] {name}")

    print(f"\n[regime] {reg['asof']}  {reg['posture']}  "
          f"score={reg['risk_score']}  size={reg['size_multiplier']}")
    print(f"[dispersion] {disp['verdict']} (ccc weight {disp['ccc_weight']})")
    for g in gates:
        print(f"[gate {g['id']}] {g.get('state')}  "
              f"value={g.get('value')}  fired={g.get('fired_on')}")
    for t in trigs:
        print(f"[trig] {t['label']}: {t.get('value')} vs "
              f"{t.get('threshold')} -> {t['state']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
