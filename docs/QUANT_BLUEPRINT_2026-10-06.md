# Quant research & execution blueprint — gold (XAUUSD / MGC) — 2026-10-06

Scope: everything provided so far (33 ICT videos, 32 saved reels, 195 web articles, 17 books, 331 TradingView scripts,
the owner's STATION2 workflow seen on screen) tested on XAUUSD 2012–2026 with pre-registered studies 001–010.
Execution stays paper-only: no strategy has yet met the bar for live capital, and live trading is not authorised.

## 1. Executive summary — what survived, what didn't

| # | Structural effect (all after realistic MGC costs unless stated) | Evidence | Status |
|---|---|---|---|
| E1 | **Multi-timeframe location**: a 15m Station zone's first touch inside a same-direction 4H Station zone beats the same touch with no 4H zone by ≈ +0.15 R; inside an opposite 4H zone is worst | Study 010, A > B > C in 2012–20 and 2021–23 | **Real relative effect**; aligned group ≈ break-even (+0.02 R), not yet tradeable |
| E2 | **Order-block first-touch reaction** (unmitigated OB, stop past far edge) | Study 007: +0.038 R gross (CI +0.019…+0.057), positive 12/15 years, both sides | Real but thinner than one tick of cost on small zones |
| E3 | **STATION2 POOL-RIDE door** (first touch of a living zone with an unswept equal-high/low pool ≤ 2 ATR beyond) on 30m | 37 trades 2016–26, 65% win at 10/15, +$1,169, both sides | Small sample, found by splitting; fails on 15m. Paper-track only |
| E4 | **Trend beta**: buys with the daily uptrend outperform; sells against it lose | Studies 006–007, regime splits | Market drift, not an entry edge |
| — | Rejected: ICT sweep/FVG/CHoCH/OTE/CISD/IFVG/breaker entries (387 rules), time models, 4H-zone reaction, $100/day scalper, TJR key-level model, reel playbook (sweep→BOS→50% fib, POC rejection), intraday momentum, all 331 owner scripts with fixed or scalping exits | Studies 001–009, 007-A2 | Fail out of sample after costs |

Why so much fails: the median gold scalp edge in these setups is 0 ± 0.05 R gross, and a round trip costs $3.5–4.0
(0.35–0.40 pt) — 0.1–0.6 R on the small stops these setups produce. Edges that look strong on TradingView come from
weeks-to-months samples inside one regime (2025–26 bull market) and tracker artefacts.

## 2. Formal ruleset — primary research candidate (H-MTF), not yet validated

State per 15m bar t (all inputs known at t's close):
* Z4 = 4H Station zones (STA-2.2 engine, `models/station_zones.py`) with score ≥ 3, usable from 4H close, alive while not
  broken (far edge not traded).
* Z15 = 15m Station zones, score ≥ 3.
* **Setup**: first touch of z ∈ Z15 at bar t, and ∃ Z ∈ Z4 with dir(Z) = dir(z) and [bot,top] overlap.
* **Entry**: market at open of t+1, direction dir(z).
* **Invalidation / stop**: far edge of z ∓ 0.5 · ATR14(15m).
* **Target**: 2R (research grid allowed next: nearest unswept pool in direction ≤ 2 ATR, E3 logic).
* **Time stop**: 64 bars (16 h). One position at a time. No trades when a same-direction position is open.
* **Risk**: risk_$ = min($250, f · equity), contracts = floor(risk_$ / (stop_points · $10)); skip if < 1 contract.
  f = 0 until an edge is validated (Kelly f* = μ_R / σ²_R ≈ 0.018/1.2 ≈ 1.5% in DEVELOP, but its CI includes 0 ⇒ f* = 0).
* **Portfolio guards**: daily loss stop −$250; weekly −$500; equity-curve filter (halt if 20-trade rolling mean R < 0 and
  equity below its 50-trade MA); max 1 open position (portfolio heat ≤ 1 × risk).

Next refinements to test (each pre-registered, one at a time): (a) target = pool beyond (E3), (b) OB-kind zones only (E2),
(c) 4H zone first touch only (fresher location), (d) cost reduction via limit entry at zone edge with no-touch-credit fill
model.

## 3. System architecture (built ✓ / to build ☐)

```
data/          ✓ HistData 1m XAUUSD 2012–26 (NY-DST verified) · ✓ resampler · ✓ synthetic DXY (ICE formula, ρ=0.9998)
features/      ✓ ATR, swings, BOS/CHoCH, FVG, OB, breaker, IFVG, CISD, rejection (causal, tested)
               ✓ Station zone engine (STA-2.2 port) · ✓ key-level / session levels · ☐ futures roll-adjusted MGC data
signals/       ✓ Python model ports · ✓ PineTS runner: owner's Pine scripts unchanged (chunked, memory-safe)
execution sim/ ✓ 1m path simulator: stop-first, break-even, gaps fill at open, limit-fill no target credit, costs
risk/          ✓ daily/weekly budgets, ruin Monte Carlo (week-block bootstrap) · ☐ position sizer + equity-curve filter module
validation/    ✓ pre-registration, DEV/VAL/HOLDOUT, BH-FDR, bootstrap CIs, random-direction baselines, look-ahead checks
paper/         ☐ live paper engine: TradingView alert webhook → state machine → simulated fills → journal (no broker orders)
reporting/     ✓ morning report generator, per-study REPORT.md, artefact CSVs
```
Strategy state machine: IDLE → ARMED (15m station touched inside aligned 4H station) → PENDING (order for next open) →
IN_TRADE (stop/target/time) → COOLDOWN (1 bar) → IDLE; global HALT when any guard trips.

## 4. Validation roadmap and pass/fail benchmarks

1. Pre-register rule + parameters (no tuning after DEVELOP results are seen).
2. DEVELOP 2012–20: n ≥ 300, mean R > 0 with 95% CI > 0, beats random-direction baseline.
3. VALIDATE 2021–23H1: n ≥ 100, mean R > 0, same sign long and short or a pre-stated directional reason.
4. HOLDOUT 2023H2–26, opened once: profit factor ≥ 1.20 at 0.40 pt cost and ≥ 1.05 at 0.60 pt; daily-return Sharpe ≥ 1.0,
   Sortino ≥ 1.5; max drawdown ≤ 15% of a $2,000 account at the proposed size; P(lose 50% in a year) < 5% by Monte Carlo.
5. Walk-forward (yearly re-anchored, parameters frozen): ≥ 70% of windows positive.
6. Stress: slippage +1 tick each side, spread ×2 in news hours, 1-bar latency — must stay positive.
7. Paper trading ≥ 100 trades; live results inside the backtest's 95% CI before any real capital, at minimum size.

Current position on this roadmap: E1 fails step 2 (CI spans 0); everything else failed at step 2 or 3.
