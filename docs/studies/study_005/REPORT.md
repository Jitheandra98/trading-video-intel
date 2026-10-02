# Study 005 — report (every extracted rule, incl. previously blocked concepts)

Protocol: `docs/studies/STUDY_005_PROTOCOL.md` (no amendments). Run 2026-10-02, ~2 h.

## Result in one line
**Nothing passed.** 387 rules × 3 timeframes = 1,161 tests (0 errors). 1 passed DEVELOP, 0 passed VALIDATE,
0 significant after BH. Holdout not opened.

## Universe
163 `defined` (direction stated), 211 `mirrored` (no direction in the source → tested long and short),
13 `approx` (concept still without a detector: propulsion block, PD array, premium, negation). Sources: 33 videos,
195 web articles, 17 public-domain books (papers produced no rules).

## Overall (921 tests with enough DEVELOP trades)
Only **3.1%** have a positive DEVELOP mean after 0.25-pt costs; median −0.40 R (5m), −0.23 R (15m), −0.13…−0.15 R (1h).

| New concept in the rule | Tests | DEVELOP median R | Share positive | VALIDATE median R |
|---|---|---|---|---|
| Order block | 258 | −0.25 | 4% | −0.21 |
| Breaker | 103 | −0.34 | 2% | −0.25 |
| Inversion FVG | 48 | −0.64 | 4% | −0.45 |
| CISD | 54 | −0.26 | 2% | −0.18 |
| Rejection / rejection block | 40 | −0.24 | 7% | −0.18 |
| Breakaway gap | 36 | −0.70 | 0% | −0.55 |
| OTE entry | 70 | −0.38 | 1% | −0.30 |
| 50% retracement entry | 65 | −0.28 | 0% | −0.22 |

## The one DEVELOP pass
1h LONG: bullish displacement → bullish CHoCH within 12 bars, HTF trend bullish, next-open, 1 ATR stop, 2R:
DEVELOP 213 trades +0.20 R (CI +0.01), all three sub-periods positive → VALIDATE 51 trades **−0.18 R**. Failed.
The few near-misses are all 1h longs with a bullish trend filter, consistent with gold's long-run upward drift rather
than the pattern.

## Caveats
Zone definitions v1 are one reading each (documented in `tvie/detectors/zones.py`); sources define them loosely.
Rules extracted from web text by keyword matching include noise. Spot data, simple fills.
