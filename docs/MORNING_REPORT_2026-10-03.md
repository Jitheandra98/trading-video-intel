# Morning report — every TradingView script tested (2026-10-03)

Plain summary first, details after. Paper results only; nothing was traded.

## Bottom line

**No script passed all three tests yet.** Nothing is ready for real money.

| Class | Scripts |
|---|---|
| WORKING | 0 |
| PROVISIONAL | 0 |
| NOT WORKING | 71 |
| NOT TESTABLE | 117 |
| PENDING | 143 |

* WORKING = profit on 2025 (selection), 2026 and 2016–2024 with the same frozen exits.
* PROVISIONAL = passed 2025 and 2026; 2016–2024 still running.
* NOT TESTABLE = the code has no buy/sell markers, needs data we do not have, or PineTS cannot run it.
* PENDING = still running in PineTS (heavy Quantum Flow versions; ~1–4 GB of memory each on this Mac).

## Best-looking scripts on 2025 (before any confirmation)

| Script | Best 2025 exits (stop, target, break-even, minutes) | Trades | Win | Net $ (1 MGC) | PF | Final class |
|---|---|---|---|---|---|---|
| SWING STRUCTURE THEORY | (15.0, 15.0, None, 240) | 1422 | 51% | 6,162 | 1.09 | NOT WORKING |
| Elite Confluence Trader | (25.0, 15.0, None, 240) | 482 | 57% | 5,487 | 1.24 | NOT WORKING |
| Confluence TA System [PRO Strategy + PF/WR] | (15.0, 15.0, None, 240) | 525 | 54% | 4,936 | 1.2 | NOT WORKING |
| QUANTUM FLOW: Ultimate Trading System [PRO REBUILD] | (15.0, 7.5, None, 240) | 1397 | 63% | 4,930 | 1.09 | NOT WORKING |
| Confluence TA System — Indicator | (10.0, 15.0, None, 240) | 387 | 50% | 4,227 | 1.25 | NOT WORKING |
| My strategy | (10.0, 15.0, 3.0, 240) | 824 | 24% | 3,116 | 1.16 | NOT WORKING |
| Liquidity Memory & Control — LMC v2 | (10.0, 15.0, None, 60) | 921 | 49% | 1,968 | 1.08 | NOT WORKING |
| Station_FirstTouch_Research_v1 | (25.0, 15.0, None, 60) | 353 | 55% | 1,807 | 1.16 | NOT WORKING |
| Chart Patterns & Trendlines | (25.0, 15.0, 5.0, 240) | 569 | 36% | 1,789 | 1.08 | NOT WORKING |
| QF_MTF_v1 | (25.0, 15.0, 5.0, 240) | 51 | 41% | 1,718 | 2.83 | NOT WORKING |
| QUANTUM FLOW v17.0 — GOLD MEMORY ENGINE | (25.0, 15.0, 5.0, 240) | 51 | 41% | 1,718 | 2.83 | NOT WORKING |
| me | (25.0, 10.0, None, 240) | 514 | 60% | 1,713 | 1.07 | NOT WORKING |
| RSI Extremes Futures/Forex Fixed | (25.0, 10.0, None, 240) | 514 | 60% | 1,713 | 1.07 | NOT WORKING |
| THE_STATION_APPOINTMENT_v2 | (5.0, 10.0, None, 240) | 838 | 39% | 1,660 | 1.06 | NOT WORKING |
| Market Physics Dashboard (Liquidity • Phases • Structure) | (15.0, 15.0, None, 240) | 315 | 50% | 1,603 | 1.11 | NOT WORKING |

## Your scalping rule on every script (2025)

| Exit rule | Scripts | Profitable | Median net $ | Median win |
|---|---|---|---|---|
| (10.0, 15.0, None, 240) | 71.0 | 25.0 | -409 | 44% |
| (10.0, 5.0, 3.0, 60) | 71.0 | 9.0 | -1,486 | 43% |
| (25.0, 5.0, 3.0, 240) | 71.0 | 23.0 | -1,819 | 50% |

## Scripts that passed 2025 → result on 2026

| Script | Exits | 2025 net $ | 2026 trades | 2026 win | 2026 net $ | Passed 2026 |
|---|---|---|---|---|---|---|
| Elite Confluence Trader | [15.0, 10.0, None, 240] | 4,624 | 405 | 64% | 3,232 | True |
| Confluence TA System — Indicator | [10.0, 15.0, None, 240] | 4,227 | 321 | 38% | -2,675 | False |

## 2016–2024 check for the 2026 survivors

| Script | Trades | Win | Net $ | PF | Positive years | Passed |
|---|---|---|---|---|---|---|
| Elite Confluence Trader | 3590 | 47% | -10,358 | 0.88 | 0/9 | False |

## Your original rule: stop $10, target $15 (1 MGC), every tested script

71 scripts produced trades. Profitable in 2025: 25; in 2026: 9; in both years: 3. (Profit in both years is still not proof — about a quarter of zero-edge scripts would do that by chance.)

| Script | 2025 trades | 2025 win | 2025 net $ | 2026 trades | 2026 win | 2026 net $ |
|---|---|---|---|---|---|---|
| THE_STATION_APPOINTMENT_v1.1 | 92 | 42% | -1,272 | 70 | 60% | 3,158 |
| Elite Confluence Trader | 506 | 48% | 3,315 | 398 | 44% | 1,279 |
| Boss: Divergence + Consolidation + Dashboard (Pro) | 241 | 43% | -1,354 | 181 | 45% | 1,150 |
| ZONE_TREND_TRIGGER_4H | 215 | 46% | 555 | 148 | 43% | 574 |
| Boss PRO Scalper v1.0 2 | 544 | 41% | -3,649 | 689 | 42% | 511 |
| EMA + RSI Precision Trend Strategy V7 | 544 | 41% | -3,649 | 689 | 42% | 511 |
| APEX FLOW v1.0 — Best Possible System | 83 | 43% | 98 | 68 | 48% | 406 |
| THE_STATION_APPOINTMENT_v2 | 752 | 45% | -1,540 | 644 | 42% | 306 |
| Station_FirstTouch_Research_v1 | 334 | 44% | -409 | 292 | 44% | 233 |
| THE_STATION_APPOINTMENT_AUDITED | 25 | 52% | 63 | 0 | nan% | 0 |
| THE_STATION_ENGINE_v3 | 19 | 53% | 283 | 0 | nan% | 0 |
| Volume-Price Intelligence for XAUUSD | 4 | 50% | 86 | 0 | nan% | 0 |
| Gold Futures Strategy v6 | 1 | 100% | 146 | 0 | nan% | 0 |
| Volume-Price Intelligence Pro - XAUUSD | 9 | 44% | -96 | 0 | nan% | 0 |
| Volume-Price Intelligence for XAUUSD 1 | 4 | 50% | 86 | 0 | nan% | 0 |
| dwdwd | 20 | 50% | -177 | 0 | nan% | 0 |
| THE STATION ENGINE v3.0 | 19 | 53% | 283 | 0 | nan% | 0 |
| QUANTUM FLOW ULTRA v7 — PROFESSIONAL EDGE | 1 | 0% | -104 | 0 | nan% | 0 |
| STATION_v2_BASELINE_FIXED | 28 | 57% | 228 | 0 | nan% | 0 |
| ICT Signal — 2022 Model / Silver Bullet / CISD | 2 | 100% | 194 | 0 | nan% | 0 |

(Full table: `docs/studies/study_007/owner_rule_10_15_all_scripts.csv`.)


Full per-script list: `docs/studies/study_007/ALL_SCRIPTS_CLASSIFIED.csv`.
