# Study 012 — random stop and take-profit on every engine hypothesis (pre-registered)

Owner request (2026-11-24): "change the stop and take profit randomly to check how these hypotheses react".
Written before any evaluation.

## Question
Keep each hypothesis's own entries exactly as compiled, and replace only the exit with many random stop / take-profit
pairs:
1. Does any stop/target make a hypothesis profitable after costs, and does that exit still work on later data?
2. How does each hypothesis "react": what do the stop and the target change (win rate, average result)?
3. Do the hypothesis entries beat random-time entries that get the very same exits?

## Universe and data
* All 392 rules the engine compiles from non-rejected setups (videos, web, books): 165 `defined`, 214 `mirrored`
  (no direction in the source → tested long and short), 13 `approx` (named approximate variants). Built by
  `study005.universe()`; entries exactly as compiled (`run_spec`, one position at a time under the rule's own exit).
* XAUUSD HistData 5m / 15m / 1h (Study 002 datasets), HTF filters as in Study 002/005.
* Cost 0.25 points per round trip ($2.50 per MGC), charged on every trade; headline numbers repeated at 0.40.

## Random exits (the same draws for every rule and timeframe; seed 12)
* 200 draws. Stop = s × ATR(14) of the decision bar, s log-uniform on [0.25, 4]. Take-profit = k × stop,
  k log-uniform on [0.25, 6].
* Two reference exits: 1 ATR / 2R, and the rule's own compiled exit.
* Time stop = the rule's horizon (48 bars), exit at that bar's close. Engine conventions unchanged: the path starts on
  the entry bar; stop and target in the same bar = loss; a limit-fill bar never credits the target; stop and target
  fill at their price.

## Control: random-time twin
Every trade gets one twin with the same direction, entered at the open of a bar with the same New York clock time on a
random other day within ±30 calendar days, ATR of that bar's previous bar. The twin gets every exit the rule gets.
(Limit-entry rules get market-entry twins; disclosed.)

## Periods
DEVELOP: trades closed before 2021-01-01. VALIDATE: entered from 2021-01-01, path ends before 2023-07-01.
**HOLDOUT (2023-07 onward) is not read at all.** Any survivor needs its own pre-registered confirmation study.

## Pass criterion for a (rule, timeframe, exit) cell
DEVELOP: n ≥ 150 / 150 / 100 (5m / 15m / 1h), mean net R > 0 with Benjamini–Hochberg q < 0.10 over all
rule × timeframe × exit cells (one-sided t-test), and above its twin's mean net R at the same exit.
VALIDATE: n ≥ 50 / 50 / 30, mean net R > 0, and above the twin.

## Descriptive analyses (decided now)
1. Response surface per timeframe: mean net R and win rate by stop bin × target bin, all rules pooled, DEVELOP.
2. Per rule: share of exits profitable in DEVELOP; correlation of win rate and mean R across exits.
3. Exit mining: each rule's best DEVELOP exit → its VALIDATE result, against the median exit and against the
   twin's best DEVELOP exit.
4. Entry value: rule minus twin gross R, averaged over exits, DEVELOP and VALIDATE.

## Amendments
(none)
