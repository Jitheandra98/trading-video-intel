# Study 004 — trade-through zones: inversion retest (pre-registered)

Owner input (2026-10-01): "some zones are trade through zones, not only touch and react". Asked what identifies
them in advance, the owner answered: **you don't know beforehand — wait for a body close through, then trade the
retest of the broken zone from the other side** (ICT inversion FVG / breaker logic). Written before any evaluation
of this rule.

## Prior information disclosed
* Study 002 component D tested 4H FVG zones as touch-and-react zones on all periods, including the holdout window
  2023-07…2026-09. This rule is different, but the holdout window is not pristine for "zone" ideas in general.
* `research/exploratory/zone_through_dev.md` (DEVELOP 2012–2020, 1h only): 46% of zone arrivals trade through; after
  a close through, price continued 2 ATR 47% vs reclaimed the zone 51%. No VALIDATE/HOLDOUT data was looked at.

## Data and costs
XAUUSD HistData (NY-DST verified), execution timeframes 5m / 15m / 1h (Study 002 datasets). Cost 0.25 points per
round trip charged in R (holdout also at 0.40). Spot, not MGC futures.

## Rule (all causal — every input is known at the bar it is used)
1. **Zones:** FVGs on the zone timeframe (4H for all execution TFs; also 1H for 5m and 15m), usable from the close
   of the bar that completes them. A zone is live for at most 30 × 4H (120 h) from creation.
2. **Break (trade-through):** an execution-TF bar **closes beyond the far edge** (bullish FVG: close < bottom;
   bearish FVG: close > top). The zone is now **inverted**: a broken bullish FVG becomes resistance (shorts), a broken
   bearish FVG becomes support (longs). Inverted zone stays valid for 120 h after the break.
3. **Retest:** the first later bar that trades back into the inverted zone (short: high ≥ bottom; long: low ≤ top).
   One trade per inverted zone, first retest only.
4. **Entry variants:**
   * **E1 limit** — limit at the zone's near edge (short at bottom / long at top); fill = worse of open and edge
     (short: max(open, bottom)); skipped if the open is already beyond the stop. Fill bar gets no target credit.
   * **E2 confirm** — the retest bar must close back outside the zone on the trade side (short: close < bottom);
     enter at the next bar's open; otherwise no trade.
5. **Stop:** beyond the zone's far side + 0.25 × ATR(14, execution TF) (short: top + 0.25 ATR). Skip if risk
   < 0.2 ATR. **Target:** R × risk, R ∈ {1, 2, 3}. **Time stop:** 48 execution bars. Same-bar stop and target = loss.
6. **Trend filter:** any / with — "with" requires the trade direction to equal the sign of the 4H EMA(100) slope over
   10 completed 4H bars.
7. One open position at a time per variant.

Grid: (5m×{4H,1H} + 15m×{4H,1H} + 1h×{4H}) × {E1,E2} × R{1,2,3} × trend{any,with} = **60 variants**.

## Baseline
Same signal bars, entries, risk and R, but **random direction** (seed 7). A variant must beat its own baseline.

## Periods
DEVELOP 2012-01…2020-12 · VALIDATE 2021-01…2023-06 · HOLDOUT 2023-07…2026-09, opened once via a frozen, hashed
finalists file. Trades are assigned by exit time (purged).

## Selection
DEVELOP: n ≥ 150 (5m/15m) or 100 (1h); mean R > 0 with bootstrap 95% CI low > 0; beats random baseline.
VALIDATE: n ≥ 50 (5m/15m) or 30 (1h); mean R > 0; beats baseline. Benjamini–Hochberg (10%) on DEVELOP p-values across
all 60. Up to 3 finalists by min(DEVELOP, VALIDATE) mean R → HOLDOUT once.

## Success
HOLDOUT mean R > 0 with CI low > 0 at 0.25 cost, still > 0 at 0.40, beats random. A survivor becomes a
paper-trading candidate only — nothing here authorises live trading.

## Amendments
* 2026-10-01 (before the screen): a mechanics smoke test ran on the last 3,000 1h bars (inside HOLDOUT) and printed
  outcome counts for one variant (1h/4H E1 R2 any: 30 target, 68 stop, 5 other of 103). Disclosed as a holdout leak;
  it did not change any rule or grid value. Future smoke tests use DEVELOP bars only.
