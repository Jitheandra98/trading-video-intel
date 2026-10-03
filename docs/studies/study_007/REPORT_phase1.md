# Study 007 — phase 1 report: the owner's three flagship models on 14 years

Protocol: `docs/studies/STUDY_007_PROTOCOL.md`. Ports: `backend/tvie/models/owner_scripts.py`. Data XAUUSD 2012-01…2026-09.
Per-trade CSVs (with regime tags) in this folder; numbers below from `results.json`.

| Model (default inputs) | Trades | Mean R (95% CI) | Win | Long R | Short R | 2026 (owner's period) | 2012–2025 |
|---|---|---|---|---|---|---|---|
| OB REACT v1.0, 15m | 14,469 | −0.43 (−0.45…−0.41) | 41.5% | −0.44 | −0.42 | −0.06 (n 954) | −0.46 |
| Asian-Range Break v1.0, 5m | 1,362 | +0.02 (−0.03…+0.07) | 46.9% | −0.03 | **+0.08** | +0.40 (n 19) | +0.02 |
| Station Appointment A (STA-2.2), 30m | 285 | −0.06 (−0.21…+0.11) | 36.5% | +0.05 | −0.16 | −0.30 (n 11) | −0.06 |

## Why each one made (or seemed to make) money
**OB REACT — a real but tiny two-sided reaction, eaten by a fixed $1 cost.** Before costs the first touch of an
unmitigated order block returns **+0.038 R (CI +0.019…+0.057)**, positive in 12 of 15 years, longs (+0.03) and shorts
(+0.05) alike, with or without the daily trend. The script charges a fixed 1.0 point per trade and uses fixed-dollar zone
limits ($1–30). In 2014 the median stop was 1.65 points, so the cost was 0.59 R; in 2026 (gold ≈ $4,500) the median stop
is 8.7 points and the cost only 0.13 R. That, not a better market read, is why it looked good in 2026. With realistic
MGC costs (≈0.35 pt) it is about +0.02 R in 2026 and negative before. Two tracker quirks also flattered it: trades
whose zone broke while open were never counted, and the stop was not checked on the touch bar (on the owner's own
Jun 22–Jul 17 window: as coded +39 pts, honest −29 pts).

**Asian-Range Break — break-even over 14 years; shorts slightly better.** Shorts +0.08 R (CI −0.00…+0.17), longs −0.03.
Shorts in low-volatility days +0.15 R (CI +0.02…+0.30; one cell of many, not confirmed). 2026 had only 19 trades because the
40-point maximum Asian range excludes most 2026 days, so its +0.40 R is 19 trades.

**Station Appointment A — buys paid only with the trend.** BUY with daily uptrend **+0.34 R** (n 67, CI −0.04…+0.72),
BUY with positive 20-day momentum +0.37 R (n 61); BUY against the trend −0.27 R; SELLs lose in every regime (−0.15 to
−0.16 R). By year it alternates. 285 trades in 14 years is ~20/year — too few to judge any cell with confidence.

## Answer to "when did buys and sells pay, and why"
* The one consistent market behaviour in the owner's logic is the **order-block first-touch reaction**: small (+0.04 R
  gross), two-sided, present in almost every year. It is real; it is just thinner than one tick of costs on small zones.
* Buys made money when **gold was trending up** (Station A buys with the daily trend / positive 20-day momentum). 2025–2026
  was one of gold's strongest up-trends, which also lifts any long-biased discretionary trading.
* Sells made money mainly in the Asian-Range model and in OB first touches — never strongly.
* Results that look excellent over weeks (the owner's samples were 25 days to 8 months) are within the year-to-year swing
  seen here (e.g. Station A: −0.65 R in 2018, +0.44 R in 2025).

## Caveats
Station A port covers Appointment A only (no Pool/Reaction/Breaker, no kill-switch). Spot HistData vs the owner's
TradingView feed. The regime splits are descriptive (many cells), not confirmations.
