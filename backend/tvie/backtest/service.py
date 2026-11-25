"""Run and persist an experiment (hypothesis test) with full provenance.

Hypothesis status handling: the service moves a hypothesis to TESTING and stores the machine
verdict on the Backtest row. It NEVER sets SUPPORTED / REJECTED / FORWARD_TEST; a human does,
via the review API, after reading the results.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.backtest.engine import ENGINE_VERSION, baseline, funnel, run_spec
from tvie.backtest.robustness import monte_carlo_drawdown, sensitivity, walk_forward
from tvie.backtest.stats import benjamini_hochberg, compare_to_baseline, split_of, summarize, verdict
from tvie.config import get_settings
from tvie.db.models import Backtest, BacktestOccurrence, Hypothesis, MarketDataset
from tvie.detectors.core import DETECTOR_VERSION, compute_features
from tvie.hypotheses.spec import HypothesisSpec
from tvie.log import get_logger
from tvie.market.store import load_bars

import pandas as pd

HOLDOUT_START = pd.Timestamp("2023-07-01", tz="UTC")
HOLDOUT_STARTS_AFTER_DEV = pd.Timestamp("2021-01-01", tz="UTC")

log = get_logger("tvie.backtest")


def _default_sensitivity(spec: HypothesisSpec) -> tuple[str, list] | None:
    for i, s in enumerate(spec.steps):
        if s.event == "displacement":
            base = s.params.get("min_atr", 1.2)
            return f"steps.{i}.params.min_atr", [round(base + d, 2) for d in (-0.4, -0.2, -0.1, 0.0, 0.1, 0.2, 0.4)]
    if spec.anchor.event == "displacement":
        base = spec.anchor.params.get("min_atr", 1.2)
        return "anchor.params.min_atr", [round(base + d, 2) for d in (-0.4, -0.2, -0.1, 0.0, 0.1, 0.2, 0.4)]
    if spec.target.type == "r_multiple":
        return "target.r", [1.0, 1.5, 2.0, 2.5, 3.0]
    return "horizon_bars", [24, 36, 48, 72, 96]


def run_spec_test(db: Session, spec: HypothesisSpec, dataset_id: str, *, hypothesis_id: str | None = None,
                  sensitivity_grid: tuple[str, list] | None = None, walk_forward_grid: tuple[str, list] | None = None,
                  folds: int = 4) -> Backtest:
    settings = get_settings()
    ds = db.get(MarketDataset, dataset_id)
    if ds is None:
        raise ValueError(f"unknown dataset {dataset_id}")
    df = load_bars(dataset_id)
    # Protected holdout: datasets that reach back before 2021 are cut at 2023-07-01, so this classic test never reads
    # the period kept for one final evaluation (audit F15). Shorter datasets are used whole.
    holdout_note = None
    if df.index[0] < HOLDOUT_STARTS_AFTER_DEV and df.index[-1] >= HOLDOUT_START:
        df = df[df.index < HOLDOUT_START]
        holdout_note = "Bars from July 2023 onward (protected holdout) were not used."
    if len(df) < 200:
        raise ValueError(f"dataset too small ({len(df)} bars)")
    fs = compute_features(df, atr_period=spec.atr_period)
    res = run_spec(df, spec, fs)
    occ = res.occurrences
    overall = summarize(occ, iters=settings.bootstrap_iterations, seed=settings.random_seed)
    n = len(df)
    by_split = {name: summarize([o for o in occ if split_of(o.anchor_bar, n) == name], iters=500)
                for name in ("train", "valid", "test")}
    traded = [o for o in occ if o.status == "QUALIFIED" and o.outcome]
    stop_atr = float(np.median([o.features["stop_atr"] for o in traded])) if traded else 1.0
    target_r = float(np.median([o.features["target_r"] for o in traded])) if traded else (spec.target.r or 2.0)
    base = baseline(df, spec, fs, stop_atr, target_r)
    cmp = compare_to_baseline(overall, occ, base)
    robustness: dict[str, Any] = {}
    flags: list[str] = []
    sens_grid = sensitivity_grid or _default_sensitivity(spec)
    if sens_grid:
        robustness["sensitivity"] = sensitivity(df, fs, spec, sens_grid[0], sens_grid[1], settings.min_sample_size)
        flags += [f for f in robustness["sensitivity"]["flags"] if not f.startswith("THIN_GRID")]
    wf_grid = walk_forward_grid or sens_grid
    if wf_grid:
        robustness["walk_forward"] = walk_forward(df, fs, spec, wf_grid[0], wf_grid[1], folds=folds)
        if robustness["walk_forward"]["oos_summary"]["expectancy_r"] is not None and \
                robustness["walk_forward"]["oos_summary"]["expectancy_r"] <= 0 and (overall["expectancy_r"] or 0) > 0:
            flags.append("WALK_FORWARD_OOS_NONPOSITIVE")
    r = np.array([o.r for o in traded], dtype=float)
    robustness["monte_carlo_drawdown"] = monte_carlo_drawdown(r)
    v, reasons = verdict(overall, by_split, cmp, flags, settings.min_sample_size)
    robustness["flags"] = flags

    # multiple-testing awareness: BH over every experiment run on this dataset
    prior = db.scalars(select(Backtest).where(Backtest.dataset_id == dataset_id)).all()
    pvals = [b.results.get("baseline_comparison", {}).get("binomial_p_greater") for b in prior]
    pvals = [p for p in pvals if p is not None]
    this_p = cmp.get("binomial_p_greater")
    mt = {"experiments_on_dataset": len(prior) + 1}
    if this_p is not None:
        q = benjamini_hochberg(pvals + [this_p])
        mt.update(bh_q_value=q[-1], note="BH q-value across all experiments on this dataset, including earlier ones")
        if q[-1] >= 0.1 and v == "CANDIDATE_SUPPORT":
            v = "INCONCLUSIVE"
            reasons.append(f"not significant after multiple-testing correction (q={q[-1]})")

    equity = np.cumsum(r).round(4).tolist() if len(r) else []
    results = {
        "summary": {**overall, "verdict_reasons": reasons},
        "funnel": funnel(occ, spec),
        "by_split": by_split,
        "split_definition": "chronological by anchor bar: train 0-60%, valid 60-80%, test 80-100% of the bars used",
        "holdout_note": holdout_note,
        "baseline_comparison": cmp,
        "equity_curve_r": equity,
        "multiple_testing": mt,
        "dataset": {"id": ds.id, "symbol": ds.symbol, "timeframe": ds.timeframe, "bars": n,
                    "start": str(df.index[0]), "end": str(df.index[-1])},
        "spec_description": spec.describe(),
        "versions": {"engine": ENGINE_VERSION, "detectors": DETECTOR_VERSION},
        "disclaimer": "Historical, in-sample-aware statistics. Not a guarantee of future performance.",
    }
    bt = Backtest(hypothesis_id=hypothesis_id, dataset_id=dataset_id, kind="single", spec=spec.model_dump(),
                  results=results, robustness=robustness, verdict=v, code_version=f"engine {ENGINE_VERSION}/det {DETECTOR_VERSION}")
    db.add(bt)
    db.flush()
    idx = df.index
    for o in occ:
        if o.status not in ("QUALIFIED", "NO_ENTRY", "INCOMPLETE", "FILTERED", "OVERLAP", "INVALID"):
            continue
        if o.status == "INCOMPLETE":
            continue  # anchors that never completed the pattern are counted, not stored row-by-row
        db.add(BacktestOccurrence(
            backtest_id=bt.id, anchor_time=idx[o.anchor_bar].to_pydatetime(),
            entry_time=idx[o.entry_bar].to_pydatetime() if o.entry_bar is not None else None,
            exit_time=idx[o.exit_bar].to_pydatetime() if o.exit_bar is not None else None,
            direction=o.direction, qualified=o.status == "QUALIFIED" and o.outcome is not None, entry=o.entry, stop=o.stop,
            target=o.target, outcome=o.outcome or o.status, r_multiple=o.r, mae_r=o.mae_r, mfe_r=o.mfe_r,
            bars_to_outcome=o.bars_to_outcome, split=split_of(o.anchor_bar, n),
            details={"steps": [str(idx[b]) for b in o.steps], **_jsonable(o.features)}))
    if hypothesis_id:
        h = db.get(Hypothesis, hypothesis_id)
        if h and h.status in ("READY_FOR_TEST", "DISCOVERED", "INCONCLUSIVE"):
            h.status = "TESTING"
    db.commit()
    log.info("backtest.done", backtest_id=bt.id, verdict=v, qualified=overall["qualified"], expectancy=overall["expectancy_r"])
    return bt


def run_hypothesis_test(db: Session, hypothesis_id: str, dataset_id: str, *, sensitivity=None, walk_forward=None,
                        folds: int = 4, spec_overrides: dict | None = None) -> Backtest:
    h = db.get(Hypothesis, hypothesis_id)
    if h is None:
        raise ValueError(f"unknown hypothesis {hypothesis_id}")
    if not h.test_spec:
        raise ValueError(f"hypothesis {hypothesis_id} has no operational test spec (unoperationalized: {h.unoperationalized})")
    spec = HypothesisSpec.model_validate({**h.test_spec, **(spec_overrides or {})})
    return run_spec_test(db, spec, dataset_id, hypothesis_id=hypothesis_id, sensitivity_grid=sensitivity,
                         walk_forward_grid=walk_forward, folds=folds)


def _jsonable(x: Any) -> Any:
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating,)):
        return float(x)
    return x
