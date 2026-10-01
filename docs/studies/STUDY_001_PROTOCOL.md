# Study 001 — ICT liquidity-sweep model on XAUUSD 5m (pre-registered)

Written **before** any candidate was evaluated. Changing these rules after seeing results invalidates the study;
any change must be logged in "Amendments" with the reason.

## Data
* XAUUSD spot, HistData 1-minute bid bars → 5m, 2012-01-02 … 2026-09-24 (dataset `mds_e3292077322341bc`).
  Timestamps verified against CME GC futures and a TradingView export (NY local time with DST → UTC).
* Secondary (cross-market sanity check only, not used for selection): NQ futures 1h (Yahoo), 2024-05 … 2026-10.

## Periods (by anchor time, UTC)
| Block | Range | Use |
|---|---|---|
| DEVELOP | 2012-01-01 … 2020-12-31 | generate & rank candidates |
| VALIDATE | 2021-01-01 … 2023-06-30 | confirm survivors, pick finalists |
| HOLDOUT | 2023-07-01 … 2026-09-24 | **opened once**, finalists only; results reported whatever they are |

## Costs
Round-trip cost **0.35 price points** per trade (spread + slippage + commission), charged in R on every trade.
Finalists are re-checked at 0.20 and 0.60.

## Candidate space (both directions, symmetric)
* Anchor: liquidity sweep (wick through, close back) of pool ∈ {swing, equal highs/lows, previous-day high/low,
  Asia range, previous session}. Long = sell-side sweep, short = buy-side sweep.
* Confirmation ∈ {none; displacement ≥ 0.8 / 1.2 / 1.6 ATR within 3 bars; displacement ≥ 1.2 ATR then FVG within
  2 bars (entry = first touch of that FVG); CHoCH within 12 bars}.
* Session at the sweep ∈ {any, asia, london, ny_am, ny_pm} (ET windows in docs/BACKTESTING.md).
* Higher-timeframe trend (1h EMA50 on completed 1h bars) ∈ {any, with trade, against trade}.
* Target ∈ {1.5R, 2R, 3R}; stop = sweep extreme ± 0.1 ATR; horizon 48 bars (4h); one open trade at a time.

## Selection rules
DEVELOP (all must hold): ≥ 150 trades; net expectancy ≥ +0.05R; bootstrap 95% CI of expectancy > 0;
positive net expectancy in ≥ 2 of the 3 sub-blocks 2012–14 / 2015–17 / 2018–20.
For displacement-threshold variants, the neighbouring threshold(s) of the same family must also be > 0
(no isolated peaks).

VALIDATE: ≥ 50 trades and net expectancy > 0. Finalists = top 5 by min(DEVELOP expectancy, VALIDATE expectancy).

Multiple testing: one-sided t-test of mean R > 0 on DEVELOP for every candidate; Benjamini–Hochberg at 10% FDR
reported. The number of candidates tested is reported with every result.

## ML filter (secondary)
Family: any sweep → displacement ≥ 0.8 ATR within 3 bars → next-open entry, 2R, both directions.
Features known at entry time only. Gradient-boosted trees trained on DEVELOP; probability threshold chosen on
VALIDATE (≥ 100 trades kept); evaluated once on HOLDOUT against the unfiltered family.

## What counts as a result
A finalist is a **forward-test candidate** only if HOLDOUT net expectancy > 0 with a bootstrap CI lower bound > 0.
Anything else is reported as not confirmed. No result here is a guarantee of future profit.

## Amendments
(none)
