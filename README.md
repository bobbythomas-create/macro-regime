# macro-regime

US credit, liquidity and rates, read for Indian equity risk. Companion to
`market-breadth`: breadth says **what** to trade, this says **how much**.

## Daily routine

Nothing to run. GitHub Actions fires at 02:30 UTC (08:00 IST) Mon to Sat and
commits to `data/`. Type `/macro-regime` in Claude any time after **09:00 IST**
to refresh the published page.

Morning on purpose: FRED publishes on the US close, so an IST morning run sees
the previous US session complete, before the Indian market opens. The breadth
job is the mirror image, running after the NSE close.

## Cross-fetch, both directions

```
macro-regime                                   market-breadth
────────────                                   ──────────────
Actions 08:00 IST                              Actions 19:15 IST
 └ curl breadth_history.csv (9.1MB)   ◄──────── data/breadth_history.csv
   filter 1 universe, keep 6 cols
   write data/nifty_slim.csv (~96KB)
 └ write data/regime.json  ──────────────────►  render.py prints the
                                                position-sizing band
```

Both repos are public, so neither needs a token. **The 9.1 MB pull happens only
inside Actions.** The Claude sandbox and the published page read `nifty_slim.csv`
and nothing larger.

## Files

| Path | Role |
|---|---|
| `scripts/series_config.py` | every series, every threshold, every base rate, in one place |
| `scripts/fetch_fred.py` | 33 FRED series, no API key, grouped by frequency |
| `scripts/fetch_move.py` | MOVE with scrape fallbacks and a realised-vol proxy |
| `scripts/fetch_markets.py` | Stooq metals and FX, plus the Nifty cross-fetch and backfill |
| `scripts/recover_ccc.py` | pre-truncation CCC history via ALFRED or reconstruction |
| `scripts/compute.py` | merge to one daily panel, derive net liquidity, dispersion, percentiles |
| `scripts/evaluate.py` | gate state machine, dispersion filter, regime score |
| `scripts/render.py` | self-contained dark-theme HTML, 7 tabs |
| `references/model_spec.md` | the model formalised, with every addition flagged |

## Design rules this repo is held to

- Frequency groups are never mixed in one `fredgraph.csv` call: FRED silently
  aggregates a mixed request down to the lowest frequency present.
- Every fetch step is `continue-on-error`. A stale series beats no dashboard;
  `data/fetch_status.json` records what broke.
- Weekly and monthly series carry a companion `<name>_asof` column so the page
  can never imply a monthly figure is a fresh daily reading.
- Daily market series forward-fill at most 5 sessions, so a dead feed shows up
  rather than flatlining convincingly.
- No probability of a crash is computed anywhere. n = 2 for India.

## Reading the output

`data/regime.json` is the contract with the breadth repo:

```json
{ "posture": "NEUTRAL", "risk_score": 37.0, "size_multiplier": 0.85,
  "band": "Macro regime: NEUTRAL (37/100). Size longs at 85% of normal.",
  "dispersion": "IDIOSYNCRATIC", "drivers": [...] }
```
