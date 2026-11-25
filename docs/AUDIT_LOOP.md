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
