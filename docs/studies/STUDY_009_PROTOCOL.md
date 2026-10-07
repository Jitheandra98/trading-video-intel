# Study 009 — the owner's reel playbook (pre-registered 2026-10-06, before any computation)

Source: 32 short clips the owner saved to ~/Downloads (Oct 5–6) and described as "how I trade" (ingested as
`Owner clip …` videos). They teach one SMC playbook; components already tested elsewhere (order block / FVG /
breaker entries — Studies 002/005/007) are not re-tested. Two components are new:

## Model F — sweep → break of structure → 50% Fibonacci (clip "That stop-hunt that keeps taking you out?")
* Swings: 3/3 fractal pivots (confirmed 3 bars late). Chart TF ∈ {15m, 30m, 1h} (clips use 30m/1h).
* Sweep (long): a bar trades below the most recent confirmed swing low and **closes back above it**.
* Break of structure: within 20 bars after the sweep, a close above the most recent confirmed swing high.
* Range = sweep low → highest high from sweep to the BOS bar. Entry = limit at the **50%** level, valid for 20 bars
  after the BOS; cancelled if price trades below the sweep low first. Fill bar gets no target credit.
* Stop = sweep low − 0.1 ATR(14). Target = nearest confirmed swing high above the range high formed before the sweep
  (resting liquidity / "equal highs") within 8 ATR; none → the range high. Time stop 48 bars. Mirror for shorts.
## Model V — previous-day POC rejection (clips "volume profile")
* HistData has no volume → POC proxy = **time-at-price profile** of the previous trading day (18:00–17:00 ET) on 1m
  closes, 0.5-point bins (TPO-style). Disclosed as an approximation.
* NY 08:30–12:00 ET: first touch of the previous-day POC; entry when that 5m bar closes back on the side it came from
  (rejection), next 5m open. Stop = touch extreme ± 0.25 ATR(14, 5m); target = previous-day VAH/VAL (70% time
  area) on the far side; < 1R away → 1.5R. Time stop 16:00 ET.
## Costs, data, periods, decision
XAUUSD 2012–2026 (1m from 2016 for Model V). MGC $10/pt, cost 0.40 pt. DEVELOP 2012(2016)–2020 · VALIDATE 2021–2023H1 ·
HOLDOUT 2023H2–2026 opened once for any variant passing DEVELOP (n ≥ 150, mean R > 0, CI > 0) and VALIDATE (n ≥ 50,
mean R > 0). Disclosure: the holdout window was used by Studies 002–007 for other rules.
