# Study 002 — report (MGC-oriented, 5m / 15m / 1h, all hypothesis families)

Protocol: `docs/studies/STUDY_002_PROTOCOL.md` (amendment A1: exit-time purging, faithful-only component A).
Data: XAUUSD HistData 2012–2026 (NY-DST verified), resampled to 5m/15m/1h. Cost 0.25 points per round trip,
charged in R; minimum stop 1.0 ATR for the search grid. Run completed 2026-10-01.

## Result in one line
**Nothing passed.** 8,134 tests; 0 passed DEVELOP; 0 passed VALIDATE; 0 significant after Benjamini–Hochberg.
The holdout was not opened because there were no finalists. Holdout data stays unspent for Study 002.

## By component
| Component | What | Tests | Outcome |
|---|---|---|---|
| A | Faithful video hypotheses (6 rules × 3 TF) | 18 | Every rule with ≥100 DEVELOP trades is negative; best 1h −0.003 R… −0.03 R; the broad "sweep → FVG" rule loses −0.4…−1.2 R per trade (tiny stops, costs dominate) |
| B | Study-001 "pockets" (confirmatory, own window) | 6 | Not confirmed: PDL-long −0.14…−0.26 R OOS; NY-AM short ≈ 0 to −0.18 R (`confirm_results.json`) |
| C | ICT time models (C1 first presented FVG 9:30–10:00, C2 silver bullet 10–11) | 16 | Strongly negative everywhere (−0.31…−1.05 R DEVELOP); best VALIDATE cell +0.03 R on 92 trades — noise |
| D | 4H-zone Grade A (4H FVG zones, with trend) | 3 TF | Negative on the independent window (5m −0.12 R, CI −0.17…−0.08; 1h −0.065 R, CI −0.13…−0.0005) and on 2023H2–2026 |
| E | System search grid (2,700 × 3 TF) | 8,100 | Of 1,998 cells with ≥100 DEVELOP trades, 13.5% are positive (fewer than the ~50% expected from zero-edge noise once costs are charged); exactly 1 has a CI above 0, and it fails VALIDATE |

Top raw DEVELOP numbers (≈ +3 R) are single-trade cells; they are excluded by the ≥ MIN_N gate, which is why
the gate exists.

## Interpretation
* On gold intraday, the tested ICT entry mechanics (sweep / displacement / FVG / CHoCH, session and HTF filters,
  time models) show **no edge before costs and a reliable loss after costs**. Results are consistent across three
  timeframes and two independent periods.
* The faithful sample is small (6 rules) because 29 of 35 video hypotheses depend on concepts without a detector
  (order block, suspension block, reversal context). Those are **untested, not refuted**.

## Caveats
Spot bid data rather than MGC futures; next-open/limit fills with no queue model; 4H zones use FVGs only (no order
blocks) and UTC 4H buckets; extraction quality of the source hypotheses is not yet measured (milestone 2).

## Artifacts
`screen_all.csv` (all 8,134 rows, including failures), `pass_develop.csv` / `pass_validate.csv` (empty),
`confirm_results.json`, `zone4h_trades_{5m,15m,1h}.csv`.
