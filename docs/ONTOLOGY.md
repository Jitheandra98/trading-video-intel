# Ontology

File: `backend/tvie/ontology/ontology_v1.json` (version `1.0.0`). Loaded and validated by
`backend/tvie/ontology/registry.py` (duplicate keys, unknown categories and dangling `related`
references are rejected — see `tests/unit/test_ontology_knowledge.py`).

Every extracted record stores the `ontology_version` that produced it.

## Concept fields

| Field | Meaning |
|---|---|
| `key` | stable ID (`FVG`, `LIQUIDITY_SWEEP`, …) |
| `category` | market_structure · liquidity · imbalance · zones · price_delivery · sessions · trade · indicators · timeframe_context |
| `forms` | spoken/written surface forms (case-insensitive; hyphen/space tolerant) |
| `abbrev` | abbreviations matched **case-sensitively** (`OB`, `BOS`, `CHoCH`) |
| `asr_variants` | likely speech-to-text misspellings (`chock`, `fair value gab`) — matched with low confidence |
| `event_type` | event type created when the concept is narrated |
| `directional` / `implied_direction` / `liquidity_side` | how direction is resolved |
| `session` | session key for session concepts |
| `operational` | deterministic detector primitive + default params, or absent (= not testable yet) |

Other sections: `directions` (cue words for BULLISH/BEARISH/BUY_SIDE/SELL_SIDE), `negations`,
`conditional_markers` (if/when/once…), `expectation_markers`, `sweep_actions` (took, swept, ran, raided…),
`event_types`, `sequence_core_types`.

## Coverage (v1)

* **Market structure:** swing high/low, HH/HL/LH/LL, BOS, CHoCH, MSS, trend, HTF bias, range, expansion,
  retracement, premium/discount/equilibrium
* **Liquidity:** generic, BSL/SSL, equal highs/lows, PDH/PDL, PWH/PWL, Asia high/low, session high/low,
  internal/external, sweep, run, stop hunt
* **Imbalance:** FVG, IFVG, volume imbalance, gap, BPR
* **Zones:** order block, breaker, mitigation block, supply, demand, support, resistance, generic zone/POI
* **Price delivery:** displacement, impulse, rejection, reversal, continuation, retest, first touch, mitigation
* **Sessions:** Asia, London, NY AM, NY PM, killzone
* **Trade:** entry, stop loss, take profit, target, risk, reward, R multiple, long, short, invalidation
* **Indicators:** ATR, moving averages, VWAP

## Normalisation rules

1. Longest match wins; matches never overlap ("sell side liquidity" beats "liquidity").
2. Match confidence: multi-word form 0.92; single word 0.75; abbreviation 0.85 (0.5 if ≤2 chars or common);
   ASR variant 0.55; low-specificity English words (range, trend, support, continue…) 0.5.
3. The original phrase and its char span are always stored; `normalized_text` rewrites only ASR variants.
4. Direction: nearest cue in the same clause (≤60 chars), or the concept's inherent side/direction.
5. Negation: a negation token within the 4 words before the mention, same clause.
6. Rule-talk: a conditional marker in the clause → `hypothetical=True` (goes to claims, not events).
7. Low-specificity words create events only with other strong trading concepts within ±250 chars.

## Event composition rules (`knowledge/events.py`)

* Liquidity level + sweep verb in the same clause → `LIQUIDITY_SWEEP` with `pool` attribute
  ("took sell-side liquidity", "swept the Asian low").
* "the sweep **low/high**" refers to an existing sweep extreme → no new event.
* FVG/OB preceded by an entry concept or "into/back to" → zone reference, not creation.

## Operationalisation (testability)

| Concept | Primitive | Default |
|---|---|---|
| LIQUIDITY_SWEEP / STOP_HUNT / SSL / BSL / swing levels | `sweep` pool=swing | lookback 20 bars |
| PDH/PDL, PWH/PWL, ASIA_HIGH/LOW, SESSION_HIGH/LOW, EQUAL_HIGHS/LOWS | `sweep` with that pool | — |
| DISPLACEMENT / IMPULSE | `displacement` | ≥1.2 / ≥1.0 ATR body, body ≥60% of range |
| FVG | `fvg_created` | any size |
| CHOCH / MSS, BOS | `choch`, `bos` | swing 3/3 |
| sessions | `session` filter | ET windows (see BACKTESTING.md) |
| HTF_BIAS / TREND | `htf_trend` filter | EMA50 on 12× timeframe, completed bars only |
| FIRST_TOUCH / RETRACEMENT into FVG | entry `fvg_first_touch` | within 6 bars |

**Not operationalized in v1** (hypotheses containing them stay DISCOVERED or list them in
`unoperationalized`): order block, breaker, mitigation block, IFVG, BPR, premium/discount, rejection,
reversal, killzone, volume imbalance, supply/demand, support/resistance.

## Adding a concept

1. Add an entry to `concepts` (key, label, category, forms, …).
2. Optionally add `operational` and implement the primitive in `detectors/core.py` + `backtest/engine.py`.
3. Bump `version`; run `pytest backend/tests/unit/test_ontology_knowledge.py`.
