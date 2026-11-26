"""Volatility, Algo Trader and institutional rules for the rule builder (owner 2026-11-26).
Writes rules/volatility, rules/algotrader, rules/institutional (long + short each, unless one-sided)."""
import json, pathlib, copy
root = pathlib.Path(__file__).parent
NY = lambda a, b: {"feature": "time_window", "op": "eq", "value": True, "params": {"windows": [{"start": a, "end": b, "tz": "NY"}]}}
HTF = lambda d: {"feature": "htf_trend", "op": "eq", "value": "bullish" if d == "long" else "bearish", "params": {"tf": "1h", "ema": 50}}
GATE = {"feature": "atr_ratio", "op": "eq", "value": [0.0, 2.5]}          # skip the most extreme volatility bars
ATRSTOP = lambda m: {"type": "atr", "atr_mult": m}
R = {
 "volatility": [
  ("vol01_squeeze_breakout_trend", "Squeeze → breakout with the 1h trend (vol rule 1)", "ATR(14) < 0.6×ATR(100) in last 5 bars, close breaks 20-bar range",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "vol_squeeze_break", "ratio": 0.6, "range": 20}}, "filters": [HTF(d)],
              "entry": {"type": "next_open"}, "stop": ATRSTOP(1.5), "target": {"type": "r_multiple", "r": 2.0}, "horizon_bars": 16}),
  ("vol02_jump_follow_ny", "Jump follow 08:20–10:30 NY (vol rule 2)", "|return| ≥ 4 × robust local vol (Lee–Mykland), follow it",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "jump", "k": 4.0}}, "filters": [NY("08:20", "10:30")],
              "entry": {"type": "next_open"}, "stop": ATRSTOP(1.5), "target": {"type": "r_multiple", "r": 2.0}, "horizon_bars": 36}),
  ("vol03_jump_fade_asia", "Jump fade in quiet Asia hours (vol rule 3)", "|J| ≥ 4 between 19:00–02:00 NY, fade it",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "jump", "k": 4.0, "fade": True}}, "filters": [NY("19:00", "02:00")],
              "entry": {"type": "next_open"}, "stop": ATRSTOP(1.5), "target": {"type": "r_multiple", "r": 1.0}, "horizon_bars": 12}),
  ("vol04_em_fade_range_day", "Expected-move fade on a range day (vol rule 4)", "first hour < 0.5 EM (EWMA/GARCH daily forecast), fade open ± 1 EM",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "em_fade", "start": "08:20", "minutes": 60, "end": "12:00", "k": 1.0, "narrow": 0.5}},
              "entry": {"type": "close"}, "stop": ATRSTOP(2.0), "target": {"type": "r_multiple", "r": 1.0}, "horizon_bars": 20}),
  ("vol05_em_break_trend_day", "Expected-move breakout on a trend day (vol rule 5)", "first hour ≥ 0.8 EM, trade the first break of the first-hour range",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "em_break", "start": "08:20", "minutes": 60, "end": "13:30", "k": 0.8}},
              "entry": {"type": "next_open"}, "stop": ATRSTOP(1.5), "target": {"type": "r_multiple", "r": 2.0}, "horizon_bars": 20}),
  ("vol06_donchian_trend", "Volatility-sized trend breakout (vol rule 6, turtle style)", "close beyond 55-bar high/low, ATR stop (daily/4h use)",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "donchian_break", "length": 55}}, "filters": [GATE],
              "entry": {"type": "next_open"}, "stop": ATRSTOP(2.0), "target": {"type": "r_multiple", "r": 3.0}, "horizon_bars": 60}),
 ],
 "algotrader": [
  ("at01_bb_squeeze_fire", "Algo Trader: Bollinger-in-Keltner squeeze fires", "algotrader/strategies/bollinger_squeeze.py",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "bb_squeeze_fire"}}, "entry": {"type": "next_open"}, "stop": ATRSTOP(1.5),
              "target": {"type": "r_multiple", "r": 2.0}, "horizon_bars": 32}),
  ("at02_rsi_reversion", "Algo Trader: RSI(14) < 30 above SMA200 (mirror > 70 below)", "algotrader/strategies/rsi_mean_reversion.py",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "rsi_reversion"}}, "entry": {"type": "next_open"}, "stop": ATRSTOP(2.0),
              "target": {"type": "r_multiple", "r": 1.0}, "horizon_bars": 32}),
  ("at03_sma_cross", "Algo Trader: SMA 20/50 crossover", "algotrader/strategies/sma_crossover.py",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "sma_cross", "fast": 20, "slow": 50}}, "entry": {"type": "next_open"},
              "stop": ATRSTOP(2.0), "target": {"type": "r_multiple", "r": 3.0}, "horizon_bars": 96}),
  ("at04_td9_reversal", "Algo Trader: TD Sequential setup 9 reversal", "algotrader/strategies/td_sequential_reversal.py",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "td9"}}, "entry": {"type": "next_open"}, "stop": ATRSTOP(1.5),
              "target": {"type": "r_multiple", "r": 1.5}, "horizon_bars": 24}),
 ],
 "institutional": [
  ("in01_opening_range_breakout", "Opening-range breakout, first 30 min after 09:30 (Zarattini et al.)", "first close outside the 09:30–10:00 range, exit by close",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "opening_range_break", "start": "09:30", "minutes": 30, "end": "15:30"}},
              "entry": {"type": "next_open"}, "stop": ATRSTOP(1.0), "target": {"type": "r_multiple", "r": 10.0}, "horizon_bars": 72}),
  ("in02_gold_comex_orb", "Gold COMEX-open range breakout (08:20 + 30 min)", "first close outside 08:20–08:50 range",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "opening_range_break", "start": "08:20", "minutes": 30, "end": "13:30"}},
              "entry": {"type": "next_open"}, "stop": ATRSTOP(1.0), "target": {"type": "r_multiple", "r": 10.0}, "horizon_bars": 60}),
  ("in03_intraday_momentum", "Intraday momentum: prior close→10:00 return sets the last-half-hour trade (Gao et al. 2018)", "enter 15:30, exit 16:00",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "clock", "at": "15:30", "momentum": {"start": "16:00", "end": "10:00"}}},
              "entry": {"type": "close"}, "stop": ATRSTOP(3.0), "target": {"type": "r_multiple", "r": 10.0}, "horizon_bars": 6}),
  ("in04_turn_of_month", "Turn of the month: buy the close 2 days before month-end, hold 4 trading days (Lakonishok & Smidt)", "use DAILY data (SPY/QQQ/IWM/GLD)",
   lambda d: {"anchor": {"event": "signal", "params": {"kind": "clock", "at": "every_bar"}},
              "filters": [{"feature": "calendar", "op": "eq", "value": "day", "params": {"tdom_end": [-2, -2]}}],
              "entry": {"type": "close"}, "stop": ATRSTOP(4.0), "target": {"type": "r_multiple", "r": 10.0}, "horizon_bars": 4, "entry_tf": "1d"}),
 ],
}
ONE_SIDED = {"in04_turn_of_month": "long"}
for group, rules in R.items():
    (root / group).mkdir(exist_ok=True)
    idx = []
    for key, title, src, fn in rules:
        for d in ([ONE_SIDED[key]] if key in ONE_SIDED else ["long", "short"]):
            spec = {"direction": d, "steps": [], "filters": [], "entry_tf": "15m" if group != "institutional" else "5m", **fn(d)}
            f = f"{key}_{'buy' if d == 'long' else 'sell'}.json"
            json.dump(spec, open(root / group / f, "w"), indent=2)
            idx.append({"file": f, "title": f"{title} — {'BUY' if d == 'long' else 'SELL'}", "from": src, "not_modelled": ""})
    json.dump(idx, open(root / group / "index.json", "w"), indent=1)
    print(group, len(idx))
