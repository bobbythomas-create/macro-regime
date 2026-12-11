#!/usr/bin/env python3
"""Merge every source into one daily panel and add the derived series.

Output: data/macro_history.csv, one row per calendar weekday.

Weekly and monthly series are forward-filled onto the daily grid, and each
gets a companion <name>_asof column so the page can never imply that a
monthly figure is a fresh daily reading.
"""
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(DATA, "macro_history.csv")
# Monthly series such as payrolls run back to 1939. The credit indices
# begin 1996 and nothing here is read earlier, so the panel floors there.
START_FLOOR = "1996-01-01"

SLOW = {"w": ["fed_assets", "tga", "bank_reserves", "initial_claims"],
        "m": ["recession_flag", "unemployment", "nonfarm_payrolls",
              "cpi_index", "copper_monthly"]}


def _read(name, **kw):
    p = os.path.join(DATA, name)
    if not os.path.exists(p):
        print(f"  skip {name} (absent)")
        return None
    df = pd.read_csv(p, parse_dates=["date"], **kw)
    return df.sort_values("date")


def main():
    daily = _read("fred_d.csv")
    if daily is None:
        print("FATAL fred_d.csv missing", file=sys.stderr)
        return 1

    # Daily weekday grid from first observation to latest across all sources
    ends = [daily["date"].max()]
    frames = {}
    # nifty_long is the Stooq-backfilled splice; nifty_slim is the
    # cross-fetch alone. Prefer long, fall back to slim, never load both.
    nifty_src = ("nifty_long.csv"
                 if os.path.exists(os.path.join(DATA, "nifty_long.csv"))
                 else "nifty_slim.csv")
    for nm in ("fred_w.csv", "fred_m.csv", "move.csv", "markets.csv",
               nifty_src, "ccc_history_full.csv"):
        f = _read(nm)
        if f is not None:
            frames[nm] = f
            ends.append(f["date"].max())

    # Merge on the UNION of all observation dates first, then forward-fill,
    # and only then restrict to business days. Merging straight onto a
    # business-day grid silently drops any series observed on a weekend:
    # initial claims is Saturday-dated, so every value vanished before the
    # forward-fill could see it.
    all_dates = set(daily["date"])
    for f in frames.values():
        all_dates |= set(f["date"])
    union = pd.DataFrame({"date": sorted(all_dates)})
    panel = union.merge(daily, on="date", how="left")

    for nm, f in frames.items():
        cols = [c for c in f.columns if c != "date"]
        if nm == "ccc_history_full.csv":
            # Recovered pre-truncation CCC. Only fills where FRED's live
            # series has no value, so live data always wins.
            vcol = ("ccc_oas_recovered" if "ccc_oas_recovered" in cols
                    else cols[0])
            f = f.rename(columns={vcol: "_ccc_recovered"})
            panel = panel.merge(f[["date", "_ccc_recovered"]], on="date",
                                how="left")
            if "ccc_oas" in panel.columns:
                panel["ccc_oas"] = panel["ccc_oas"].fillna(
                    panel["_ccc_recovered"])
            else:
                panel["ccc_oas"] = panel["_ccc_recovered"]
            panel = panel.drop(columns=["_ccc_recovered"])
            continue
        if nm == "nifty_slim.csv":
            keep = [c for c in cols if c.startswith(("nifty", "midcap"))]
            f = f[["date"] + keep]
            cols = keep
        dupes = [c for c in cols if c in panel.columns]
        f = f.drop(columns=dupes) if dupes else f
        panel = panel.merge(f, on="date", how="left")

    # Seed history from the TradingView exports. These fill only where the
    # live feed has nothing: FRED's April 2026 truncation removed the whole
    # ICE BofA family's pre-2023 history, and Stooq is rate-limited from the
    # runner so metals and MOVE have no automated history at all.
    seed_dir = os.path.join(DATA, "seed")
    if os.path.isdir(seed_dir):
        seeded = []
        for fn in sorted(os.listdir(seed_dir)):
            if not fn.endswith(".csv") or fn == "ccc_ey.csv":
                continue
            col = fn[:-4]
            sd = pd.read_csv(os.path.join(seed_dir, fn), parse_dates=["date"])
            if col not in sd.columns:
                continue
            sd = sd.rename(columns={col: "_seed"})
            panel = panel.merge(sd[["date", "_seed"]], on="date", how="left")
            if col in panel.columns:
                before = int(panel[col].notna().sum())
                panel[col] = panel[col].fillna(panel["_seed"])
                seeded.append(f"{col}+{int(panel[col].notna().sum()) - before}")
            else:
                panel[col] = panel["_seed"]
                seeded.append(f"{col}={int(panel[col].notna().sum())}")
            panel = panel.drop(columns=["_seed"])
        if seeded:
            print(f"[seed] {' '.join(seeded)}")

    # Forward-fill slow series and stamp their true as-of date
    for cols in SLOW.values():
        for c in cols:
            if c in panel.columns:
                asof = panel["date"].where(panel[c].notna()).ffill()
                panel[c] = panel[c].ffill()
                panel[f"{c}_asof"] = asof.dt.strftime("%Y-%m-%d")

    # Now drop back to business days, after the fills have propagated.
    start = max(panel["date"].min(), pd.Timestamp(START_FLOOR))
    grid = pd.bdate_range(start, panel["date"].max())
    panel = panel[panel["date"].isin(grid)].reset_index(drop=True)

    # Daily market series: ffill at most 5 sessions, so a stale feed shows up
    # VIX, INR, DXY, the real yield and net liquidity were missing from this
    # list, so the two inputs the evidence model leans on hardest were blank
    # on the most recent row whenever FRED lagged by a day.
    for c in ("ccc_oas", "hy_oas", "bb_oas", "b_oas", "ig_oas", "bbb_oas",
              "move", "move_proxy_raw", "gold", "silver", "copper",
              "dxy_futures", "dxy_tv", "nifty_close", "curve_10y_3m",
              "ust_10y", "ust_2y", "ust_10y_real", "vix", "inr_per_usd",
              "em_corp_oas", "wti", "brent", "gold_silver_ratio"):
        if c in panel.columns:
            panel[c] = panel[c].ffill(limit=5)

    # ---------------------------------------------------------- derived series
    # Net liquidity, the honest replacement for a dead RRP gauge.
    # All three FRED inputs are in millions; RRP is in billions.
    if {"fed_assets", "tga", "rrp"} <= set(panel.columns):
        panel["net_liquidity_bn"] = (
            panel["fed_assets"] / 1000.0
            - panel["tga"] / 1000.0
            - panel["rrp"].ffill(limit=5)
        )
        panel["net_liquidity_13w_chg_bn"] = panel["net_liquidity_bn"].diff(65)

    # Gold / silver ratio was only ever computed inside the Stooq fetch, which
    # always fails from the runner, so the column never existed and its tile
    # rendered empty. Derive it here from whatever source supplied the metals.
    if {"gold", "silver"} <= set(panel.columns):
        panel["gold_silver_ratio"] = panel["gold"] / panel["silver"].replace(0, np.nan)

    # Credit dispersion. This is what separates one sector repricing its own
    # leverage from an economy-wide default cycle.
    if {"ccc_oas", "bb_oas"} <= set(panel.columns):
        panel["disp_ccc_bb"] = panel["ccc_oas"] - panel["bb_oas"]
    if {"ccc_oas", "ig_oas"} <= set(panel.columns):
        panel["disp_ccc_ig"] = panel["ccc_oas"] - panel["ig_oas"]
    if {"ccc_oas", "hy_oas"} <= set(panel.columns):
        panel["ratio_ccc_hy"] = panel["ccc_oas"] / panel["hy_oas"]

    # Vol regime
    if {"vix", "move"} <= set(panel.columns):
        panel["ratio_vix_move"] = panel["vix"] / panel["move"]

    # Real-rate and curve dynamics
    if "curve_10y_3m" in panel.columns:
        panel["curve_21d_chg_bp"] = panel["curve_10y_3m"].diff(21) * 100
        panel["curve_inverted"] = (panel["curve_10y_3m"] < 0).astype("Int64")
    if {"gold", "ust_10y_real"} <= set(panel.columns):
        panel["gold_real_yield_gap"] = panel["gold"].pct_change(65) * 100

    # Policy direction, from the target upper bound
    if "fed_funds_target_upper" in panel.columns:
        t = panel["fed_funds_target_upper"].ffill()
        chg = t.diff()
        panel["policy_last_move_bp"] = (
            chg.where(chg.abs() > 1e-9).ffill() * 100
        )

    # Percentile ranks over the full available history, for every gauge the
    # page shows a meter for. Expanding, so no lookahead.
    for c in ("ccc_oas", "hy_oas", "bb_oas", "b_oas", "ig_oas", "move",
              "disp_ccc_bb", "disp_ccc_ig", "ratio_ccc_hy", "vix"):
        if c in panel.columns and panel[c].notna().sum() > 250:
            panel[f"{c}_pctile"] = (
                panel[c].expanding(min_periods=250).rank(pct=True) * 100
            )

    # Z-scores on a 3-year window, for the cockpit heat strip
    for c in ("ccc_oas", "hy_oas", "move", "disp_ccc_bb", "net_liquidity_bn"):
        if c in panel.columns:
            r = panel[c].rolling(756, min_periods=250)
            panel[f"{c}_z"] = (panel[c] - r.mean()) / r.std()

    # ROLLING percentiles, 5-year window. Expanding percentiles on a trending
    # series sort the sample by ERA, not by regime: "low gold" means 1998, not
    # a risk state. Anything the evidence model scores must use these.
    ROLL = 1260          # ~5 years of business days
    for c in ("ccc_oas", "hy_oas", "bb_oas", "b_oas", "ig_oas", "move", "vix",
              "ust_10y", "ust_10y_real", "curve_10y_3m", "dxy_tv",
              "inr_per_usd", "gold", "silver", "copper",
              "net_liquidity_bn", "disp_ccc_bb"):
        if c in panel.columns and panel[c].notna().sum() > ROLL // 2:
            panel[f"{c}_rpct"] = (panel[c].rolling(ROLL, min_periods=252)
                                  .rank(pct=True) * 100)

    # A percentile is only meaningful against enough history. Trust was a
    # single global flag keyed on CCC, so single-B, which nobody exported and
    # which FRED still truncates to 3 years, printed a 97th percentile beside
    # BB's 21st. Judge every column on its OWN span and blank the rest.
    MIN_PCTILE_YEARS = 10
    blanked = []
    for c in [c for c in panel.columns if c.endswith("_pctile")]:
        base = c[:-7]
        sd = panel.loc[panel[base].notna(), "date"] if base in panel else None
        yrs = ((sd.max() - sd.min()).days / 365.25
               if sd is not None and len(sd) else 0)
        if yrs < MIN_PCTILE_YEARS:
            panel[c] = np.nan
            blanked.append(f"{base}({yrs:.1f}y)")
    if blanked:
        print(f"[pctile] blanked for short history: {' '.join(blanked)}")

    panel = panel.replace([np.inf, -np.inf], np.nan)
    panel.to_csv(OUT, index=False, date_format="%Y-%m-%d")

    nn = {c: int(panel[c].notna().sum()) for c in panel.columns if c != "date"}
    live = [c for c, n in nn.items() if n > 0]
    dead = [c for c, n in nn.items() if n == 0]
    print(f"[panel] rows={len(panel)} cols={len(panel.columns)} -> {OUT}")
    print(f"[panel] {panel['date'].min():%Y-%m-%d} to {panel['date'].max():%Y-%m-%d}")
    print(f"[panel] populated={len(live)} empty={len(dead)}")
    if dead:
        print(f"[panel] WARN empty columns: {dead}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
