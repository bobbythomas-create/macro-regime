#!/usr/bin/env python3
"""Turn TradingView chart exports into clean seed history.

TradingView exports every indicator on the chart, so the files arrive with a
header like `time,close,EMA,EMA,EMA,RSI,...` and duplicate column names. Only
columns 1 and 2 matter. The time column is ISO dates in some exports and Unix
epoch seconds in others, sometimes within the same batch.

Seeds are history only. The live FRED pull always wins on any date it covers;
seeds fill the span FRED's April 2026 truncation removed.
"""
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SEED = os.path.join(DATA, "seed")

# upload filename fragment -> (output column, note)
MAP = {
    "NSE_NIFTY":            "nifty_close",
    "TVC_DXY":              "dxy_tv",
    "TVC_GOLD":             "gold",
    "TVC_MOVE":             "move",
    "TVC_SILVER":           "silver",
    "COMEX_DL_HG1":         "copper",
    "FRED_BAMLC0A0CM":      "ig_oas",
    "FRED_BAMLH0A0HYM2":    "hy_oas",
    "FRED_BAMLH0A1HYBB":    "bb_oas",
    "FRED_BAMLH0A2HYB":     "b_oas",
    "FRED_BAMLH0A3HYC_":    "ccc_oas",  # the real OAS, supplied later
    "FRED_BAMLH0A3HYCEY":   "ccc_ey",   # effective YIELD, kept as a cross-check
}


def parse_time(col):
    """TradingView writes ISO dates or Unix epoch seconds, unpredictably."""
    s = col.astype(str).str.strip()
    numeric = pd.to_numeric(s, errors="coerce")
    looks_epoch = numeric.notna() & (numeric > 1e8)
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    if looks_epoch.any():
        out[looks_epoch] = pd.to_datetime(numeric[looks_epoch], unit="s",
                                          errors="coerce")
    rest = ~looks_epoch
    if rest.any():
        out[rest] = pd.to_datetime(s[rest], errors="coerce", format="mixed")
    return out


def load(path, colname):
    # Duplicate header names ("EMA,EMA,EMA") break a normal read, and only
    # the first two columns are ever wanted, so read by position.
    df = pd.read_csv(path, usecols=[0, 1], header=0, names=["t", "v"],
                     skiprows=1, low_memory=False)
    df["date"] = parse_time(df["t"])
    df["v"] = pd.to_numeric(df["v"], errors="coerce")
    df = (df.dropna(subset=["date", "v"])[["date", "v"]]
            .rename(columns={"v": colname})
            .drop_duplicates(subset=["date"], keep="last")
            .sort_values("date"))
    return df


def main(src_dir):
    os.makedirs(SEED, exist_ok=True)
    found, report = {}, []
    for fn in sorted(os.listdir(src_dir)):
        if not fn.lower().endswith(".csv"):
            continue
        key = next((k for k in MAP if k in fn), None)
        if key is None:
            report.append(f"  SKIP (unmapped): {fn}")
            continue
        col = MAP[key]
        df = load(os.path.join(src_dir, fn), col)
        found[col] = df
        out = os.path.join(SEED, f"{col}.csv")
        df.to_csv(out, index=False, date_format="%Y-%m-%d")
        report.append(f"  {col:12} {len(df):6} rows  "
                      f"{df['date'].min():%Y-%m-%d} to {df['date'].max():%Y-%m-%d}"
                      f"  last={df[col].iloc[-1]:.4g}")
    print("Seed files written:")
    print(*report, sep="\n")
    return found


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/mnt/user-data/uploads")


def build_ccc_oas_from_ey(hist_csv, out_csv):
    """Reconstruct CCC OAS history from the effective-yield export.

    The TradingView export supplied is FRED:BAMLH0A3HYCEY, the CCC effective
    YIELD, not BAMLH0A3HYC, the option-adjusted SPREAD the model needs. They
    differ by roughly the risk-free rate (4.74pp on the last common date).

    Fitted on the 775 days where FRED's live OAS and the yield export overlap:
        OAS = -0.2304 + 0.9613*EY - 0.7685*UST10Y
        R2 = 0.975, residual sd 0.218pp, max residual 0.504pp
    The coefficients land near +1 and -1, which is the structural identity
    OAS = yield minus risk-free, so the fit is recovering real mechanics
    rather than curve-fitting a short window.

    Used for history ONLY. Live FRED OAS always wins where it exists.
    """
    import numpy as np
    h = pd.read_csv(hist_csv, parse_dates=["date"])
    ey = pd.read_csv(os.path.join(SEED, "ccc_ey.csv"), parse_dates=["date"])
    m = (h[["date", "ccc_oas", "ust_10y"]].merge(ey, on="date", how="inner")
         .dropna(subset=["ccc_oas", "ccc_ey", "ust_10y"]))
    if len(m) < 250:
        raise RuntimeError(f"only {len(m)} overlap days, refusing to fit")
    X = np.column_stack([np.ones(len(m)), m["ccc_ey"], m["ust_10y"]])
    beta, *_ = np.linalg.lstsq(X, m["ccc_oas"], rcond=None)
    resid = m["ccc_oas"] - X @ beta

    full = ey.merge(h[["date", "ust_10y"]], on="date", how="left")
    full["ust_10y"] = full["ust_10y"].ffill().bfill()
    full["ccc_oas_recovered"] = (beta[0] + beta[1] * full["ccc_ey"]
                                 + beta[2] * full["ust_10y"])
    full["ccc_source"] = "reconstructed_from_tv_effective_yield"
    full[["date", "ccc_oas_recovered", "ccc_source"]].to_csv(
        out_csv, index=False, date_format="%Y-%m-%d")
    print(f"[ccc] reconstructed {len(full)} rows "
          f"{full['date'].min():%Y-%m-%d} to {full['date'].max():%Y-%m-%d}; "
          f"fit R2 computed on {len(m)} overlap days, "
          f"resid sd {resid.std():.3f}pp")
    return beta, resid.std()
