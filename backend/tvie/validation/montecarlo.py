"""Monte Carlo and resampling tools for a single strategy's trade / daily P&L in dollars.

* bootstrap_ci        – how sure are we about the average trade? (iid, or stationary blocks for dependent data)
* shuffle_drawdown    – how bad can the drawdown get if the same trades came in another order?
* equity_fan          – the range of equity paths if the future looks like a resample of the past
* ruin                – chance a $ account falls to half / zero within a horizon (block bootstrap of trading days)
* sign_flip_test      – is the average trade above zero, or could random signs produce it?
* placebo_test        – does the rule beat random-time twins given the same exits?
"""
from __future__ import annotations

from typing import Any

import numpy as np


def stationary_indices(T: int, mean_block: float, size: int, rng: np.random.Generator) -> np.ndarray:
    """Politis–Romano stationary bootstrap: `size` index rows of length T, geometric blocks with mean `mean_block`."""
    p = 1.0 / max(1.0, mean_block)
    idx = np.empty((size, T), dtype=np.int64)
    idx[:, 0] = rng.integers(0, T, size)
    new = rng.random((size, T)) < p
    jumps = rng.integers(0, T, (size, T))
    for t in range(1, T):
        idx[:, t] = np.where(new[:, t], jumps[:, t], (idx[:, t - 1] + 1) % T)
    return idx


def bootstrap_ci(x: np.ndarray, *, iters: int = 2000, seed: int = 7, block: float | None = None,
                 alpha: float = 0.05) -> dict[str, Any]:
    x = np.asarray(x, float)
    if len(x) < 3:
        return {"mean": float(x.mean()) if len(x) else None, "low": None, "high": None, "p_le_0": None}
    rng = np.random.default_rng(seed)
    if block and block > 1:
        means = x[stationary_indices(len(x), block, iters, rng)].mean(1)
    else:
        means = x[rng.integers(0, len(x), (iters, len(x)))].mean(1)
    return {"mean": float(x.mean()), "low": float(np.quantile(means, alpha / 2)),
            "high": float(np.quantile(means, 1 - alpha / 2)), "p_le_0": float((means <= 0).mean())}


def _cap(iters: int, width: int, budget: float = 4e6) -> int:
    """Keep iters × width under ~4M cells (8 GB machine); never below 200 resamples."""
    return int(max(200, min(iters, budget // max(1, width))))


def _max_dd(paths: np.ndarray) -> np.ndarray:
    eq = np.concatenate([np.zeros((paths.shape[0], 1)), np.cumsum(paths, axis=1)], axis=1)
    return (np.maximum.accumulate(eq, axis=1) - eq).max(axis=1)


def shuffle_drawdown(pnl: np.ndarray, *, iters: int = 2000, seed: int = 7) -> dict[str, Any]:
    """Same trades, random order: distribution of the maximum drawdown ($)."""
    pnl = np.asarray(pnl, float)
    if len(pnl) < 5:
        return {"observed": None}
    iters = _cap(iters, len(pnl))
    rng = np.random.default_rng(seed)
    perm = np.argsort(rng.random((iters, len(pnl))), axis=1)
    dd = _max_dd(pnl[perm])
    obs = float(_max_dd(pnl[None, :])[0])
    return {"observed": obs, "median": float(np.median(dd)), "p95": float(np.quantile(dd, 0.95)),
            "p99": float(np.quantile(dd, 0.99)), "share_worse_than_observed": float((dd > obs).mean())}


def equity_fan(pnl: np.ndarray, *, iters: int = 2000, seed: int = 7, points: int = 60,
               horizon: int | None = None) -> dict[str, Any]:
    """Resample trades with replacement: percentile bands (5/25/50/75/95) of cumulative $ after k trades."""
    pnl = np.asarray(pnl, float)
    if len(pnl) < 5:
        return {"k": [], "bands": {}}
    H = horizon or len(pnl)
    iters = _cap(iters, H)
    rng = np.random.default_rng(seed)
    cum = np.cumsum(pnl[rng.integers(0, len(pnl), (iters, H))], axis=1)
    ks = np.unique(np.linspace(1, H, min(points, H)).astype(int))
    bands = {str(q): [float(v) for v in np.quantile(cum[:, ks - 1], q / 100, axis=0)] for q in (5, 25, 50, 75, 95)}
    return {"k": ks.tolist(), "bands": bands, "share_paths_ending_below_0": float((cum[:, -1] < 0).mean())}


def ruin(daily: np.ndarray, account: float, *, days: int = 252, iters: int = 4000, block: float = 5.0,
         seed: int = 7) -> dict[str, Any]:
    """Block-bootstrap `days` trading days of $ P&L from `account`: chance of falling to half / zero, end range."""
    daily = np.asarray(daily, float)
    if len(daily) < 20 or account <= 0:
        return {"p_half": None, "p_zero": None}
    rng = np.random.default_rng(seed)
    idx = stationary_indices(len(daily), block, iters, rng)
    reps = int(np.ceil(days / len(daily)))
    sim = np.tile(daily[idx], reps)[:, :days] if reps > 1 else daily[idx][:, :days]
    eq = account + np.cumsum(sim, axis=1)
    low = eq.min(axis=1)
    dd = (np.maximum.accumulate(np.concatenate([np.full((iters, 1), account), eq], 1), axis=1)[:, 1:] - eq).max(1)
    return {"account": account, "days": days, "p_half": float((low <= account / 2).mean()),
            "p_zero": float((low <= 0).mean()), "median_end": float(np.median(eq[:, -1])),
            "p5_end": float(np.quantile(eq[:, -1], 0.05)), "p95_end": float(np.quantile(eq[:, -1], 0.95)),
            "median_max_drawdown": float(np.median(dd)), "p_end_below_start": float((eq[:, -1] < account).mean())}


def sign_flip_test(x: np.ndarray, *, iters: int = 4000, seed: int = 7) -> dict[str, Any]:
    """One-sided p-value for mean > 0 under a symmetric null (random signs)."""
    x = np.asarray(x, float)
    if len(x) < 5:
        return {"p": None}
    rng = np.random.default_rng(seed)
    signs = rng.choice([-1.0, 1.0], size=(iters, len(x)))
    null = (signs * np.abs(x)).mean(1)
    return {"mean": float(x.mean()), "p": float((null >= x.mean()).mean())}


def placebo_test(rule: np.ndarray, twin: np.ndarray, *, iters: int = 4000, seed: int = 7) -> dict[str, Any]:
    """Rule vs random-time twins with identical exits: difference in average $ per trade, label-shuffle p-value
    (one-sided: rule better) and a bootstrap CI of the difference."""
    rule, twin = np.asarray(rule, float), np.asarray(twin, float)
    if len(rule) < 5 or len(twin) < 5:
        return {"diff": None, "p": None}
    rng = np.random.default_rng(seed)
    obs = rule.mean() - twin.mean()
    pooled = np.r_[rule, twin]
    perm = np.argsort(rng.random((iters, len(pooled))), axis=1)
    a = pooled[perm[:, : len(rule)]].mean(1)
    b = pooled[perm[:, len(rule):]].mean(1)
    diffs = rule[rng.integers(0, len(rule), (iters, len(rule)))].mean(1) - twin[rng.integers(0, len(twin), (iters, len(twin)))].mean(1)
    return {"rule_mean": float(rule.mean()), "twin_mean": float(twin.mean()), "diff": float(obs),
            "p": float(((a - b) >= obs).mean()), "ci_low": float(np.quantile(diffs, 0.025)),
            "ci_high": float(np.quantile(diffs, 0.975))}
