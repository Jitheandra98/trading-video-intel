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
