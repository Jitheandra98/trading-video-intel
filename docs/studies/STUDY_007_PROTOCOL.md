# Study 007 — the owner's own TradingView models on 14 years (pre-registered)

Owner (2026-10-03): test every script; find when buys and when sells made money and why. Written before any result.

## Scope, phase 1 (the owner's three flagship models, ported line by line with default inputs)
| Model | Pine source | Chart | Owner's own evidence |
|---|---|---|---|
| OB REACT v1.0 | `OB_REACT_v1.pine` | XAUUSD 15m | 72 trades, Jun 22–Jul 17 2026, +$189, PF 1.6, both sides positive |
| MGC Asian-Range Break v1.0 | `MGC_AsianRangeBreak_HonestPnL_v1.pine` | 5m, UTC | 50-session study, ~65–68% follow-through |
| THE STATION APPOINTMENT STA-2.2, Appointment A | `station_audit/*.pine` | XAUUSD 30m | 5,174 bars Jan–Aug 2026: +0.28 R/trade, 73.7% win (n=38) |
Port: `backend/tvie/models/owner_scripts.py`. Deviations from the Pine trackers are reported, not hidden:
OB REACT's Pine tracker never counts a trade whose zone breaks while the trade is open, and never checks the stop on the
touch bar; the port manages both honestly and flags them. Asian-Range fills at the signal close as coded (next-open
variant also reported). Station A: Appointment A only (Pool/Reaction/Breaker profiles and the kill-switch not
ported); daily −1.5 R and weekly −6 R budgets kept.

## Data and economics
XAUUSD HistData 2012-01…2026-09 (NY-DST verified), 5m → 15m/30m by resampling. Costs as each script's defaults.
MGC $10 per point, 1 contract.

## Analysis (no parameter is changed; nothing is selected)
* Per model: trades, win rate, mean R, $ per trade, by year; **long vs short**; **2026 (the owner's calibration
  period) vs 2012–2025 (out of sample for the owner)**.
* Why buys/sells paid: split by regime known at the signal — daily trend (prior close vs daily EMA50), with/against
  that trend, 20-day return, daily-range volatility rank (terciles), session (UTC).
* Benchmark: same number of random-direction trades is not needed for fixed rules; instead each split is compared with
  the model's overall mean and with zero, with 95% bootstrap CIs.

## Phase 2
Automatic inventory of all 276 scripts → distinct signal models → ported in order of the owner's use (latest
versions first). Each port is appended here before it is run.

## Amendments
(none)
* **A1 (2026-10-03, before any phase-2 result):** owner's instruction — evaluate EVERY script with one fixed exit rule:
  stop 10 points ($10 in gold price) and take-profit 15 points from the entry. Scripts run unchanged in PineTS
  (open-source Pine runtime, `tools/pine_runner/`) on XAUUSD 15m (30m for Station/Constitution scripts), window
  2025-01-01…2026-09-25 (the owner's trading period plus the 8 months before it). Only drawing retention
  (`max_labels_count`) is raised so labels are not discarded. Entry signals = plotshape/plotchar titles naming
  buy/long/bull or sell/short/bear (exit/TP/SL/pre/radar/journal titles excluded) and labels whose first line says
  BUY/SELL. Entry at the next bar's open; exits simulated on 1-minute bars, stop first; one position at a time per
  script; cost 0.35 points per round trip (MGC ≈ $3.50). Break-even win rate = (10 + 0.35) / 25 = 41.4%.
  Scripts with errors or no detectable signals are listed, not dropped. Promising scripts are then re-run on
  2016–2024 as an out-of-sample check before any conclusion.
* **A2 (2026-10-03 ~05:00 local, before any exit-grid result is seen):** owner's scalping brief — risk ≤ $250 per trade
  on 1 MGC (stop ≤ 25 points), quick profits (~5 points = $50), stop to break-even once in profit, few disciplined trades.
  Exit grid applied to every script's entry signals (1-minute simulation, stop checked first, break-even stop active
  from the bar AFTER the trigger, cost 0.35 pt):
  stop ∈ {5, 10, 15, 25} pts · target ∈ {3, 5, 7.5, 10, 15} pts · break-even trigger ∈ {none, 3, 5} pts (< target) ·
  time stop ∈ {60, 240} min. One position at a time per script.
  **Selection is three-stage, no stage reuses the previous stage's data:**
  1. DEVELOP = entries in 2025-01-01…2025-12-31. A (script, exit) cell qualifies if n ≥ 60, net > 0, profit factor ≥ 1.2,
     bootstrap 95% CI of $/trade > 0, and ≥ 7 of 12 months positive. For each script keep at most its single best
     qualifying cell (by DEVELOP CI-low of $/trade) → candidates.
  2. VALIDATE = entries 2026-01-01…2026-09-25 with the frozen cell: n ≥ 30, net > 0, profit factor ≥ 1.1.
     Candidates and VALIDATE results are frozen (hashed) before stage 3.
  3. OUT-OF-SAMPLE = the script re-run unchanged in PineTS on 2016-01-01…2024-12-31, same frozen cell: net > 0,
     profit factor ≥ 1.1, ≥ 5 of 9 years positive.
  Only scripts passing all three are "WORKING". The final system combines them with one position at a time across the
  whole system, ≤ $250 risk per trade, daily loss stop −$250, and is a PAPER-trading candidate only.
  Everything else is classified NOT WORKING (with the stage it failed) or NOT TESTABLE (error / no signals).
