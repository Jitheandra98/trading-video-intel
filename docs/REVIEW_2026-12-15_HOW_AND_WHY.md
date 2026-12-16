# Review guide — what was built on 2026-12-15, how, and why

Read this first, then the files in the order below. Each section says **what** it does, **how** it works,
**why** it was built that way, and **where it could be wrong**, so you can judge it.

---

## 1. `backend/tvie/backtest/intrabar.py`: enter inside the candle (U1)

**What.** Your point was that a trader doesn't wait for the 15m candle to close: they enter while the
rejection or break is forming, in the last minutes. Most rules in the engine entered at the next candle's
open, after the close.

**How.**
1. `partial_bars()`: for every 15m candle, rebuild the candle as it looked at minute 10 (for "last 5 min"),
   using only the 1-minute bars that had finished: open, high so far, low so far, last price.
2. `early_structure()`: BOS/CHoCH fires if the **partial** close is already beyond the last swing.
3. `early_sweeps()`: a sweep fires if, by minute 10, the wick went through the level AND price is back on
   the other side.
4. `remap_entries()`: the trade enters at the **open of the 1-minute bar at minute 10**, and the exit is
   walked from that minute.

**Why it was built this way.**
- Only minutes that had already happened are used. The test `test_partial_candle_ignores_unseen_minutes`
  scrambles minutes 11–14 of every candle and checks that nothing changes. If the code peeked at the
  future, that test would fail.
- **False breaks are kept.** If price broke at minute 10 but the candle closed back, the early trader is
  still in that trade. Leaving those out would make early entry look better than it is. (I first measured
  only the candles that confirmed at the close, saw a big win, then caught this bias and redid it.)
- Swings and pools come from finished earlier candles, the same as the normal detectors.

**Where it could be wrong.**
- The fill is the 1-minute open with the normal cost model. On fast candles, real slippage can be worse.
- Only BOS / CHoCH / sweep triggers have an early version. Zone entries (order block / FVG touch) already
  fill at the touch, so Rules 6 and 7 are unchanged.

**Wired into the engine.** `entry.timing` in `hypotheses/spec.py`, `signals()` in `lab/dollar.py`, and the
"Entry timing" dropdown in the Lab rule builder (`frontend/src/pages/Lab.tsx`).

## 2. `research/s1_intrabar/`: Study S1 (does entering early help?)

- `run_s1.py`: 24 rules × {wait for close, last 5 min, last 2 min} × 2 exits, each against random entries.
- `run_s1b.py`: the honest comparison: all early trades (including false breaks) vs all close trades, and
  20 random draws per rule.
- `run_s1c.py`: the 4 best rules against 200 random draws.

**Result (gold 15m, 2012–Jun 2023, the holdout never loaded).**
- Entering in the last 5 minutes improved the average rule by about **+$1 to +$2 per trade** in both
  periods and with both exits.
- Including false breaks, early beat waiting for the close on **18/23 rules** in 2012–20.
- **It does not by itself make most rules beat random entries.** A few do; S1c checks them properly.

## 3. `backend/tvie/lab/improve.py`: "Improve this rule" (U2)

**What.** When a rule fails, try adjustments instead of stopping.

**How.**
1. `variants()`: for every number in the rule (lookbacks, windows, ATR sizes, EMA lengths, levels), it tries
   ×0.5, ×0.75, ×1.25, ×1.5 and ×2. It also tries each entry timing, and removing each step or filter
   (ablation).
2. Each variant is tested with your exit, plus a grid of 18 dollar exits for the base rule and timing
   variants.
3. **Walk-forward:** for each year, it picks the variant with the best result in the previous 3 years and
   trades it blind for the next year. Only those blind years count.
4. Stability: whether the neighbouring values of a number are also positive (a plateau) or only one
   value works (a spike, likely luck).
5. Every variant is recorded as a trial in the database, so the luck checks know how many tries were made.

**Why.** Tuning is fine, but picking the best of 100 tries on the same data always looks good. The
walk-forward is the honest test of the tuned rule.

**Where it could be wrong.**
- Exits are walked on 5-minute bars in this sweep for speed. Single Lab runs use 1-minute bars.
- The ×0.5 to ×2 steps are coarse. A finer search can come later.

## 4. Changed files (small edits)
- `backend/tvie/hypotheses/spec.py`: new field `entry.timing`.
- `backend/tvie/lab/dollar.py`: `signals()` handles timing.
- `backend/tvie/lab/service.py`: `minute_exec()` / `timing_exec()` give rules that enter inside the candle
  their 1-minute data.
- `backend/tvie/lab/batch.py`, `crossmarket.py`: pass the 1-minute data through.
- `backend/tests/unit/test_intrabar.py`: the 3 causality tests.

## Earlier in this session (still uncommitted)
- `backend/tvie/knowledge/ai_extract.py`, `ai_to_rule.py`, `ai_watch_owner.py`: the AI video reader and
  the converter to rules.
- `backend/tvie/search/rag.py`: meaning search (index not built yet).
- `backend/tvie/detectors/zones.py`: level tests, structure state, premium/discount.
- `backend/tvie/hypotheses/generator.py`: converter v4.

---

## 5. `backend/tvie/lab/exits.py`: the exit lab (U3)

**What.** The same entries under 8 exit styles:
- your wide stop + small target;
- a stepped trailing stop;
- half off at the first target, then breakeven;
- a target at the next swing (liquidity);
- flat by 16:00 NY.

**How.**
- It walks every trade minute by minute.
- "Random" = the same exit on random-time entries, which is what the exit shape earns on its own. "Entry edge"
  = the rule minus random.
- The risk view shows worst day, worst week, longest losing run, max drawdown and the account size needed
  (2 × drawdown + $1,000).

**Why it was built this way, and a mistake I caught.**
- I first started zone (limit) trades at the first minute of the candle instead of the minute price
  touched the zone. Cross-checking against the engine showed a big gap (−$4.59 vs +$6.47 per trade).
- I fixed it: fill at the touch minute, no target credit in the fill minute, gaps through the stop cost the
  gap, and trades across missing data are skipped.
- Now it matches the engine (Rule 6: +$13.56 vs +$13.75). `test_improve_exits.py` keeps it that way.

**Results** (`research/s1_intrabar/u3_exit_lab.json`).
- Your fixed wide-stop / small-target style was the best family on every candidate. Trailing stops and
  half-off exits earned less.
- Rule 6 BUY with a **$500 stop / $100 target**: +$14.38 / +$15.69 per trade (random +$6.58 / −$2.95), max
  drawdown about $1,250, worst week −$503. That's better than $1,000/$75.

## 6. `backend/tvie/detectors/feel.py`: market feel inside the engine (U5)

**What.** It's ported from the watch-video skill.
- 18 feelings per candle, measured against what's normal for that time of day.
- New filter `{"feature": "feel", ...}`; feelings flip automatically for the sell side.
- `test_feel.py` checks that cutting off the future never changes an earlier candle's feeling.

**Study S2** (`run_s2.py`) asked whether feelings before entry separate the winners from the losers.
- **Mostly no.** A few "skip if…" filters helped both periods by about $1 per trade.
- Out of 54 tries, that's about what luck gives. It isn't the answer to which trades to skip.

## 7. `backend/tvie/lab/paper.py` + `frontend/src/pages/Pipeline.tsx`: pipeline and paper scorecard (U4)

**Stages.** idea → tested → tuned → walk-forward → beats random → holdout → paper.
- Each stage has a written pass bar (`BARS`).
- The candidates and their evidence are in `rules/candidates.json`.

**Paper scorecard.**
- It's read-only Yahoo GC=F data, and nothing here can place an order.
- Every signal is logged with the wall-clock time it was logged, before its outcome is known.
- A signal first seen more than 30 minutes late is logged but never counted.
- A drift flag fires if the live average leaves the backtest's 95% band.
- **No candidate is at the paper stage yet:** the holdout test comes first, and it needs you to type
  `OPEN HOLDOUT`.

## 8. `backend/tvie/api/routers/mark.py` + `frontend/src/pages/MarkIt.tsx`: Mark it (U6)

**How it works.**
- Pick a day, click a candle, choose a word ("now", "trap below", "heavy"…) and save.
- Each mark stores the measured market at that candle.
- The summary shows what each of your words looks like in numbers.

**Learning your "now".**
- After 40 "now" marks over 5 or more days, a small model learns to predict your "now" calls.
- It's tested on days it never saw, as the share of its calls within 1 candle of yours, compared with chance.
- Holdout days are blocked.

## 9. `backend/tvie/knowledge/cluster_setups.py`: same idea, many creators (U7)

**Mistake I caught.** The first version used "single-link" grouping. It chained A~B~C into one giant group
of 164 setups.

**Fix and result.**
- Switched to average-link: a setup joins a group only if it's close to the group as a whole.
- Result: 207 setups → 110 ideas; 25 ideas are taught by 2 or more sources.
- The groups are in `data/ai_extract/clusters.json`.

## 10. `backend/tvie/detectors/news.py`: news days (U8)

- NFP comes from the first-Friday rule, marked approximate.
- **CPI and FOMC are not generated, because their dates follow no simple rule.** They need a verified list
  in `data/news/events.csv` first. I didn't guess them.

## 11. Engine quality (U9)

- **Dashboard:** it now counts Lab work: 830 rules tested and 6,178 trials, instead of "11 hypotheses tested".
- **Run stamps:** every Lab run records the engine version (now 1.8.0), the signals version and the data's
  sha256 plus row count, so a run id always points to one reproducible result.
- **CI:** `.github/workflows/tests.yml` runs the look-ahead tests first, then the full suite.
