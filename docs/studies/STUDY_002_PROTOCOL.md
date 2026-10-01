# Study 002 — all hypotheses, pockets, ICT time models, 4H-zone model, automated search (pre-registered)

Written before any Study 002 evaluation. Study 001 (`docs/studies/study_001/REPORT.md`) used the same 5m
DEVELOP/VALIDATE data; its HOLDOUT was only touched by the pre-registered ML family.

## Data, periods, costs
* XAUUSD spot (HistData) at **5m, 15m, 1h**, 2012-01-02 … 2026-09-24. Datasets `mds_e3292077322341bc` (5m),
  `mds_807c90dc5b42445c` (15m), `mds_20f6bbbea9744144` (1h).
* Periods as Study 001: DEVELOP 2012–2020 · VALIDATE 2021-01 … 2023-06 · HOLDOUT 2023-07 … 2026-09.
* Instrument modelled: **MGC micro gold futures**. Round-trip cost **0.25 price points**; finalists re-checked
  at 0.15 and 0.40.
* Every trade: one position at a time, conservative same-bar handling, horizon 48 bars of the test timeframe.

## Components
**A. Every hypothesis generated from the videos** with a test spec (as stored in the DB), run on 5m / 15m / 1h
with cost 0.25. Same gates as E.

**B. Two pockets found in Study 001 DEVELOP data** (confirmatory — DEVELOP is NOT used for judging them):
B1 long after previous-day-low sweep, no confirmation, 2R. B2 short after swing buy-side sweep + displacement
≥ 1.6 ATR within 3 bars, sweep in NY AM, 2R. Confirmed if net expectancy > 0 with bootstrap CI > 0 on
VALIDATE+HOLDOUT combined, at 5m (and reported at 15m / 1h).

**C. ICT time models** (5m and 15m; 1h bars are too coarse for these windows):
C1 *First presented FVG*: the first FVG (either direction) created after 09:30 ET and before 10:00 ET each
day; trade in its direction on the first touch within 12 bars; stop = FVG far edge ∓ 0.1 ATR; 2R.
C2 *Silver bullet*: any FVG created 10:00–11:00 ET; same entry/stop/target; first touch within 6 bars.
Variants: with / without 1h-trend agreement. Same gates as E.

**D. 4H-zone model (Grade A from `research/zone_reactions_full_2026-09-30_run2/strategy.md`)**, 4H zones =
4H FVGs (STATION2 OB logic not available — documented limitation). 4H trend = sign(EMA100 − EMA100 10 bars
ago) on completed 4H bars; trade only with trend; zone intact (no close beyond far edge on the test
timeframe); first 3 arrivals; arrival = bar trades into the zone from outside; entry next open; stop = further
of far edge and touch extreme ± 0.25 ATR; skip if risk < 0.2 ATR; 2R; 48-bar time stop. Run on 5m, 15m, 1h.
Its original discovery period (Nov 2025 – Sep 2026) lies inside HOLDOUT, so **2012-01 … 2023-06 is its
independent test**: confirmed if net expectancy > 0 with bootstrap CI > 0 there; HOLDOUT reported too.

**E. Automated search**: the Study 001 grid (2,700 candidates per timeframe) on 5m / 15m / 1h, cost 0.25, plus a
**minimum stop of 1.0 ATR** (stop widened to the floor when structure is closer).
Gates — DEVELOP: trades ≥ 150 (5m, 15m) / ≥ 100 (1h); net expectancy ≥ +0.05R; bootstrap CI > 0; positive in
≥ 2 of 3 sub-blocks; no isolated displacement-threshold peak. VALIDATE: trades ≥ 50 (≥ 30 at 1h); net > 0.

## Finalists and HOLDOUT
All A/C/E candidates passing DEVELOP and VALIDATE are ranked by min(DEVELOP, VALIDATE) expectancy; the top 10
overall are frozen (hashed file) and evaluated **once** on HOLDOUT with costs 0.15 / 0.25 / 0.40 and a
geometry-matched random-entry baseline. A finalist is a **forward-test candidate** only if HOLDOUT net
expectancy > 0 with bootstrap CI > 0 **and** it survives Benjamini–Hochberg (10%) across the finalists.

## Multiple testing
Every candidate's DEVELOP one-sided p-value enters one Benjamini–Hochberg pass; the total number of tests is
reported. B and D are confirmatory tests of pre-specified rules and are reported separately.

## Amendments
**A1 (2026-10-01, before any Study 002 evaluation was run)** — correctness fixes from the owner's audit charter
(docs/CHARTER.md), no results seen:
1. *Purging*: a trade belongs to DEVELOP / VALIDATE only if its exit (not just its signal) falls inside the period;
   the 4H-zone independent window uses exit < 2023-07-01.
2. *Component A* uses only hypotheses whose rule compiles **faithfully** (operationalizer v2). Rules containing
   unsupported concepts (CISD, OTE, order blocks, negations, retracement without a detectable zone…) are blocked
   rather than silently approximated; consequent encroachment is implemented faithfully as a limit at the FVG 50%.
Study 001's results were computed without purging; its conclusions are unaffected in direction (no candidate came
close to the gates) but its numbers are not exactly reproducible under A1.
