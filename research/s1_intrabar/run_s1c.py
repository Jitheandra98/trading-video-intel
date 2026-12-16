"""S1c — top early-entry rules vs 200 random-time draws (wide exit), early AND close mode."""
import os, sys, json, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_s1 as R
import run_s1b as B
from tvie.backtest import intrabar as ib
from tvie.backtest.random_exits import twin_trades
from tvie.backtest.random_exits_service import _market
from tvie.db.models import MarketDataset
from tvie.db.session import SessionLocal
from tvie.detectors.core import compute_features
from tvie.lab.dollar import Exec, oat, signals, simulate_dollar
from tvie.lab.instruments import Costs, instrument_for
from tvie.lab.service import execution_for
TOP = ("vid_f41fdb27d8d14886", "vid_346c2b08952641ca_text_0", "vid_346c2b08952641ca_text_1", "vid_7bd73bfda6c445c9_text_1")
db = SessionLocal(); ds = db.get(MarketDataset, R.DS); inst = instrument_for(ds.symbol); costs = Costs.default(inst)
df, _ = _market(R.DS, 14); df = df[df.index < R.CUT]; fs = compute_features(df)
X, _ = execution_for(db, ds); k = X.ns < R.CUT.value
X = Exec(X.ns[k], X.o[k], X.h[k], X.l[k], X.c[k], X.day[k], X.bar_ns, None if X.holes is None else X.holes[k])
P = ib.partial_bars(df, X.ns, X.o, X.h, X.l, X.c, 5); FE = ib.early_featureset(df, fs, P)
ex = R.EXITS["wide_1000_100"]; out = {}
for name, spec in R.rules():
    if not name.startswith(TOP): continue
    kw = dict(execution=X, one_at_a_time=oat(spec, True))
    for mode, tr in (("close", signals(df, fs, spec)), ("early", ib.remap_entries(df, signals(df, FE, spec), P, 96))):
        real = B.per(simulate_dollar(df, tr, inst, ex, costs, **kw)); rr = {"dev": [], "val": []}
        for s in range(200):
            r2 = B.per(simulate_dollar(df, twin_trades(df, fs, tr, horizon=96, seed=1000 + s, max_end_ns=R.CUT.value), inst, ex, costs, **kw))
            for p in ("dev", "val"): rr[p].append(r2[p].mean())
        res = {}
        for p in ("dev", "val"):
            a = real[p].mean(); rs = np.array(rr[p]); net = real[p]
            w, l = net[net > 0].sum(), -net[net < 0].sum()
            res[p] = dict(n=len(net), win=round((net > 0).mean(), 3), pf=round(w / l, 2), avg=round(a, 2), total=round(net.sum()),
                          rand=round(rs.mean(), 2), p=round((1 + (rs >= a).sum()) / 201, 3))
        out[f"{name}|{mode}"] = res
        print(name[:60], mode, res, flush=True)
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "s1c_results.json"), "w"), indent=1, default=float)
