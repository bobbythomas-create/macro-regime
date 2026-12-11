#!/usr/bin/env python3
"""Render the cockpit as one self-contained dark-theme HTML file.

Conventions this file is held to:
  - dark theme only
  - every chart carries a crosshair that reads out values on hover
  - no prose: tables, meters and keyword notes
  - compact, nothing overflows
  - no external assets, the published page cannot fetch anything
"""
import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

# Validated dark palette. Categorical slots pass all-pairs CVD at 3 slots;
# the blue ordinal ramp passes the monotone + step-gap gates.
PAL = {
    "s1": "#338ced", "s2": "#e76624", "s3": "#00a888",
    "s4": "#d28e05", "s5": "#e24d8b",
    "ord": ["#b6d5f8", "#84b9f3", "#519ced", "#257de0"],
    "good": "#0aac23", "warning": "#fbb315",
    "serious": "#f18a59", "critical": "#dc3c3d",
}
STATE_COLOR = {
    "FIRED": "warning", "UN_FIRED": "good", "RE_ARMING": "serious",
    "RE_INVERTED": "critical", "ARMED": "good", "UNKNOWN": "warning",
    "TRIPPED": "critical", "CLEAR": "good", "NO_DATA": "warning",
    "IDIOSYNCRATIC": "warning", "SPREADING": "serious",
    "SYSTEMIC": "critical", "CALM": "good",
    "RISK_ON": "good", "NEUTRAL": "warning",
    "CAUTIOUS": "serious", "DEFENSIVE": "critical",
}
STATE_ICON = {
    "FIRED": "●", "UN_FIRED": "↺", "RE_ARMING": "▲", "RE_INVERTED": "▼",
    "ARMED": "○", "TRIPPED": "▲", "CLEAR": "✓", "NO_DATA": "?",
    "UNKNOWN": "?", "IDIOSYNCRATIC": "◐", "SPREADING": "◑",
    "SYSTEMIC": "●", "CALM": "✓",
}


def series(df, col, start=None, weekly=False):
    """Extract [[epoch_days, value], ...] for the JS charts."""
    if col not in df.columns:
        return []
    d = df[["date", col]].dropna()
    if start:
        d = d[d["date"] >= start]
    if weekly:
        d = d.set_index("date").resample("W-FRI").last().dropna().reset_index()
    return [[int(r.date.timestamp() // 86400), round(float(getattr(r, col)), 4)]
            for r in d.itertuples()]


def bands(df, col="recession_flag", start=None, weekly=False):
    """NBER recession spans as [[from, to], ...] in epoch days."""
    if col not in df.columns:
        return []
    d = df[["date", col]].dropna()
    if start:
        d = d[d["date"] >= start]
    out, s = [], None
    for r in d.itertuples():
        f = float(getattr(r, col)) > 0.5
        if f and s is None:
            s = r.date
        elif not f and s is not None:
            out.append([int(s.timestamp() // 86400),
                        int(r.date.timestamp() // 86400)])
            s = None
    if s is not None:
        out.append([int(s.timestamp() // 86400),
                    int(d["date"].iloc[-1].timestamp() // 86400)])
    return out


def meter(label, value, threshold, unit="", invert=False, note="", span=None):
    """Distance-to-trigger bar. Fraction of the way to the threshold.

    invert=True means the trigger is crossing DOWN through the threshold, so
    the bar shows cushion consumed out of `span` rather than a ratio. A ratio
    is meaningless when the threshold is zero.
    """
    if value is None:
        return {"label": label, "pct": 0, "value": None, "threshold": threshold,
                "unit": unit, "state": "NO_DATA", "note": note}
    if invert:
        sp = span or 1.0
        used = max(0.0, min(1.0, 1 - (value - threshold) / sp))
        return {"label": label, "pct": round(used * 100, 1), "value": value,
                "threshold": threshold, "unit": unit,
                "state": "TRIPPED" if value <= threshold else "CLEAR",
                "note": note}
    if threshold in (None, 0):
        return {"label": label, "pct": 0, "value": value, "threshold": threshold,
                "unit": unit, "state": "NO_DATA", "note": note}
    pct = max(0.0, min(1.0, value / threshold)) * 100
    tripped = value >= threshold if not invert else value <= threshold
    return {"label": label, "pct": round(pct, 1), "value": value,
            "threshold": threshold, "unit": unit,
            "state": "TRIPPED" if tripped else "CLEAR", "note": note}


def main():
    out_path = (sys.argv[sys.argv.index("--out") + 1]
                if "--out" in sys.argv else
                "/mnt/user-data/outputs/macro_cockpit.html")
    note_path = (sys.argv[sys.argv.index("--note") + 1]
                 if "--note" in sys.argv else None)

    df = pd.read_csv(os.path.join(DATA, "macro_history.csv"),
                     parse_dates=["date"]).sort_values("date")

    def load(n):
        p = os.path.join(DATA, n)
        return json.load(open(p)) if os.path.exists(p) else {}

    gates, trigs, reg = load("gates.json"), load("triggers.json"), load("regime.json")
    mv_status = load("move_status.json")

    # Stooq is blocked from Actions, so MOVE history can be a single quote.
    # Fall back to the realised-vol proxy for the SHAPE, keep the real value
    # for the LEVEL, and label the chart for whichever is drawn.
    mv_real = int(df["move"].notna().sum()) if "move" in df.columns else 0
    use_proxy = mv_real < 250 and "move_proxy_raw" in df.columns
    anchors = (mv_status.get("proxy_anchors") or {})
    claude_note = json.load(open(note_path)) if note_path and os.path.exists(note_path) else {}
    last = df.iloc[-1]

    def g(c):
        v = last.get(c)
        return None if v is None or pd.isna(v) else float(v)

    S2Y = df["date"].max() - pd.Timedelta(days=730)

    payload = {
        "asof": reg.get("asof", str(df["date"].max().date())),
        "regime": reg, "gates": gates.get("gates", []),
        "triggers": trigs.get("triggers", []),
        "dispersion": trigs.get("dispersion", {}),
        "base_rates": gates.get("base_rates", {}),
        "note": claude_note,
        "meters": [
            meter("CCC & lower OAS", g("ccc_oas"), 9.7, "%",
                  note="danger band 9.7 to 10.0"),
            meter("Broad HY OAS", g("hy_oas"), 5.0, "%",
                  note="danger band 5.0 to 6.5, re-risk below 3.5"),
            meter("MOVE", g("move"), 120.0, "",
                  note="high above 100, danger above 120"),
            meter("10Y minus 3M", g("curve_10y_3m"), 0.0, "%", invert=True,
                  span=1.0,
                  note="bar = cushion consumed toward re-inversion, 100bp span"),
        ],
        "latest": {k: g(k) for k in (
            "ccc_oas", "hy_oas", "bb_oas", "b_oas", "ig_oas", "bbb_oas",
            "move", "move_proxy_raw", "curve_10y_3m", "curve_10y_2y",
            "ust_3m", "ust_2y", "ust_10y", "ust_30y", "ust_10y_real",
            "fed_funds_target_upper", "rrp", "net_liquidity_bn",
            "net_liquidity_13w_chg_bn", "vix", "gold", "silver",
            "gold_silver_ratio", "copper", "wti", "dxy_broad", "dxy_futures",
            "inr_per_usd", "nifty_close", "disp_ccc_bb", "disp_ccc_ig",
            "ratio_ccc_hy", "ccc_oas_pctile", "bb_oas_pctile", "ig_oas_pctile",
            "move_pctile", "curve_21d_chg_bp", "breakeven_10y")},
        "charts": {
            "ccc_long":   {"ccc": series(df, "ccc_oas", weekly=True)},
            "ccc_2y":     {"ccc": series(df, "ccc_oas", S2Y)},
            "ladder": {
                "ccc": series(df, "ccc_oas", S2Y), "b": series(df, "b_oas", S2Y),
                "bb": series(df, "bb_oas", S2Y), "ig": series(df, "ig_oas", S2Y),
            },
            "hy_long":    {"hy": series(df, "hy_oas", weekly=True)},
            "disp":       {"ccc_bb": series(df, "disp_ccc_bb", S2Y),
                           "ccc_ig": series(df, "disp_ccc_ig", S2Y)},
            "ratio":      {"r": series(df, "ratio_ccc_hy", weekly=True)},
            "curve":      {"c": series(df, "curve_10y_3m", weekly=True)},
            "curve_2y":   {"c": series(df, "curve_10y_3m", S2Y)},
            "move":       {"m": series(df, "move_proxy_raw" if use_proxy
                                        else "move", weekly=True)},
            "move_2y":    {"m": series(df, "move_proxy_raw" if use_proxy
                                        else "move", S2Y)},
            "rates":      {"y10": series(df, "ust_10y", S2Y),
                           "ffr": series(df, "fed_funds_target_upper", S2Y)},
            "netliq":     {"n": series(df, "net_liquidity_bn", weekly=True)},
            "rrp":        {"r": series(df, "rrp", weekly=True)},
            "nifty":      {"n": series(df, "nifty_close", weekly=True)},
            "vix":        {"v": series(df, "vix", S2Y)},
            "gold":       {"g": series(df, "gold", weekly=True)},
            "gsr":        {"r": series(df, "gold_silver_ratio", weekly=True)},
        },
        "recessions": bands(df, start=None, weekly=True),
        "move_meta": {
            "real_points": mv_real,
            "using_proxy": bool(use_proxy),
            "high_equiv": round(anchors.get("proxy_high_equiv"), 1)
                          if anchors.get("proxy_high_equiv") else 100.0,
            "danger_equiv": round(anchors.get("proxy_danger_equiv"), 1)
                            if anchors.get("proxy_danger_equiv") else 120.0,
            "attempts": (mv_status.get("attempts") or {}),
        },
        "palette": PAL,
        "state_color": STATE_COLOR, "state_icon": STATE_ICON,
    }

    html = TEMPLATE.replace("__PAYLOAD__", json.dumps(payload, default=str))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as f:
        f.write(html)
    kb = os.path.getsize(out_path) / 1024
    print(f"[render] {out_path}  {kb:.0f}KB  asof={payload['asof']}")
    print(f"[render] posture={reg.get('posture')} "
          f"score={reg.get('risk_score')} size={reg.get('size_multiplier')}")
    return 0


TEMPLATE = r'''<!DOCTYPE html>
<html lang="en" data-theme="dark"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Macro Regime Cockpit</title>
<style>
/* Terminal aesthetic: monospace throughout, square corners, hairline rules,
   tabular numerals, uppercase micro-labels. Colour carries state only. */
:root{
  --bg:#0c0d0e;--surface:#121415;--surface2:#171a1b;--raise:#1d2122;
  --line:#23282a;--line2:#303638;
  --tx:#e8eaea;--tx2:#9aa3a5;--tx3:#646d70;
  --s1:#338ced;--s2:#e76624;--s3:#00a888;--s4:#d28e05;--s5:#e24d8b;
  --o1:#b6d5f8;--o2:#84b9f3;--o3:#519ced;--o4:#257de0;
  --good:#0aac23;--warning:#fbb315;--serious:#f18a59;--critical:#dc3c3d;
  --mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,"Liberation Mono","DejaVu Sans Mono",monospace;
}
*{box-sizing:border-box;margin:0;padding:0}
html{-webkit-text-size-adjust:100%}
body{background:var(--bg);color:var(--tx);
  font:12.5px/1.5 var(--mono);font-variant-numeric:tabular-nums;
  -webkit-font-smoothing:antialiased;padding:0 0 44px;letter-spacing:-0.1px}
.wrap{max-width:1320px;margin:0 auto;padding:0 16px}

/* status bar */
.statusbar{display:flex;gap:0;align-items:stretch;border:1px solid var(--line);
  border-top:0;background:var(--surface);margin-bottom:0;flex-wrap:wrap}
.statusbar .cell{padding:7px 12px;border-right:1px solid var(--line);
  display:flex;gap:7px;align-items:baseline;white-space:nowrap}
.statusbar .cell:last-child{border-right:0;margin-left:auto}
.statusbar k{color:var(--tx3);font-size:10px;text-transform:uppercase;letter-spacing:.09em}
.statusbar v{font-weight:600;font-size:12.5px}

header{padding:15px 0 11px;display:flex;flex-wrap:wrap;gap:10px;
  align-items:baseline;justify-content:space-between}
h1{font-size:13.5px;font-weight:700;letter-spacing:.14em;text-transform:uppercase}
h1 span{color:var(--tx3);font-weight:400;font-size:11px;margin-left:10px;
  letter-spacing:.02em;text-transform:none}
.asof{font-size:11px;color:var(--tx3);letter-spacing:.04em}

nav{display:flex;gap:0;flex-wrap:wrap;border:1px solid var(--line);
  border-bottom:0;background:var(--surface);margin-top:12px}
nav button{background:none;border:0;border-right:1px solid var(--line);
  color:var(--tx3);font:600 11px/1 var(--mono);letter-spacing:.09em;
  text-transform:uppercase;padding:10px 14px;cursor:pointer;white-space:nowrap}
nav button:hover{color:var(--tx);background:var(--surface2)}
nav button[aria-selected=true]{color:var(--bg);background:var(--tx)}
#tabs{border:1px solid var(--line);border-top:0;padding:12px;background:var(--bg)}
.tab{display:none}.tab.on{display:block}

.band{display:flex;gap:11px;align-items:center;background:var(--surface);
  border:1px solid var(--line);border-left-width:3px;padding:10px 13px;margin-bottom:11px}
.band .pill{font:700 11px var(--mono);letter-spacing:.1em;padding:4px 9px;white-space:nowrap}
.band .txt{font-size:12px;color:var(--tx2)}
.band .txt b{color:var(--tx);font-weight:600}

.grid{display:grid;gap:9px;margin-bottom:11px;align-items:start}
.g2{grid-template-columns:repeat(auto-fit,minmax(310px,1fr))}
.g3{grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
.g4{grid-template-columns:repeat(auto-fit,minmax(168px,1fr))}
.card{background:var(--surface);border:1px solid var(--line);padding:10px 12px 11px;min-width:0}
.card h3{font-size:10px;font-weight:700;color:var(--tx3);text-transform:uppercase;
  letter-spacing:.12em;margin-bottom:9px;padding-bottom:7px;
  border-bottom:1px solid var(--line);display:flex;justify-content:space-between;
  gap:8px;align-items:baseline}
.card h3 em{font:400 10px var(--mono);color:var(--tx3);font-style:normal;
  text-transform:none;letter-spacing:.02em;opacity:.8}
.kpi{font:700 23px/1.05 var(--mono);letter-spacing:-.5px}
.kpi small{font:400 11px var(--mono);color:var(--tx3);margin-left:5px;letter-spacing:0}
.sub{font-size:10.5px;color:var(--tx3);margin-top:5px;letter-spacing:.02em}

table{width:100%;border-collapse:collapse;font-size:11.5px}
th,td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--line)}
th{font-size:9.5px;font-weight:700;color:var(--tx3);text-transform:uppercase;
  letter-spacing:.11em;white-space:nowrap}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
tbody tr:hover{background:var(--surface2)}
tr:last-child td{border-bottom:0}
.tag{display:inline-flex;align-items:center;gap:5px;font:700 9.5px var(--mono);
  letter-spacing:.09em;padding:3px 7px;white-space:nowrap}

.meter{margin-bottom:11px}
.meter:last-child{margin-bottom:0}
.meter .top{display:flex;justify-content:space-between;gap:8px;font-size:11px;
  margin-bottom:5px;align-items:baseline;color:var(--tx2)}
.meter .top b{font-weight:700;font-size:11.5px}
.track{height:6px;background:var(--surface2);border:1px solid var(--line);
  overflow:hidden;position:relative}
.fill{height:100%}
.mnote{font-size:9.5px;color:var(--tx3);margin-top:4px;letter-spacing:.02em}

.chart{position:relative;width:100%}
.chart svg{display:block;width:100%;height:auto;overflow:visible}
.cross{position:absolute;inset:0;pointer-events:none}
.tip{position:absolute;z-index:9;background:#000;border:1px solid var(--line2);
  padding:7px 9px;font:11px/1.55 var(--mono);color:var(--tx);pointer-events:none;
  white-space:nowrap;opacity:0;transition:opacity .07s;box-shadow:0 6px 20px rgba(0,0,0,.75)}
.tip.on{opacity:1}
.tip .d{color:var(--tx3);margin-bottom:4px;font-size:10px;letter-spacing:.06em}
.tip .r{display:flex;gap:9px;align-items:center;justify-content:space-between}
.tip .r u{width:8px;height:2.5px;text-decoration:none;flex:none}
.tip .r b{font-weight:700;margin-left:auto}
.lgd{display:flex;gap:13px;flex-wrap:wrap;font-size:10px;color:var(--tx2);
  margin-top:8px;letter-spacing:.04em}
.lgd span{display:inline-flex;align-items:center;gap:5px}
.lgd i{width:10px;height:2.5px;display:inline-block}

ul.k{list-style:none;font-size:11.5px}
ul.k li{padding:4px 0 4px 14px;position:relative;color:var(--tx2);line-height:1.55}
ul.k li:before{content:"\203A";position:absolute;left:2px;top:4px;color:var(--tx3)}
.warn{background:var(--surface);border:1px solid var(--line);
  border-left:3px solid var(--warning);padding:10px 12px;font-size:11.5px;
  margin-bottom:11px;color:var(--tx2);line-height:1.6}
.warn b{color:var(--tx);font-weight:700;letter-spacing:.04em}
footer{margin-top:16px;padding:11px 0 0;border-top:1px solid var(--line);
  font-size:9.5px;color:var(--tx3);line-height:1.8;letter-spacing:.02em}
@media(max-width:600px){
  body{font-size:12px}.kpi{font-size:19px}
  nav button{padding:9px 10px;font-size:10px}
  #tabs{padding:9px}.wrap{padding:0 10px}
}
</style></head><body>
<div class="wrap">
<header>
  <h1>Macro Regime Cockpit<span>US credit, liquidity and rates, read for Indian equity risk</span></h1>
  <div class="asof" id="asof"></div>
</header>
<div class="statusbar" id="statusbar"></div>
<nav id="nav"></nav>
<div id="tabs"></div>
<footer id="foot"></footer>
</div>
<script>
const D = __PAYLOAD__;
const MM = D.move_meta || {using_proxy:false,high_equiv:100,danger_equiv:120};
const PT = (D.dispersion||{}).percentiles_trustworthy !== false;
const $ = (t,a={},...k)=>{const e=document.createElement(t);
  for(const[p,v]of Object.entries(a)){if(p==="html")e.innerHTML=v;else if(p==="cls")e.className=v;else e.setAttribute(p,v)}
  k.flat().forEach(c=>c!=null&&e.append(c));return e};
const nf=(v,d=2)=>v==null||isNaN(v)?"—":Number(v).toLocaleString("en-IN",{minimumFractionDigits:d,maximumFractionDigits:d});
const n0=v=>nf(v,0);
const dstr=e=>new Date(e*86400000).toISOString().slice(0,10);
const cvar=n=>getComputedStyle(document.documentElement).getPropertyValue("--"+n).trim()||n;
const sc=s=>cvar(D.state_color[s]||"warning");
const si=s=>D.state_icon[s]||"";
const tag=s=>$("span",{cls:"tag",style:`color:${sc(s)};background:${sc(s)}1f`},si(s)+" "+String(s||"").replace(/_/g," "));

/* ---------- line chart with the mandatory crosshair readout ---------- */
function chart(host, specs, opt={}){
  const H=opt.h||150, PL=42, PR=opt.pr||10, PT=10, PB=20, W=1000;
  const all=specs.flatMap(s=>s.data);
  if(!all.length){host.append($("div",{cls:"sub"},"no data"));return}
  const xs=all.map(p=>p[0]), ys=all.map(p=>p[1]);
  let x0=Math.min(...xs), x1=Math.max(...xs);
  let y0=opt.y0!=null?opt.y0:Math.min(...ys), y1=opt.y1!=null?opt.y1:Math.max(...ys);
  (opt.bandsY||[]).forEach(b=>{y0=Math.min(y0,b.from);y1=Math.max(y1,b.to)});
  (opt.rules||[]).forEach(r=>{y0=Math.min(y0,r.y);y1=Math.max(y1,r.y)});
  const pad=(y1-y0)*0.08||1; y0-=pad; y1+=pad;
  const X=v=>PL+(v-x0)/((x1-x0)||1)*(W-PL-PR);
  const Y=v=>PT+(1-(v-y0)/((y1-y0)||1))*(H-PT-PB);
  const ns="http://www.w3.org/2000/svg";
  const mk=(t,a)=>{const e=document.createElementNS(ns,t);
    for(const[k,v]of Object.entries(a))e.setAttribute(k,v);return e};
  const svg=mk("svg",{viewBox:`0 0 ${W} ${H}`,preserveAspectRatio:"none",role:"img",
    style:`aspect-ratio:${W}/${H};height:auto`});

  (opt.recessions||[]).forEach(([a,b])=>{ if(b<x0||a>x1)return;
    svg.append(mk("rect",{x:X(Math.max(a,x0)),y:PT,width:Math.max(1,X(Math.min(b,x1))-X(Math.max(a,x0))),
      height:H-PT-PB,fill:"#ffffff",opacity:.055})) });
  (opt.bandsY||[]).forEach(b=>svg.append(mk("rect",{x:PL,y:Y(b.to),width:W-PL-PR,
    height:Math.max(1,Y(b.from)-Y(b.to)),fill:b.color||cvar("critical"),opacity:b.op||.12})));

  const ticks=4;
  for(let i=0;i<=ticks;i++){const v=y0+(y1-y0)*i/ticks, y=Y(v);
    svg.append(mk("line",{x1:PL,x2:W-PR,y1:y,y2:y,stroke:cvar("line"),"stroke-width":1}));
    const tl=mk("text",{x:PL-6,y:y+3.5,"text-anchor":"end",fill:cvar("tx3"),
      "font-size":10,"font-family":"ui-monospace,monospace"});
    tl.textContent=(opt.fmt||(x=>nf(x,1)))(v); svg.append(tl)}
  (opt.rules||[]).forEach(r=>{svg.append(mk("line",{x1:PL,x2:W-PR,y1:Y(r.y),y2:Y(r.y),
    stroke:r.color||cvar("critical"),"stroke-width":1.5,"stroke-dasharray":"5 4",opacity:.85}));
    if(r.label){const t=mk("text",{x:W-PR-2,y:Y(r.y)-4,"text-anchor":"end",fill:r.color||cvar("critical"),
      "font-size":9.5,"font-family":"ui-monospace,monospace"});t.textContent=r.label;svg.append(t)}});
  [x0,(x0+x1)/2,x1].forEach((v,i)=>{const t=mk("text",{x:X(v),y:H-5,
    "text-anchor":i==0?"start":i==2?"end":"middle",fill:cvar("tx3"),"font-size":10,
    "font-family":"ui-monospace,monospace"});t.textContent=dstr(v).slice(0,7);svg.append(t)});

  specs.forEach(s=>{ if(!s.data.length)return;
    const d=s.data.map((p,i)=>(i?"L":"M")+X(p[0]).toFixed(1)+" "+Y(p[1]).toFixed(1)).join(" ");
    if(s.area)svg.append(mk("path",{d:d+` L ${X(s.data.at(-1)[0])} ${Y(y0)} L ${X(s.data[0][0])} ${Y(y0)} Z`,
      fill:cvar(s.color),opacity:.1}));
    svg.append(mk("path",{d,fill:"none",stroke:cvar(s.color),"stroke-width":2,
      "stroke-linejoin":"round","stroke-linecap":"round"})) });

  /* Direct end labels: identity must never rest on color alone. */
  if(specs.length>1 && !opt.noEndLabels){
    const ends=specs.filter(s=>s.data.length)
      .map(s=>({n:s.name,c:s.color,x:X(s.data.at(-1)[0]),y:Y(s.data.at(-1)[1])}))
      .sort((a,b)=>a.y-b.y);
    for(let i=1;i<ends.length;i++)
      if(ends[i].y-ends[i-1].y<11) ends[i].y=ends[i-1].y+11;
    ends.forEach(e=>{const t=mk("text",{x:Math.min(e.x+6,W-2),y:e.y+3.5,
      "text-anchor":"end",fill:cvar(e.c),"font-size":10,"font-weight":600,
      "font-family":"ui-monospace,monospace","paint-order":"stroke",
      stroke:cvar("surface"),"stroke-width":3,"stroke-linejoin":"round"});
      t.textContent=e.n; svg.append(t)});
  }
  host.append(svg);
  /* crosshair: standing requirement, every chart, values read out on move */
  const ov=$("div",{cls:"cross"}), tip=$("div",{cls:"tip"});
  const vline=mk("line",{y1:PT,y2:H-PB,stroke:cvar("tx3"),"stroke-width":1,opacity:0});
  const dots=specs.map(s=>mk("circle",{r:4,fill:cvar(s.color),stroke:cvar("surface"),
    "stroke-width":2,opacity:0}));
  svg.append(vline); dots.forEach(d=>svg.append(d));
  host.append(ov,tip);
  const near=(data,t)=>{let b=null,bd=1e18;for(const p of data){const dd=Math.abs(p[0]-t);
    if(dd<bd){bd=dd;b=p}}return b};
  function move(ev){
    const r=host.getBoundingClientRect();
    const px=(ev.touches?ev.touches[0].clientX:ev.clientX)-r.left;
    const frac=(px/r.width*W-PL)/((W-PL-PR)||1);
    const t=x0+Math.max(0,Math.min(1,frac))*(x1-x0);
    const rows=[]; let xp=null;
    specs.forEach((s,i)=>{const p=s.data.length?near(s.data,t):null;
      if(!p){dots[i].setAttribute("opacity",0);return}
      xp=X(p[0]); dots[i].setAttribute("cx",xp); dots[i].setAttribute("cy",Y(p[1]));
      dots[i].setAttribute("opacity",1);
      rows.push({n:s.name,v:p[1],c:cvar(s.color),d:p[0]})});
    if(xp==null){leave();return}
    vline.setAttribute("x1",xp);vline.setAttribute("x2",xp);vline.setAttribute("opacity",.65);
    tip.innerHTML="";
    tip.append($("div",{cls:"d"},dstr(rows[0].d)));
    rows.forEach(o=>tip.append($("div",{cls:"r"},
      $("u",{style:`background:${o.c}`}),$("span",{},o.n),
      $("b",{},(opt.tfmt||(v=>nf(v,2)))(o.v)))));
    tip.classList.add("on");
    const tw=tip.offsetWidth||130, lx=xp/W*r.width;
    tip.style.left=Math.max(2,Math.min(r.width-tw-2,lx+12))+"px";
    tip.style.top="4px";
  }
  function leave(){vline.setAttribute("opacity",0);dots.forEach(d=>d.setAttribute("opacity",0));
    tip.classList.remove("on")}
  host.addEventListener("mousemove",move);host.addEventListener("mouseleave",leave);
  host.addEventListener("touchmove",e=>{move(e)},{passive:true});
  host.addEventListener("touchend",leave);
  if(specs.length>1||opt.legend){
    host.append($("div",{cls:"lgd"},specs.map(s=>$("span",{},
      $("i",{style:`background:${cvar(s.color)}`}),s.name))))}
}
function cardChart(title,sub,specs,opt){
  const c=$("div",{cls:"card"}); c.append($("h3",{},title,sub?$("em",{},sub):null));
  const h=$("div",{cls:"chart"}); c.append(h); chart(h,specs,opt); return c }
function kpi(title,val,sub,unit){
  return $("div",{cls:"card"},$("h3",{},title),
    $("div",{cls:"kpi"},val,unit?$("small",{},unit):null),sub?$("div",{cls:"sub"},sub):null)}
</script>
<script>
/* ---------------------------- tabs ---------------------------- */
const L=D.latest, C=D.charts, R=D.recessions, reg=D.regime||{};
document.getElementById("asof").textContent="DATA "+D.asof;
(function(){
  const p=reg.posture||"UNKNOWN", sb=document.getElementById("statusbar");
  const cells=[
    ["posture",String(p).replace("_"," "),sc(p)],
    ["score",(reg.risk_score??"--")+"/100",null],
    ["size",Math.round((reg.size_multiplier??1)*100)+"%",null],
    ["dispersion",reg.dispersion||"--",sc(reg.dispersion)],
    ["ccc",nf(L.ccc_oas,2)+"%",null],
    ["hy",nf(L.hy_oas,2)+"%",null],
    ["move",nf(L.move,1),null],
    ["10y-3m",nf(L.curve_10y_3m,2)+"%",null],
    ["nifty",n0(L.nifty_close),null]];
  cells.forEach(([k,v,col])=>sb.append($("div",{cls:"cell"},
    $("k",{},k),$("v",col?{style:`color:${col}`}:{},v))));
})();

function regimeBand(){
  const p=reg.posture||"UNKNOWN";
  return $("div",{cls:"band",style:`border-left-color:${sc(p)}`},
    $("span",{cls:"pill",style:`color:${sc(p)};background:${sc(p)}1f`},
      si(p)+" "+String(p).replace("_"," ")+" · "+(reg.risk_score??"—")+"/100"),
    $("span",{cls:"txt"},"Size longs at "+Math.round((reg.size_multiplier??1)*100)
      +"% of normal · credit dispersion "+(reg.dispersion||"—")))}

function meters(){
  const c=$("div",{cls:"card"});
  c.append($("h3",{},"Distance to trigger",$("em",{},"bar = share of threshold reached")));
  (D.meters||[]).forEach(m=>{
    const col=sc(m.state);
    c.append($("div",{cls:"meter"},
      $("div",{cls:"top"},$("span",{},m.label),
        $("b",{style:`color:${col}`},nf(m.value,2)+m.unit+" / "+nf(m.threshold,2)+m.unit)),
      $("div",{cls:"track"},$("div",{cls:"fill",style:`width:${m.pct}%;background:${col}`})),
      $("div",{cls:"mnote"},m.note)))});
  return c}

function gatesCard(){
  const c=$("div",{cls:"card"});
  c.append($("h3",{},"Gate archive",$("em",{},"his three conditions, with state and age")));
  const t=$("table",{},$("thead",{},$("tr",{},
    $("th",{},"Gate"),$("th",{},"State"),$("th",{cls:"n"},"Value"),
    $("th",{cls:"n"},"Fired"),$("th",{cls:"n"},"Days"))));
  const b=$("tbody");
  (D.gates||[]).forEach(g=>b.append($("tr",{},
    $("td",{},(g.id||"")+" "+(g.label||"")),
    $("td",{},tag(g.state)),
    $("td",{cls:"n"},nf(g.value,2)),
    $("td",{cls:"n"},g.fired_on||"—"),
    $("td",{cls:"n"},g.days_since??"—"))));
  t.append(b); c.append(t);
  c.append($("ul",{cls:"k"},(D.gates||[]).filter(g=>g.note)
    .map(g=>$("li",{},g.id+": "+g.note))));
  return c}

function dispCard(){
  const d=D.dispersion||{};
  const c=$("div",{cls:"card"});
  c.append($("h3",{},"Credit dispersion filter",$("em",{},"is CCC confirmed up the ladder?")));
  c.append($("div",{cls:"kpi",style:`color:${sc(d.verdict)}`},si(d.verdict)+" "+(d.verdict||"—")));
  c.append($("div",{cls:"sub"},"CCC weighted at "+nf(d.ccc_weight,2)
    +" · "+(d.rungs_confirming??0)+" of 2 rungs confirming"));
  const t=$("table",{style:"margin-top:9px"},$("thead",{},$("tr",{},
    $("th",{},"Rung"),$("th",{cls:"n"},"OAS %"),
    $("th",{cls:"n"},(D.dispersion||{}).percentiles_trustworthy===false?"Pctile":"Pctile"))));
  const b=$("tbody");
  [["CCC & lower","ccc_oas","ccc_oas_pctile"],["BB","bb_oas","bb_oas_pctile"],
   ["IG","ig_oas","ig_oas_pctile"]].forEach(([n,v,p])=>b.append($("tr",{},
    $("td",{},n),$("td",{cls:"n"},nf(L[v],2)),
    $("td",{cls:"n"},d.percentiles_trustworthy===false?"n/a":nf(L[p],0)))));
  t.append(b); c.append(t);
  c.append($("div",{cls:"mnote",style:"margin-top:7px"},d.note||""));
  return c}

const TABS={
"Cockpit":()=>{const f=document.createDocumentFragment();
  f.append(regimeBand());
  if((D.note||{}).points?.length) f.append($("div",{cls:"warn"},
    $("b",{},"Claude note · "+(D.note.asof||D.asof)+" "),
    $("ul",{cls:"k"},D.note.points.map(p=>$("li",{},p)))));
  f.append($("div",{cls:"grid g4"},
    kpi("CCC & lower","​"+nf(L.ccc_oas,2),
      PT?"pctile "+nf(L.ccc_oas_pctile,0):"vs 9.7 danger \u00b7 pctile n/a","%"),
    kpi("Broad HY",nf(L.hy_oas,2),"re-risk below 3.50","%"),
    kpi("MOVE",nf(L.move,1),"danger above 120",""),
    kpi("10Y − 3M",nf(L.curve_10y_3m,2),nf(L.curve_21d_chg_bp,0)+"bp over 21d","%")));
  f.append($("div",{cls:"grid g2"},meters(),dispCard()));
  if((D.dispersion||{}).percentiles_trustworthy===false)
    f.append($("div",{cls:"warn"},$("b",{},"Percentiles are suppressed. "),
      "FRED truncated the whole ICE BofA OAS family to a rolling 3-year window in "
      +"April 2026, so only "+(D.dispersion.history_years)+"y of credit history is "
      +"available. On that window investment grade at "+nf(L.ig_oas,2)+"% ranks near "
      +"its 79th percentile while being historically tight. Rungs are therefore judged "
      +"against long-run reference levels, not percentiles, and the extremity floor is "
      +"switched off."));
  f.append($("div",{cls:"warn"},$("b",{},"Policy rate lag. "),
    "FRED posts the fed funds target with a short lag after an FOMC decision, "
    +"so the gate A2 value and its last-move date can trail the announcement by "
    +"a day or two. Treat the decision date in the news as authoritative over "
    +"this tile until the series catches up."));
  f.append($("div",{cls:"grid g2"},gatesCard(),
    cardChart("CCC & lower OAS, 2y","daily",[{name:"CCC",data:C.ccc_2y.ccc,color:"o1",area:1}],
      {h:185,rules:[{y:9.7,label:"9.7 danger",color:"critical"},{y:10,color:"critical"}],
       bandsY:[{from:9.7,to:10,color:"#dc3c3d",op:.2}]})));
  f.append($("div",{cls:"grid g2"},
    kpi("Net liquidity","$"+n0(L.net_liquidity_bn)+"bn",
      "13w change $"+n0(L.net_liquidity_13w_chg_bn)+"bn"),
    kpi("Nifty 50",n0(L.nifty_close),"cross-fetched from the breadth repo")));
  return f},

"Credit":()=>{const f=document.createDocumentFragment();
  f.append($("div",{cls:"grid g4"},
    kpi("CCC & lower",nf(L.ccc_oas,2),"danger 9.7 to 10.0","%"),
    kpi("Single-B",nf(L.b_oas,2),"","%"),
    kpi("BB",nf(L.bb_oas,2),PT?"pctile "+nf(L.bb_oas_pctile,0):"3.2 normal","%"),
    kpi("IG",nf(L.ig_oas,2),PT?"pctile "+nf(L.ig_oas_pctile,0):"1.5 normal","%")));
  f.append($("div",{cls:"grid g2"},
    cardChart("CCC & lower OAS, full history","weekly · shaded = NBER recession",
      [{name:"CCC",data:C.ccc_long.ccc,color:"o1"}],
      {h:175,recessions:R,rules:[{y:9.7,label:"9.7 danger",color:"critical"}]}),
    cardChart("Broad HY OAS, full history","weekly · shaded = NBER recession",
      [{name:"HY",data:C.hy_long.hy,color:"s2"}],
      {h:175,recessions:R,rules:[{y:5,label:"5.0 danger",color:"critical"},
        {y:3.5,label:"3.5 re-risk",color:"good"}]})));
  f.append($("div",{cls:"grid"},
    cardChart("Rating ladder, 2y","daily · lightest = riskiest rung",
      [{name:"CCC & lower",data:C.ladder.ccc,color:"o1"},
       {name:"Single-B",data:C.ladder.b,color:"o2"},
       {name:"BB",data:C.ladder.bb,color:"o3"},
       {name:"IG",data:C.ladder.ig,color:"o4"}],{h:200,pr:88})));
  f.append($("div",{cls:"warn"},$("b",{},"History caveat. "),
    "FRED truncated BAMLH0A3HYC to a rolling 3-year window in April 2026. Any CCC "
    +"observation before that window is recovered data, not FRED's live series. "
    +"Percentiles computed on a short window overstate how extreme a reading is."));
  return f},

"Dispersion":()=>{const f=document.createDocumentFragment();
  f.append($("div",{cls:"band",style:`border-left-color:${sc((D.dispersion||{}).verdict)}`},
    $("span",{cls:"pill",style:`color:${sc((D.dispersion||{}).verdict)};background:${sc((D.dispersion||{}).verdict)}1f`},
      si((D.dispersion||{}).verdict)+" "+((D.dispersion||{}).verdict||"")),
    $("span",{cls:"txt"},(D.dispersion||{}).note||"")));
  f.append($("div",{cls:"grid g3"},
    kpi("CCC − BB",nf(L.disp_ccc_bb,2),"spread between rungs","pp"),
    kpi("CCC − IG",nf(L.disp_ccc_ig,2),"spread to investment grade","pp"),
    kpi("CCC / HY",nf(L.ratio_ccc_hy,2),"ratio, not a spread","x")));
  f.append($("div",{cls:"grid g2"},
    cardChart("Dispersion, 2y","daily",
      [{name:"CCC − BB",data:C.disp.ccc_bb,color:"s1"},
       {name:"CCC − IG",data:C.disp.ccc_ig,color:"s2"}],{h:185}),
    cardChart("CCC / HY ratio, full history","weekly · shaded = NBER recession",
      [{name:"CCC/HY",data:C.ratio.r,color:"s3"}],{h:185,recessions:R})));
  f.append($("div",{cls:"card"},$("h3",{},"Why this tab exists"),
    $("ul",{cls:"k"},[
      "His model reads CCC as an economy-wide recession proxy",
      "CCC extreme + BB and IG tight = one sector repricing its own leverage",
      "Run literally, his rules would have gone defensive through a large rally",
      "The filter discounts an unconfirmed CCC signal rather than obeying or ignoring it",
      "Watch for stress leaking up the ladder: BB then IG is the confirmation path"
    ].map(t=>$("li",{},t)))));
  return f},

"Rates & Vol":()=>{const f=document.createDocumentFragment();
  f.append($("div",{cls:"grid g4"},
    kpi("Fed funds upper",nf(L.fed_funds_target_upper,2),"","%"),
    kpi("US 10Y",nf(L.ust_10y,2),"real "+nf(L.ust_10y_real,2)+"%","%"),
    kpi("MOVE",nf(L.move,1),"high 100 · danger 120",""),
    kpi("VIX",nf(L.vix,1),"","")));
  f.append($("div",{cls:"grid g2"},
    cardChart("10Y minus 3M, full history","weekly · shaded = NBER recession",
      [{name:"10Y − 3M",data:C.curve.c,color:"s1"}],
      {h:175,recessions:R,rules:[{y:0,label:"inversion",color:"critical"}]}),
    cardChart("10Y minus 3M, 2y","daily",
      [{name:"10Y − 3M",data:C.curve_2y.c,color:"s1"}],
      {h:175,rules:[{y:0,label:"inversion",color:"critical"},
        {y:.75,label:"0.75 re-arm band",color:"serious"}]})));
  if(MM.using_proxy) f.append($("div",{cls:"warn"},$("b",{},"MOVE history is a proxy. "),
    "Only "+MM.real_points+" real MOVE observation(s) were retrievable: ICE licenses the "
    +"index and the free source is blocked from the build runner. The current value "
    +"is real; the history line is 20-day annualised realised volatility of the 10-year "
    +"yield, percentile-matched so "+MM.high_equiv+" stands in for 100 and "
    +MM.danger_equiv+" for 120. His literal 100 and 120 lines do not apply to it. "
    +"Real observations accumulate one per day from here."));
  f.append($("div",{cls:"grid g2"},
    cardChart("MOVE, full history","weekly · shaded = NBER recession",
      [{name:"MOVE",data:C.move.m,color:"s4"}],
      {h:175,recessions:R,rules:[{y:120,label:"120 danger",color:"critical"},
        {y:100,label:"100 high",color:"warning"}]}),
    cardChart("Policy rate vs 10Y, 2y","daily · his divergence test",
      [{name:"US 10Y",data:C.rates.y10,color:"s1"},
       {name:"Fed funds upper",data:C.rates.ffr,color:"s2"}],{h:175,pr:110})));
  return f},

"Liquidity":()=>{const f=document.createDocumentFragment();
  f.append($("div",{cls:"grid g3"},
    kpi("Net liquidity","$"+n0(L.net_liquidity_bn)+"bn","assets − TGA − RRP"),
    kpi("13w change","$"+n0(L.net_liquidity_13w_chg_bn)+"bn","negative = draining"),
    kpi("RRP","$"+nf(L.rrp,1)+"bn","gate A1, spent")));
  f.append($("div",{cls:"grid g2"},
    cardChart("Net liquidity","weekly · $bn",
      [{name:"Net liquidity",data:C.netliq.n,color:"s3",area:1}],{h:180,fmt:v=>n0(v)}),
    cardChart("RRP balance","weekly · $bn · the dead variable",
      [{name:"RRP",data:C.rrp.r,color:"s5",area:1}],{h:180,fmt:v=>n0(v)})));
  f.append($("div",{cls:"card"},$("h3",{},"Why RRP was replaced"),
    $("ul",{cls:"k"},[
      "Peaked $2.37tn early 2023, drained through mid-2024, now rounding to zero",
      "A spent facility cannot carry new information, so it is archived not plotted as a gauge",
      "Net liquidity is the honest successor: Fed assets minus TGA minus RRP",
      "QT run rate and reserve levels decide the marginal dollar now, not the RRP"
    ].map(t=>$("li",{},t)))));
  return f},

"Nifty overlay":()=>{const f=document.createDocumentFragment();
  f.append($("div",{cls:"grid g3"},
    kpi("Nifty 50",n0(L.nifty_close),"from the breadth repo"),
    kpi("INR per USD",nf(L.inr_per_usd,2),""),
    kpi("DXY",nf(L.dxy_broad,2),"broad index")));
  f.append($("div",{cls:"grid"},
    cardChart("Nifty 50","weekly · shaded = NBER US recession",
      [{name:"Nifty",data:C.nifty.n,color:"s1",area:1}],{h:230,recessions:R,fmt:v=>n0(v)})));
  f.append($("div",{cls:"grid g2"},
    cardChart("Gold","weekly · USD/oz",[{name:"Gold",data:C.gold.g,color:"s4"}],
      {h:160,fmt:v=>n0(v)}),
    cardChart("Gold / silver ratio","weekly",[{name:"GSR",data:C.gsr.r,color:"s5"}],{h:160})));
  f.append($("div",{cls:"warn"},$("b",{},"Coverage. "),
    "The breadth repo starts 2019-01-02, so it carries the 2019-20 cycle in full. "
    +"Pre-2019 Nifty is Stooq backfill, used only for the 2006-08 overlay."));
  return f},

"Base rates":()=>{const f=document.createDocumentFragment();
  const br=D.base_rates||{};
  f.append($("div",{cls:"warn"},$("b",{},"Read this tab first. "),
    "Every threshold on this dashboard rests on a handful of observations. "
    +"n is 2 for India and 3 to 4 for the US. These are directional priors, "
    +"not statistics, and no probability of a crash is computed anywhere here."));
  Object.entries(br).forEach(([k,v])=>{
    const c=$("div",{cls:"card"});
    c.append($("h3",{},k.replace(/_/g," "),$("em",{},"n = "+(v.n??"?"))));
    const keys=v.cases?.length?Object.keys(v.cases[0]):[];
    const t=$("table",{},$("thead",{},$("tr",{},keys.map(h=>
      $("th",{cls:typeof v.cases[0][h]==="number"?"n":""},h.replace(/_/g," "))))));
    const b=$("tbody");
    (v.cases||[]).forEach(cs=>b.append($("tr",{},keys.map(h=>
      $("td",{cls:typeof cs[h]==="number"?"n":""},cs[h]==null?"—":String(cs[h]))))));
    t.append(b); c.append(t);
    if(v.caveat)c.append($("div",{cls:"mnote",style:"margin-top:7px"},"Caveat: "+v.caveat));
    f.append($("div",{cls:"grid"},c))});
  const dr=$("div",{cls:"card"});
  dr.append($("h3",{},"Current regime drivers",$("em",{},"what moved the score")));
  dr.append($("ul",{cls:"k"},(reg.drivers||[]).map(t=>$("li",{},t))));
  if(reg.caveat)dr.append($("div",{cls:"mnote",style:"margin-top:7px"},reg.caveat));
  f.append($("div",{cls:"grid"},dr));
  return f}
};

const nav=document.getElementById("nav"), host=document.getElementById("tabs");
Object.keys(TABS).forEach((name,i)=>{
  const b=$("button",{role:"tab","aria-selected":i===0?"true":"false"},name);
  const d=$("div",{cls:"tab"+(i===0?" on":"")});
  let built=false;
  const build=()=>{if(!built){d.append(TABS[name]());built=true}};
  if(i===0)build();
  b.onclick=()=>{build();
    [...nav.children].forEach(x=>x.setAttribute("aria-selected","false"));
    b.setAttribute("aria-selected","true");
    [...host.children].forEach(x=>x.classList.remove("on"));
    d.classList.add("on")};
  nav.append(b); host.append(d)});

document.getElementById("foot").innerHTML=
  "Sources: FRED (rates, credit OAS, liquidity, VIX, FX, oil), pulled daily · "
  +"TradingView exports as seed history (MOVE 2002, CCC/IG 1997, BB 2004, gold/silver/copper/DXY/Nifty 1996+) · "
  +"bobbythomas-create/market-breadth (Nifty, cross-fetched daily). "
  +"Model formalised from the Indranil Guha video set; thresholds are his, "
  +"the dispersion filter and gate state machine are not.<br>"
  +"Research and scenario analysis for personal use. Not investment advice, "
  +"not a forecast, no probability of a crash implied. Data as of "+D.asof+".";
</script></body></html>'''


if __name__ == "__main__":
    sys.exit(main())
