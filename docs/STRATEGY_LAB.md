# Strategy Lab (engine v2, 2026-11-24)

The Lab is the engine's main testing surface: any hypothesis — or any hand-written rule — tested with **dollar** stops and
targets per contract, with the luck checks built in. Nothing is blocked: every hypothesis runs as its faithful rule, its
named approximate variant, or long and short when the source gave no direction; the label always says which.

## Flow
signals (rule entries, exit-independent, cached per rule × dataset) → dollar exit walked on 5-minute bars (gap-through
stops, limit fills never credit the target inside the fill bar, same-bar stop+target = loss) → one position at a time and
daily loss / profit limits on closed trades → DEVELOP 2012–2020 / VALIDATE 2021–Jun 2023 (HOLDOUT only by typing
"OPEN HOLDOUT", logged) → checks → advisor → experiment registry (`lab_runs`).

## Checks on every run
| Check | Question it answers |
|---|---|
| Random-time twins (100 sets) | Do the entries beat entering at random times with the same exits, direction and costs? |
| Bootstrap CI (per trade, per day in week blocks) | How sure is the average result? |
| Break-even win rate | What win rate this stop/target/cost needs — next to the actual one |
| Stress | Costs × 2, +1 tick each fill, entries 1 bar late, without the best 5% of trades, without the best year |
| Monte Carlo | Equity fan for the next year, drawdown if trades came in another order, chance a $ account halves / is wiped out (also if the edge is really zero) |
| Deflated Sharpe | Confidence it beats the luckiest of all variants tried on this market (lab registry + ~6,000 earlier gold variants) |
| Minimum track record | Trading days needed to prove it at this Sharpe |

Exit map (stop $ × target $ grid): luck line (best cell for random-time entries), PBO via CSCV, Hansen SPA / White RC,
walk-forward "re-pick the best exit every year", share of exits profitable in both periods.
Test every hypothesis: one exit for all ~390 rule versions, 40-set placebo, BH across rules, ledger-inclusive DSR.

## Code
`backend/tvie/lab/` (instruments, dollar, metrics, service, batch, advisor), `backend/tvie/validation/` (montecarlo,
overfitting), API `backend/tvie/api/routers/lab.py`, page `frontend/src/pages/Lab.tsx`. Advisor agent for future
sessions: `.claude/agents/quant-advisor.md` (project root).

## Known limits / next
1-minute execution for small dollar exits; break-even and trailing stops; persisted hypothesis variants table; status
gate for SUPPORTED (F17); forward paper journal on MGC data after 2026-09-24 (the only clean holdout left, F18).
