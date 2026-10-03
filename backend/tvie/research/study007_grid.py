"""Study 007 amendment A2 — scalping exit grid on every script's entries, 3-stage selection.

Exits are simulated on 1-minute bars from the entry (next chart bar open after the signal):
  stop first; break-even stop (entry price) is active from the minute AFTER the trigger minute; a stop that is
  gapped through fills at the minute's open; time stop exits at that minute's close. Cost 0.35 pt per trade.
"""
from __future__ import annotations

import hashlib
import itertools
import json

import numpy as np
import pandas as pd

from tvie.config import PROJECT_ROOT
from tvie.research.study007_fixed import COST, MAN, SIG, USD, m1

OUT = PROJECT_ROOT / "docs" / "studies" / "study_007"
SLS, TPS, BES, TSS = (5.0, 10.0, 15.0, 25.0), (3.0, 5.0, 7.5, 10.0, 15.0), (None, 3.0, 5.0), (60, 240)
GRID = [(sl, tp, be, ts) for sl, tp, be, ts in itertools.product(SLS, TPS, BES, TSS) if be is None or be < tp]
DEV = ("2025-01-01", "2026-01-01")
VAL = ("2026-01-01", "2026-09-26")
L = max(TSS)


def _ms(s: str) -> int:
    return int(pd.Timestamp(s, tz="UTC").value // 10**6)


def build_paths(sigs: list[tuple[int, int]], tf_min: int):
    """Direction-normalised minute paths for every signal: favourable, adverse (low/high), adverse at open, close P&L."""
    t, o, h, l, c = m1()
    rows = []
    for st, d in sorted(sigs):
        et = st + tf_min * 60000
        i = int(np.searchsorted(t, et, "left"))
        if i + L >= len(t) or t[i] - et > 3 * 86400000:
            continue
        rows.append((i, d))
    if not rows:
        return None
    idx = np.array([r[0] for r in rows])
    d = np.array([r[1] for r in rows], dtype=float)[:, None]
    win = idx[:, None] + np.arange(L)[None, :]
    e = o[idx][:, None]
    H, Lo, O, C = h[win], l[win], o[win], c[win]
    fav = np.where(d > 0, H - e, e - Lo)
    adv = np.where(d > 0, e - Lo, H - e)
    advo = np.where(d > 0, e - O, O - e)
    advo[:, 0] = 0.0
    clo = d * (C - e)
    return {"i": idx, "t": t[idx], "tm": t[win], "dir": d[:, 0], "fav": fav, "adv": adv, "advo": advo, "clo": clo}


def _first(mask: np.ndarray, default: int) -> np.ndarray:
    any_ = mask.any(1)
    return np.where(any_, mask.argmax(1), default)


def exits(P: dict, sl: float, tp: float, be: float | None, ts: int):
    fav, adv, advo, clo = P["fav"][:, :ts], P["adv"][:, :ts], P["advo"][:, :ts], P["clo"][:, :ts]
    big = ts
    k_tp = _first(fav >= tp, big)
    k_sl = _first(adv >= sl, big)
    k_stop, stop_amt = k_sl, np.full(len(k_sl), sl)
    if be is not None:
        k_trig = _first(fav >= be, big)
        cols = np.arange(ts)[None, :]
        k_bes = _first((adv >= 0) & (cols > k_trig[:, None]), big)
        use_be = k_bes < k_sl
        k_stop = np.where(use_be, k_bes, k_sl)
        stop_amt = np.where(use_be, 0.0, sl)
    k = np.minimum(np.minimum(k_stop, k_tp), ts - 1)
    rows = np.arange(len(k))
    is_stop = k_stop <= k_tp
    is_stop &= k_stop < big
    is_tp = ~is_stop & (k_tp < big) & (k_tp <= k)
    gap = advo[rows, k]
    pnl = np.where(is_stop, -np.maximum(stop_amt, gap), np.where(is_tp, tp, clo[rows, k]))
    out = np.where(is_stop, np.where(stop_amt == 0, "BE", "STOP"), np.where(is_tp, "TARGET", "TIME"))
    return k, pnl - COST, out


def one_at_a_time(P: dict, k: np.ndarray) -> np.ndarray:
    entry_t, exit_t = P["t"], P["tm"][np.arange(len(k)), k]
    keep = np.zeros(len(k), dtype=bool)
    busy = -1
    for j in range(len(k)):
        if entry_t[j] > busy:
            keep[j] = True
            busy = exit_t[j]
    return keep


def metrics(t_ms: np.ndarray, pts: np.ndarray, iters: int = 400) -> dict:
    n = len(pts)
    if n == 0:
        return {"n": 0}
    usd = pts * USD
    wins, losses = usd[usd > 0].sum(), -usd[usd < 0].sum()
    rng = np.random.default_rng(7)
    bs = usd[rng.integers(0, n, (iters, n))].mean(1) if n >= 10 else np.array([np.nan])
    months = pd.Series(usd, index=pd.to_datetime(t_ms, unit="ms")).resample("ME").sum()
    eq = np.cumsum(usd)
    return {"n": int(n), "win": round(float((usd > 0).mean()), 3), "net_usd": round(float(usd.sum()), 0),
            "usd_per_trade": round(float(usd.mean()), 2), "pf": round(float(wins / losses), 2) if losses > 0 else None,
            "ci_low": round(float(np.quantile(bs, 0.025)), 2), "pos_months": int((months > 0).sum()), "months": int(len(months)),
            "max_dd_usd": round(float((np.maximum.accumulate(np.r_[0, eq])[1:] - eq).max()), 0)}


def load_signals(f) -> tuple[list[tuple[int, int]], int, dict]:
    s = json.loads(f.read_text())
    sigs = [(int(x), 1) for x in s.get("long", [])] + [(int(x), -1) for x in s.get("short", [])]
    return sigs, int(s.get("chart_tf") or 15), s


def evaluate_cell(P: dict, cell, lo: str, hi: str) -> tuple[dict, pd.DataFrame]:
    sl, tp, be, ts = cell
    sel = (P["t"] >= _ms(lo)) & (P["t"] < _ms(hi))
    Q = {k: (v[sel] if isinstance(v, np.ndarray) else v) for k, v in P.items()}
    if len(Q["t"]) == 0:
        return {"n": 0}, pd.DataFrame()
    k, pnl, out = exits(Q, sl, tp, be, ts)
    keep = one_at_a_time(Q, k)
    tr = pd.DataFrame({"entry_ms": Q["t"][keep], "exit_ms": Q["tm"][np.arange(len(k)), k][keep], "dir": Q["dir"][keep],
                       "pts": pnl[keep], "outcome": out[keep]})
    return metrics(tr.entry_ms.to_numpy(), tr.pts.to_numpy()), tr


def stage1_2(final: bool = True, sig_dir=None, tag: str = "") -> pd.DataFrame:
    """DEVELOP grid for every script, pick each script's best qualifying cell, then VALIDATE it. Freeze.
    final=False: interim DEVELOP-only pass (no VALIDATE numbers computed, nothing frozen)."""
    man = {m["file"].replace(".pine", ".json"): m for m in json.loads(MAN.read_text())}
    rows, cands = [], []
    for f in sorted((sig_dir or SIG).glob("*.json")):
        sigs, tf, s = load_signals(f)
        m = man.get(f.name, {})
        base = {"file": f.name, "name": m.get("name"), "status": s.get("status"), "signals": len(sigs)}
        if s.get("status") != "ok" or not sigs:
            rows.append({**base, "stage": "NOT TESTABLE", "reason": s.get("error") or "no entry signals detected"})
            continue
        P = build_paths(sigs, tf)
        if P is None:
            rows.append({**base, "stage": "NOT TESTABLE", "reason": "signals outside price data"})
            continue
        best = None
        for cell in GRID:
            mt, _ = evaluate_cell(P, cell, *DEV)
            ok = (mt.get("n", 0) >= 60 and mt["net_usd"] > 0 and (mt["pf"] or 0) >= 1.2 and mt["ci_low"] > 0
                  and mt["pos_months"] >= 7)
            rows.append({**base, "stage": "grid", "cell": str(cell), **{f"dev_{k}": v for k, v in mt.items()}, "dev_qualifies": ok})
            if ok and (best is None or mt["ci_low"] > best[1]["ci_low"]):
                best = (cell, mt)
        if best and not final:
            cands.append({**base, "cell": list(best[0]), **{f"dev_{k}": v for k, v in best[1].items()}})
        elif best:
            vm, vtr = evaluate_cell(P, best[0], *VAL)
            passed = vm.get("n", 0) >= 30 and vm["net_usd"] > 0 and (vm["pf"] or 0) >= 1.1
            cands.append({**base, "cell": list(best[0]), **{f"dev_{k}": v for k, v in best[1].items()},
                          **{f"val_{k}": v for k, v in vm.items()}, "val_pass": passed})
    grid = pd.DataFrame(rows)
    cand = pd.DataFrame(cands)
    if not final:
        return cand
    grid.to_csv(OUT / f"grid_dev_all{tag}.csv", index=False)
    cand.to_csv(OUT / f"grid_candidates_dev_val{tag}.csv", index=False)
    frozen = cand[cand.val_pass][["file", "name", "cell"]].to_dict("records") if len(cand) else []
    (OUT / f"grid_finalists_FROZEN{tag}.json").write_text(json.dumps({
        "frozen_at": pd.Timestamp.now(tz="UTC").isoformat(), "finalists": frozen,
        "sha256": hashlib.sha256(json.dumps(frozen, default=str).encode()).hexdigest()}, indent=2, default=str))
    return cand


OOS = ("2016-01-01", "2025-01-01")


def stage3(finalists: list[dict], sig_dir) -> pd.DataFrame:
    """OUT-OF-SAMPLE 2016-2024 for frozen (file, cell) pairs whose signals cover that window."""
    rows = []
    for f in finalists:
        sigs, tf, _ = load_signals(sig_dir / f["file"])
        P = build_paths(sigs, tf)
        cell = tuple(None if x is None else x for x in f["cell"])
        mt, tr = evaluate_cell(P, cell, *OOS)
        yearly = tr.groupby(pd.to_datetime(tr.entry_ms, unit="ms").dt.year).pts.sum() if len(tr) else pd.Series(dtype=float)
        ok = mt.get("n", 0) >= 30 and mt["net_usd"] > 0 and (mt["pf"] or 0) >= 1.1 and int((yearly > 0).sum()) >= 5
        rows.append({**f, **{f"oos_{k}": v for k, v in mt.items()}, "oos_pos_years": f"{int((yearly > 0).sum())}/{len(yearly)}",
                     "oos_pass": ok})
    return pd.DataFrame(rows)
