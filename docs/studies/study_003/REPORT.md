# Study 003 — report ("$100/day scalper", 1 MGC, $2,000 account)

Protocol: `docs/studies/STUDY_003_PROTOCOL.md` (no amendments). Data: XAUUSD 1-minute 2016-01…2026-09.
Cost $4.00 per round trip (0.40 points). Run completed 2026-10-01.

## Result in one line
**No variant passed.** 270 variants; 0 passed DEVELOP; 0 significant after BH. Every variant, including the
best, **loses money per day** in both DEVELOP (2016–2020) and VALIDATE (2021–2023H1). Holdout not opened.

## Best variant per signal (DEVELOP 2016–2020, 1,289 trading days)
| Signal | Best setting | $/day (95% CI) | Days hitting daily target | Worst day | Per trade | P(lose half of $2,000 in 1 yr) |
|---|---|---|---|---|---|---|
| S0 random | k3 R1.5 L100 T100 | −18.71 (−20.9…−16.7) | 1.6% | −148 | −3.90 | 100% |
| S1 breakout | k3 R2 L100 T100 | −20.32 (−22.4…−18.3) | 2.0% | −208 | −4.11 | 100% |
| S2 sweep-reclaim fade | k3 R1.5 L100 T100 | −19.10 (−21.2…−17.0) | 1.6% | −157 | −3.87 | 100% |
| S3 first presented FVG | k5 R1.5 L100 T200 | −3.05 (−4.1…−2.0) | 0.0% | −153 | −4.08 | 26% |
| S4 opening-range breakout | k3 R2 L100 T100 | −3.25 (−4.4…−2.2) | 0.2% | −79 | −3.30 | 36% |

S3/S4 lose less per day only because they trade at most once a day.

## Why it fails
* **Before costs the signals are ≈ zero.** Gross per-trade result (per-trade + $4) is within ±$0.5 for S0–S3 in
  DEVELOP; the $4 round trip is the whole loss. S1 breakouts and S3 FVG entries are worse than random.
* S4 (opening-range breakout) is the only signal with positive gross per trade in both periods (median +$0.41 /
  +$0.99) — far smaller than the $4 cost. Noted as an observation, not a finding.
* **The $100/day target is rarely reachable with 1 MGC.** In 2016–2020 the 1-minute ATR was a fraction of a point,
  so a k×ATR stop risked only ~$10–40; daily targets were hit on ≤ 2.6% of days. Volatility in 2025–26 is ~5× higher,
  which changes the dollar scale (and the single-trade risk) but not the zero edge seen in the smoke test.
* A single wide-ATR stop can exceed the daily loss limit (worst day −$208 with a $100 limit): the limit is checked
  between trades, not inside one.

## Caveats
Spot bid 1m bars; next-open fills, limit fills at level with no queue model; $4 cost may be optimistic in fast markets.

## Artifacts
`screen_all.csv` (all 270 variants, both periods, including ruin simulations).
