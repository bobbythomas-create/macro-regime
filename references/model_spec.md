# The Indranil Guha model, formalised

Source: a 5-video set, transcripts plus NotebookLM summary tables.
Every threshold below is his. The gate state machine, the dispersion filter
and the regime score are not his: they are documented as additions in §4.

## 1. Layer A, the gate conditions

All three must hold before, in his framing, a US recession and the equity
crash that follows it can begin.

| Gate | Condition | Trigger | Source |
|---|---|---|---|
| A1 | RRP balance drains to zero | `RRPONTSYD` to ~0 | Video 1 |
| A2 | Fed begins cutting | first cut of the cycle | Video 1, 3 |
| A3 | Yield curve un-inverts | `T10Y3M` crosses back above 0 | Video 1, 5 |

Historical lag from the last gate to the Nifty top: 5 months (2007-08),
3 months (2019-20). n = 2.

## 2. Layer B, the live triggers

| Indicator | Series | De-risk | Re-risk | Crash band |
|---|---|---|---|---|
| CCC & lower OAS | `BAMLH0A3HYC` | rising through 9.7 | — | 9.7 to 10.0 |
| Broad HY OAS | `BAMLH0A0HYM2` | above 5.0 | below 3.5, better below 3.0 | 5.0 to 6.5 |
| MOVE | not on FRED | above 120 | below 100 | above 120 |
| US 10Y | `DGS10` | spiking while the Fed cuts | clear downtrend | — |

He also states that historically a US recession has followed only after broad
HY spreads exceeded 10%.

## 3. Layer C, the base rates, with n stated

- Inversions lasting over 500 days, n = 4 in 100 years: 1929 (Dow -89%),
  1972-73 (S&P -48%), 2006-07 (S&P -52%, Nifty -60%), 2022-24 (780 days,
  longest on record, outcome pending).
- Nifty rallies after inversion, n = 3: +109% over 17 months from Jul 2006,
  +13% over 8 months from May 2019, +29% and counting from Oct 2022.

**Transcript integrity.** The audio transcription garbles several figures,
rendering "+13%" as "+133%". The NotebookLM summary tables carry corrected
numbers and are the values used here. Do not quote the raw transcript for any
figure.

## 4. What this implementation adds, and why

### 4.1 Gate state machine
His three conditions are presented as lamps that latch on. In practice A2
reversed: a cutting cycle that began Sep 2024 turned into hikes during 2026.
A latched lamp cannot express that. Each gate therefore carries a state
(`ARMED` / `FIRED` / `UN_FIRED` / `RE_ARMING` / `RE_INVERTED`), the date it
last changed, days elapsed, and its distance to re-arming.

A3 re-arming is a level **and** momentum test: below 0.75 cushion **and** at
least 15bp of flattening over 21 sessions. A curve sitting quietly at +0.60 is
not a warning; one that has shed 29bp in a month on the way there is.

A1 fires only on a drain that follows real funding (a prior balance above
$250bn). Without that anchor the gate matches the pre-2021 era, when the
facility was near zero simply because nobody used it.

### 4.2 Dispersion filter
His model reads CCC spreads as an economy-wide recession proxy. When CCC is at
an extreme while BB and IG sit tight, the stress is one sector repricing its
own leverage. Run literally through 2026, his rules would have forced a
defensive posture through a large Nifty rally.

The filter counts how many higher rungs confirm (BB and IG at or above their
70th percentile) and weights CCC accordingly:

| Rungs confirming | Verdict | CCC weight |
|---|---|---|
| 0 | IDIOSYNCRATIC | 0.35 |
| 1 | SPREADING | 0.70 |
| 2 | SYSTEMIC | 1.00 |

CCC is discounted, never ignored. A reading at or above its 95th percentile
adds a risk floor whatever the filter says, because idiosyncratic stress can
become systemic.

### 4.3 Regime score
Weighted sum of the live triggers plus the A3 gate state and the net-liquidity
trend, mapped to a posture and a position-size multiplier.

| Score | Posture | Size |
|---|---|---|
| 70+ | DEFENSIVE | 40% |
| 45 to 69 | CAUTIOUS | 60% |
| 25 to 44 | NEUTRAL | 85% |
| under 25 | RISK ON | 100% |

Design rules: no component contributes a negative score. A calm vol reading
must not cancel a live credit signal, which is what let an early version print
RISK ON while CCC sat at the 99th percentile. A2 being reversed is recorded as
context and scored at zero.

**No probability is ever emitted.** With n = 2 for India, a percentage chance
of a crash would be false precision.

### 4.4 Net liquidity replaces RRP
The RRP is spent and rounds to zero, so it cannot carry new information. Net
liquidity (Fed assets minus TGA minus RRP) is the live successor; the RRP is
kept as an archived chart.

## 5. Known data constraints

| Constraint | Effect | Handling |
|---|---|---|
| FRED truncated `BAMLH0A3HYC` to 3 years in Apr 2026 | his 2000/2008/2015/2020 claims are unverifiable from the live series, and short-window percentiles overstate extremity | `recover_ccc.py` pulls a pre-truncation ALFRED vintage, else reconstructs from effective yield minus Treasury; the page carries the caveat |
| MOVE is ICE proprietary, not on FRED | no free full history guaranteed | scrape with fallback, plus an always-computable realised-vol proxy from `DGS10`, percentile-matched and labelled as a proxy |
| Breadth repo starts 2019-01-02 | no 2006-08 Nifty overlay | Stooq backfill, spliced below the cutoff only; breadth repo wins on overlap so the two dashboards never disagree |
| FRED and Stooq unreachable from the Claude sandbox | no fetching at render time | all fetching runs in GitHub Actions; the sandbox reads only committed files |
