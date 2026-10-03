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
