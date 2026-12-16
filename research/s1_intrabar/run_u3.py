"""U3 run: exit lab on the current candidates (holdout untouched)."""
import json, glob, os, sys
from tvie.db.session import SessionLocal
from tvie.lab.exits import exit_lab
HERE = os.path.dirname(os.path.abspath(__file__)); RULES = os.path.join(HERE, "..", "..", "rules")
def load(pat, timing=None):
    s = json.load(open(glob.glob(os.path.join(RULES, pat))[0]))
    for k in ("source_exit", "unused_values", "spec_version", "entry_tf"): s.pop(k, None)
    if timing: s["entry"]["timing"] = timing
    return s
C = {"Rule 6 BUY": load("owner/6_asia_london_ob_ny_touch_buy.json"),
     "Rule 7 SELL": load("owner/7_any_ob_first_touch_sell.json"),
     "Ascending channel OB (last 5m)": load("videos/vid_f41fdb27d8d14886*.json", "last_5m"),
     "Bullish order-flow zone (last 5m)": load("videos/vid_346c2b08952641ca_text_0*.json", "last_5m"),
     "Bearish order-flow zone (last 5m)": load("videos/vid_346c2b08952641ca_text_1*.json", "last_5m"),
     "Liquidity Run (last 5m)": load("videos/vid_7bd73bfda6c445c9_text_1*.json", "last_5m")}
out = {}
db = SessionLocal()
for name, s in C.items():
    r = exit_lab(db, dataset_id="mds_9ffdb6f7019e438b", spec=s); out[name] = r
    print("==", name, flush=True)
    for row in r["rows"]:
        d, v = row["dev"], row["val"]
        print(f"  {row['exit'][:48]:48s} dev n{d.get('n')} {d.get('avg')} (rand {d.get('random_avg')}) | val n{v.get('n')} {v.get('avg')} (rand {v.get('random_avg')}) | DD {row['risk'].get('max_drawdown')} acct {row['risk'].get('account_needed')}", flush=True)
json.dump(out, open(os.path.join(HERE, "u3_exit_lab.json"), "w"), indent=1, default=str)
