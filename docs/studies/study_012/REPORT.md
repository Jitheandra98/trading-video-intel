# Study 012 — random stop and take-profit on every hypothesis (report, all three timeframes)

Protocol: `docs/studies/STUDY_012_PROTOCOL.md` (no amendments). 392 rules × 201 exits (200 random + 1 ATR / 2R) ×
rule and random-time twin × DEVELOP and VALIDATE. Holdout not read. Simulator: the pre-registered one
(`backtest/random_exits.py`: signal-timeframe bars, stop fills at its price); the Strategy Lab built afterwards adds
5-minute execution and gap fills, which can only make results worse.

## Result in one line
**No (rule, timeframe, exit) cell passed** — 0 of 230,346 on 5m + 15m + 1h. 71 DEVELOP cells were significant after
Benjamini–Hochberg; none stayed positive in VALIDATE and beat their twins.

## What the stop and target change (DEVELOP, all rules pooled)
Mean result per trade after costs (R), by stop size (× ATR, rows) and target (× stop, columns):

| 1h | target 0.25–0.5 | 0.5–1 | 1–2 | 2–4 | 4–6 |
|---|---|---|---|---|---|
| stop 0.25–0.5 ATR | −0.74 | −0.62 | −0.52 | −0.33 | −0.26 |
| 0.5–1 | −0.28 | −0.25 | −0.16 | −0.14 | −0.04 |
| 1–2 | −0.11 | −0.08 | −0.04 | −0.02 | −0.00 |
| 2–4 | −0.04 | −0.04 | −0.02 | +0.01 | +0.01 |

5m, same grid: from −1.55 R (tiniest stops) to −0.11 R (widest) — no cell above zero.
Win rate over the same grid ran from 17% to 72% (1h), 11% to 71% (15m) and 3% to 71% (5m). Across a rule's 200 exits the median
rule's win rate moved from 13% to 78% (1h) / 3% to 77% (15m) — while the average result only moved from "loses a lot"
(tiny stops: costs eat them) to "about zero" (wide stops: costs become small relative to the stop).

## The three questions
1. **Does some exit make a rule profitable — and does it last?** On 1h, 16% of rule×exit cells were profitable in
   DEVELOP; for random-time twins with the same exits it was also 16%. Only 5.5% were profitable in both periods.
   Each rule's best DEVELOP exit (median +0.078 R) fell to −0.038 R in VALIDATE; the twins' best exit fell from
   +0.061 R to −0.011 R. On 15m: 3.1% of cells profitable in DEVELOP (twins 4.2%); best exits −0.021 → −0.024 R.
   On 5m almost nothing survives costs: 0.2% of cells profitable in DEVELOP (twins 0.2%); best exits −0.091 → −0.070 R.
2. **What do stop and target change?** The win rate — a lot. The average result — only through costs.
3. **Do the entries beat random timing?** No: median entry value (rule minus twin, before costs) −0.025 R / −0.029 R
   on 1h, −0.045 R / −0.022 R on 15m and −0.054 R / −0.038 R on 5m (DEVELOP / VALIDATE). Only 17% (1h), 9% (15m) and
   9% (5m) of rules beat their twins in both periods — fewer than the ~25% expected by chance.

## Takeaway
Changing stop and target never turned a hypothesis into an edge. It trades win rate against payoff; with no entry
edge, the result is "minus the costs" whatever the exit, and the "best" exit found on old data is luck.

Artifacts: `rules_{tf}.csv`, `per_rule.csv`, `response_surface_dev.csv`, `passed_cells.csv` (empty), `summary.json`.
Per-draw cells: `data/study_012/cells_{tf}.csv.gz` (local, large).
