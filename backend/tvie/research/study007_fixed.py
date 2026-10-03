"""Study 007 phase 2 (amendment A1): every script's signals with the owner's fixed 10-point stop / 15-point target."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from tvie.config import PROJECT_ROOT
from tvie.research.study003 import load_1m

SIG = PROJECT_ROOT / "data" / "tradingview" / "signals"
MAN = PROJECT_ROOT / "data" / "tradingview" / "sources" / "manifest.json"
OUT = PROJECT_ROOT / "docs" / "studies" / "study_007"
SL, TP, COST, USD = 10.0, 15.0, 0.35, 10.0
_M1: dict = {}


def m1() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    if not _M1:
        df = load_1m(2016)
        _M1["t"] = df.index.asi8 // 10**6 if df.index.asi8[0] > 1e14 else df.index.asi8 * (1000 if df.index.asi8[0] < 1e11 else 1)
        if _M1["t"][0] > 1e14:        # ns
            _M1["t"] = df.index.asi8 // 10**6
        _M1["o"], _M1["h"], _M1["l"], _M1["c"] = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    return _M1["t"], _M1["o"], _M1["h"], _M1["l"], _M1["c"]


def simulate(sigs: list[tuple[int, int]], tf_min: int, sl=SL, tp=TP, cost=COST, max_days=5) -> pd.DataFrame:
    t, o, h, l, c = m1()
    rows, busy_until = [], -1
    for st, d in sorted(sigs):
        et = st + tf_min * 60000                              # next chart bar's open
        i = int(np.searchsorted(t, et, "left"))
        if i >= len(t) or t[i] - et > 3 * 86400000 or i <= busy_until:
            continue
        e = o[i]
        stop, tgt = e - d * sl, e + d * tp
        end = int(np.searchsorted(t, t[i] + max_days * 86400000, "left"))
        px, out, j = c[min(end, len(t) - 1)], "TIME", min(end, len(t) - 1)
        for k in range(i, min(end, len(t))):
            if (d == 1 and l[k] <= stop) or (d == -1 and h[k] >= stop):
                px = min(o[k], stop) if d == 1 else max(o[k], stop)
                out, j = "STOP", k
                break
            if (d == 1 and h[k] >= tgt) or (d == -1 and l[k] <= tgt):
                px, out, j = tgt, "TARGET", k
                break
        pts = d * (px - e) - cost
        rows.append({"signal_ms": st, "entry_ms": int(t[i]), "exit_ms": int(t[j]), "dir": d, "entry": e, "pts": pts, "outcome": out})
        busy_until = j
    return pd.DataFrame(rows)


def summarise(tr: pd.DataFrame) -> dict:
    if tr.empty:
        return {"n": 0}
    tr = tr.assign(month=pd.to_datetime(tr.entry_ms, unit="ms").dt.to_period("M").astype(str))
    eq = np.cumsum(tr.pts.to_numpy() * USD)
    monthly = tr.groupby("month").pts.sum() * USD
    win = (tr.pts > 0).mean()
    se = np.sqrt(win * (1 - win) / len(tr))
    return {"n": int(len(tr)), "win": round(float(win), 3), "win_ci95": [round(float(win - 1.96 * se), 3), round(float(win + 1.96 * se), 3)],
            "net_usd": round(float(tr.pts.sum() * USD), 0), "usd_per_trade": round(float(tr.pts.mean() * USD), 2),
            "long_n": int((tr.dir == 1).sum()), "long_usd": round(float(tr[tr.dir == 1].pts.sum() * USD), 0),
            "short_n": int((tr.dir == -1).sum()), "short_usd": round(float(tr[tr.dir == -1].pts.sum() * USD), 0),
            "max_dd_usd": round(float((np.maximum.accumulate(np.r_[0, eq])[1:] - eq).max()), 0),
            "pos_months": f"{int((monthly > 0).sum())}/{len(monthly)}", "worst_month_usd": round(float(monthly.min()), 0),
            "y2025_usd": round(float(tr[tr.month < "2026"].pts.sum() * USD), 0), "y2026_usd": round(float(tr[tr.month >= "2026"].pts.sum() * USD), 0),
            "time_exits": int((tr.outcome == "TIME").sum())}


def run() -> pd.DataFrame:
    man = {m["file"].replace(".pine", ".json"): m for m in json.loads(MAN.read_text())}
    rows = []
    for f in sorted(SIG.glob("*.json")):
        s = json.loads(f.read_text())
        m = man.get(f.name, {})
        base = {"file": f.name, "name": m.get("name"), "origin": m.get("origin"), "status": s.get("status"),
                "error": (s.get("error") or "")[:120], "chart_tf": s.get("chart_tf"),
                "signal_titles": "; ".join(f"{k}={v['role']}({v['n']})" for k, v in (s.get("titles") or {}).items())[:400]}
        sigs = [(int(x), 1) for x in s.get("long", [])] + [(int(x), -1) for x in s.get("short", [])]
        if s.get("status") != "ok" or not sigs:
            rows.append({**base, "n": 0})
            continue
        tr = simulate(sigs, int(s.get("chart_tf") or 15))
        tr.to_csv(OUT / "fixed_trades" / f.name.replace(".json", ".csv"), index=False) if (OUT / "fixed_trades").exists() else None
        rows.append({**base, "signals": len(sigs), **summarise(tr)})
    res = pd.DataFrame(rows)
    res.to_csv(OUT / "fixed_10_15_all_scripts.csv", index=False)
    return res
