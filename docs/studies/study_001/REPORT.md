# Study 001 — results (ICT liquidity-sweep models, XAUUSD 5m, 2012–2026)

Protocol: [../STUDY_001_PROTOCOL.md](../STUDY_001_PROTOCOL.md) (committed before any evaluation, `d9d7350`).
Data: 1,035,986 five-minute bars, 2012-01-02 … 2026-09-24. Cost 0.35 points round trip.

## Outcome: no candidate qualified

| Stage | Count |
|---|---|
| Candidates tested | 2,700 |
| ≥ 150 DEVELOP trades | 669 |
| Net expectancy > 0 on DEVELOP | 6 (best +0.046R, CI −0.13…+0.22) |
| Net expectancy ≥ 0.05R | 0 |
| Bootstrap CI > 0 | 0 |
| Significant after Benjamini–Hochberg (10% FDR) | 0 |
| Passed DEVELOP → VALIDATE | 0 |
| Finalists taken to HOLDOUT | 0 — holdout not opened by the rule screen |

Median net expectancy of candidates with ≥150 trades: **−0.42R**.

## Why: no gross edge, and costs dominate small stops

| Pattern (DEVELOP) | Trades | Gross R | Net R | Median stop |
|---|---|---|---|---|
| Swing sweep → displacement ≥1.2 ATR, long | 2,103 | +0.011 | −1.056 | 1.58 pts |
| Swing sweep → displacement ≥1.2 ATR, short | 2,087 | +0.016 | −0.312 | 1.62 pts |
| Sweep → displacement → FVG first touch, long | 1,031 | +0.010 | −0.440 | 1.31 pts |
| Sweep → CHoCH with 1h trend, long | 1,787 | +0.005 | −0.232 | 1.95 pts |
| Previous-day-low sweep, long | 436 | **+0.127** | −0.305 | 1.20 pts |
| Swing sweep → displacement ≥1.6 ATR, NY AM, short | 279 | **+0.206** | +0.046 | 2.63 pts |

The core sweep → displacement / FVG / CHoCH patterns are statistically indistinguishable from random entries
*before* costs on 5-minute gold over nine years. A realistic cost of 0.35 points equals 0.2–0.3R at typical
stops, so net results are negative; very small stops make individual trades extremely expensive (mean net far
below median).

## ML filter (pre-registered secondary analysis)
Family: any sweep → displacement ≥ 0.8 ATR → next-open entry, 2R, both directions.

| | Trades | Net expectancy | 95% CI |
|---|---|---|---|
| DEVELOP, unfiltered | 9,263 | −0.631R | −1.02 … −0.41 |
| VALIDATE, unfiltered | 2,672 | −0.405R | −0.58 … −0.28 |
| HOLDOUT, unfiltered | 3,407 | −0.132R | −0.18 … −0.08 |
| HOLDOUT, model-filtered | 105 | +0.122R | −0.12 … +0.37 |

Classifier AUC: 0.521 (validate), 0.534 (holdout) — near chance. The most important feature is stop size in
ATR, i.e. the cost effect, not a market pattern. **Not confirmed.**

## Interpretation (separate from results)
* These tests do **not** support the claim that generic ICT liquidity-sweep entries on 5-minute gold carry an
  edge. This is evidence about these operational definitions; other definitions (time windows, specific PD
  arrays, discretionary context) were not tested.
* Two pockets show a gross edge worth a *new*, separately pre-registered study: previous-day-low sweeps (long)
  and NY-AM shorts after strong displacement. They were found by looking at DEVELOP data, so they must be
  confirmed on data not used to find them.
* Cost drag argues for higher timeframes (15m / 1h) or a minimum stop size.

Not investment advice. Historical results do not guarantee future performance.
