# Audit → fix → re-audit loop

Started 2026-11-25 at the owner's request: "create one agent that goes and checks everything, comes and reports to you,
you fix all this, then the agent checks back again… loop this around 10–20 times… every time build entirely… think
futuristic." Auditor: `engine-auditor` agent (`.claude/agents/engine-auditor.md`, read-only, expert trader + quant
engineer + QA), plus the `quant-advisor` agent for statistics reviews.

## Protocol (every round)
1. **Audit**: the auditor(s) verify the previous round's fixes (regression check), then audit the round's focus areas
   with evidence and web research, and return findings P0 / P1 / P2 with acceptance tests.
2. **Fix**: the engineer fixes all P0 and the most valuable P1 findings, each with a test.
3. **Build entirely**: full test suite, frontend type-check + build, server restart, API smoke test, one end-to-end run
   (ingest → rules → Lab) — results recorded below.
4. **Log**: findings, fixes, what was verified, what is still open — in this file. Commit.
5. Stop after 20 rounds, or earlier when two consecutive rounds find no P0 and no P1.

Boundaries for every round (charter): public/legal sources only, no paid APIs, no live trading, no deleting
irreplaceable data, protected holdout stays closed, negative results are kept.

---

## Round log

### Round 0 — baseline (2026-11-25)
Build check (`scripts/build_check.py`, writes nothing to the registry): 98 tests pass · frontend type-check + build OK
(282 kB) · 15 API endpoints 200 · end-to-end Lab run, exit map and 3-rule batch OK. Study 012 finished: 0 of 230,346
rule × timeframe × random-exit cells pass. Round 1 auditors started: A = knowledge → rules fidelity (owner's complaint
"the rules are not taking all the values"), B = engine / Lab / API / UI / tests / data.

### Round 1 — in progress (2026-11-25)
First auditor run stopped on an account billing error (HTTP 403, not an engine fault); restarted with the
`engine-auditor` agent. While the auditors work, two owner requests were started:
- **Rule values** (owner: "the rules are not taking all the values"): `knowledge/values.py` extracts stop/target sizes,
  risk:reward, R multiples, retracement %, clock windows with time zone, timeframe roles (bias vs entry), management
  (break-even, partials, trailing); spoken numbers normalised. 6 tests. Wiring into claims → setups → rules follows
  the auditor's report.
- **Every market** (owner: "all the forex and everything stocks data should work"): Parquet market lake
  (`market/lake.py`, one compressed 1-minute or daily base file per symbol, other timeframes derived; gold 1m = 85 MB,
  loads in 0.08 s; verified row-for-row against the SQLite 5m gold — 104 bars differ, all in 2026 from re-downloaded
  HistData monthly files, inside the protected holdout); free universe (`market/universe.py`): 7 FX majors, silver,
  S&P/Nasdaq index CFDs, dollar index, oil, BTC/ETH (Binance archive), 35 stocks/ETFs daily (Yahoo); per-asset
  instruments with per-trade FX conversion; Lab walks exits on 1-minute bars when the lake has them; markets page with
  download buttons; "test this rule on every market" (ATR stop, R target, results in R and each market's $).

### Round 1 — findings and fixes (2026-11-25)
**Auditor A (knowledge → rules)** confirmed the owner's complaint with numbers: of 2,125 corpus sentences stating a
stop/target size, 0 reached a compiled rule; 801 sentences with a timeframe → 0; a stated 1:3 compiled to 2R.
**Auditor B (engine/data)**: HistData clock wrong by 1h in DST-mismatch weeks (P0); Study 006 time-unit bug (P0);
deflated-Sharpe variance 6× too large (gate unreachable); float32 lake flips exact touches; limit-entry bias; others.

Fixed this round (all tested, 110 tests): R1-A1 'then' merge glued far sentences (claims up to 108k words) ·
R1-A2 values → compiled rules (R:R → target, clock window → `time_window` filter, stated % → entry level, bias tf →
true-timeframe trend, stated stop/target → `source_exit`, the rest → `unused_values`) · R1-A3 false directions
("lower timeframe", "as long as") · R1-A4 unplaced/invalidation concepts block the faithful rule (approx still runs) ·
R1-A8 empty transcripts fail, never cache, media kept · R1-A11 no default SUPPORTED + confirm ·
R1-B1 HistData clock (EET−7h) · R1-B2 ns time buckets + lint · R1-B3 DSR variance · R1-B5 limit fill bar located ·
R1-B6 float64 lake, zips kept, rebuild mode · R1-B7 cross-market trials per family · R1-B11 PBO wording.
Re-extraction of all 639 sources started with the fixed extractor.

Open (next rounds): R1-A5 claim classifier (definition vs rule, action vs prediction, OR → alternatives) ·
R1-A6 grouping that keeps differing values apart · R1-A7 ontology gaps (silver bullet/macro windows, Power of Three,
SMT, opening price, NWOG/NDOG, units…) · R1-A9 OCR trade labels → rules · R1-A10 "stated vs default" in UI ·
R1-B4 data-hole mask · R1-B8 persistent jobs · R1-B9 feature memory/speed · R1-B10 prior-swing 1-bar look-ahead ·
sequence-event timeframes · rebuild the other HistData markets with the clock fix.

### Round 2 — findings and fixes (2026-11-25)
Regression check of round 1: most fixes PASS; R1-B1 clock fix **moved** the error (HistData used New York time up to
2018 and EET−7h from 2019); "a short entry" regression from R1-A3; values still reached almost no rule (only 3).
Funnel found: 81,009 sentences → 4,428 with values → 140 claims with values → 38 setups → 0 rules changed by a value.

Fixed (116 tests): **R2-1** clock calibrated per file (NY ≤2018 / EET−7h ≥2019; FOMC spike test 2016/18/22/24 at
14:00 NY), no exit walking across clocks, Lab prefers lake data, `rebuild_from_zips` · **R2-2** "a long/short entry"
keeps its direction · **R2-3/R2-4** procedure assembler: each article recipe section ("How to trade…", #1…#7, stop step,
target step) becomes ONE setup with values taken from their own step and per-paragraph provenance (267 procedure
setups) · **R2-5** stated exits → $ per contract with a "use the source's exit" button · **R2-6** extractor: ranges,
break-even triggers, risk size from R:R, bias role to nearest timeframe, % zones, window unions · **R2-7** stop-step
concepts become a stop anchor, not a trigger · **R2-8** backend refuses SUPPORTED/FORWARD_TEST without a reason or
against negative tests (explained override allowed) · **R2-10** value-rich group representatives · **R2-11** FX $ tests.

Result: setups carrying values 38 → **198**; compiled rules using a stated bias timeframe 40, stated R:R or entry
level 23, stated clock window 17, stated stop/target 10 (all were 0–3). Hypotheses: 633 (140 faithful, 493 blocked —
mostly direction not stated; the Lab runs those long and short).

Open: mirrored compile for direction-less rules (R2-2b) · stop-anchor → executable stop (R2-7b) · data-hole mask
(R2-9) · rebuild FX/index lake from zips with the calibrated clock (running) · retire/rebuild the old SQLite gold sets ·
speech: attach stop/target sentences within ±2 of a claim · ontology gaps (R1-A7) · OCR trade labels (R1-A9).
