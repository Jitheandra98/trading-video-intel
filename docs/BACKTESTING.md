# Backtesting & statistics

## Market data

`tvie load-ohlcv FILE --symbol XAUUSD --timeframe 5m --tz America/New_York` (or upload in *Market Data*).
Adapters: CSV (auto-detects `timestamp|time|datetime|date|…`, epoch s/ms or strings, OHLC aliases) and JSON
(list of bar objects). Timestamps are localised from `--tz` and stored in UTC. Validation removes duplicates,
NaN rows and inconsistent bars (high < max(open, close), …) and reports gaps; the report is stored on the
dataset. New sources implement `MarketDataAdapter.load()`.

## Detectors (`detectors/core.py`, v1.0.0) — all lookahead-free

Every event has `bar` (the bar it refers to) and `known_bar` (the first bar whose **close** makes it knowable).
The engine sequences on `known_bar`.

| Detector | Definition |
|---|---|
| ATR | Wilder RMA of true range, period 14; NaN during warm-up |
| swing high/low | fractal pivot, `left`=`right`=3; known at `bar+right` |
| displacement | body ≥ k·ATR(previous bar) and body ≥ 60% of range |
| FVG | bullish: low[i] > high[i−2] (zone [high[i−2], low[i]]); bearish mirror; known at i |
| BOS / CHoCH | close beyond the most recent *confirmed*, unbroken swing; CHoCH if it reverses the prevailing structure |
| liquidity pools | confirmed swings (expire after 60 bars), equal highs/lows (≤0.1 ATR apart), PDH/PDL, PWH/PWL, Asia range, previous session |
| sweep | wick through an active pool and **close back** the same bar; a close through is a break (pool consumed, no sweep); each pool used once |
| sessions (ET) | asia 19:00–24:00, london 02:00–05:00, ny_am 07:00–11:00, ny_pm 13:30–16:00; DST-aware |
| trading day | starts 18:00 ET |
| HTF trend | resample to `tf_mult`× base spacing; EMA on HTF closes; each base bar uses only HTF bars that closed at or before its own close |
| first touch | first bar after creation whose low ≤ FVG top (bull) / high ≥ bottom (bear) |

Detector unit tests use hand-built candles with known answers (`tests/unit/test_detectors.py`), including a
test that changing the last bar does not change any earlier HTF classification.

## Outcome measurement (`backtest/engine.py`)

* Entry: `next_open`, `close`, or `fvg_first_touch` (limit at the FVG edge; a gap through fills at the open).
* Stop: sweep extreme ± buffer·ATR, FVG far edge, or k·ATR. Invalid geometry ⇒ `INVALID`, not traded.
* Target: R multiple, or nearest prior confirmed swing ≥ `min_r`·risk away (else `NO_ENTRY`).
* Walk forward bar by bar up to `horizon_bars`:
  * stop and target inside the same bar ⇒ **AMBIGUOUS, scored −1R** (order unknowable from OHLC);
  * on a limit-fill bar a target touch is **not credited**; a stop touch counts;
  * horizon reached ⇒ `NEITHER`, marked to market at the horizon close.
* `allow_overlap=False` (default): one open trade at a time; anchors during a trade are `OVERLAP`.
* No commissions/slippage are modelled in v1 — results are gross R.

**Funnel**: every result reports attrition — anchors → passed filters → each step → filled entries.

## Statistics (`backtest/stats.py`)

* counts (target first / stop first / ambiguous / neither), target-first rate with **Wilson 95% CI**
* expectancy (mean R) with **bootstrap 95% CI** and P(mean>0); median R; MAE/MFE (R); profit factor;
  max drawdown (R)
* **Baseline** — same direction, same stop distance (median stop in ATR of the qualified trades), same R
  target, entered at the next open every `horizon/4` bars that pass only the spec's filters. One-sided and
  two-sided **binomial test** of target-first vs baseline rate, **Cohen's h**, Welch t-test of mean R.
* **Chronological splits** by anchor bar: train 0–60%, valid 60–80%, test 80–100%.

## Robustness (`backtest/robustness.py`)

* **Sensitivity** — vary one parameter (default: displacement `min_atr` ±0.4) and recompute. Flags:
  `ISOLATED_PEAK` (best value positive, both neighbours ≤0 or <50% of it), `SIGN_FLIPS`, `THIN_GRID_POINTS`.
* **Walk-forward** — anchored, `folds` folds: pick the best value on all earlier data (≥10 trades), evaluate
  only on the next block; reports per-fold OOS, aggregate OOS, OOS/IS ratio, parameter stability.
* **Monte Carlo** — reshuffled trade order → 5/50/95% max-drawdown distribution.
* **Multiple testing** — Benjamini–Hochberg q-value across *every* experiment ever run on the dataset
  (including earlier ones). A q ≥ 0.1 downgrades CANDIDATE_SUPPORT to INCONCLUSIVE.

## Machine verdict (suggestion only)

| Verdict | Rule |
|---|---|
| `INSUFFICIENT_SAMPLE` | qualified trades < `TVIE_MIN_SAMPLE_SIZE` (30) |
| `EVIDENCE_AGAINST` | expectancy CI entirely below 0 |
| `CANDIDATE_SUPPORT` | positive in train, valid **and** test; test has enough trades; p < 0.05 vs baseline; expectancy CI excludes 0; no fragility flags; BH q < 0.1 |
| `NO_DETECTABLE_EDGE` | not positive in-sample nor out-of-sample |
| `INCONCLUSIVE` | anything else (reasons listed) |

Even `CANDIDATE_SUPPORT` only means "worth forward testing". Backtests are not guarantees.

## Example

```bash
tvie test HYPOTHESIS_ID --dataset DATASET_ID \
     --sensitivity steps.0.params.min_atr=0.8,1.0,1.2,1.4,1.6 \
     --walk-forward steps.0.params.min_atr=0.8,1.0,1.2,1.4 --folds 4
tvie test-spec my_spec.json --dataset DATASET_ID
```

Real result recorded during the build (6 months XAUUSD 30m, Jan 29 – Aug 4 2026), spec
`sweep(swing, sell-side) → displacement ≥1.0 ATR within 3 → bullish FVG within 2 → first touch ≤6 bars,
stop below sweep, 2R`: funnel 181 → 175 → 29 → 17 → 9 trades; 3 target / 5 stop / 1 neither; target-first
37.5% (CI 13.7–69.4%) vs baseline 27.2%, p = 0.38; expectancy +0.14R (CI −0.67…+1.00) ⇒
**INSUFFICIENT_SAMPLE**. No edge can be claimed from this data.
