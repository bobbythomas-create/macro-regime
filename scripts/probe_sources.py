#!/usr/bin/env python3
"""One-off: which market-data sources are reachable from the Actions runner?

Stooq is blocked there, which cost us MOVE history, metals and pre-2019
Nifty. Rather than guess at a replacement, test the candidates and report.
"""
import io
import json
import sys
import time
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120 Safari/537.36"}


def probe(name, url, check):
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=45) as r:
            raw = r.read()
        ok, detail = check(raw)
        return {"source": name, "ok": ok, "detail": detail,
                "bytes": len(raw), "secs": round(time.time() - t0, 1)}
    except Exception as e:                            # noqa: BLE001
        return {"source": name, "ok": False,
                "detail": f"{type(e).__name__}: {str(e)[:110]}",
                "secs": round(time.time() - t0, 1)}


def yahoo_check(raw):
    d = json.loads(raw)
    res = (d.get("chart") or {}).get("result") or []
    if not res:
        return False, "no result"
    ts = res[0].get("timestamp") or []
    q = ((res[0].get("indicators") or {}).get("quote") or [{}])[0]
    cl = [c for c in (q.get("close") or []) if c is not None]
    if not ts:
        return False, "no timestamps"
    first = time.strftime("%Y-%m-%d", time.gmtime(ts[0]))
    last = time.strftime("%Y-%m-%d", time.gmtime(ts[-1]))
    return True, f"{len(cl)} closes, {first} to {last}, last={cl[-1] if cl else '?'}"


def csv_check(raw):
    import pandas as pd
    df = pd.read_csv(io.BytesIO(raw))
    if df.shape[1] < 2 or len(df) < 20:
        return False, f"shape {df.shape}"
    return True, f"{len(df)} rows, cols={list(df.columns)[:4]}"


Y = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range=max&interval=1d"
Y2 = "https://query2.finance.yahoo.com/v8/finance/chart/{}?range=max&interval=1d"

TESTS = [
    ("yahoo1 ^MOVE",   Y.format("%5EMOVE"),   yahoo_check),
    ("yahoo2 ^MOVE",   Y2.format("%5EMOVE"),  yahoo_check),
    ("yahoo GC=F gold", Y.format("GC%3DF"),   yahoo_check),
    ("yahoo SI=F silver", Y.format("SI%3DF"), yahoo_check),
    ("yahoo HG=F copper", Y.format("HG%3DF"), yahoo_check),
    ("yahoo DX-Y.NYB", Y.format("DX-Y.NYB"),  yahoo_check),
    ("yahoo ^NSEI nifty", Y.format("%5ENSEI"), yahoo_check),
    ("stooq ^move",    "https://stooq.com/q/d/l/?s=%5Emove&i=d", csv_check),
    ("stooq xauusd",   "https://stooq.com/q/d/l/?s=xauusd&i=d",  csv_check),
    ("fredgraph T10Y3M",
     "https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y3M", csv_check),
    ("alfredgraph CCC full",
     "https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=BAMLH0A3HYC"
     "&vintage_date=2026-03-01&cosd=1996-12-31", csv_check),
    ("lbma gold json",
     "https://prices.lbma.org.uk/json/gold_pm.json",
     lambda r: (True, f"{len(json.loads(r))} rows")),
]

if __name__ == "__main__":
    out = [probe(*t) for t in TESTS]
    print(f"{'SOURCE':22} {'OK':3} {'SECS':>5}  DETAIL")
    for r in out:
        print(f"{r['source']:22} {'YES' if r['ok'] else 'no ':3} "
              f"{r['secs']:>5}  {r['detail']}")
    json.dump(out, open("data/source_probe.json", "w"), indent=2)
    sys.exit(0)
