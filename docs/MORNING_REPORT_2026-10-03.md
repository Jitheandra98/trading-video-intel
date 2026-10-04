# Morning report — every TradingView script tested (2026-10-03)

Plain summary first, details after. Paper results only; nothing was traded.

## Bottom line

**No script passed all three tests yet.** Nothing is ready for real money.

| Class | Scripts |
|---|---|
| WORKING | 0 |
| PROVISIONAL | 0 |
| NOT WORKING | 184 |
| NOT TESTABLE | 147 |
| PENDING | 0 |

* WORKING = profit on 2025 (selection), 2026 and 2016–2024 with the same frozen exits.
* PROVISIONAL = passed 2025 and 2026; 2016–2024 still running.
* NOT TESTABLE = the code has no buy/sell markers, needs data we do not have, or PineTS cannot run it.
* PENDING = still running in PineTS (heavy Quantum Flow versions; ~1–4 GB of memory each on this Mac).

## Best-looking scripts on 2025 (before any confirmation)

| Script | Best 2025 exits (stop, target, break-even, minutes) | Trades | Win | Net $ (1 MGC) | PF | Final class |
|---|---|---|---|---|---|---|
| SWING STRUCTURE THEORY | (15.0, 15.0, None, 240) | 1422 | 51% | 6,162 | 1.09 | NOT WORKING |
| QUANTUM FLOW ULTIMATE v16.0 — INSTITUTIONAL FUTURES ENGINE | (10.0, 15.0, None, 240) | 853 | 49% | 5,608 | 1.15 | NOT WORKING |
| QUANTUM FLOW ULTIMATE v16.1 — INSTITUTIONAL FUTURES ENGINE | (10.0, 15.0, None, 240) | 853 | 49% | 5,523 | 1.15 | NOT WORKING |
| Elite Confluence Trader | (25.0, 15.0, None, 240) | 482 | 57% | 5,487 | 1.24 | NOT WORKING |
| QUANTUM FLOW ULTIMATE v15.2 — INSTITUTIONAL FUTURES ENGINE 1 | (25.0, 15.0, None, 240) | 662 | 56% | 5,052 | 1.15 | NOT WORKING |
| QUANTUM FLOW ULTIMATE v15.2 — INSTITUTIONAL FUTURES ENGINE | (25.0, 15.0, None, 240) | 662 | 56% | 5,052 | 1.15 | NOT WORKING |
| Confluence TA System [PRO Strategy + PF/WR] | (15.0, 15.0, None, 240) | 525 | 54% | 4,936 | 1.2 | NOT WORKING |
| QUANTUM FLOW: Ultimate Trading System [PRO REBUILD] | (15.0, 7.5, None, 240) | 1397 | 63% | 4,930 | 1.09 | NOT WORKING |
| QUANTUM FLOW v21.0 — AI APPROVAL ENGINE | (25.0, 10.0, 5.0, 240) | 1356 | 42% | 4,574 | 1.1 | NOT WORKING |
| v21 | (25.0, 10.0, 5.0, 240) | 1356 | 42% | 4,574 | 1.1 | NOT WORKING |
| QUANTUM FLOW ULTRA v8.2 — GOLD SWING (Enhanced) | (25.0, 15.0, None, 240) | 284 | 62% | 4,320 | 1.33 | NOT WORKING |
| QUANTUM FLOW ULTIMATE v14.0 — INSTITUTIONAL FUTURES ENGINE | (15.0, 15.0, None, 240) | 762 | 52% | 4,311 | 1.12 | NOT WORKING |
| QUANTUM FLOW ULTIMATE v11.0 — GOLD INSTITUTIONAL ENGINE | (15.0, 10.0, None, 240) | 543 | 59% | 4,235 | 1.2 | NOT WORKING |
| Confluence TA System — Indicator | (10.0, 15.0, None, 240) | 387 | 50% | 4,227 | 1.25 | NOT WORKING |
| QUANTUM FLOW ULTRA v10.1 — GOLD FUTURES PRO 1 | (15.0, 10.0, None, 240) | 595 | 60% | 4,157 | 1.17 | NOT WORKING |

## Your scalping rule on every script (2025)

| Exit rule | Scripts | Profitable | Median net $ | Median win |
|---|---|---|---|---|
| (10.0, 15.0, None, 240) | 184.0 | 74.0 | -252 | 45% |
| (10.0, 5.0, 3.0, 60) | 184.0 | 26.0 | -1,809 | 44% |
| (25.0, 5.0, 3.0, 240) | 184.0 | 63.0 | -1,286 | 51% |

## Scripts that passed 2025 → result on 2026

| Script | Exits | 2025 net $ | 2026 trades | 2026 win | 2026 net $ | Passed 2026 |
|---|---|---|---|---|---|---|
| QUANTUM FLOW ULTRA v8.2 — GOLD SWING (Enhanced) | [25.0, 15.0, None, 240] | 4,320 | 260 | 60% | -171 | False |
| QUANTUM FLOW PRO v9 — GOLD FUTURES | [15.0, 10.0, None, 240] | 3,107 | 112 | 55% | -1,943 | False |
| QUANTUM FLOW PRO v9 — GOLD FUTURES 1 | [15.0, 10.0, None, 240] | 3,107 | 112 | 55% | -1,943 | False |
| QUANTUM FLOW ULTRA v9.0 — GOLD FUTURES PRO 1 | [15.0, 10.0, None, 240] | 2,765 | 125 | 55% | -2,189 | False |
| QUANTUM FLOW ULTRA v9.1 — GOLD FUTURES PRO 1 | [15.0, 10.0, None, 240] | 3,209 | 114 | 55% | -2,000 | False |
| Elite Confluence Trader | [15.0, 10.0, None, 240] | 4,624 | 405 | 64% | 3,232 | True |
| QUANTUM FLOW ULTRA v9.0 — GOLD FUTURES PRO | [15.0, 15.0, None, 240] | 3,136 | 151 | 52% | -383 | False |
| QUANTUM FLOW ULTRA v10.0 — GOLD FUTURES PRO 1 | [25.0, 3.0, None, 240] | 2,810 | 342 | 87% | -1,191 | False |
| QUANTUM FLOW ULTIMATE v11.0 — GOLD INSTITUTIONAL ENGINE | [15.0, 15.0, 5.0, 60] | 3,397 | 496 | 30% | -2,683 | False |
| Confluence TA System — Indicator | [10.0, 15.0, None, 240] | 4,227 | 321 | 38% | -2,675 | False |

## 2016–2024 check for the 2026 survivors

| Script | Trades | Win | Net $ | PF | Positive years | Passed |
|---|---|---|---|---|---|---|
| Elite Confluence Trader | 3590 | 47% | -10,358 | 0.88 | 0/9 | False |

## Your original rule: stop $10, target $15 (1 MGC), every tested script

187 scripts produced trades. Profitable in 2025: 74; in 2026: 36; in both years: 15. (Profit in both years is still not proof — about a quarter of zero-edge scripts would do that by chance.)

| Script | 2025 trades | 2025 win | 2025 net $ | 2026 trades | 2026 win | 2026 net $ |
|---|---|---|---|---|---|---|
| High Probability Adaptive RSI + Divergence + Dashboard 2 | 599 | 46% | 374 | 474 | 46% | 3,914 |
| High Probability Adaptive RSI + Divergence + Dashboard 1 | 599 | 46% | 374 | 474 | 46% | 3,914 |
| THE STATION APPOINTMENT v1.1 | 184 | 45% | -417 | 132 | 52% | 3,335 |
| THE_STATION_APPOINTMENT_v1.1 | 92 | 42% | -1,272 | 70 | 60% | 3,158 |
| QUANTUM FLOW ULTIMATE v11.1 — GOLD INSTITUTIONAL ENGINE | 487 | 46% | 720 | 430 | 46% | 3,105 |
| QUANTUM FLOW ULTRA v7 — GOLD | 170 | 46% | -245 | 111 | 50% | 2,028 |
| QUANTUM FLOW ULTRA v10.1 — GOLD FUTURES PRO 1 | 593 | 48% | 1,366 | 524 | 44% | 1,759 |
| THE STATION APPOINTMENT — Claude build | 107 | 48% | 523 | 74 | 51% | 1,669 |
| XAUUSD Session Breakout + Divergence | 1001 | 44% | -3,553 | 932 | 43% | 1,548 |
| xauusd_session_breakout | 1001 | 44% | -3,553 | 932 | 43% | 1,548 |
| QUANTUM FLOW ULTIMATE v12.1 — INSTITUTIONAL GOLD ENGINE | 811 | 46% | -1,671 | 813 | 43% | 1,548 |
| QUANTUM FLOW CORE HP | 741 | 44% | -4,634 | 705 | 43% | 1,456 |
| Elite Confluence Trader | 506 | 48% | 3,315 | 398 | 44% | 1,279 |
| QUANTUM FLOW ULTRA v10.1 — GOLD FUTURES PRO | 582 | 47% | 293 | 501 | 44% | 1,156 |
| Boss: Divergence + Consolidation + Dashboard (Pro) | 241 | 43% | -1,354 | 181 | 45% | 1,150 |
| QUANTUM FLOW ULTRA v10.0 — GOLD FUTURES PRO 1 | 372 | 48% | 887 | 334 | 44% | 1,064 |
| QUANTUM FLOW ULTIMATE v11.2 — INSTITUTIONAL ENTRY | 522 | 45% | -1,125 | 449 | 43% | 840 |
| QUANTUM FLOW ULTIMATE v11.3 — GOLD INSTITUTIONAL ENGINE | 522 | 45% | -1,125 | 449 | 43% | 840 |
| 4H Zone × Trend Trigger | 214 | 45% | 271 | 127 | 44% | 759 |
| ZONE_TREND_TRIGGER_4H | 215 | 46% | 555 | 148 | 43% | 574 |

(Full table: `docs/studies/study_007/owner_rule_10_15_all_scripts.csv`.)


Full per-script list: `docs/studies/study_007/ALL_SCRIPTS_CLASSIFIED.csv`.
