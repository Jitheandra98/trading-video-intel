> **2026-11-25 — results invalid, rerun needed (audit R1-B2).** A pandas-3 time-unit bug made the "last completed 1H / 4H candle" levels into ~41-day and ~167-day highs/lows; this study tested a different model from the registered one. Fixed in `models/key_level_sweep.py`; the verdict is not evidence about the stated model.

# Study 006 — report (owner's key-level sweep strategy as a trading model)

Protocol: `docs/studies/STUDY_006_PROTOCOL.md`. Model: `backend/tvie/models/key_level_sweep.py`. Run 2026-10-03.
Source: 52 s clip `vid_78403def6ffe4ae4` ("trading explained in 40 seconds"). 1 MGC, $4 round trip unless noted.

## Result in one line
**Not confirmed.** The model as stated (1m, NY open, any order-flow change) loses slightly in every period and is
indistinguishable from taking the same trades in a random direction. No variant passed DEVELOP + VALIDATE.

## Primary model (1m, NY 09:30–12:00, BOS | IFVG | 79% close)
| Period | Trades | Win rate | Mean R (95% CI) | Random-direction R | $/trade | $/window-day |
|---|---|---|---|---|---|---|
| DEVELOP 2016–2020 | 453 | 28.9% | −0.24 (−0.39…) | −0.24 | | −1.43 |
| VALIDATE 2021–2023H1 | 247 | | −0.26 | −0.29 | | |
| **HOLDOUT 2023H2–2026 (opened once)** | 326 (98/yr) | 29.8% | **−0.05 (−0.25…+0.17)** | −0.05 | +$2.97 | +$1.16 |

Holdout details at $4 cost: exits — 217 stop, 95 time stop (16:00 ET), 14 target; max drawdown $1,552; worst day −$308;
**P(lose half of a $2,000 account within a year) = 36%**, P(lose all) = 8%. At $2.50 cost: −0.01 R; at $6: −0.10 R.
Dollar results are slightly positive while R is negative because a few large-risk 2025 trades won (high volatility).

## Variants (DEVELOP / VALIDATE mean R)
All 16 variants are negative or ≈0 in at least one period; none beats random consistently. Best-looking cells
(5m NY BOS +0.00 / −0.15; 5m London fib +0.05 / −0.03; 1m London fib +0.04 / +0.09 on only ~100 trades) are noise-level.

## Why (from the trade log)
* The take-profit "previous key level" is usually far (holdout median 6.5 R; median stop 5.0 points = $50); only 4% of trades reach it, most end at the
  stop or the 16:00 time stop.
* After a level is swept, the order-flow change + PD-array retrace + close-out entry fires often, but the subsequent
  direction is a coin flip on gold.

## Interpretation choices that could matter (not tested here; each would be a new pre-registered study)
"Hourly/4H highs" as last completed candle; 79% read as retracement of the swept leg; same-candle push-out allowed;
target = nearest unswept opposite key level ≥ 1R; time stop 16:00 ET; ≤ 2 trades/day.
