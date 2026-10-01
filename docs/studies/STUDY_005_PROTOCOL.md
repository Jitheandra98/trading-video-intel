# Study 005 — every extracted rule (videos + web + books), including previously blocked concepts (pre-registered)

Owner request (2026-10-01): "how many rules block, test them all". Written before any evaluation.

## What changed since Study 002
* New causal detectors (`tvie/detectors/zones.py`, definitions v1, unit-tested for causality): order block,
  breaker, inversion FVG, CISD, rejection / rejection block, breakaway gap, suspension block, range regime; new entries
  OTE (70.5% leg retracement) and leg retracement (50%) with a leg-origin stop. REVERSAL is compiled as CHoCH.
  Every definition is written into the hypothesis as an assumption (`operationalizer v3`).
* Knowledge base now includes 195 web articles, 17 public-domain books, 360 paper abstracts, 33 videos.
* After recompiling: 163 hypotheses compile; 189 have no stated trade direction; ~10 name concepts still without a
  detector (propulsion block, PD array, premium, negations).

## Universe (built from every non-rejected setup, de-duplicated by compiled spec)
| Class | Meaning |
|---|---|
| `defined` | direction stated by the source; every concept compiled (some under the stated v1 definitions) |
| `mirrored` | source gives no direction; the rule is compiled and tested **both long and short** |
| `approx` | a concept still has no detector; the named approximate variant (substitutions listed) is tested — results describe the variant, never the source rule |

## Data, costs, mechanics
XAUUSD HistData 5m / 15m / 1h (Study 002 datasets). Cost 0.25 points per round trip, charged in R. Specs run exactly as
compiled (no minimum stop added), engine conventions unchanged (same-bar stop+target = loss; limit fill bar gets no
target credit; one position at a time). HTF trend filter uses the same multipliers as Study 002.

## Periods and selection (identical to Study 002)
DEVELOP 2012…2020 · VALIDATE 2021-01…2023-06 · HOLDOUT 2023-07…2026-09, opened once from a frozen, hashed finalists
file. Exit-time purging. DEVELOP: n ≥ 150/150/100 (5m/15m/1h), mean ≥ +0.05 R, bootstrap CI low > 0, ≥ 2 of 3
DEVELOP sub-periods positive. VALIDATE: n ≥ 50/50/30, mean > 0. Up to 10 finalists by min(DEVELOP, VALIDATE) mean.
Benjamini–Hochberg (10%) on DEVELOP p-values across **all** tests, and across finalists at holdout.

## Success
HOLDOUT mean R > 0, CI low > 0, BH q < 0.10 → forward-test (paper) candidate only. Live trading is not authorised.

## Disclosures
The holdout window was used by Study 002 component D (4H zones). The new zone definitions were written before any
results on them were looked at; no detector parameter will be changed after this screen without a logged amendment.

## Amendments
(none)
