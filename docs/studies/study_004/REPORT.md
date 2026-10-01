# Study 004 — report (trade-through zones: inversion retest)

Protocol: `docs/studies/STUDY_004_PROTOCOL.md` (one disclosed amendment). Run 2026-10-01.

## Result in one line
**No variant passed.** 60 variants; 0 passed DEVELOP; 0 significant after BH. Holdout not opened.

## Best variants (mean R per trade after 0.25-pt cost)
| TF / zone | Entry | R | Trend | DEVELOP n, mean (CI low) | random | VALIDATE n, mean | random |
|---|---|---|---|---|---|---|---|
| 1h / 4H | E2 confirm | 3 | with | 349, +0.014 (−0.16) | −0.12 | 115, −0.19 | −0.14 |
| 1h / 4H | E2 confirm | 2 | with | 360, +0.000 (−0.15) | −0.11 | 117, −0.07 | −0.11 |
| 1h / 4H | E2 confirm | 2 | any | 767, −0.032 (−0.12) | −0.16 | 214, +0.028 | −0.09 |
| 15m / 4H | E2 confirm | 2 | any | 856, −0.036 (−0.13) | −0.02 | 245, +0.010 | −0.24 |

Median by group (DEVELOP / VALIDATE): 4H zones + E2 −0.09 / −0.14 R; 4H + E1 limit −0.26 / −0.15; 1H zones are
worse (E2 −0.23, E1 −0.47).

## Reading
* The inverted-zone direction **beats random direction in ~72% of variants in both periods** — the break/retest does
  carry a little directional information, mostly with 4H zones, the confirmation entry and the 1h chart.
* It is **not enough to pay costs**: the best cells sit at break-even with CIs spanning roughly ±0.15 R.
* Limit entries at the edge (E1) are clearly worse than waiting for the retest bar to close back outside (E2).
* 1H zones and 5m execution are dominated by costs.

## Caveats
FVG zones only (no order blocks/breakers); spot data; next-open/limit fills; one smoke test peeked at holdout outcome
counts for one variant (disclosed in the protocol).
