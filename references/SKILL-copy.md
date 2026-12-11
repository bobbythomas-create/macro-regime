---
name: macro-regime
description: Render and interpret a US macro regime cockpit (credit spreads, liquidity, rates, bond volatility) read for Indian equity position sizing, from the formalised Indranil Guha model. Carries a gate state machine for his three exit conditions, a credit dispersion filter that separates sector-specific credit stress from a systemic default cycle, and a regime score mapped to a position-size multiplier that the market-breadth dashboard imports. ALWAYS use this skill when the user types /macro-regime, asks about the macro regime, credit spreads, CCC or junk bond spreads, the MOVE index, the yield curve or its inversion, the RRP or net liquidity, whether a US recession or crash signal has fired, how much equity exposure to carry, or asks to refresh, update or read the macro cockpit.
---

# Macro Regime Cockpit

Companion to `/market-breadth`. Breadth says **what** to trade; this says
**how much**. Never merge the two pages: they run on opposite schedules and
different decision horizons.

## Daily routine (tell the user this)

Nothing to run. GitHub Actions (`macro-daily.yml`) fires 02:30 UTC, which is
08:00 IST, Monday to Saturday, and commits to `data/`. The user types
`/macro-regime` any time after **09:00 IST**. Claude then refreshes, writes
the Claude note, renders, and **republishes the same private page**.

Morning on purpose: FRED publishes on the US close, so the IST morning run
sees the previous US session complete before the Indian market opens. The
breadth job is deliberately the mirror image, after the NSE close.

**Published dashboard (update this one, never create a second):**
`https://claude.ai/artifact/QRpBcjZ1u4FDG17wXrEwvy` (slug
`bdb91e03-5ed6-4e62-a19e-f3624b8fb52a`)

**Repo:** `bobbythomas-create/macro-regime`, public, main branch.

## Non-negotiable token rules

1. **Never** read `macro_history.csv` or `breadth_history.csv` into context.
   Scripts read them, not you.
2. Print only `posture`, `risk_score`, `size_multiplier`, `dispersion` and
   `drivers` from `regime.json`, plus the gate states. Never the whole panel.
3. If you must inspect data, use pandas in a script and print aggregates or
   `.tail(5)` only.
4. The 9.1 MB breadth cross-fetch happens in Actions, never here.

Budget: refresh, note, render and publish should cost well under 3,000 tokens.

## Mode: refresh and render (the default)

```bash
mkdir -p ~/mr/data ~/mr/scripts && cd ~/mr
B="https://raw.githubusercontent.com/bobbythomas-create/macro-regime/main"
for f in macro_history.csv nifty_slim.csv regime.json gates.json triggers.json \
         fetch_status.json move_status.json ccc_recovery_status.json; do
  curl -sfL "$B/data/$f" -o "data/$f" || echo "missing: $f"
done
curl -sL "$B/scripts/render.py" -o scripts/render.py
python3 -c "
import json;r=json.load(open('data/regime.json'));g=json.load(open('data/gates.json'))
print(r['asof'],r['posture'],r['risk_score'],r['size_multiplier'],r['dispersion'])
print(*r['drivers'],sep='\n')
print(*[f\"{x['id']} {x['state']} {x.get('value')}\" for x in g['gates']],sep='\n')"
```

`raw.githubusercontent.com` is reachable from the sandbox.
**`fred.stlouisfed.org` and `stooq.com` are NOT** (403 at the proxy), so never
try to fetch market data here; that runs in Actions.

### Freshness check before commenting
Compare `regime.json`'s `asof` with the last completed US session. If they
differ, say the file is stale and by how many sessions, write the note's
`asof` as the data date (never today's), and do not carry the last row
forward. Check `fetch_status.json` for failed series and say which.

### Write the Claude note
`/tmp/note.json` as `{"asof": "<data date>", "points": ["...", "..."]}`.
2 to 5 points, keyword style, judgement only. Good note points:

- Where the mechanical read is misleading, named plainly.
- Whether CCC stress is leaking up the ladder (BB then IG is the path).
- Curve momentum: bp of flattening and cushion left to re-inversion.
- Policy direction versus the gate logic, when they disagree.
- Corrections to a previous read. Own the error.

### Render and publish
```bash
python3 scripts/render.py --out /mnt/user-data/outputs/macro_cockpit.html --note /tmp/note.json
```
Then `get_artifact` on the published URL for the live `version`, and
`publish_files` with that `base_version`, `files` =
`[{"as":"index.html","path":"/mnt/user-data/outputs/macro_cockpit.html"}]`,
`label` = the data date.

## Known data constraints, verified in production

| Constraint | Effect | What to say |
|---|---|---|
| FRED truncated the **whole** ICE BofA OAS family (not just CCC) to a rolling 3-year window in Apr 2026 | percentiles are meaningless; IG at 0.95% ranks ~79th while historically tight | `evaluate.py` switches to absolute long-run levels below 10y history and sets `percentiles_trustworthy:false`. Say percentiles are suppressed and why |
| Stooq is blocked from the Actions runner | no MOVE history, no gold/silver/copper, no pre-2019 Nifty | MOVE level is real (quote page), history is the labelled proxy. Real points accumulate one per day |
| FRED posts `DFEDTARU` a day or two after an FOMC decision | gate A2 value and last-move date trail the news | Treat the announced decision as authoritative until the series catches up |
| Gate A1 fire date is approximate | RRP quarter-end spikes push it later than the true mid-2024 drain | A1 is a dead variable; the date is cosmetic, do not over-read it |

## Two models run side by side (option C)

`regime.json` carries BOTH. Always report both and the divergence.

| | Basis |
|---|---|
| `posture` / `risk_score` | the video model, his gates and triggers as stated |
| `evidence.posture` / `evidence.risk_score` | what survived testing: INR, US 10Y, VIX, CCC (drawdown only), net liquidity, all as 5-YEAR ROLLING percentiles |
| `divergence` | evidence minus video. The number worth watching |
| `data/scoreboard.csv` | both logged daily, so which reads the tape better becomes checkable |

Neither has an out-of-sample record. The evidence model is fitted to this
dataset. Say so every time; never present it as the right answer.

## What the testing actually found, state these plainly

| Finding | Number |
|---|---|
| CCC crossings of his 9.7% trigger since 1997 | 8, of which **1** preceded a recession within 12m |
| His 9.7% trigger vs CCC's 30-year median | 9.70 vs 9.47. It is the median, not an extreme |
| CCC partial correlation with Nifty, controlling for all else | **-0.03** (raw -0.31). Redundant once INR and VIX are known |
| Yield curve, his headline gate, drawdown lift | **+1pp** over a 28% base. Carries nothing |
| US 10Y top quintile, drawdown lift | 28% to **65%**. The strongest single flag, and his model ignores it |
| INR partial correlation with Nifty | **-0.29**, the only survivor |
| Credit ladder internal correlation | HY/BB +0.99, HY/B +0.99, CCC/HY +0.90. One factor, not five |
| Variance in 3 factors | 58% |

Lead/lag tested at weekly, monthly and quarterly, lags -26 to +26: everything
peaks at lag 0. **Nothing leads Nifty.** These are coincident gauges.

## Reading the output, and the traps

**The model's three gates all fired by Dec 2024 and the market did not crash.**
Do not present the gate panel as a live crash signal. A2 reversed when the Fed
resumed hiking in 2026. Report gate states as history plus a re-arm watch.

**The dispersion filter is the point.** CCC extreme while BB and IG sit tight
means one sector repricing its own leverage, not a default cycle. Run his
rules literally through 2026 and they force a defensive posture through a
large rally. Say `IDIOSYNCRATIC` plainly when that is what the filter reads,
and name what would change it: BB confirming first, then IG.

**Level bands on trending series sort by ERA, not regime.** "Low gold" means
1998. Anything scored must use the `_rpct` columns (5-year rolling
percentile), never a raw level or an expanding percentile.

**Superimposed charts cap at 3 series.** No categorical palette separates
more than three under colour-vision simulation. Past three, use stacked
panels, where each panel is single-series and colour carries no identity.

**Index-to-100 is unsafe for any series that crosses zero**, the curve above
all: it divides by the first value. Z-score or percentile instead.

**Never emit a probability.** n = 2 for India, 3 to 4 for the US. Posture and
size multiplier only.

**CCC history is truncated.** FRED cut `BAMLH0A3HYC` to a rolling 3-year
window in April 2026. If `ccc_recovery_status.json` shows recovery failed,
say that percentiles are computed on a short window and overstate extremity,
and that his "called the last 4 crashes" claim cannot be verified from the
live series.

**MOVE may be a proxy.** Check `move_status.json`. If the source reads
`proxy_dgs10_rv20`, say so: it is realised volatility of the 10-year yield,
percentile-matched to MOVE, not the index. His 100 and 120 lines do not apply
literally to it.

## Cross-link with market-breadth

`data/regime.json` is the contract. `market-breadth`'s `render.py` curls it
and prints the sizing band. If that band is missing from the breadth page,
the breadth repo has not been wired yet; say so rather than assuming the
macro read reached it.

## Output conventions

Dark theme. Every chart carries a crosshair that reads out values on hover.
No prose: tables, meters, keyword bullets. Compact, nothing overflows.
Chat reply after publishing: terse bullets, lead with posture and size, then
the 2 to 3 things that changed, then what would flip it.
