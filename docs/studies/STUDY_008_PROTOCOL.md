# Study 008 — intraday momentum in gold (pre-registered, 2026-10-03 ~10:00 local, before any computation)

Motivation: Gao, Han, Li & Zhou (2018, JFE) "Market intraday momentum": the first half-hour return predicts the
last half-hour return (S&P 500 ETF); follow-ups report similar effects in futures. A short, once-a-day trade fits the
owner's "few disciplined trades, in and out" brief. Independent of the owner's scripts.

## Rules (COMEX gold regular session 08:20–13:30 ET; XAUUSD 1m HistData, NY-DST-verified)
* r1 = close(08:50) / close(prior day 13:30) − 1   (overnight + first half hour, as in the paper's first-half-hour return)
* r12 = close(13:00) / close(12:30) − 1             (second-to-last half hour)
* Primary signal: sign(r1). Variant B: sign(r1) only when sign(r12) agrees.
* Entry at 13:00 ET (open of the 13:00 minute) in the signal direction, exit at 13:30 ET close. 1 MGC, cost 0.35 pt.
* Variants: also with a protective stop of 10 pts (stop-first on 1m bars).
## Periods
DEVELOP 2016–2020 · VALIDATE 2021-01…2023-06 · HOLDOUT 2023-07…2026-09 (opened once, for the primary only unless a
variant passes DEVELOP and VALIDATE with mean > 0 and CI > 0 in DEVELOP).
## Baseline
Same days, random direction (seed 7); and always-long.
## Success
HOLDOUT mean $/trade > 0 with bootstrap CI > 0 and beats random. Paper only.
