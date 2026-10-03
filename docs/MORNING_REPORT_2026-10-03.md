# Morning report — every TradingView script tested (2026-10-03)

Plain summary first, details after. Paper results only; nothing was traded.

## Bottom line

**No script passed all three tests yet.** Nothing is ready for real money.

| Class | Scripts |
|---|---|
| WORKING | 0 |
| PROVISIONAL | 0 |
| NOT WORKING | 65 |
| NOT TESTABLE | 117 |
| PENDING | 149 |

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
| Chart Patterns & Trendlines | (25.0, 15.0, 5.0, 240) | 569 | 36% | 1,789 | 1.08 | NOT WORKING |
| QUANTUM FLOW v17.0 — GOLD MEMORY ENGINE | (25.0, 15.0, 5.0, 240) | 51 | 41% | 1,718 | 2.83 | NOT WORKING |
| QF_MTF_v1 | (25.0, 15.0, 5.0, 240) | 51 | 41% | 1,718 | 2.83 | NOT WORKING |
| RSI Extremes Futures/Forex Fixed | (25.0, 10.0, None, 240) | 514 | 60% | 1,713 | 1.07 | NOT WORKING |
| me | (25.0, 10.0, None, 240) | 514 | 60% | 1,713 | 1.07 | NOT WORKING |
| Market Physics Dashboard (Liquidity • Phases • Structure) | (15.0, 15.0, None, 240) | 315 | 50% | 1,603 | 1.11 | NOT WORKING |
| OB_REACT_v1 | (15.0, 15.0, None, 240) | 950 | 51% | 1,520 | 1.03 | NOT WORKING |
| Confluence TA System — Strategy | (10.0, 15.0, None, 240) | 119 | 45% | 1,216 | 1.23 | NOT WORKING |

## Your scalping rule on every script (2025)

| Exit rule | Scripts | Profitable | Median net $ | Median win |
|---|---|---|---|---|
| (10.0, 15.0, None, 240) | 65.0 | 23.0 | -266 | 44% |
| (10.0, 5.0, 3.0, 60) | 65.0 | 8.0 | -1,803 | 43% |
| (25.0, 5.0, 3.0, 240) | 65.0 | 21.0 | -1,961 | 50% |

## Scripts that passed 2025 → result on 2026

| Script | Exits | 2025 net $ | 2026 trades | 2026 win | 2026 net $ | Passed 2026 |
|---|---|---|---|---|---|---|
| Elite Confluence Trader | [15.0, 10.0, None, 240] | 4,624 | 405 | 64% | 3,232 | True |
| Confluence TA System — Indicator | [10.0, 15.0, None, 240] | 4,227 | 321 | 38% | -2,675 | False |

## 2016–2024 check for the 2026 survivors

| Script | Trades | Win | Net $ | PF | Positive years | Passed |
|---|---|---|---|---|---|---|
| Elite Confluence Trader | 3590 | 47% | -10,358 | 0.88 | 0/9 | False |

Full per-script list: `docs/studies/study_007/ALL_SCRIPTS_CLASSIFIED.csv`.
