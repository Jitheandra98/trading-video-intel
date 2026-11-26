"""Owner's confluence hypotheses (2026-11-26): the highest-win-rate pieces of Quantum Flow + Station joined into ONE
rule. Picked on 2019-2021 win rate only (rules/combo_scan_gold15m_v2.csv). Each is a base QF entry that is taken only when
the Station sweep-and-turn (sweep -> CHoCH, London/NY AM, 1h trend) has COMPLETED in the 16 bars (4 h on 15m) before it."""
import json, pathlib
here = pathlib.Path(__file__).parent; rules = here.parent
PAIRS = [("confluence01_station_turn_ifvg", "qf04_ifvg_retest", "Station sweep-and-turn + QF inverse-FVG retest"),
         ("confluence02_station_turn_fvg_ce", "qf02_fvg_ce", "Station sweep-and-turn + QF FVG 50% (CE) entry")]
idx = []
for key, base, title in PAIRS:
    for side in ("buy", "sell"):
        spec = json.load(open(rules / "qf" / f"{base}_{side}.json"))
        spec["confirm"] = [{"name": "Station sweep-and-turn", "within_bars": 16,
                            "spec": json.load(open(rules / "station" / f"station02_sweep_turn_{side}.json"))}]
        f = f"{key}_{side}.json"
        json.dump(spec, open(here / f, "w"), indent=2)
        idx.append({"file": f, "title": f"CONFLUENCE: {title} — {side.upper()}",
                    "from": f"{base} (Quantum Flow) confirmed by station02 (THE STATION v7) within 4 h",
                    "not_modelled": "Station's named supply/demand 'station'; QF's shift candle after the touch"})
json.dump(idx, open(here / "index.json", "w"), indent=1)
print(len(idx), "confluence rules")
