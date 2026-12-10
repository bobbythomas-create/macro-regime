#!/usr/bin/env python3
"""Fetch every FRED series into data/fred_<freq>.csv. Runs in GitHub Actions.

No API key: fredgraph.csv is an open endpoint. Series are requested in
frequency groups because a mixed-frequency request is silently aggregated
down to the lowest frequency present.

Exit code is 0 unless EVERY group failed, so one bad series never kills the
whole run. Per-series failures are recorded in data/fetch_status.json.
"""
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
from series_config import FRED_GROUPS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
START = "1996-01-01"          # ICE BofA credit indices begin 1996-12-31
UA = {"User-Agent": "Mozilla/5.0 (macro-regime pipeline)"}


def _get(url, tries=4, timeout=90):
    """GET with exponential backoff. FRED rate-limits bursts."""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as e:
            last = e
            time.sleep(2 ** i)
    raise RuntimeError(f"failed after {tries} tries: {last}")


def fetch_group(ids, label):
    """One fredgraph.csv call for a whole frequency group."""
    url = (
        "https://fred.stlouisfed.org/graph/fredgraph.csv"
        f"?id={','.join(ids)}&cosd={START}"
    )
    raw = _get(url)
    df = pd.read_csv(io.BytesIO(raw))
    # FRED labels the date column DATE or observation_date depending on vintage
    datecol = next(
        (c for c in df.columns if c.strip().lower() in ("date", "observation_date")),
        df.columns[0],
    )
    df = df.rename(columns={datecol: "date"})
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])
    # FRED writes "." for missing observations
    for c in df.columns:
        if c != "date":
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def main():
    os.makedirs(DATA, exist_ok=True)
    status, ok_groups = {}, 0

    for freq, mapping in FRED_GROUPS:
        ids = list(mapping.keys())
        try:
            df = fetch_group(ids, freq)
        except Exception as e:                       # noqa: BLE001
            # Fall back to one-at-a-time so a single dead series is isolated
            frames = []
            for sid in ids:
                try:
                    frames.append(fetch_group([sid], freq).set_index("date"))
                    status[sid] = "ok_individual"
                except Exception as e2:              # noqa: BLE001
                    status[sid] = f"FAILED: {e2}"
            if not frames:
                status[f"group_{freq}"] = f"FAILED: {e}"
                continue
            df = pd.concat(frames, axis=1).reset_index()

        present = [c for c in df.columns if c != "date"]
        for sid in ids:
            status.setdefault(
                sid,
                "ok" if sid in present and df[sid].notna().any() else "empty",
            )

        df = df.rename(columns={k: v for k, v in mapping.items() if k in df.columns})
        df = df.sort_values("date")
        out = os.path.join(DATA, f"fred_{freq}.csv")
        df.to_csv(out, index=False, date_format="%Y-%m-%d")
        ok_groups += 1
        print(f"[fred_{freq}] rows={len(df)} cols={len(df.columns) - 1} -> {out}")

    with open(os.path.join(DATA, "fetch_status.json"), "w") as f:
        json.dump({"fred": status, "fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ")},
                  f, indent=2)

    failed = [k for k, v in status.items() if str(v).startswith("FAILED")]
    if failed:
        print(f"WARN {len(failed)} series failed: {failed}", file=sys.stderr)
    if ok_groups == 0:
        print("FATAL no FRED group fetched", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
