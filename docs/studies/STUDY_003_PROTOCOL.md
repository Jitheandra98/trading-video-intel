# Study 003 — "$100/day scalper": 1 MGC, $2,000 account, minutes-long trades (pre-registered)

Owner's goal (2026-10-01): one MGC contract, $2,000 live account, hold a few minutes, take profit and stop for the
day; happy with $100–200/day. This study measures whether any simple, explicit scalp plan achieves that on
history **after costs**, and how likely it is to destroy a $2,000 account. Written before any evaluation.

## Data and instrument
* XAUUSD 1-minute bars (HistData, NY-DST-verified, see RESEARCH_VALIDITY F10), **2016-01 … 2026-09**, read
  directly from the cached raw files.
* Instrument economics: **MGC**, $10 per $1.00 of gold price. Round-trip cost **0.40 points = $4.00**
  (≈ 1 tick spread/slippage each side + commission). Sensitivity: 0.25 and 0.60 points.
* Spot-vs-futures basis is ignored (intraday moves track closely; RESEARCH_VALIDITY F10).

## Trading window and mechanics (all variants)
* NY morning **08:30–11:30 ET** (signals only; open trades may finish after).
* One position at a time; at most **5 trades per day**.
* Stop and target are fixed at entry: stop = k × ATR(14, 1m), target = R × stop. Same-bar stop/target → loss.
  **Time stop: 15 minutes** (exit at the 15th bar's close).
* Daily rules: stop trading for the day once day P&L ≥ **daily target**, or ≤ **−daily loss limit**.

## Signals (decided at a 1m bar close; market entry at the next bar's open unless noted)
| ID | Signal |
|---|---|
| S0 | **Random baseline**: random minute in the window, random direction (seeded) — same rules as everything else |
| S1 | Breakout: close beyond the prior 15-minute high (long) / low (short) |
| S2 | Sweep-and-reclaim fade (ICT-style): high above the prior 15-min high but close back below → short; mirror long |
| S3 | First presented FVG (ICT): first 1m FVG created 09:30–10:00 ET; limit entry at the FVG edge on the first touch within 10 minutes, in the FVG's direction |
| S4 | Opening-range breakout: range 09:30–09:45 ET; first close beyond it after 09:45 → trade the break (once per day) |

## Variant grid
signal (S0–S4) × stop k ∈ {3, 5, 8} × target R ∈ {1, 1.5, 2} × daily loss limit ∈ {$100, $150, $200} ×
daily target ∈ {$100, $200} = **270 variants**.

## Periods
DEVELOP 2016-01 … 2020-12 · VALIDATE 2021-01 … 2023-06 · HOLDOUT 2023-07 … 2026-09 (opened once).
Trades belong to a period by exit time (purged).

## Metrics (per variant, per period)
Trades, trading days, mean and median **$ per day**, % of days reaching the daily target, % of days hitting the
daily loss limit, worst day, max drawdown ($), expectancy per trade ($ and R), and **risk of ruin**: block
bootstrap of whole weeks to simulate 252 trading days from $2,000 — probability of falling to ≤ $1,000 (half the
account) and to ≤ $0.

## Selection
DEVELOP: ≥ 300 trades; mean $/day > 0 with bootstrap 95% CI > 0; mean $/day must beat **S0 (random)** with the
same stop/target/limits. VALIDATE: ≥ 100 trades, mean $/day > 0, beats S0. Up to 5 finalists by
min(DEVELOP, VALIDATE) mean $/day → HOLDOUT once, costs 0.25/0.40/0.60. Benjamini–Hochberg (10%) across all 216
non-random variants on DEVELOP p-values.

## What counts as success
A variant is a **paper-trading candidate** only if HOLDOUT mean $/day > 0 with CI > 0 at 0.40-point costs, it
beats random, and its simulated 1-year probability of losing half the account is below 10%. Nothing here
authorises live trading; the next step for any survivor is ≥ 100 paper trades under the risk engine.

## Amendments
(none)
