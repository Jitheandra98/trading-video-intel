# Research validity — audit log and current guarantees

Charter milestone 1 ("audit and repair research/extraction correctness"). This file lists every validity issue
found, its status, and how it is now guarded. Newest first.

## Acceptance criteria for milestone 1
1. No silent substitution: every executable rule is either a faithful compilation of its source or a separately
   named approximate variant listing each substitution. *(met — F1, tests)*
2. No outcome leakage across period cutoffs in any study. *(met for Study 002 — F4; Study 001 predates it)*
3. Evidence kinds are never conflated in storage or UI: speech claim / chart annotation / AI interpretation /
   market fact / experimental result. *(partially met — F6; market-fact alignment not built)*
4. Heuristic scores are never presented as probabilities. *(met in UI and API docs — F5)*
5. No media or evidence deletion after failed/partial processing; resume completes unfinished work. *(met — F2, F3)*
6. Every study is pre-registered, its holdout opened once, and all candidates (including failures) recorded.
   *(met for Studies 001–002)*
7. A reviewed evaluation set exists for extraction quality. *(NOT met — milestone 2)*

## Findings

| ID | Issue (charter lead) | Status | Guard |
|---|---|---|---|
| F1 | Unsupported substitutions: CISD→CHoCH, OTE/CE→generic FVG touch, retracement→next-bar entry, unsupported concepts (order block, IFVG, suspension block, negations…) silently dropped while the hypothesis stayed READY_FOR_TEST | **Fixed** (operationalizer v2) | Faithful spec only when every essential concept has a detector; otherwise `operationalization=blocked`, status DISCOVERED, `approx_spec` + `approximations` list the substitutions; `assumptions` lists unstated defaults (2R, displacement threshold, HTF definition). CE implemented faithfully (limit at FVG 50%). Tests: `test_ontology_knowledge.py::test_cisd_*`, `test_ote_*`, `test_retracement_*`, `test_order_block_and_negation_block`. Effect: 6 of 35 hypotheses compile faithfully; 29 are blocked. |
| F2 | Media deleted after failed or partial processing | **Fixed** | `delete_media()` refuses unless the video status is COMPLETED (defence in depth, not just callers). Test: `test_media_is_never_deleted_after_partial_processing`. |
| F3 | Resume skipped partially processed videos | **Fixed** | URL resume re-processes any known video whose status is not COMPLETED and whose media is present. |
| F4 | Trades whose outcome window crossed a period cutoff counted in the earlier period | **Fixed for Study 002** | `trades_from_occ` records exit time; DEVELOP/VALIDATE membership requires exit before the cutoff. Study 001 numbers predate this (direction of conclusions unaffected). |
| F5 | Heuristic confidence displayed as if it were a probability | **Fixed (labels)** | UI shows "score (heuristic, uncalibrated)"; event breakdown states it is an extraction score, not P(event happened). Calibration requires reviewed labels (milestone 2). |
| F6 | OCR labels treated as independent confirmation of price behaviour | **Fixed (semantics)** | Events now separate `chart_annotation` (what the trader drew) and `ai_interpretation` (vision model); sources use those names; UI states annotations are not market facts. Annotation still raises the *extraction* score (consistent with the speech) — never a market-validity score. |
| F7 | Source event order lost during rule generation (confirmations sorted canonically) | **Open** | Claims rarely encode temporal order reliably; sequences do. Planned: preserve narrated order for sequence-derived rules and test order variants explicitly. |
| F8 | Video events have no market time; claims cannot be checked against OHLCV individually | **Open** | Needs chart-time alignment (OCR time axis + symbol + calibration). Until then, video and market meet only through hypotheses. |
| F9 | `select()` name collision in study code crashed Study 002 screen on first run | **Fixed** | Renamed `select_finalists`. No results were produced by the failed run. |
| F10 | HistData timestamps documented as "EST without DST" but follow NY DST | **Fixed** | Verified against CME GC (Yahoo) and a TradingView export by season: correct offset now wins in both (summer 0.896, winter 0.992 return correlation). Re-imported. |
| F11 | Commentary order treated as a narrated setup (sequence → hypothesis) | **Fixed** | Sequences become setups only when a liquidity trigger is followed by a confirmation. |
| F12 | Risky ASR variants ("busy"→BISI) | **Fixed** | Removed; ontology 1.1.1. |
| F13 | Duplicate hypotheses testing the same rule inflate multiple testing | **Fixed** | Hypotheses grouped by faithful operational spec. |
| F14 | Costs ignored in early backtests | **Fixed** | `cost_points` charged in R per trade, also to baselines. |
| F15 | The classic "Test on OHLCV" endpoint split 60/20/20 by bar count, so on 2012–2026 data its whole run (and its "test" slice) read the protected holdout | **Fixed 2026-11-24** | Datasets that start before 2021 are cut at 2023-07-01 (`backtest/service.py`). The 7 earlier runs were recorded as holdout exposures in `lab_runs` (`scripts/backfill_holdout_exposures.py`); the Lab warns on those hypotheses. |
| F16 | Strategy Lab v0 (same day) — found by the quant-advisor review before any decision used it: signals filtered by the exit being replaced; stops never gapped; 1h/15m stop+target in one bar always a loss; daily limits counted open trades; one-draw placebo with mismatched costs; resampling arrays up to several GB | **Fixed 2026-11-24** | Exit-independent signal extraction (`lab/dollar.normalise`), 5-minute execution for coarser signals, gap-through stop fills, closed-trade daily limits, 100-set replicate placebo with matched costs, chunked resampling. Tests: no-edge random walk gives the break-even win rate and −cost; gap and finer-execution cases. |
| F17 | A hypothesis can be marked SUPPORTED with no passing run (one was, 2026-11-24, against an EVIDENCE_AGAINST 5m result) | **Open** | Planned: allow SUPPORTED / FORWARD_TEST only with a linked passing Lab run; otherwise record as "owner belief". |
| F18 | No clean gold holdout remains: earlier studies and F15 runs have read 2023-07 → 2026-09 for many rules | **Open (structural)** | The honest final test is forward data after 2026-09-24 (paper trading). The Lab says so on every run. |
| F19 | HistData clock is EET−7h, not New York: in the ~4 US/EU DST-mismatch weeks a year every HistData bar was 1 hour early (same-hour correlation with CME gold 0.09 vs 0.94) — sessions, the 18:00 day boundary, news-time rules affected | **Fixed in the market lake 2026-11-25** | `sources._parse_histdata_zip`; lake rebuilt (gold verified: CPI 2024-03-12 at 08:30 ET, no 17:00 reopens). The original SQLite 5m/15m/1h gold datasets (studies 001–012) keep the old timestamps and are flagged; new work uses the lake. |
| F20 | Study 006 key-level model used µs-resolution integers as ns → wrong 1H/4H levels | **Fixed 2026-11-25** | `.as_unit("ns")` + lint test `test_time_units.py`; Study 006 report flagged invalid. |

## Standing guarantees (enforced in code)
* Detectors are causal: every event has `known_bar`; the engine sequences on it. HTF features use completed
  higher-timeframe bars only (tested by mutating the last bar).
* Same-bar stop/target is scored as a loss; limit-fill bars never credit a target.
* Studies are pre-registered in `docs/studies/STUDY_*_PROTOCOL.md` and committed before evaluation; amendments are
  logged with timestamps; holdout evaluation reads a frozen, hashed finalists file.
* Benjamini–Hochberg across every candidate in a study; candidate tables (including failures) are committed.

## Known limitations (not yet addressed)
* No dependence-aware uncertainty (block bootstrap) — trades are treated as independent; one-position-at-a-time
  limits overlap but serial correlation is not modelled.
* Fills: next-open or limit at level; no partial fills, no queue position, no gap-through slippage model beyond
  filling at the open.
* Spot (HistData bid) vs futures differences; continuous-futures roll effects in Yahoo data.
* Extraction quality unmeasured on real videos (no reviewed labels yet).
