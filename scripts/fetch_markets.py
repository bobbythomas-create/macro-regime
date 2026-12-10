#!/usr/bin/env python3
"""Gold, silver, copper and DXY futures from Stooq, plus the Nifty cross-fetch.

Two jobs in one script because both are "markets data from outside FRED".

CROSS-FETCH RULE, important: the breadth repo's breadth_history.csv is ~9 MB
and in long format (one row per universe per date). It is pulled HERE, inside
GitHub Actions, where bandwidth is free, and reduced to a ~300 KB slim file.
The Claude sandbox and the published page must only ever read the slim file.
"""
import io
import os
import sys
import json
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
from series_config import STOOQ_DAILY

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
UA = {"User-Agent": "Mozilla/5.0 (macro-regime pipeline)"}

BREADTH_CSV = ("https://raw.githubusercontent.com/bobbythomas-create/"
               "market-breadth/main/data/breadth_history.csv")
INDEX_COLS = ["nifty_close", "niftynext50", "midcap150_close",
              "nifty500_close", "nifty_chg_pct"]


def _get(url, tries=3, timeout=180):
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


def fetch_stooq():
    frames, notes = [], {}
    for sym, name in STOOQ_DAILY.items():
        try:
            raw = _get(f"https://stooq.com/q/d/l/?s={sym}&i=d", timeout=60)
            df = pd.read_csv(io.BytesIO(raw))
            if "Close" not in df.columns or len(df) < 50:
                notes[name] = "empty or too short"
                continue
            df = df.rename(columns={"Date": "date", "Close": name})[["date", name]]
            df["date"] = pd.to_datetime(df["date"], errors="coerce")
            frames.append(df.dropna().set_index("date"))
            notes[name] = f"ok, {len(df)} rows"
        except Exception as e:                       # noqa: BLE001
            notes[name] = f"FAILED: {e}"
    if not frames:
        return None, notes
    out = pd.concat(frames, axis=1).sort_index().reset_index()
    # Gold / silver ratio is a signal in its own right
    if {"gold", "silver"} <= set(out.columns):
        out["gold_silver_ratio"] = out["gold"] / out["silver"]
    out.to_csv(os.path.join(DATA, "markets.csv"), index=False,
               date_format="%Y-%m-%d")
    print(f"[stooq] rows={len(out)} cols={len(out.columns) - 1}")
    return out, notes


def cross_fetch_nifty():
    """Pull the big breadth CSV, keep 6 columns, write the slim file."""
    raw = _get(BREADTH_CSV)
    mb = len(raw) / 1e6
    # usecols keeps peak memory low even though the download is full size
    want = ["date", "universe"] + INDEX_COLS
    df = pd.read_csv(io.BytesIO(raw), usecols=lambda c: c in want)
    have = [c for c in INDEX_COLS if c in df.columns]
    if not have:
        raise RuntimeError(f"no index columns found; got {list(df.columns)}")

    # Long format: index level is repeated across universes, so take the
    # universe with the most complete nifty_close coverage and dedupe by date.
    if "universe" in df.columns:
        key = "nifty_close" if "nifty_close" in have else have[0]
        best = (df.dropna(subset=[key])
                  .groupby("universe")[key].count().sort_values())
        if len(best):
            df = df[df["universe"] == best.index[-1]]
        df = df.drop(columns=["universe"])

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = (df.dropna(subset=["date"])
            .drop_duplicates(subset=["date"], keep="last")
            .sort_values("date"))
    out = os.path.join(DATA, "nifty_slim.csv")
    df.to_csv(out, index=False, date_format="%Y-%m-%d")
    kb = os.path.getsize(out) / 1024
    print(f"[nifty] source {mb:.1f}MB -> slim {kb:.0f}KB, "
          f"rows={len(df)} cols={have} -> {out}")
    return df, {"source_mb": round(mb, 1), "slim_kb": round(kb),
                "rows": len(df), "cols": have}


def main():
    os.makedirs(DATA, exist_ok=True)
    status = {}
    _, status["stooq"] = fetch_stooq()
    try:
        _, status["nifty_crossfetch"] = cross_fetch_nifty()
    except Exception as e:                           # noqa: BLE001
        status["nifty_crossfetch"] = f"FAILED: {e}"
        print(f"WARN nifty cross-fetch failed: {e}", file=sys.stderr)
    try:
        _, status["nifty_backfill"] = backfill_nifty_long()
    except Exception as e:                           # noqa: BLE001
        status["nifty_backfill"] = f"FAILED: {e}"
        print(f"WARN nifty backfill failed: {e}", file=sys.stderr)

    with open(os.path.join(DATA, "markets_status.json"), "w") as f:
        json.dump({**status,
                   "fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ")},
                  f, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())


def backfill_nifty_long():
    """Splice pre-2019 Nifty from Stooq onto the breadth-repo series.

    Breadth repo wins wherever it has data, so the two dashboards never
    disagree on a date they both cover.
    """
    slim = os.path.join(DATA, "nifty_slim.csv")
    if not os.path.exists(slim):
        raise RuntimeError("nifty_slim.csv missing, run cross_fetch_nifty first")
    base = pd.read_csv(slim, parse_dates=["date"])

    raw = _get("https://stooq.com/q/d/l/?s=^nsei&i=d", timeout=60)
    lon = pd.read_csv(io.BytesIO(raw))
    if "Close" not in lon.columns:
        raise RuntimeError("stooq ^nsei: no Close column")
    lon = lon.rename(columns={"Date": "date", "Close": "nifty_close"})
    lon = lon[["date", "nifty_close"]]
    lon["date"] = pd.to_datetime(lon["date"], errors="coerce")
    lon = lon.dropna().sort_values("date")

    cutoff = base["date"].min()
    pre = lon[lon["date"] < cutoff].copy()
    pre["nifty_source"] = "stooq_backfill"
    base["nifty_source"] = "breadth_repo"

    out = (pd.concat([pre, base], ignore_index=True)
             .drop_duplicates(subset=["date"], keep="last")
             .sort_values("date"))
    path = os.path.join(DATA, "nifty_long.csv")
    out.to_csv(path, index=False, date_format="%Y-%m-%d")
    print(f"[nifty_long] {out['date'].min():%Y-%m-%d} to "
          f"{out['date'].max():%Y-%m-%d}, rows={len(out)} "
          f"(backfilled {len(pre)} pre-{cutoff:%Y-%m-%d})")
    return out, {"rows": len(out), "backfilled": len(pre),
                 "start": str(out["date"].min().date())}
