"""Statistics for hypothesis tests. Conservative by design; small samples are reported as such."""
from __future__ import annotations

import math
from typing import Any, Iterable

import numpy as np
from scipy import stats as sps

from tvie.backtest.engine import Occurrence

SPLITS = (("train", 0.0, 0.6), ("valid", 0.6, 0.8), ("test", 0.8, 1.0))


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    if n == 0:
        return None, None
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return round(centre - half, 4), round(centre + half, 4)


def bootstrap_mean_ci(x: np.ndarray, iters: int = 2000, seed: int = 7, alpha: float = 0.05) -> dict[str, Any]:
    if len(x) < 2:
        return {"low": None, "high": None, "p_mean_gt_0": None}
    rng = np.random.default_rng(seed)
    means = rng.choice(x, size=(iters, len(x)), replace=True).mean(axis=1)
    return {"low": round(float(np.quantile(means, alpha / 2)), 4), "high": round(float(np.quantile(means, 1 - alpha / 2)), 4),
            "p_mean_gt_0": round(float((means > 0).mean()), 4)}


def max_drawdown(r: np.ndarray) -> float:
    if not len(r):
        return 0.0
    eq = np.cumsum(r)
    peak = np.maximum.accumulate(np.r_[0.0, eq])[1:]
    return round(float((peak - eq).max()), 4)


def cohens_h(p1: float, p2: float) -> float:
    return round(2 * math.asin(math.sqrt(p1)) - 2 * math.asin(math.sqrt(p2)), 4)


def summarize(occ: Iterable[Occurrence], *, iters: int = 2000, seed: int = 7) -> dict[str, Any]:
    occ = list(occ)
    traded = [o for o in occ if o.status == "QUALIFIED" and o.outcome]
    status_counts: dict[str, int] = {}
    for o in occ:
        status_counts[o.status] = status_counts.get(o.status, 0) + 1
    oc = {k: sum(1 for o in traded if o.outcome == k) for k in ("TARGET", "STOP", "AMBIGUOUS", "NEITHER")}
    resolved = oc["TARGET"] + oc["STOP"] + oc["AMBIGUOUS"]
    r = np.array([o.r for o in traded], dtype=float)
    lo, hi = wilson_ci(oc["TARGET"], resolved)
    wins = r[r > 0].sum()
    losses = -r[r < 0].sum()
    return {
        "anchors": len(occ),
        "status_counts": status_counts,
        "qualified": len(traded),
        "target_first": oc["TARGET"], "stop_first": oc["STOP"], "ambiguous_scored_as_stop": oc["AMBIGUOUS"],
        "neither_within_horizon": oc["NEITHER"],
        "target_first_rate": round(oc["TARGET"] / resolved, 4) if resolved else None,
        "target_first_rate_ci95": [lo, hi],
        "expectancy_r": round(float(r.mean()), 4) if len(r) else None,
        "expectancy_r_ci95": bootstrap_mean_ci(r, iters, seed) if len(r) else None,
        "median_r": round(float(np.median(r)), 4) if len(r) else None,
        "avg_mae_r": round(float(np.mean([o.mae_r for o in traded])), 4) if traded else None,
        "avg_mfe_r": round(float(np.mean([o.mfe_r for o in traded])), 4) if traded else None,
        "profit_factor": round(float(wins / losses), 3) if losses > 0 else None,
        "max_drawdown_r": max_drawdown(r),
        "avg_bars_to_outcome": round(float(np.mean([o.bars_to_outcome for o in traded])), 2) if traded else None,
    }


def compare_to_baseline(summary: dict, occ: list[Occurrence], base: dict) -> dict[str, Any]:
    traded = [o for o in occ if o.status == "QUALIFIED" and o.outcome]
    k = summary["target_first"]
    n = summary["target_first"] + summary["stop_first"] + summary["ambiguous_scored_as_stop"]
    p0 = base.get("target_first_rate")
    out: dict[str, Any] = {"baseline_target_first_rate": round(p0, 4) if p0 is not None else None,
                           "baseline_mean_r": round(base["mean_r"], 4) if base.get("mean_r") is not None else None,
                           "baseline_n": base.get("n"), "baseline_geometry": {"stop_atr": base.get("stop_atr"),
                                                                               "target_r": base.get("target_r")}}
    if n and p0 is not None and 0 < p0 < 1:
        out["binomial_p_greater"] = round(float(sps.binomtest(k, n, p0, alternative="greater").pvalue), 6)
        out["binomial_p_two_sided"] = round(float(sps.binomtest(k, n, p0).pvalue), 6)
        out["cohens_h"] = cohens_h(k / n, p0)
    r = np.array([o.r for o in traded], dtype=float)
    br = base.get("r_values")
    if len(r) >= 2 and br is not None and len(br) >= 2:
        t = sps.ttest_ind(r, br, equal_var=False)
        out["welch_t_mean_r"] = round(float(t.statistic), 4)
        out["welch_p_mean_r"] = round(float(t.pvalue), 6)
        out["mean_r_minus_baseline"] = round(float(r.mean() - br.mean()), 4)
    return out


def split_of(bar: int, n_bars: int) -> str:
    f = bar / max(1, n_bars)
    for name, a, b in SPLITS:
        if a <= f < b:
            return name
    return "test"


def benjamini_hochberg(pvals: list[float]) -> list[float]:
    m = len(pvals)
    if not m:
        return []
    order = np.argsort(pvals)
    q = np.empty(m)
    prev = 1.0
    for rank, idx in reversed(list(enumerate(order, start=1))):
        prev = min(prev, pvals[idx] * m / rank)
        q[idx] = prev
    return [round(float(x), 6) for x in q]


def verdict(overall: dict, by_split: dict[str, dict], cmp: dict, flags: list[str], min_n: int) -> tuple[str, list[str]]:
    """Machine SUGGESTION only. Hypothesis status is changed by a human reviewer."""
    reasons = []
    n = overall["qualified"]
    if n < min_n:
        return "INSUFFICIENT_SAMPLE", [f"only {n} qualified occurrences (< {min_n})"]
    test = by_split.get("test", {})
    insample = [by_split.get("train", {}), by_split.get("valid", {})]
    ci = (overall.get("expectancy_r_ci95") or {})
    p = cmp.get("binomial_p_greater")
    if ci.get("high") is not None and ci["high"] < 0:
        return "EVIDENCE_AGAINST", ["expectancy CI entirely below 0R"]
    is_pos = all((s.get("expectancy_r") or -1) > 0 for s in insample if s.get("qualified"))
    oos_pos = (test.get("expectancy_r") or -1) > 0
    if test.get("qualified", 0) < max(5, min_n // 4):
        reasons.append(f"out-of-sample (test) has only {test.get('qualified', 0)} trades")
    if p is not None and p >= 0.05:
        reasons.append(f"target-first rate not significantly above baseline (p={p})")
    if ci.get("low") is not None and ci["low"] <= 0:
        reasons.append("expectancy CI includes 0R")
    if flags:
        reasons += flags
    if is_pos and oos_pos and not reasons:
        return "CANDIDATE_SUPPORT", ["positive in train, valid and test; above baseline; robust to tested parameters"]
    if not is_pos and not oos_pos:
        return "NO_DETECTABLE_EDGE", reasons or ["no positive expectancy in-sample or out-of-sample"]
    return "INCONCLUSIVE", reasons or ["mixed results across splits"]
