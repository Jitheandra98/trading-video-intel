import json
NY_OPEN = {"feature": "time_window", "op": "eq", "value": True, "params": {"windows": [{"start": "07:00", "end": "08:30", "tz": "NY"}]}}
NY_AM = {"feature": "time_window", "op": "eq", "value": True, "params": {"windows": [{"start": "07:00", "end": "11:00", "tz": "NY"}]}}
ASIA = {"feature": "time_window", "op": "eq", "value": True, "params": {"windows": [{"start": "19:00", "end": "00:00", "tz": "NY"}]}}
rules = {
 "1_ny_open_sweeps_asia_low_buy": {"direction": "long",
   "anchor": {"event": "sweep", "params": {"pool": "asia", "side": "SELL_SIDE"}},
   "steps": [{"event": "displacement", "params": {"min_atr": 0.8, "min_body_frac": 0.5}, "within_bars": 6}],
   "filters": [NY_OPEN], "entry": {"type": "next_open"}, "stop": {"type": "sweep_extreme", "buffer_atr": 0.1},
   "target": {"type": "r_multiple", "r": 2.0}, "horizon_bars": 32, "entry_tf": "15m"},
 "2_ny_open_sweeps_asia_high_sell": {"direction": "short",
   "anchor": {"event": "sweep", "params": {"pool": "asia", "side": "BUY_SIDE"}},
   "steps": [{"event": "displacement", "params": {"min_atr": 0.8, "min_body_frac": 0.5}, "within_bars": 6}],
   "filters": [NY_OPEN], "entry": {"type": "next_open"}, "stop": {"type": "sweep_extreme", "buffer_atr": 0.1},
   "target": {"type": "r_multiple", "r": 2.0}, "horizon_bars": 32, "entry_tf": "15m"},
 "3_asia_fvg_retested_buy": {"direction": "long",
   "anchor": {"event": "fvg_created", "params": {"direction": "bullish"}},
   "filters": [ASIA], "entry": {"type": "fvg_first_touch", "within_bars": 64}, "stop": {"type": "fvg_far_edge", "buffer_atr": 0.1},
   "target": {"type": "r_multiple", "r": 2.0}, "horizon_bars": 32, "entry_tf": "15m"},
 "4_asia_ob_retested_buy": {"direction": "long",
   "anchor": {"event": "ob_created", "params": {"direction": "bullish"}},
   "filters": [ASIA], "entry": {"type": "fvg_first_touch", "within_bars": 64}, "stop": {"type": "fvg_far_edge", "buffer_atr": 0.1},
   "target": {"type": "r_multiple", "r": 2.0}, "horizon_bars": 32, "entry_tf": "15m"},
 "5_ny_breaker_buy": {"direction": "long",
   "anchor": {"event": "breaker_created", "params": {"direction": "bullish"}},
   "filters": [NY_AM], "entry": {"type": "fvg_first_touch", "within_bars": 16}, "stop": {"type": "fvg_far_edge", "buffer_atr": 0.1},
   "target": {"type": "r_multiple", "r": 2.0}, "horizon_bars": 32, "entry_tf": "15m"},
}
for k, v in rules.items():
    json.dump(v, open(f"{k}.json", "w"), indent=2)
print("written", len(rules))
