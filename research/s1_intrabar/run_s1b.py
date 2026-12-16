"""S1b — the clean timing test.

1. Paired: for each trigger candle that fires in BOTH modes, compare the trade entered at minute N-5 with the trade
   entered at the next open. Same setup, same exit; only the entry time differs.
2. False breaks: trades that fired early but whose full candle did NOT confirm (the cost of entering early).
3. Random baseline with 20 seeds (instead of 1) for each mode.
Holdout cut before anything is computed. Gold 15m, exits on 1-minute bars.
"""
from __future__ import annotations

import json
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_s1 as R  # noqa: E402

from tvie.backtest import intrabar as ib  # noqa: E402
from tvie.backtest.random_exits import twin_trades  # noqa: E402
from tvie.backtest.random_exits_service import _market  # noqa: E402
from tvie.db.models import MarketDataset  # noqa: E402
from tvie.db.session import SessionLocal  # noqa: E402
from tvie.detectors.core import compute_features  # noqa: E402
from tvie.lab.dollar import Exec, oat, signals, simulate_dollar  # noqa: E402
from tvie.lab.instruments import Costs, instrument_for  # noqa: E402
from tvie.lab.service import execution_for  # noqa: E402

SEEDS = 20
K = 5


def per(t: pd.DataFrame, col="net_usd"):
    if not len(t):
        return {}
    dev = (pd.to_datetime(t["entry_time"], utc=True) < R.SPLIT).to_numpy()
    return {"dev": t.loc[dev, col].to_numpy(float), "val": t.loc[~dev, col].to_numpy(float)}


def main():
    t0 = time.time()
    db = SessionLocal()
    ds = db.get(MarketDataset, R.DS)
    inst = instrument_for(ds.symbol)
    costs = Costs.default(inst)
    df, _ = _market(R.DS, 14)
    df = df[df.index < R.CUT]
    fs = compute_features(df)
    X, _ = execution_for(db, ds)
    keep = X.ns < R.CUT.value
    X = Exec(X.ns[keep], X.o[keep], X.h[keep], X.l[keep], X.c[keep], X.day[keep], X.bar_ns,
             None if X.holes is None else X.holes[keep])
    P = ib.partial_bars(df, X.ns, X.o, X.h, X.l, X.c, K)
    FE = ib.early_featureset(df, fs, P)
    seen, out = set(), []
    for name, spec in R.rules():
        kw = dict(execution=X, one_at_a_time=False)        # paired test: every signal, no position blocking
        tc = signals(df, fs, spec)
        te = ib.remap_entries(df, signals(df, FE, spec), P, 96)
        key = (len(tc), len(te), int(tc.start.sum()) if len(tc) else 0)
        if key in seen:
            continue
        seen.add(key)
        row = {"rule": name}
        for ename, ex in R.EXITS.items():
            c = simulate_dollar(df, tc, inst, ex, costs, **kw)
            e = simulate_dollar(df, te, inst, ex, costs, **kw)
            # map to trigger bar: close trades enter at trigger+1, early trades start AT the trigger bar
            c_trig = tc.start[c["sig"].to_numpy(int)] - 1
            e_trig = te.start[e["sig"].to_numpy(int)]
            cs = pd.Series(c["net_usd"].to_numpy(float), index=c_trig)
            es = pd.Series(e["net_usd"].to_numpy(float), index=e_trig)
            cs, es = cs[~cs.index.duplicated()], es[~es.index.duplicated()]
            both = cs.index.intersection(es.index)
            only_e = es.index.difference(cs.index)       # early fired, full candle never confirmed (false break)
            only_c = cs.index.difference(es.index)       # break/sweep appeared only in the last 5 minutes
            ts = df.index
            def sp(idx, s):
                d = ts[idx] < R.SPLIT
                return {"dev": s.loc[idx[d]].to_numpy(float), "val": s.loc[idx[~d]].to_numpy(float)}
            pe, pc = sp(both, es), sp(both, cs)
            res = {}
            for p in ("dev", "val"):
                diff = pe[p] - pc[p]
                res[p] = {"pairs": int(len(diff)),
                          "early_avg": float(pe[p].mean()) if len(diff) else None,
                          "close_avg": float(pc[p].mean()) if len(diff) else None,
                          "diff_avg": float(diff.mean()) if len(diff) else None,
                          "diff_t": float(diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff)))) if len(diff) > 2 and diff.std() > 0 else None}
            fb, lc = sp(only_e, es), sp(only_c, cs)
            for p in ("dev", "val"):
                res[p]["false_break_n"] = int(len(fb[p])); res[p]["false_break_avg"] = float(fb[p].mean()) if len(fb[p]) else None
                res[p]["late_only_n"] = int(len(lc[p])); res[p]["late_only_avg"] = float(lc[p].mean()) if len(lc[p]) else None
            # random baseline, 20 seeds, per mode (same one-at-a-time rule as the engine)
            kw1 = dict(execution=X, one_at_a_time=oat(spec, True))
            for mname, tr in (("close", tc), ("early", te)):
                real = per(simulate_dollar(df, tr, inst, ex, costs, **kw1))
                rnd = {"dev": [], "val": []}
                for s in range(SEEDS):
                    tw = twin_trades(df, fs, tr, horizon=96, seed=100 + s, max_end_ns=R.CUT.value)
                    rr = per(simulate_dollar(df, tw, inst, ex, costs, **kw1))
                    for p in ("dev", "val"):
                        if rr and len(rr[p]):
                            rnd[p].append(float(rr[p].mean()))
                for p in ("dev", "val"):
                    a = float(real[p].mean()) if real and len(real[p]) else None
                    rs = np.array(rnd[p])
                    res[p][f"{mname}_real_avg"] = a
                    res[p][f"{mname}_n"] = int(len(real[p])) if real else 0
                    res[p][f"{mname}_rand_avg"] = float(rs.mean()) if len(rs) else None
                    res[p][f"{mname}_p"] = float((1 + (rs >= a).sum()) / (1 + len(rs))) if a is not None and len(rs) else None
            row[ename] = res
        out.append(row)
        w = row["wide_1000_100"]
        print(f"{name[:55]:55s} pairs {w['dev']['pairs']}/{w['val']['pairs']} early−close $ "
              f"{(w['dev']['diff_avg'] or 0):+.2f}/{(w['val']['diff_avg'] or 0):+.2f}  [{time.time()-t0:.0f}s]", flush=True)
    json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "s1b_results.json"), "w"), indent=1)
    print("DONE", len(out), f"{time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
