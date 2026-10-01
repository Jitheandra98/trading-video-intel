# Hypothesis engine

## Categories kept separate

observation (events, claims) → hypothesis (`hypotheses`) → experiment (`backtests`) → result
(`results`, `robustness`) → interpretation (machine `verdict` + reasons) → conclusion (human `status`).

## From video to hypothesis

1. **Claims** (`knowledge/claims.py`): a sentence with a conditional marker (if/when/once…) or a first-person
   expectation ("I look for", "I wait for", "I expect") and ≥2 distinct trading concepts. Split point =
   first expectation marker after the condition ("then" only splits a conditional; it never creates a claim
   by itself). A following "Then I target X." sentence extends the previous rule. `quote` is verbatim.
2. **Sequences**: narrated event chains (≤90 s gaps).
3. **Setups** (`knowledge/setups.py`): concepts are assigned to slots by concept *and* by rule part —
   a liquidity pool in the condition is a trigger, in the expectation it is a target; an FVG named in the
   expectation ("retrace into the FVG") is the entry zone. Direction: sweeping sell-side ⇒ long (weight 2),
   other bullish/bearish cues weight 1; ties ⇒ unresolved.
4. **Grouping**: setups with the same fingerprint (direction + trigger/confirmation/entry/context concept
   sets) across all videos form one hypothesis; `video_sample_count` counts them.
5. **Operationalisation** (`hypotheses/generator.py`) → `HypothesisSpec`:

```
anchor:   sweep(side, pool)              # or the first confirmation if no trigger
steps:    displacement(min_atr) within 3 → fvg_created within 2 → choch/bos within 12
filters:  session in [...], htf_trend == bullish|bearish   (only if stated)
entry:    fvg_first_touch within 6 bars  (if a retracement into an FVG is stated) | next_open
stop:     sweep_extreme (anchor) | fvg_far_edge | 1 ATR
target:   prior_swing (≥1R)  if a liquidity target is stated | 2R default (noted)
horizon:  48 bars
```

If direction is unresolved or nothing is operationalizable, the hypothesis is `DISCOVERED` with the
reason in `notes`; otherwise `READY_FOR_TEST`. Concepts with no detector are listed in `unoperationalized`
and reduce the faithfulness confidence (−0.15 each, floor 0.3).

**`confidence` on a hypothesis = how faithfully it represents its sources. It is not a probability of
profit.**

## Statuses

`DISCOVERED`, `READY_FOR_TEST` (automatic) → `TESTING` (set when a test runs) → `SUPPORTED`, `REJECTED`,
`INCONCLUSIVE`, `FORWARD_TEST` (**human only**, via `POST /api/reviews` `action=set_status`, logged with
reviewer and rationale). Regeneration never overwrites a human status.

## Worked example (from the synthetic demo)

Spoken: *"When price sweeps the Asian low during London and creates bullish displacement, I look for a
retracement into the fair value gap, then I target the buy side liquidity above."*

```
[LONG] sweep(side=SELL_SIDE, pool=asia) -> within 3 bars: displacement(bullish, min_atr=1.2)
 -> within 3 bars: fvg_created(bullish) | filters: session in ['london'] | entry: fvg_first_touch
 | stop: sweep_extreme | target: prior swing (min 1.0R) | horizon: 48 bars
```

Tested on 6 months of 30-minute XAUUSD bars: 40 Asian-low sweeps, 32 outside London, 8 never completed
the pattern → **0 trades → INSUFFICIENT_SAMPLE**. That is the honest result: this exact rule is rare on
30m data; it needs 5m data across years.

## Pattern mining

* `GET /api/sequences/patterns` — frequent ordered (gapped) subsequences, support = #videos.
* `GET /api/claims/association-rules` — concept co-occurrence rules (support/confidence/lift).

These rank *ideas* for testing. They are never evidence of edge.
