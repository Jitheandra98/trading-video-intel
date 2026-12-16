"""S2 — do market feelings just before entry separate the winners from the losers? (Rules 6 BUY, 7 SELL, 7 BUY)
Feeling = any of the 4 completed 15m candles before the entry candle. Develop 2012–20 picks; validate 2021–Jun 2023 checks.
A "skip" is only worth keeping if skipping it raises $/trade in BOTH periods with ≥ 30 / 10 trades removed."""
import json, os
import numpy as np, pandas as pd
from tvie.db.session import SessionLocal
from tvie.db.models import MarketDataset
from tvie.backtest.random_exits_service import _market
from tvie.detectors.core import compute_features
from tvie.detectors.feel import FEELINGS, feelings
from tvie.lab.dollar import DollarExit, signals, simulate_dollar
from tvie.lab.instruments import Costs, instrument_for
from tvie.lab.service import execution_for
from tvie.hypotheses.spec import HypothesisSpec
HERE = os.path.dirname(os.path.abspath(__file__)); RULES = os.path.join(HERE, "..", "..", "rules", "owner")
db = SessionLocal(); ds = db.get(MarketDataset, "mds_9ffdb6f7019e438b"); inst = instrument_for(ds.symbol); costs = Costs.default(inst)
df, _ = _market(ds.id, 14); df = df[df.index < "2023-07-01"]; fs = compute_features(df); X, _ = execution_for(db, ds)
names = feelings(df); SPLIT = pd.Timestamp("2021-01-01", tz="UTC")
out = {}
for f, ex in (("6_asia_london_ob_ny_touch_buy", DollarExit(1000, 75, 96)), ("7_any_ob_first_touch_sell", DollarExit(900, 100, 96)),
              ("7_any_ob_first_touch_buy", DollarExit(900, 100, 96))):
    s = json.load(open(os.path.join(RULES, f + ".json"))); s.pop("source_exit", None)
    tr = signals(df, fs, HypothesisSpec.model_validate(s))
    t = simulate_dollar(df, tr, inst, ex, costs, execution=X)
    st = tr.start[t["sig"].to_numpy(int)]
    before = [set(names[max(0, b - 4):b]) - {""} for b in st]
    net = t["net_usd"].to_numpy(float); dev = (pd.to_datetime(t["entry_time"], utc=True) < SPLIT).to_numpy()
    base = {"dev": net[dev].mean(), "val": net[~dev].mean()}
    rows = []
    for fe in FEELINGS:
        has = np.array([fe in b for b in before])
        r = {"feel": fe}
        for p, m in (("dev", dev), ("val", ~dev)):
            r[f"{p}_n_with"] = int((has & m).sum()); r[f"{p}_avg_with"] = round(float(net[has & m].mean()), 2) if (has & m).any() else None
            r[f"{p}_avg_skip"] = round(float(net[~has & m].mean()), 2) if (~has & m).any() else None
        r["skip_helps_both"] = bool(r["dev_n_with"] >= 30 and r["val_n_with"] >= 10 and r["dev_avg_skip"] > base["dev"] and r["val_avg_skip"] > base["val"])
        rows.append(r)
    out[f] = {"base": {k: round(v, 2) for k, v in base.items()}, "n": [int(dev.sum()), int((~dev).sum())], "rows": rows}
    print("==", f, "base $/trade", out[f]["base"], "n", out[f]["n"])
    for r in sorted(rows, key=lambda r: (r["dev_avg_with"] or 0)):
        if r["dev_n_with"] >= 30:
            print(f"   {r['feel']:16s} with: dev {r['dev_avg_with']:+7.2f} (n{r['dev_n_with']}) val {r['val_avg_with'] if r['val_avg_with'] is not None else 'na':>7} (n{r['val_n_with']}) | skip → dev {r['dev_avg_skip']:+.2f} val {r['val_avg_skip']:+.2f} {'<< HELPS BOTH' if r['skip_helps_both'] else ''}")
json.dump(out, open(os.path.join(HERE, "s2_feel.json"), "w"), indent=1)
