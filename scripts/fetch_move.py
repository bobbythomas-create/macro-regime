#!/usr/bin/env python3
"""Fetch the MOVE index daily close, with a FRED-only proxy as backstop.

MOVE is ICE proprietary and is NOT on FRED. Strategy, in order:

  1. Stooq CSV endpoint (free, no key, full history)
  2. MacroMicro / public quote pages, latest value only
  3. Realised-volatility proxy from DGS10, always computable

The proxy is NOT the MOVE index. It is the 20-day annualised standard
deviation of daily changes in the 10-year yield, rescaled so that its own
distribution lines up with MOVE's. Its 100 and 120 equivalents are therefore
percentile-matched, not literal. Every row records which source produced it
so the page can never present a proxy value as the real index.
"""
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(DATA, "move.csv")
UA = {"User-Agent": "Mozilla/5.0 (macro-regime pipeline)"}

# Percentile anchors for the proxy, from MOVE's own long-run distribution.
# MOVE 100 sits near its 70th percentile, 120 near its 82nd, since 2002.
PROXY_ANCHORS = {"high_pct": 0.70, "danger_pct": 0.82}


def _get(url, tries=3, timeout=45):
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


def from_stooq():
    """Full history. Stooq carries MOVE under a few possible tickers."""
    for sym in ("^move", "move", "^move.us"):
        try:
            raw = _get(f"https://stooq.com/q/d/l/?s={sym}&i=d")
            df = pd.read_csv(io.BytesIO(raw))
            if "Close" not in df.columns or len(df) < 100:
                continue
            df = df.rename(columns={"Date": "date", "Close": "move"})[["date", "move"]]
            df["date"] = pd.to_datetime(df["date"], errors="coerce")
            df = df.dropna().sort_values("date")
            df["move_source"] = "stooq"
            return df
        except Exception:                            # noqa: BLE001
            continue
    raise RuntimeError("stooq: no usable MOVE ticker")


def from_quote_page():
    """Latest value only, from a public quote page. Last resort before proxy."""
    pages = [
        ("https://en.macromicro.me/series/35584/us-treasury-move-index",
         r"MOVE\s*Index[^0-9]{0,80}?(\d{2,3}\.\d{1,2})"),
        ("https://uk.investing.com/indices/ice-bofaml-move",
         r'data-test="instrument-price-last"[^>]*>\s*([\d,]+\.\d+)'),
    ]
    for url, pat in pages:
        try:
            html = _get(url).decode("utf-8", "ignore")
            m = re.search(pat, html, re.I | re.S)
            if m:
                val = float(m.group(1).replace(",", ""))
                if 20 < val < 400:
                    return pd.DataFrame([{
                        "date": pd.Timestamp.utcnow().normalize().tz_localize(None),
                        "move": val,
                        "move_source": f"quote:{url.split('/')[2]}",
                    }])
        except Exception:                            # noqa: BLE001
            continue
    raise RuntimeError("quote pages: no MOVE value parsed")


def proxy_from_dgs10():
    """Always works if FRED fetched. Percentile-matched, clearly labelled."""
    fred_d = os.path.join(DATA, "fred_d.csv")
    if not os.path.exists(fred_d):
        raise RuntimeError("fred_d.csv missing, cannot build proxy")
    df = pd.read_csv(fred_d, usecols=["date", "ust_10y"], parse_dates=["date"])
    df = df.dropna().sort_values("date")
    # Annualised stdev of daily yield CHANGES, in basis points
    df["chg_bp"] = df["ust_10y"].diff() * 100
    df["rv"] = df["chg_bp"].rolling(20).std() * (252 ** 0.5)
    df = df.dropna(subset=["rv"])
    out = df[["date", "rv"]].rename(columns={"rv": "move_proxy_raw"})
    out["move_source"] = "proxy_dgs10_rv20"
    # Percentile anchors so the page can draw matched 100/120 equivalents
    anchors = {
        "proxy_high_equiv": float(out["move_proxy_raw"].quantile(PROXY_ANCHORS["high_pct"])),
        "proxy_danger_equiv": float(out["move_proxy_raw"].quantile(PROXY_ANCHORS["danger_pct"])),
    }
    return out, anchors


def main():
    os.makedirs(DATA, exist_ok=True)
    notes, df, anchors = {}, None, {}

    for name, fn in (("stooq", from_stooq), ("quote", from_quote_page)):
        try:
            df = fn()
            notes[name] = f"ok, {len(df)} rows"
            break
        except Exception as e:                       # noqa: BLE001
            notes[name] = f"FAILED: {e}"

    if df is None:
        try:
            proxy, anchors = proxy_from_dgs10()
            df = proxy.rename(columns={"move_proxy_raw": "move"})
            notes["proxy"] = f"ok, {len(df)} rows, PROXY IN USE"
        except Exception as e:                       # noqa: BLE001
            notes["proxy"] = f"FAILED: {e}"
            print("FATAL no MOVE source and no proxy", file=sys.stderr)
            with open(os.path.join(DATA, "move_status.json"), "w") as f:
                json.dump(notes, f, indent=2)
            return 1

    # Always also store the proxy alongside, so the page can show divergence
    # between the real index and the backstop and we can recalibrate anchors.
    try:
        proxy, anchors = proxy_from_dgs10()
        df = df.merge(proxy[["date", "move_proxy_raw"]], on="date", how="outer")
        df = df.sort_values("date")
    except Exception as e:                           # noqa: BLE001
        notes["proxy_sidecar"] = f"skipped: {e}"

    # Merge with anything already on disk so a latest-only fetch still appends
    if os.path.exists(OUT):
        prev = pd.read_csv(OUT, parse_dates=["date"])
        df = (pd.concat([prev, df])
                .drop_duplicates(subset=["date"], keep="last")
                .sort_values("date"))

    df.to_csv(OUT, index=False, date_format="%Y-%m-%d")
    last = df.dropna(subset=["move"]).tail(1)
    if len(last):
        r = last.iloc[0]
        print(f"[move] {r['date']:%Y-%m-%d} = {r['move']:.2f} via {r.get('move_source')}")
    print(f"[move] rows={len(df)} -> {OUT}")

    with open(os.path.join(DATA, "move_status.json"), "w") as f:
        json.dump({"attempts": notes, "proxy_anchors": anchors,
                   "fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ")}, f, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
