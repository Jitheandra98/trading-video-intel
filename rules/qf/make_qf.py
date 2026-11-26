"""Quantum Flow buy/sell ideas -> Strategy Lab rule-builder rules (long + mirrored short).
Source: 144 unique QF Pine scripts (~80 families). Each rule lists the scripts it comes from and what the builder
cannot express yet. Run: python3 make_qf.py"""
import json, copy, pathlib

def htf(d):  # QF 'biasAllowBuy': higher-timeframe close vs EMA 50 (1h on a 15m chart)
    return {"feature": "htf_trend", "op": "eq", "value": "bullish" if d == "long" else "bearish", "params": {"tf": "1h", "ema": 50}}

SHIFT = {"event": "displacement", "params": {"min_atr": 1.0, "min_body_frac": 0.6}, "within_bars": 3}   # QF shiftBull
KZ = {"feature": "session", "op": "in", "value": ["london", "ny_am"]}

R = [
 ("qf01_zone_ob_retest", "Order block retest with HTF bias (QF setupA / v16 OB-retest)",
  "v12.4–v17 INSTITUTIONAL GOLD/FUTURES ENGINE setupA, v16.2 obRetestBull, QF CORE OB/FVG",
  {"anchor": {"event": "ob_created", "params": {}}, "filters": ["HTF"], "entry": {"type": "fvg_first_touch", "within_bars": 32}},
  "QF also waits for a shift candle inside the zone before entering; the builder enters on the first touch."),
 ("qf02_fvg_ce", "FVG consequent-encroachment (50%) entry with HTF bias (v23 FVG CE)",
  "v23 FVG CE + TP TIERS fvgCEBuyTrigger, v25 RSI EDGE MERGED",
  {"anchor": {"event": "fvg_created", "params": {}}, "filters": ["HTF"], "entry": {"type": "fvg_ce", "within_bars": 32}},
  "QF's first-touch-only and chop/streak pauses are not modelled."),
 ("qf03_breaker_retest", "Breaker block retest with HTF bias (v18 breakerBullR)",
  "v18 DISCIPLINED / v18.1 FIXED / v19 CONFIGURABLE (breakerBullR in anyBullZone)",
  {"anchor": {"event": "breaker_created", "params": {}}, "filters": ["HTF"], "entry": {"type": "fvg_first_touch", "within_bars": 32}},
  "QF's premium/discount gate and 'not near an opposite OB' guard are not modelled."),
 ("qf04_ifvg_retest", "Inverse FVG retest with HTF bias (QF setupC)",
  "v12.4–v17 setupC (ifvBullR + bias + shift)",
  {"anchor": {"event": "ifvg_created", "params": {}}, "filters": ["HTF"], "entry": {"type": "fvg_first_touch", "within_bars": 32}},
  "Shift candle after the touch not modelled."),
 ("qf05_asia_sweep_shift", "Asia (previous Tokyo) low sweep + shift candle + HTF bias (QF setupB)",
  "v12.4–v17 setupB, v25 ULTIMATE swpSource 'Prev TK Lo', v17.2 SWEEP & TURN",
  {"anchor": {"event": "sweep", "params": {"pool": "asia"}}, "steps": ["SHIFT"], "filters": ["HTF"], "entry": {"type": "next_open"}},
  "QF also requires a rejection wick on the sweep bar (lower wick > 30%); approximated by the shift candle."),
 ("qf06_swing_sweep_shift", "Swing-low sweep + shift candle + HTF bias (QF LEAN)",
  "quantum_flow_lean BUY (bias + displacement + swept low), v22 ENGINE BAY eng_swpBuy",
  {"anchor": {"event": "sweep", "params": {"pool": "swing"}}, "steps": ["SHIFT"], "filters": ["HTF"], "entry": {"type": "next_open"}},
  "LEAN also needs price inside a zone; not combined here."),
 ("qf07_pdl_sweep_reclaim", "Previous-day low swept and closed back above (QF PRO v2 MEASURED)",
  "QUANTUM_FLOW_PRO_v2_MEASURED sweepPdl, sweep reclaim family",
  {"anchor": {"event": "sweep", "params": {"pool": "pdl"}}, "filters": ["HTF"], "entry": {"type": "close"}},
  "PRO v2 adds a score (VWAP, volume, regime) that the builder cannot compute."),
 ("qf08_any_sweep_reclaim", "Any liquidity sweep (PDL, Asia, swing) reclaimed (QF PRO v2 bullSweep)",
  "QUANTUM_FLOW_PRO_v2_MEASURED bullSweep = PDL or Asia low or swing low",
  {"anchor": {"event": "sweep", "params": {}}, "filters": ["HTF"], "entry": {"type": "close"}},
  "Score gate not modelled."),
 ("qf09_sweep_ote", "Sweep + displacement, enter at the 70.5% OTE retrace in discount (QF setupD / oteReaction)",
  "v12.4–v17 setupD (extDisc + sweep + shift), oteReaction zone, v18 ENTRY MODELS oteB",
  {"anchor": {"event": "sweep", "params": {}}, "steps": [{"event": "displacement", "params": {"min_atr": 1.0, "min_body_frac": 0.6}, "within_bars": 6}],
   "filters": ["HTF"], "entry": {"type": "ote", "level": 0.705, "within_bars": 12}}, ""),
 ("qf10_choch_at_zone", "CHoCH after an order block forms (v17.x 'CHoCH@ZONE')",
  "v17.1 RESEARCH / v17.2 DELIVERY / v18 DELIVERY ENGINE setupName CHoCH@ZONE",
  {"anchor": {"event": "ob_created", "params": {}}, "steps": [{"event": "choch", "params": {}, "within_bars": 16}], "filters": ["HTF"], "entry": {"type": "next_open"}},
  "QF requires price to be INSIDE the zone when the CHoCH prints; the builder only orders the events."),
 ("qf11_bos_fvg_retest", "BOS that leaves an FVG, enter on the FVG retest (QF 'BOS RETEST')",
  "v17.x retestBullR 'BOS RETEST', v22 eng_bosBuy",
  {"anchor": {"event": "bos", "params": {}}, "steps": [{"event": "fvg_created", "params": {}, "within_bars": 3}], "filters": ["HTF"],
   "entry": {"type": "fvg_first_touch", "within_bars": 24}}, "QF retests the broken level itself; the builder uses the FVG the break left."),
 ("qf12_killzone_choch", "CHoCH in the London / NY killzone (QF 10/10 OPTIMIZED buyS)",
  "104 Ultimate Trading System 10/10 (COC_UP/BOS_UP + killzone), 130 ALL-SESSION MASTER",
  {"anchor": {"event": "choch", "params": {}}, "filters": ["HTF", "KZ"], "entry": {"type": "next_open"}},
  "Pressure / SIGNAL_SCORE (volume based) not modelled."),
]

out = pathlib.Path(__file__).parent
index = []
for key, title, src, body, gap in R:
    for d in ("long", "short"):
        b = copy.deepcopy(body)
        a = b["anchor"]
        if a["event"] == "sweep":
            a["params"]["side"] = "SELL_SIDE" if d == "long" else "BUY_SIDE"
            if d == "short" and a["params"].get("pool") == "pdl":
                a["params"]["pool"] = "pdh"
        else:
            a["params"]["direction"] = "bullish" if d == "long" else "bearish"
        steps = []
        for s in b.get("steps", []):
            s = copy.deepcopy(SHIFT if s == "SHIFT" else s)
            if s["event"] in ("displacement", "fvg_created", "choch", "bos"):
                s["params"]["direction"] = "bullish" if d == "long" else "bearish"
            steps.append(s)
        b["steps"] = steps
        b["filters"] = [htf(d) if f == "HTF" else KZ for f in b["filters"]]
        spec = {"direction": d, **b, "horizon_bars": 32, "entry_tf": "15m"}
        name = f"{key}_{'buy' if d == 'long' else 'sell'}"
        json.dump(spec, open(out / f"{name}.json", "w"), indent=2)
        index.append({"file": f"{name}.json", "title": title + (" — BUY" if d == "long" else " — SELL (mirror)"), "from": src, "not_modelled": gap})
json.dump(index, open(out / "index.json", "w"), indent=1)
print(len(index), "rules")
