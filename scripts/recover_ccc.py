#!/usr/bin/env python3
"""Recover CCC & lower OAS history from before FRED's 3-year truncation.

FRED truncated BAMLH0A3HYC to a rolling 3-year window in April 2026. That
matters: the 2000, 2008, 2015-16 and 2020 episodes behind Indranil's "this
indicator called the last 4 crashes" claim are no longer in the live series,
so the claim cannot be checked and percentiles computed on a 3-year window
overstate how extreme a current reading is.

Two recovery routes, tried in order:

  1. ALFRED vintages. The archive keeps what FRED served historically, so a
     pre-truncation vintage still carries the full series.
  2. Reconstruct. CCC effective yield (BAMLH0A3HYCEY) minus a maturity-matched
     Treasury yield approximates the OAS. Close, not identical: it omits the
     option adjustment, so it is stored in its own column and labelled.

Once data/ccc_history_full.csv exists and covers the old era, this is a no-op.
Live FRED data always wins on any date both cover.
"""
import io
import json
import os
import sys
import time
import urllib.request

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(DATA, "ccc_history_full.csv")
UA = {"User-Agent": "Mozilla/5.0 (macro-regime pipeline)"}
PRE_TRUNCATION_VINTAGE = "2026-03-01"


def _get(url, tries=3, timeout=90):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:                       # noqa: BLE001
            last = e
            time.sleep(2 ** i)
    raise RuntimeError(str(last))


def from_alfred():
    url = ("https://alfred.stlouisfed.org/graph/alfredgraph.csv"
           f"?id=BAMLH0A3HYC&vintage_date={PRE_TRUNCATION_VINTAGE}"
           "&cosd=1996-12-31")
    raw = _get(url)
    try:
        df = pd.read_csv(io.BytesIO(raw))
    except UnicodeDecodeError:
        df = pd.read_csv(io.BytesIO(raw), encoding="latin-1")
    datecol = next((c for c in df.columns
                    if c.strip().lower() in ("date", "observation_date")),
                   df.columns[0])
    valcol = [c for c in df.columns if c != datecol][0]
    df = df.rename(columns={datecol: "date", valcol: "ccc_oas_recovered"})
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["ccc_oas_recovered"] = pd.to_numeric(df["ccc_oas_recovered"],
                                            errors="coerce")
    df = df.dropna().sort_values("date")
    if len(df) < 2000:
        raise RuntimeError(f"alfred returned only {len(df)} rows")
    df["ccc_source"] = "alfred_vintage"
    return df


def reconstruct():
    url = ("https://fred.stlouisfed.org/graph/fredgraph.csv"
           "?id=BAMLH0A3HYCEY,DGS10,DGS5&cosd=1996-12-31")
    # FRED occasionally answers with a latin-1 error page; strict utf-8
    # decoding then kills the step before it can report anything useful.
    raw = _get(url)
    try:
        df = pd.read_csv(io.BytesIO(raw))
    except UnicodeDecodeError:
        df = pd.read_csv(io.BytesIO(raw), encoding="latin-1")
    if df.shape[1] < 2:
        raise RuntimeError(f"unexpected response, {df.shape[1]} column(s)")
    datecol = next((c for c in df.columns
                    if c.strip().lower() in ("date", "observation_date")),
                   df.columns[0])
    df = df.rename(columns={datecol: "date"})
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for c in df.columns:
        if c != "date":
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date")
    if "BAMLH0A3HYCEY" not in df.columns:
        raise RuntimeError("CCC effective yield unavailable")
    # High yield is short duration; the 5-year is the better match, with the
    # 10-year as fallback. This is an approximation of OAS, not OAS.
    base = df["DGS5"].fillna(df["DGS10"]) if "DGS5" in df.columns else df["DGS10"]
    out = pd.DataFrame({
        "date": df["date"],
        "ccc_oas_recovered": df["BAMLH0A3HYCEY"] - base,
    }).dropna()
    out["ccc_source"] = "reconstructed_ey_minus_ust"
    return out


def main():
    os.makedirs(DATA, exist_ok=True)
    notes = {}

    if os.path.exists(OUT):
        cur = pd.read_csv(OUT, parse_dates=["date"])
        if len(cur) > 2000 and cur["date"].min() < pd.Timestamp("2000-01-01"):
            print(f"[ccc] archive present, {len(cur)} rows from "
                  f"{cur['date'].min():%Y-%m-%d}. Nothing to do.")
            return 0

    df = None
    for name, fn in (("alfred", from_alfred), ("reconstruct", reconstruct)):
        try:
            df = fn()
            notes[name] = f"ok, {len(df)} rows from {df['date'].min():%Y-%m-%d}"
            break
        except Exception as e:                       # noqa: BLE001
            notes[name] = f"FAILED: {e}"

    if df is None:
        print("WARN no CCC history recovered; the page will say so",
              file=sys.stderr)
        with open(os.path.join(DATA, "ccc_recovery_status.json"), "w") as f:
            json.dump(notes, f, indent=2)
        return 0

    if os.path.exists(OUT):
        prev = pd.read_csv(OUT, parse_dates=["date"])
        df = (pd.concat([prev, df])
                .drop_duplicates(subset=["date"], keep="last")
                .sort_values("date"))
    df.to_csv(OUT, index=False, date_format="%Y-%m-%d")
    print(f"[ccc] {df['date'].min():%Y-%m-%d} to {df['date'].max():%Y-%m-%d}, "
          f"rows={len(df)}, source={df['ccc_source'].iloc[0]}")

    with open(os.path.join(DATA, "ccc_recovery_status.json"), "w") as f:
        json.dump({**notes, "rows": len(df),
                   "start": str(df["date"].min().date())}, f, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
