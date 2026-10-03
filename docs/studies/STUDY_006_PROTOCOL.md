# Study 006 — the owner's strategy as a trading model ("key level sweep → order-flow change → PD-array entry")

Owner (2026-10-03): "this is my only strategy, make this as the trading model" — 52-second clip (TJR, "trading
explained in 40 seconds", video `vid_78403def6ffe4ae4`). Written before any evaluation.

## Source rule (transcript, verbatim essentials)
1. "Find your key levels … previous session highs, hourly highs, four-hour highs. Mark them out."
2. "Wait for market to open and wait for one of those key levels to get swept."
3. "Scale down to a lower timeframe, see a change in order flow, whether that be an inverse fair value gap or a break of
   structure or a closure above or below … the 79% extension on the Fibonacci."
4. "Look for a continuation [PD array], either a fair value gap, equilibrium, breaker block, order block; wait for that to
   get entered in and then wait for a candlestick to push out of it in the direction that you want the trade to go."
5. "Stop loss underneath the low or the high … take profit at your previous key levels."

## Model (`tvie/models/key_level_sweep.py`) — every interpretation listed
| Element | Implementation | Interpretation / assumption |
|---|---|---|
| Key levels | previous trading day H/L; latest completed Asia (19–24 ET), London (2–5), NY AM (7–11), NY PM (13:30–16) H/L; latest completed 1H candle H/L; latest completed 4H candle H/L (4H aligned to 18:00 ET); 1H/4H candles completing during the window are added | "hourly/4H highs" read as completed candle highs/lows; a level counts only until first traded through |
| Market open | NY: sweeps/entries 09:30–12:00 ET. Variant: London 03:00–06:00 ET | owner trades MGC; NY cash open assumed primary |
| Sweep | an LTF bar trades beyond an unswept level (buy-side → short, sell-side → long); both sides in one bar → ignored | "swept" = traded through (wick or close) |
| Lower timeframe | 1m (primary) and 5m | not stated |
| Order-flow change (within 30 LTF bars of the sweep; sweep extreme keeps updating until then) | **BOS**: close beyond the most recent confirmed LTF swing (2/2 fractal); **IFVG**: close through an opposite FVG created from 30 bars before the sweep; **Fib**: close beyond the 79% retracement of the leg from the 20-bar extreme before the sweep to the sweep extreme | "79% extension" read as 79% retracement of the swept leg |
| Continuation PD array (after the order-flow change, trade-direction zones formed since the sweep) | FVG; equilibrium = 50% of sweep extreme → lowest/highest price before confirmation; breaker (OB closed through, zones v1); order block (zones v1) | definitions from `tvie/detectors/zones.py` v1 |
| Entry | price trades into any of those arrays, then a candle closes back out of it in the trade direction (same candle allowed) within 60 LTF bars; enter at next bar's open | |
| Invalidation | price exceeds the sweep extreme before entry → no trade | |
| Stop | beyond the sweep extreme + 0.1 ATR(14) | |
| Target | nearest unswept opposite-side key level at least 1R away; none → 2R | 1R minimum and 2R fallback are assumptions |
| Time stop | 16:00 ET close | not stated |
| Frequency | one setup at a time; at most 2 trades per day | not stated |

## Instrument and costs
MGC ($10 per $1). Round trip 0.40 points ($4); sensitivity 0.25/0.60. 1 contract. Data: XAUUSD 1m HistData 2016-01…2026-09
(5m resampled from it). Spot vs futures basis ignored.

## Variants
LTF {1m, 5m} × window {NY, London} × confirmation {any, BOS only, IFVG only, Fib only} = **16**. **Primary** (the model
as stated): 1m, NY, any.

## Baseline
Same entry bars, same stop distance and same target distance (in R), **random direction** (seed 7).

## Periods
DEVELOP 2016…2020 · VALIDATE 2021-01…2023-06 · HOLDOUT 2023-07…2026-09 (unused by Studies 002–005 for this rule; opened
once). Trades assigned by exit time.

## Metrics
Trades, trades/year, win rate, mean R and mean $ per trade (95% bootstrap CI), $ per window-day, max drawdown $, worst
day, P(lose half of a $2,000 account in 1 year) by week-block bootstrap, share of trades using the 2R fallback.

## Decision rule
* The **primary** model always goes to HOLDOUT (it is the owner's rule; one test, no selection).
* Other variants go to HOLDOUT only if DEVELOP: ≥ 150 trades, mean R > 0 with CI > 0, beats baseline; and VALIDATE:
  ≥ 50 trades, mean R > 0, beats baseline (max 3). BH (10%) across everything opened.
* Paper-trading candidate only if HOLDOUT mean R > 0 with CI > 0 at 0.40 cost, beats random, and P(half account) < 10%.
  Live trading is not authorised by this study.

## Amendments
(none)
