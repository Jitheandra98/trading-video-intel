"""Selection-bias (overfitting) tools for many tried variants.

* psr / deflated_sharpe / min_track_record – Bailey & López de Prado (2012, 2014): is the Sharpe ratio still
  significant after accounting for non-normal returns and for how many variants were tried?
* pbo_cscv – Bailey, Borwein, López de Prado & Zhu (2017): Probability of Backtest Overfitting via combinatorially
  symmetric cross-validation. "How often does the in-sample winner land in the bottom half out of sample?"
* spa – White (2000) Reality Check and Hansen (2005) Superior Predictive Ability test: is the best of N variants
  better than doing nothing, after accounting for having searched N variants? (stationary bootstrap)
"""
from __future__ import annotations

import itertools
import math
from typing import Any

import numpy as np
from scipy import stats as sps

from tvie.validation.montecarlo import stationary_indices

EULER_GAMMA = 0.5772156649015329


def sharpe_stats(x: np.ndarray) -> dict[str, float]:
    """Per-observation Sharpe ratio with the moments the PSR needs (kurtosis is NOT excess)."""
    x = np.asarray(x, float)
    sd = x.std(ddof=1) if len(x) > 1 else np.nan
    sr = x.mean() / sd if sd and np.isfinite(sd) and sd > 0 else np.nan
    return {"sr": float(sr), "T": int(len(x)), "skew": float(sps.skew(x)) if len(x) > 2 else 0.0,
            "kurt": float(sps.kurtosis(x, fisher=False)) if len(x) > 3 else 3.0}


def psr(sr: float, T: int, skew: float, kurt: float, sr_star: float = 0.0) -> float:
    """Probabilistic Sharpe Ratio: P(true SR > sr_star) given the observed (per-period) SR."""
    if not np.isfinite(sr) or T < 3:
        return float("nan")
    den = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr
    if den <= 0:
        return float("nan")
    return float(sps.norm.cdf((sr - sr_star) * math.sqrt(T - 1) / math.sqrt(den)))


def expected_max_sr(n_trials: int, sr_var: float) -> float:
    """Expected maximum Sharpe among n_trials skill-less variants whose SR estimates have variance sr_var."""
    if n_trials < 2 or sr_var <= 0:
        return 0.0
    return float(math.sqrt(sr_var) * ((1 - EULER_GAMMA) * sps.norm.ppf(1 - 1.0 / n_trials)
                                      + EULER_GAMMA * sps.norm.ppf(1 - 1.0 / (n_trials * math.e))))


def deflated_sharpe(x: np.ndarray, n_trials: int, sr_var: float | None = None) -> dict[str, Any]:
    """DSR of the per-period returns x. sr_var defaults to 1/T (the sampling variance of SR under no skill)."""
    st = sharpe_stats(x)
    if sr_var and sr_var > 0:
        var = sr_var
    elif st["T"] > 1 and np.isfinite(st["sr"]):
        var = (1 - st["skew"] * st["sr"] + (st["kurt"] - 1) / 4 * st["sr"] ** 2) / (st["T"] - 1)
    else:
        var = 1.0 / st["T"] if st["T"] else 0.0
    sr0 = expected_max_sr(n_trials, var)
    return {**st, "n_trials": int(n_trials), "sr_benchmark": sr0,
            "psr": psr(st["sr"], st["T"], st["skew"], st["kurt"], 0.0),
            "dsr": psr(st["sr"], st["T"], st["skew"], st["kurt"], sr0)}


def min_track_record(sr: float, skew: float, kurt: float, sr_star: float = 0.0, alpha: float = 0.05) -> float:
    """Observations needed for the observed SR to be significantly above sr_star."""
    if not np.isfinite(sr) or sr <= sr_star:
        return float("inf")
    return float(1 + (1 - skew * sr + (kurt - 1) / 4 * sr * sr) * (sps.norm.ppf(1 - alpha) / (sr - sr_star)) ** 2)


def pbo_cscv(M: np.ndarray, S: int = 16, metric: str = "mean", max_combos: int = 5000, seed: int = 7) -> dict[str, Any]:
    """M: T periods × N variants (e.g. monthly $ of each exit). Returns PBO and the in-sample-winner's OOS fate."""
    M = np.asarray(M, float)
    T, N = M.shape
    if N < 2 or T < S:
        return {"pbo": None, "reason": f"need ≥ 2 variants and ≥ {S} periods (have {N}, {T})"}
    blocks = np.array_split(np.arange(T), S)
    sums = np.stack([M[b].sum(0) for b in blocks])            # S × N
    sq = np.stack([(M[b] ** 2).sum(0) for b in blocks])
    cnt = np.array([len(b) for b in blocks], float)
    combos = list(itertools.combinations(range(S), S // 2))
    if len(combos) > max_combos:
        rng = np.random.default_rng(seed)
        combos = [combos[i] for i in rng.choice(len(combos), max_combos, replace=False)]
    sel = np.zeros((len(combos), S), bool)
    for i, c in enumerate(combos):
        sel[i, list(c)] = True

    def perf(mask):
        s, q, n = mask @ sums, mask @ sq, mask @ cnt
        mean = s / n[:, None]
        if metric == "sharpe":
            var = np.maximum(q / n[:, None] - mean ** 2, 1e-12)
            return mean / np.sqrt(var)
        return mean

    is_p, oos_p = perf(sel.astype(float)), perf((~sel).astype(float))
    best = is_p.argmax(1)
    oos_best = oos_p[np.arange(len(combos)), best]
    rank = (oos_p < oos_best[:, None]).sum(1) + 1            # 1 = worst … N = best
    w = rank / (N + 1.0)
    lam = np.log(w / (1 - w))
    return {"pbo": float((lam <= 0).mean()), "n_variants": int(N), "n_periods": int(T), "n_splits": len(combos),
            "median_oos_rank_of_is_winner": float(np.median(rank) / N),
            "share_is_winner_loses_oos": float((oos_best < 0).mean()),
            "is_winner_mean_is": float(np.mean(is_p[np.arange(len(combos)), best])), "is_winner_mean_oos": float(np.mean(oos_best))}


def spa(F: np.ndarray, *, iters: int = 1000, block: float = 5.0, seed: int = 7) -> dict[str, Any]:
    """F: T periods × N variants of performance relative to the benchmark (here: no trade = 0).
    Returns White's Reality Check p-value and Hansen's SPA p-values (consistent / lower / upper)."""
    F = np.asarray(F, float)
    T, N = F.shape
    if T < 20 or N < 1:
        return {"p_rc": None, "p_spa": None}
    rng = np.random.default_rng(seed)
    fbar = F.mean(0)
    boot = np.empty((iters, N))
    for b0 in range(0, iters, 100):
        idx = stationary_indices(T, block, min(100, iters - b0), rng)
        for j, row in enumerate(idx):
            boot[b0 + j] = F[row].mean(0)
    rt = math.sqrt(T)
    omega = np.maximum((rt * (boot - fbar)).std(0, ddof=1), 1e-12)
    # White's Reality Check (not studentised, recentred at the sample mean)
    v = rt * fbar.max()
    v_star = (rt * (boot - fbar)).max(1)
    p_rc = float((v_star >= v).mean())
    # Hansen SPA (studentised)
    t_spa = max(float((rt * fbar / omega).max()), 0.0)
    thr = np.sqrt(omega ** 2 / T * 2 * math.log(max(math.log(T), 1.0000001)))
    out = {"p_rc": p_rc, "t_spa": t_spa, "best_variant": int(fbar.argmax()), "best_mean": float(fbar.max())}
    for name, g in (("p_spa", np.where(fbar >= -thr, fbar, 0.0)), ("p_spa_lower", np.maximum(fbar, 0.0)), ("p_spa_upper", fbar)):
        z = rt * (boot - g) / omega
        out[name] = float((np.maximum(z.max(1), 0.0) >= t_spa).mean())
    return out
