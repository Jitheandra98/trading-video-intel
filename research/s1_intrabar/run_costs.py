"""U8 costs — are the candidates still positive under realistic and harsh trading costs?
Standard: $1/side commission + 1 tick slippage on market legs (engine default for MGC).
Time-of-day: slippage ticks for a market leg = clip(median 1m range at that NY minute ÷ median 1m range of the day, 1, 6),
  i.e. 1 tick in quiet hours, more at the opens / 08:30 news minute when gold moves fastest (proxy: no fill data exists).
Harsh: +2 ticks on every leg on top of standard.
Holdout cut (< 2023-07-01)."""
import json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tvie.db.session import SessionLocal
from tvie.db.models import MarketDataset
from tvie.backtest.random_exits_service import _market
from tvie.detectors.core import compute_features
from tvie.lab.dollar import DollarExit, signals, simulate_dollar
from tvie.lab.instruments import Costs, instrument_for
from tvie.lab.service import execution_for
from tvie.lab.paper import registry, _spec
HERE = os.path.dirname(os.path.abspath(__file__))
db = SessionLocal(); ds = db.get(MarketDataset, "mds_9ffdb6f7019e438b"); inst = instrument_for(ds.symbol); costs = Costs.default(inst)
df, _ = _market(ds.id, 14); df = df[df.index < "2023-07-01"]; fs = compute_features(df); X, _ = execution_for(db, ds)
k = X.ns < pd.Timestamp("2023-07-01", tz="UTC").value
m1t = pd.to_datetime(X.ns[k], utc=True).tz_convert("America/New_York")
rng1 = pd.Series(X.h[k] - X.l[k]); minute = pd.Series(m1t.hour * 60 + m1t.minute)
tod = rng1.groupby(minute.values).median(); ratio = (tod / tod.median()).clip(1, 6)
print("slippage ticks by NY minute: max", round(ratio.max(), 2), "at", divmod(int(ratio.idxmax()), 60), "| 08:30", round(ratio.get(510, 1), 2),
      "| 09:30", round(ratio.get(570, 1), 2), "| 18:00", round(ratio.get(1080, 1), 2), "| 03:00", round(ratio.get(180, 1), 2))
SPLIT = pd.Timestamp("2021-01-01", tz="UTC"); out = {}
for c in registry()["candidates"]:
    sp = _spec(c); e = c["exit"]
    tr = signals(df, fs, sp, execution=X if sp.entry.timing != "close" else None)
    t = simulate_dollar(df, tr, inst, DollarExit(e["stop_usd"], e["target_usd"], e["time_bars"]), costs, execution=X)
    et = pd.to_datetime(t["entry_time"], utc=True).dt.tz_convert("America/New_York")
    xt = pd.to_datetime(t["exit_time"], utc=True).dt.tz_convert("America/New_York")
    tick = inst.tick_value
    en_t = ratio.reindex(et.dt.hour * 60 + et.dt.minute).fillna(1).to_numpy()
    ex_t = ratio.reindex(xt.dt.hour * 60 + xt.dt.minute).fillna(1).to_numpy()
    mkt_in = ~t.get("limit_entry", pd.Series(False, index=t.index)).to_numpy(bool) if "limit_entry" in t else np.full(len(t), sp.entry.type in ("next_open", "close"))
    mkt_out = (t["outcome"] != "target").to_numpy()
    extra_tod = tick * ((en_t - 1) * mkt_in + (ex_t - 1) * mkt_out)
    extra_harsh = tick * 2 * (1 + 1)
    net = t["net_usd"].to_numpy(float); dev = (pd.to_datetime(t["entry_time"], utc=True) < SPLIT).to_numpy()
    row = {}
    for name, v in (("standard", net), ("time_of_day", net - extra_tod), ("harsh_+2ticks", net - extra_harsh)):
        row[name] = {"dev": round(float(v[dev].mean()), 2), "val": round(float(v[~dev].mean()), 2)}
    out[c["id"]] = row
    print(f"{c['id']:18s} " + " | ".join(f"{k}: {v['dev']:+.2f} / {v['val']:+.2f}" for k, v in row.items()), flush=True)
json.dump(out, open(os.path.join(HERE, "u8_costs.json"), "w"), indent=1)
