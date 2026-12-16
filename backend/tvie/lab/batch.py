"""Test every hypothesis at once with one dollar exit -> a leaderboard with luck checks.

Every hypothesis contributes every runnable version (faithful, approximate, long/short when the source gave no
direction); identical rules are run once. Each rule is judged on DEVELOP and VALIDATE (the holdout is never read), against
random-time twins with the same exits, with Benjamini–Hochberg across all rules and a deflated Sharpe that counts every
rule in the batch as a try.
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.backtest.random_exits import twin_replicates
from tvie.backtest.random_exits_service import _market
from tvie.backtest.stats import benjamini_hochberg
from tvie.config import get_settings
from tvie.db.models import Hypothesis, LabRun, MarketDataset
from tvie.hypotheses.spec import HypothesisSpec
from tvie.lab.dollar import DollarExit, signals, simulate_dollar
from tvie.lab.instruments import Costs, instrument_for
from tvie.lab.metrics import daily_pnl, summarize
from tvie.lab.service import (timing_exec, _clean, _days, _dsr, _extra, _for_tf, _period_signals, _periods, _placebo, _twin_costs,
                              execution_for, spec_hash, trial_counts, variants_for)
from scipy import stats as sps

MIN_N = 100


def rule_list(db: Session) -> list[dict[str, Any]]:
    """Every runnable (hypothesis, version), de-duplicated by the compiled rule."""
    seen: dict[str, dict[str, Any]] = {}
    for h in db.scalars(select(Hypothesis).where(Hypothesis.status != "REJECTED").order_by(Hypothesis.video_sample_count.desc())):
        for v in variants_for(db, h):
            sp = HypothesisSpec.model_validate(v["spec"])
            key = spec_hash(sp)
            if key in seen:
                seen[key]["also"].append(h.id)
                continue
            seen[key] = {"hypothesis_id": h.id, "title": h.title, "variant": v["key"], "label": v["label"],
                         "spec": sp, "sources": h.video_sample_count, "also": []}
    return list(seen.values())


def _brief(s: dict[str, Any]) -> dict[str, Any]:
    return {k: s.get(k) for k in ("n", "net_usd", "avg_trade_usd", "win_rate", "breakeven_win_rate", "profit_factor",
                                  "max_drawdown_usd", "cost_share_of_stop", "long_share", "gross_avg_usd")}


def run_batch(db: Session, *, dataset_id: str, exit: DollarExit, instrument: str | None = None, costs: Costs | None = None,
              one_at_a_time: bool = True, progress: Callable[[int, int], None] | None = None, limit: int | None = None,
              seed: int = 7, placebo_sets: int = 40, record: bool = True) -> dict[str, Any]:
    exit.validate()
    ds = db.get(MarketDataset, dataset_id)
    if ds is None:
        raise ValueError("unknown dataset")
    inst = instrument_for(ds.symbol, instrument)
    costs = costs or Costs.default(inst)
    rules = rule_list(db)[:limit]
    before = trial_counts(db, "", inst.symbol)
    execution, exec_label = execution_for(db, ds, prefer="5m")   # 5m keeps 390 rules × 40 placebo sets fast
    periods, labels, _ = _periods(_market(dataset_id, 14)[0], False)
    H = exit.time_stop_bars
    kw = dict(execution=execution, one_at_a_time=one_at_a_time)
    rows, t0 = [], time.time()
    for i, r in enumerate(rules):
        rule = _for_tf(r["spec"], ds.timeframe)
        df, fs = _market(dataset_id, rule.atr_period)
        sig = signals(df, fs, rule, data_key=ds.sha256, execution=timing_exec(db, ds, rule))
        tw_costs = _twin_costs(costs, rule)
        row = {k: r[k] for k in ("hypothesis_id", "title", "variant", "label", "sources")}
        row.update(also=len(r["also"]), description=rule.describe(), spec_hash=spec_hash(rule))
        for key, (lo, hi) in periods.items():
            ps = _period_signals(sig, df, H, lo, hi)
            days = _days(df, lo, hi)
            trades = simulate_dollar(df, ps, inst, exit, costs, **kw)
            pl = _placebo(df, fs, ps, trades, inst, exit, tw_costs, kw, B=placebo_sets, seed=seed + i, hi=hi) if len(trades) else {}
            daily = daily_pnl(trades, days).to_numpy()
            p_day = float(sps.ttest_1samp(daily, 0.0, alternative="greater").pvalue) if len(trades) > 2 and daily.std() > 0 else 1.0
            row[key] = {**_brief(_extra(summarize(trades, stop_usd=exit.stop_usd, contracts=exit.contracts, all_days=days), trades, exit)),
                        "twin_avg_usd": pl.get("twin_mean"), "vs_twin_usd": pl.get("diff"), "vs_twin_p": pl.get("p"),
                        "p_mean_gt_0": p_day}
            if key == "dev":
                row["_dev_daily"] = daily
        rows.append(row)
        if progress:
            progress(i + 1, len(rules))
    n_trials = before["lab_trials"] + len(rows) + before["ledger_prior_trials"]
    sel = {**before, "lab_trials": before["lab_trials"] + len(rows) - 1}
    q = benjamini_hochberg([(r["dev"]["p_mean_gt_0"] if r["dev"]["p_mean_gt_0"] is not None else 1.0) for r in rows])
    for r, qq in zip(rows, q):
        d = r.pop("_dev_daily")
        r["dev"]["q_fdr"] = qq
        r["dsr_dev"] = (_dsr(d, sel) or {}).get("dsr") if r["dev"]["n"] else None
        r["status"], r["why"] = _status(r)
        ad, av = r["dev"].get("avg_trade_usd"), r["val"].get("avg_trade_usd")
        r["robust_usd"] = min(ad, av) if ad is not None and av is not None else None
    rows.sort(key=lambda r: ((r["dev"].get("n") or 0) >= MIN_N and (r["val"].get("n") or 0) >= MIN_N // 3,
                             -1e9 if r["robust_usd"] is None else r["robust_usd"]), reverse=True)
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("passes", "unproven", "fails", "no trades")}
    result = _clean({"dataset": {"id": ds.id, "symbol": ds.symbol, "timeframe": ds.timeframe, "execution": exec_label}, "instrument": inst.to_dict(),
                     "costs": costs.__dict__, "exit": exit.__dict__, "periods": labels, "n_rules": len(rows),
                     "n_trials_used": n_trials, "counts": counts, "minutes": round((time.time() - t0) / 60, 1), "rows": rows})
    if not record:                       # smoke tests / dry runs: nothing written, nothing counted
        return result
    run = LabRun(kind="batch", hypothesis_id=None, rule_label=f"all hypotheses ({len(rows)} rules)", spec_hash="batch",
                 spec={}, dataset_id=ds.id, instrument=inst.symbol,
                 params={"exit": exit.__dict__, "costs": costs.__dict__, "one_at_a_time": one_at_a_time},
                 n_variants=len(rows), periods_read=list(periods), holdout_opened=False, dev_sharpe=None,
                 summary={"counts": counts, "top": rows[:10]})
    db.add(run)
    db.commit()
    result["run_id"] = run.id
    path = get_settings().path("lab") / f"batch_{run.id}.json"
    path.write_text(json.dumps(result))
    return result


def _status(r: dict[str, Any]) -> tuple[str, str]:
    d, v = r["dev"], r["val"]
    if not d.get("n"):
        return "no trades", "never triggered"
    ad, av = d.get("avg_trade_usd"), v.get("avg_trade_usd")
    if ad is None or av is None or ad <= 0 or av <= 0:
        return "fails", "loses money in develop or validate"
    if d["n"] < MIN_N or (v.get("n") or 0) < MIN_N // 3:
        return "unproven", "too few trades"
    if (d.get("vs_twin_p") or 1) > 0.05 or (v.get("vs_twin_p") or 1) > 0.05:
        return "unproven", "not better than random-time entries with the same exits"
    if (d.get("q_fdr") or 1) >= 0.10 or (r.get("dsr_dev") or 0) < 0.95:
        return "unproven", "not significant after counting every rule tried"
    return "passes", "positive in both periods, beats random timing, survives the trial count — next: holdout once, then paper"


def load_batch(run_id: str) -> dict[str, Any]:
    path = get_settings().path("lab") / f"batch_{run_id}.json"
    if not path.exists():
        raise ValueError("batch result not found")
    return json.loads(path.read_text())
