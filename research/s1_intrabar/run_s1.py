"""Study S1 — does entering inside the candle (last k minutes) beat waiting for the close?

For every rule whose trigger is a close-based BOS / CHoCH / sweep entered at the next open, compare:
  close    : today's engine (trigger on the full candle, enter at the next candle's open)
  last_5m  : trigger re-checked on the partial candle at minute N-5, enter at that minute's open
  last_2m  : same at minute N-2
each against random-time entries (same count, same NY clock time, ±30 days, same exit).
Gold 15m lake, exits walked on 1-minute bars, holdout (>= 2023-07-01) cut off BEFORE anything is computed.
"""
from __future__ import annotations

import glob
import json
import os
import sys
import time

import numpy as np
import pandas as pd

from tvie.backtest import intrabar as ib
from tvie.backtest.random_exits import twin_trades
from tvie.backtest.random_exits_service import _market
from tvie.db.models import MarketDataset
from tvie.db.session import SessionLocal
from tvie.hypotheses.spec import HypothesisSpec
from tvie.lab.dollar import DollarExit, Exec, oat, signals, simulate_dollar
from tvie.lab.instruments import Costs, instrument_for
from tvie.lab.service import execution_for

DS = "mds_9ffdb6f7019e438b"          # gold 15m lake
CUT = pd.Timestamp("2023-07-01", tz="UTC")
SPLIT = pd.Timestamp("2021-01-01", tz="UTC")
HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, "..", "..", "rules")
EXITS = {"wide_1000_100": DollarExit(1000, 100, 96), "std_150_300": DollarExit(150, 300, 96)}
KS = (5, 2)


def rules() -> list[tuple[str, HypothesisSpec]]:
    out = []
    for f in sorted(glob.glob(f"{RULES}/owner/*.json") + glob.glob(f"{RULES}/replay/*.json") + glob.glob(f"{RULES}/videos_before_2026-12-15/*.json")  # frozen snapshot the study ran on):
        try:
            s = json.load(open(f))
        except Exception:
            continue
        if not isinstance(s, dict) or "anchor" not in s or s.get("entry_tf", "15m") != "15m":
            continue
        last = s["steps"][-1]["event"] if s.get("steps") else s["anchor"]["event"]
        if s["entry"]["type"] not in ("next_open", "close") or last not in ib.TRIGGERS:
            continue
        for k in ("source_exit", "unused_values", "spec_version", "entry_tf"):
            s.pop(k, None)
        out.append((os.path.basename(f)[:-5], HypothesisSpec.model_validate(s)))
    return out


def stats(t: pd.DataFrame) -> dict:
    if not len(t):
        return {"n": 0}
    net = t["net_usd"].to_numpy(float)
    w, l = net[net > 0].sum(), -net[net < 0].sum()
    eq = np.cumsum(net)
    return {"n": int(len(net)), "win": round(float((net > 0).mean()), 3), "pf": round(float(w / l), 3) if l > 0 else None,
            "avg": round(float(net.mean()), 2), "net": round(float(net.sum()), 0),
            "dd": round(float((np.maximum.accumulate(eq) - eq).max()), 0)}


def split(t: pd.DataFrame, tr_ns: np.ndarray) -> dict:
    if not len(t):
        return {"dev": {"n": 0}, "val": {"n": 0}}
    m = (pd.to_datetime(t["entry_time"], utc=True) < SPLIT).to_numpy()
    return {"dev": stats(t[m]), "val": stats(t[~m])}


def main(limit: int | None = None):
    t0 = time.time()
    db = SessionLocal()
    ds = db.get(MarketDataset, DS)
    inst = instrument_for(ds.symbol)
    costs = Costs.default(inst)
    df_all, _ = _market(DS, 14)
    df = df_all[df_all.index < CUT]
    from tvie.detectors.core import compute_features
    fs = compute_features(df)
    X, label = execution_for(db, ds)
    keep = X.ns < CUT.value
    X = Exec(X.ns[keep], X.o[keep], X.h[keep], X.l[keep], X.c[keep], X.day[keep], X.bar_ns,
             None if X.holes is None else X.holes[keep])
    print(f"data {df.index[0]} → {df.index[-1]}  {len(df)} bars; exits on {label}; {time.time()-t0:.0f}s", flush=True)
    P = {k: ib.partial_bars(df, X.ns, X.o, X.h, X.l, X.c, k) for k in KS}
    FE = {k: ib.early_featureset(df, fs, P[k]) for k in KS}
    print(f"partial candles ready {time.time()-t0:.0f}s", flush=True)
    rs = rules()[:limit] if limit else rules()
    out = []
    for name, spec in rs:
        row = {"rule": name, "direction": spec.direction}
        modes = {"close": signals(df, fs, spec)}
        for k in KS:
            modes[f"last_{k}m"] = ib.remap_entries(df, signals(df, FE[k], spec), P[k], 96)
        for mname, tr in modes.items():
            for ename, ex in EXITS.items():
                kw = dict(execution=X, one_at_a_time=oat(spec, True))
                tt = simulate_dollar(df, tr, inst, ex, costs, **kw)
                tw = twin_trades(df, fs, tr, horizon=96, seed=11, max_end_ns=CUT.value)
                rt = simulate_dollar(df, tw, inst, ex, costs, **kw)
                row[f"{mname}|{ename}"] = {"rule": split(tt, None), "random": split(rt, None)}
        out.append(row)
        c = row["close|wide_1000_100"]["rule"]; e = row["last_5m|wide_1000_100"]["rule"]
        print(f"{name[:60]:60s} close n={c['dev'].get('n')}/{c['val'].get('n')} pf={c['dev'].get('pf')}/{c['val'].get('pf')}"
              f" | last5 n={e['dev'].get('n')}/{e['val'].get('n')} pf={e['dev'].get('pf')}/{e['val'].get('pf')}"
              f"  [{time.time()-t0:.0f}s]", flush=True)
    json.dump(out, open(os.path.join(HERE, "s1_results.json"), "w"), indent=1, default=str)
    print("DONE", len(out), "rules", f"{time.time()-t0:.0f}s")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
