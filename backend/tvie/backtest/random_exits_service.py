"""Random stop / take-profit test for one hypothesis (hypothesis page). Same mechanics as Study 012.

Datasets that start before 2021 are split DEVELOP (closed before 2021) / VALIDATE (2021 → mid-2023); trades after
2023-06 are never read (protected holdout). Shorter datasets are split 60 / 40 by time and say so.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.backtest.random_exits import extract_trades, paths, period_stats, random_draws, simulate, twin_trades
from tvie.db.models import Hypothesis, HypothesisSource, MarketDataset, Setup
from tvie.detectors.core import compute_features
from tvie.hypotheses.generator import operationalize_full
from tvie.hypotheses.spec import HypothesisSpec
from tvie.market.store import load_bars

DEV_END = pd.Timestamp("2021-01-01", tz="UTC")
VAL_END = pd.Timestamp("2023-07-01", tz="UTC")
HTF_MULT = {"5m": 12, "15m": 4, "1h": 4}
MAX_DRAWS = 400


@lru_cache(maxsize=2)
def _market(dataset_id: str, atr_period: int):
    df = load_bars(dataset_id)
    return df, compute_features(df, atr_period=atr_period)


def resolve_spec(db: Session, h: Hypothesis, direction: str | None) -> tuple[HypothesisSpec, str]:
    if h.operationalization == "faithful" and h.test_spec:
        return HypothesisSpec.model_validate(h.test_spec), "faithful rule"
    if h.approx_spec:
        return HypothesisSpec.model_validate(h.approx_spec), "approximate variant (its substitutions are listed on this page)"
    sid = db.scalar(select(HypothesisSource.source_id).where(HypothesisSource.hypothesis_id == h.id,
                                                             HypothesisSource.source_type == "setup").limit(1))
    setup = db.get(Setup, sid) if sid else None
    if setup is None:
        raise ValueError("this hypothesis has no executable rule")
    d = direction if direction in ("long", "short") else "long"
    r = operationalize_full({**(setup.setup or {}), "direction": d})
    spec = r.faithful or r.approx
    if spec is None:
        raise ValueError("this hypothesis has no executable rule")
    return spec, f"the source gave no direction, so it is tested as {d.upper()}" + ("" if r.faithful else " (approximate variant)")


def _num(v, as_int: bool = False):
    v = float(v)
    if not np.isfinite(v):
        return None
    return int(v) if as_int else round(v, 4)


def _clean(st: dict[str, np.ndarray], j: int) -> dict[str, Any]:
    return {key: _num(st[key][j], key == "n") for key in ("n", "net_r", "gross_r", "win", "tgt", "pf", "usd")}


def _share_pos(x: np.ndarray) -> float | None:
    x = x[np.isfinite(x)]
    return float((x > 0).mean()) if len(x) else None


def _med(x: np.ndarray) -> float | None:
    x = x[np.isfinite(x)]
    return float(np.median(x)) if len(x) else None


def run_random_exits(db: Session, hypothesis_id: str, dataset_id: str, *, draws: int = 200, s_min: float = 0.25,
                     s_max: float = 4.0, k_min: float = 0.25, k_max: float = 6.0, cost: float = 0.25, seed: int = 12,
                     direction: str | None = None) -> dict[str, Any]:
    h = db.get(Hypothesis, hypothesis_id)
    if h is None:
        raise ValueError("unknown hypothesis")
    ds = db.get(MarketDataset, dataset_id)
    if ds is None:
        raise ValueError("unknown dataset")
    if not (0 < s_min < s_max and 0 < k_min < k_max) or not (1 <= draws <= MAX_DRAWS) or cost < 0:
        raise ValueError(f"ranges must be positive and increasing, draws 1–{MAX_DRAWS}, cost ≥ 0")
    spec, kind = resolve_spec(db, h, direction)
    d = spec.model_dump()
    d["cost_points"] = cost
    for f in d["filters"]:
        if f["feature"] == "htf_trend" and ds.timeframe in HTF_MULT:
            f["params"]["tf_mult"] = HTF_MULT[ds.timeframe]
    spec = HypothesisSpec.model_validate(d)
    df, fs = _market(dataset_id, spec.atr_period)
    if len(df) < 500:
        raise ValueError("dataset too small")

    tr = extract_trades(df, fs, spec)
    long_history = df.index[0] < DEV_END and df.index[-1] > DEV_END
    if long_history:
        tr = tr.take(tr.t_end < VAL_END.value)
        masks = {"dev": tr.t_end < DEV_END.value, "val": (tr.t_entry >= DEV_END.value) & (tr.t_end < VAL_END.value)}
        labels = {"dev": "2012–2020 (develop)", "val": "2021 – mid 2023 (validate)"}
        note = "Trades after June 2023 are not read: that period stays protected for a final test."
        max_end = VAL_END.value
    else:
        cut = int(np.quantile(tr.t_entry, 0.6)) if len(tr) else 0
        masks = {"dev": tr.t_entry < cut, "val": tr.t_entry >= cut}
        labels = {"dev": "first 60% of trades", "val": "last 40% of trades"}
        note = "Short dataset: split 60/40 by time. There is no protected period, so treat results as exploration."
        max_end = None
    tw = twin_trades(df, fs, tr, horizon=spec.horizon_bars, seed=seed, max_end_ns=max_end)
    tw_masks = ({"dev": tw.t_end < DEV_END.value, "val": (tw.t_entry >= DEV_END.value) & (tw.t_end < VAL_END.value)}
                if long_history else {"dev": tw.t_entry < cut, "val": tw.t_entry >= cut})

    s, k = random_draws(draws, seed, (s_min, s_max), (k_min, k_max))
    s, k = np.r_[s, 1.0], np.r_[k, 2.0]                       # last = reference 1 ATR / 2R
    res: dict[str, dict[str, dict[str, np.ndarray]]] = {}
    for who, t, mk in (("rule", tr, masks), ("twin", tw, tw_masks)):
        if not len(t):
            continue
        sim = simulate(paths(df, t, spec.horizon_bars), t, s, k)
        res[who] = {per: period_stats(sim, m, cost) for per, m in mk.items()}

    rows = []
    for j in range(len(s)):
        rows.append({"s": round(float(s[j]), 3), "k": round(float(k[j]), 3), "reference": j == len(s) - 1,
                     **{who: {per: _clean(st, j) for per, st in r.items()} for who, r in res.items()}})
    rnd = rows[:-1]

    def col(who, per, key):
        return np.array([np.nan if r.get(who, {}).get(per, {}).get(key) is None else r[who][per][key] for r in rnd], float)

    summary: dict[str, Any] = {}
    for per in ("dev", "val"):
        nr, win = col("rule", per, "net_r"), col("rule", per, "win")
        ev = col("rule", per, "gross_r") - col("twin", per, "gross_r")
        summary[per] = {"share_profitable": _share_pos(nr), "twin_share_profitable": _share_pos(col("twin", per, "net_r")),
                        "median_net_r": _med(nr), "median_usd": _med(col("rule", per, "usd")),
                        "win_range": [float(np.nanmin(win)), float(np.nanmax(win))] if np.isfinite(win).any() else None,
                        "entry_value_r": _med(ev)}
    dev = col("rule", "dev", "net_r")
    if np.isfinite(dev).any():
        order = np.argsort(-np.nan_to_num(dev, nan=-np.inf))[:5]
        summary["best_dev_exits"] = [rnd[i] for i in order]
    own = {per: {"n": int(m.sum()), "net_r": round(float(np.mean(tr.own_net_r[m])), 4) if m.any() else None,
                 "usd": round(float(np.mean(tr.own_net_pts[m]) * 10), 2) if m.any() else None} for per, m in masks.items()}
    return {"hypothesis_id": h.id, "rule_kind": kind, "spec": spec.describe(),
            "dataset": {"id": ds.id, "symbol": ds.symbol, "timeframe": ds.timeframe, "rows": ds.rows},
            "cost_points": cost, "usd_per_point": 10, "periods": [{"key": p, "label": labels[p], "n": int(m.sum())} for p, m in masks.items()],
            "note": note, "draws": rows, "own_exit": own, "summary": summary,
            "ranges": {"stop_atr": [s_min, s_max], "target_x_stop": [k_min, k_max], "draws": draws, "seed": seed}}
