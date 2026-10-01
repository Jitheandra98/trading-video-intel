"""Anti-overfitting tools: parameter sensitivity, walk-forward, Monte Carlo drawdowns."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from tvie.backtest.engine import run_spec
from tvie.backtest.stats import max_drawdown, summarize
from tvie.detectors.core import FeatureSet
from tvie.hypotheses.spec import HypothesisSpec, get_param, set_param


def sensitivity(df: pd.DataFrame, fs: FeatureSet, spec: HypothesisSpec, path: str, values: list[Any],
                min_n: int = 30) -> dict[str, Any]:
    """Vary one parameter; flag fragile results.

    Flags:
      ISOLATED_PEAK   – the best value is positive but both neighbours are <= 0R or < 50% of it
      SIGN_FLIPS      – expectancy changes sign across adjacent grid values more than once
      THIN_GRID_POINTS – some grid points have fewer than min_n trades
    """
    rows = []
    for v in values:
        s = summarize(run_spec(df, set_param(spec, path, v), fs).occurrences, iters=500)
        rows.append({"value": v, "qualified": s["qualified"], "target_first_rate": s["target_first_rate"],
                     "expectancy_r": s["expectancy_r"], "expectancy_ci": s["expectancy_r_ci95"]})
    flags: list[str] = []
    exps = [r["expectancy_r"] if r["expectancy_r"] is not None else np.nan for r in rows]
    if len(rows) >= 3 and not all(np.isnan(exps)):
        b = int(np.nanargmax(exps))
        best = exps[b]
        if best > 0 and 0 < b < len(rows) - 1:
            nb = [exps[b - 1], exps[b + 1]]
            if all((not np.isfinite(x)) or x <= 0 or x < 0.5 * best for x in nb):
                flags.append(f"ISOLATED_PEAK at {path}={rows[b]['value']}: neighbours {nb[0]:.3f}/{nb[1]:.3f}R vs {best:.3f}R")
        signs = [np.sign(x) for x in exps if np.isfinite(x)]
        flips = sum(1 for a, c in zip(signs, signs[1:]) if a != c and a != 0 and c != 0)
        if flips > 1:
            flags.append(f"SIGN_FLIPS: expectancy changes sign {flips}x across {path}")
    thin = [r["value"] for r in rows if r["qualified"] < min_n]
    if thin:
        flags.append(f"THIN_GRID_POINTS: {len(thin)}/{len(rows)} values of {path} have < {min_n} trades")
    return {"path": path, "base_value": get_param(spec, path), "grid": rows, "flags": flags}


def walk_forward(df: pd.DataFrame, fs: FeatureSet, spec: HypothesisSpec, path: str, values: list[Any],
                 folds: int = 4, min_train_trades: int = 10) -> dict[str, Any]:
    """Anchored walk-forward: timeline split into folds+1 equal blocks. For fold k the parameter value with
    the best in-sample expectancy (blocks 0..k-1, >= min_train_trades) is chosen and evaluated on block k only."""
    n = len(df)
    edges = np.linspace(0, n, folds + 2).astype(int)
    runs = {json_key(v): run_spec(df, set_param(spec, path, v), fs).occurrences for v in values}
    fold_rows, oos = [], []
    for k in range(1, folds + 1):
        tr_end, te_start, te_end = edges[k], edges[k], edges[k + 1]
        best_v, best_e = None, -np.inf
        for v in values:
            tr = [o for o in runs[json_key(v)] if o.anchor_bar < tr_end]
            s = summarize(tr, iters=200)
            if s["qualified"] >= min_train_trades and s["expectancy_r"] is not None and s["expectancy_r"] > best_e:
                best_v, best_e = v, s["expectancy_r"]
        if best_v is None:
            best_v = get_param(spec, path)
        te = [o for o in runs[json_key(best_v)] if te_start <= o.anchor_bar < te_end]
        st = summarize(te, iters=200)
        oos += [o for o in te if o.status == "QUALIFIED" and o.outcome]
        fold_rows.append({"fold": k, "train_bars": [0, int(tr_end)], "test_bars": [int(te_start), int(te_end)],
                          "chosen_value": best_v, "in_sample_expectancy_r": None if best_e == -np.inf else round(best_e, 4),
                          "oos_qualified": st["qualified"], "oos_expectancy_r": st["expectancy_r"],
                          "oos_target_first_rate": st["target_first_rate"]})
    agg = summarize(oos, iters=1000)
    is_vals = [f["in_sample_expectancy_r"] for f in fold_rows if f["in_sample_expectancy_r"] is not None]
    is_mean = float(np.mean(is_vals)) if is_vals else None
    return {"path": path, "values": values, "folds": fold_rows, "oos_summary": agg,
            "mean_in_sample_expectancy_r": round(is_mean, 4) if is_mean is not None else None,
            "oos_degradation": round(agg["expectancy_r"] / is_mean, 3) if (is_mean and agg["expectancy_r"] is not None and is_mean > 0) else None,
            "parameter_stable": len({json_key(f["chosen_value"]) for f in fold_rows}) == 1}


def monte_carlo_drawdown(r: np.ndarray, iters: int = 2000, seed: int = 7) -> dict[str, Any]:
    if len(r) < 5:
        return {"note": "too few trades"}
    rng = np.random.default_rng(seed)
    dds = np.array([max_drawdown(rng.permutation(r)) for _ in range(iters)])
    return {"p05": round(float(np.quantile(dds, 0.05)), 3), "p50": round(float(np.quantile(dds, 0.5)), 3),
            "p95": round(float(np.quantile(dds, 0.95)), 3), "observed": max_drawdown(r), "iters": iters}


def json_key(v: Any) -> str:
    import json

    return json.dumps(v, sort_keys=True)
