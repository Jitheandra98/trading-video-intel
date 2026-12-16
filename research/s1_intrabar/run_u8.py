"""U8: candidates on every lake market (holdout cut by the Lab's own periods), owner-style exit scaled by ATR."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tvie.db.session import SessionLocal
from tvie.lab.crossmarket import across_markets
from tvie.lab.paper import registry, _spec
HERE = os.path.dirname(os.path.abspath(__file__))
SYMS = ["XAUUSD", "XAGUSD", "EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDCAD", "USDCHF", "USDJPY", "UDXUSD", "SPXUSD", "BTCUSDT", "ETHUSDT"]
out = {}
for c in registry()["candidates"]:
    with SessionLocal() as db:
        r = across_markets(db, timeframe="15m", spec=_spec(c).model_dump(mode="json"), stop_atr=30.0, target_r=0.12,
                           time_stop_bars=96, symbols=SYMS, progress=lambda d, t: None)
    out[c["id"]] = r
    print("==", c["id"], flush=True)
    print("   summary", r["summary"], flush=True)
    for row in r.get("rows", []):
        d, v = row["dev"], row["val"]
        print(f"   {row['symbol']:8s} {row['status']:28s} dev n{d['n']} R{(d['avg_r'] or 0):+.3f} p{d.get('vs_twin_p')} | val n{v['n']} R{(v['avg_r'] or 0):+.3f} p{v.get('vs_twin_p')}", flush=True)
json.dump(out, open(os.path.join(HERE, "u8_markets.json"), "w"), indent=1, default=str)
print("DONE")
