"""U2 — "Improve this rule": adjust instead of just failing.

For one rule it tries, on data BEFORE the holdout only:
  - entry timing (wait for close / last 5 min / last 2 min) when the trigger is a close-based break or sweep,
  - neighbouring values of every number in the rule (lookbacks, windows, ATR sizes, EMA lengths, levels),
  - removing one condition at a time (ablation: which conditions carry the result),
  - a grid of dollar exits (stop × target × time stop),
then runs a rolling WALK-FORWARD: for each test year, the variant with the best result in the previous 3 years is
chosen and only its trades in the test year count. The stitched out-of-sample years are the honest answer.
Every variant tried is recorded as a trial (LabRun kind "improve", n_variants = count) for the luck checks.
"""
from __future__ import annotations

import copy
import time
from typing import Any, Callable

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from tvie.backtest import intrabar as ib
from tvie.backtest.random_exits_service import _market
from tvie.db.models import MarketDataset
from tvie.detectors.core import compute_features
from tvie.hypotheses.spec import HypothesisSpec
from tvie.lab.dollar import DollarExit, Exec, oat, signals, simulate_dollar
from tvie.lab.instruments import Costs, instrument_for
from tvie.lab.service import _clean, _for_tf, _record, execution_for, minute_exec, resolve, spec_hash

CUT = pd.Timestamp("2023-07-01", tz="UTC")        # holdout starts here: never read
DEV_END = pd.Timestamp("2021-01-01", tz="UTC")
MULTS = (0.5, 0.75, 1.25, 1.5, 2.0)
SKIP_KEYS = {"direction", "side", "pool", "mode", "kind", "value", "tz", "start", "end", "op", "feature"}
STOPS, TARGETS, TIMES = (250.0, 500.0, 1000.0), (50.0, 100.0, 200.0), (48, 96)


# ------------------------------------------------------------------ variants

def _neighbours(v: float, key: str) -> list[float]:
    if isinstance(v, bool):
        return []
    if isinstance(v, int):
        vals = sorted({max(1, int(round(v * m))) for m in MULTS} - {v})
    elif 0 < v < 1 and key in ("level",):
        vals = sorted({round(min(0.95, max(0.05, v + d)), 3) for d in (-0.2, -0.1, 0.1, 0.2)} - {v})
    else:
        vals = sorted({round(v * m, 4) for m in MULTS} - {v})
    return vals


def _numeric_slots(s: dict) -> list[tuple[list, str, float]]:
    """(path, key, value) of every tunable number in the rule dict."""
    out = []

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in SKIP_KEYS:
                    continue
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    out.append((path + [k], k, v))
                elif isinstance(v, (dict, list)):
                    walk(v, path + [k])
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, path + [i])

    for top in ("anchor", "steps", "filters", "entry"):
        if top in s:
            walk(s[top], [top])
    return [x for x in out if x[0][-1] not in ("min_bars",) and not (x[0][0] == "entry" and x[1] == "within_bars" and False)]


def _set(s: dict, path: list, v) -> dict:
    t = copy.deepcopy(s)
    node = t
    for p in path[:-1]:
        node = node[p]
    node[path[-1]] = v
    return t


def _label_path(path: list) -> str:
    return ".".join(str(p) for p in path)


def variants(spec: HypothesisSpec) -> list[dict[str, Any]]:
    s = spec.model_dump(mode="json")
    out = [{"label": "as written", "group": "base", "param": None, "value": None, "spec": s}]
    last = s["steps"][-1]["event"] if s.get("steps") else s["anchor"]["event"]
    if s["entry"]["type"] in ("next_open", "close") and last in ib.TRIGGERS:
        cur = s["entry"].get("timing", "close")
        for t in ("close", "last_5m", "last_2m"):
            if t != cur:
                out.append({"label": f"entry timing = {t}", "group": "timing", "param": "entry.timing", "value": t,
                            "spec": _set(s, ["entry", "timing"], t)})
    for path, key, v in _numeric_slots(s):
        for nv in _neighbours(v, key):
            out.append({"label": f"{_label_path(path)} = {nv} (was {v})", "group": "param", "param": _label_path(path),
                        "value": nv, "base_value": v, "spec": _set(s, path, nv)})
    for i, st in enumerate(s.get("steps", [])):
        t = copy.deepcopy(s)
        t["steps"].pop(i)
        out.append({"label": f"without step {i + 1} ({st['event']})", "group": "ablation", "param": f"steps.{i}",
                    "value": None, "spec": t})
    for i, f in enumerate(s.get("filters", [])):
        t = copy.deepcopy(s)
        t["filters"].pop(i)
        out.append({"label": f"without filter {f['feature']}", "group": "ablation", "param": f"filters.{i}",
                    "value": None, "spec": t})
    return out


# ------------------------------------------------------------------ evaluation

def _stats(net: np.ndarray) -> dict[str, Any]:
    if not len(net):
        return {"n": 0}
    w, l = net[net > 0].sum(), -net[net < 0].sum()
    eq = np.cumsum(net)
    return {"n": int(len(net)), "win": round(float((net > 0).mean()), 3),
            "pf": round(float(w / l), 3) if l > 0 else None, "avg": round(float(net.mean()), 2),
            "net": round(float(net.sum()), 0), "dd": round(float((np.maximum.accumulate(eq) - eq).max()), 0)}


def improve(db: Session, *, dataset_id: str, exit: DollarExit, hypothesis_id: str | None = None,
            spec: dict | None = None, variant: str = "auto", train_years: int = 3,
            progress: Callable[[int, int], None] | None = None) -> dict[str, Any]:
    t0 = time.time()
    ds = db.get(MarketDataset, dataset_id)
    if ds is None:
        raise ValueError("unknown dataset")
    exit.validate()
    rule, label = resolve(db, hypothesis_id=hypothesis_id, spec=spec, variant=variant)
    rule = _for_tf(rule, ds.timeframe)
    inst = instrument_for(ds.symbol)
    costs = Costs.default(inst)
    df, _ = _market(dataset_id, rule.atr_period)
    df = df[df.index < CUT]                                   # the holdout is never loaded into this study
    fs = compute_features(df, atr_period=rule.atr_period)
    ex5, _ = execution_for(db, ds, prefer="5m")
    if ex5 is not None:
        k = ex5.ns < CUT.value
        ex5 = Exec(ex5.ns[k], ex5.o[k], ex5.h[k], ex5.l[k], ex5.c[k], ex5.day[k], ex5.bar_ns,
                   None if ex5.holes is None else ex5.holes[k])
    m1 = minute_exec(db, ds)
    if m1 is not None:
        k = m1.ns < CUT.value
        m1 = Exec(m1.ns[k], m1.o[k], m1.h[k], m1.l[k], m1.c[k], m1.day[k], m1.bar_ns,
                  None if m1.holes is None else m1.holes[k])
    exits = [exit] + [DollarExit(s, t, h, exit.contracts) for s in STOPS for t in TARGETS for h in TIMES
                      if (s, t, h) != (exit.stop_usd, exit.target_usd, exit.time_stop_bars)]
    vs = variants(rule)
    years = sorted(set(df.index.year))
    cands: list[dict[str, Any]] = []        # (variant, exit) -> per-year net arrays
    rows = []
    for vi, v in enumerate(vs):
        if progress:
            progress(vi, len(vs))
        try:
            sp = HypothesisSpec.model_validate(v["spec"])
            tr = signals(df, fs, sp, execution=m1 if sp.entry.timing != "close" else None)
        except Exception as exc:                                   # an invalid neighbour value: report, skip
            rows.append({**{k: v[k] for k in ("label", "group", "param", "value")}, "error": str(exc)[:200]})
            continue
        kw = dict(execution=ex5, one_at_a_time=oat(sp, True))
        for ei, e in enumerate(exits if v["group"] in ("base", "timing") else exits[:1]):
            t = simulate_dollar(df, tr, inst, e, costs, **kw)
            ts = pd.DatetimeIndex(pd.to_datetime(t["entry_time"], utc=True)) if len(t) else pd.DatetimeIndex([])
            net = t["net_usd"].to_numpy(float) if len(t) else np.zeros(0)
            by_year = {y: net[(ts.year == y)] for y in years} if len(t) else {y: np.zeros(0) for y in years}
            cands.append({"variant": vi, "exit": ei, "by_year": by_year})
            if ei == 0:
                dev = net[ts < DEV_END] if len(t) else net
                val = net[ts >= DEV_END] if len(t) else net
                rows.append({**{k: v[k] for k in ("label", "group", "param", "value")}, "base_value": v.get("base_value"),
                             "dev": _stats(dev), "val": _stats(val)})
    # ---------------- walk-forward over all (variant, exit) candidates
    wf_years, oos, picks = [], [], []
    for y in years:
        train = [yy for yy in years if y - train_years <= yy < y]
        if len(train) < train_years:
            continue
        best, best_score = None, -np.inf
        for c in cands:
            tn = np.concatenate([c["by_year"][yy] for yy in train])
            if len(tn) < 30:
                continue
            sc = tn.mean()
            if sc > best_score:
                best, best_score = c, sc
        if best is None:
            continue
        test = best["by_year"][y]
        oos.append(test)
        wf_years.append(y)
        e = exits[best["exit"]]
        picks.append({"year": int(y), "picked": vs[best["variant"]]["label"],
                      "exit": f"${e.stop_usd:.0f} stop / " + (f"${e.target_usd:.0f} target" if e.target_usd else "no target") + f" / {e.time_stop_bars} bars",
                      "train_avg": round(float(best_score), 2), "test": _stats(test)})
    stitched = np.concatenate(oos) if oos else np.zeros(0)
    base = next(c for c in cands if c["variant"] == 0 and c["exit"] == 0)
    base_same = np.concatenate([base["by_year"][y] for y in wf_years]) if wf_years else np.zeros(0)
    pos_years = sum(1 for p in picks if p["test"].get("n") and p["test"]["net"] > 0)
    st = _stats(stitched)
    survived = bool(st.get("n", 0) >= 30 and st["avg"] > 0 and (st.get("pf") or 0) >= 1.1
                    and pos_years >= 0.6 * max(len(picks), 1))
    # ---------------- stability (neighbour values of each number, with the chosen exit)
    stability: dict[str, Any] = {}
    for r in rows:
        if r.get("group") != "param" or "dev" not in r:
            continue
        stability.setdefault(r["param"], {"base_value": r["base_value"], "points": []})["points"].append(
            {"value": r["value"], "dev_avg": r["dev"].get("avg"), "val_avg": r["val"].get("avg"),
             "dev_n": r["dev"].get("n"), "val_n": r["val"].get("n")})
    b = rows[0] if rows and rows[0]["group"] == "base" else None
    for p, d in stability.items():
        pts = [x for x in d["points"] if x["dev_avg"] is not None]
        d["points"] = sorted(d["points"], key=lambda x: x["value"])
        d["share_positive_dev"] = round(sum(1 for x in pts if x["dev_avg"] > 0) / len(pts), 2) if pts else None
        d["base_dev_avg"] = b["dev"].get("avg") if b else None
    n_trials = len(cands)
    summary = {"stitched_oos": st, "base_same_years": _stats(base_same), "positive_test_years": pos_years,
               "test_years": len(picks), "survived": survived}
    run_id = _record(db, kind="improve", hypothesis_id=hypothesis_id, rule_label=label, spec_hash=spec_hash(rule),
                     spec=rule.model_dump(mode="json"), dataset_id=dataset_id, instrument=inst.symbol,
                     params={"exit": [exit.stop_usd, exit.target_usd, exit.time_stop_bars], "train_years": train_years,
                             "exits_grid": [STOPS, TARGETS, TIMES]},
                     n_variants=n_trials, periods_read=["dev", "val"], holdout_opened=False, summary=_clean(summary))
    report = _report(rule, rows, picks, summary, stability, n_trials)
    return _clean({"run_id": run_id, "rule": rule.describe(), "label": label, "variants": rows, "walk_forward": picks,
                   "summary": summary, "stability": stability, "trials": n_trials, "report": report,
                   "seconds": round(time.time() - t0, 1)})


def _report(rule: HypothesisSpec, rows, picks, summary, stability, n_trials) -> list[str]:
    """Plain-language findings, most useful first."""
    out = []
    b = rows[0] if rows else None
    st, bs = summary["stitched_oos"], summary["base_same_years"]
    if b and "dev" in b:
        out.append(f"As written: {b['dev'].get('n', 0)} trades 2012–20 at {b['dev'].get('avg', 0):+.2f} $/trade, "
                   f"{b['val'].get('n', 0)} trades 2021–Jun 2023 at {b['val'].get('avg', 0):+.2f} $/trade.")
    good = [r for r in rows[1:] if "dev" in r and r["dev"].get("n", 0) >= 30 and r["val"].get("n", 0) >= 15
            and r["dev"]["avg"] > (b["dev"].get("avg") or 0) and r["val"]["avg"] > (b["val"].get("avg") or 0)]
    good.sort(key=lambda r: r["dev"]["avg"] + r["val"]["avg"], reverse=True)
    if good:
        out.append("Changes that helped in BOTH periods: " + "; ".join(
            f"{r['label']} ({r['dev']['avg']:+.2f} / {r['val']['avg']:+.2f})" for r in good[:5]) + ".")
    else:
        out.append("No single change improved both periods.")
    abl = [r for r in rows if r.get("group") == "ablation" and "dev" in r]
    for r in abl:
        if b and r["dev"].get("avg") is not None and b["dev"].get("avg") is not None:
            d = r["dev"]["avg"] - b["dev"]["avg"]
            out.append(f"{r['label']}: {'better' if d > 0 else 'worse'} by {abs(d):.2f} $/trade in 2012–20 "
                       f"→ that condition {'hurts' if d > 0 else 'carries part of the result'}.")
    tim = [r for r in rows if r.get("group") == "timing" and "dev" in r]
    for r in tim:
        out.append(f"{r['label']}: {r['dev'].get('avg', 0):+.2f} / {r['val'].get('avg', 0):+.2f} $/trade (2012–20 / 2021–23).")
    plateaus = [p for p, d in stability.items() if d.get("share_positive_dev") is not None and d["share_positive_dev"] >= 0.8]
    if plateaus:
        out.append("Stable (most neighbouring values also positive): " + ", ".join(plateaus[:6]) + ".")
    out.append(f"Walk-forward (best of {n_trials} variants picked on the previous 3 years, then traded blind for 1 year): "
               f"{st.get('n', 0)} trades, {st.get('avg', 0):+.2f} $/trade, PF {st.get('pf')}, "
               f"{summary['positive_test_years']}/{summary['test_years']} test years positive; "
               f"the rule as written in the same years: {bs.get('avg', 0):+.2f} $/trade.")
    out.append("SURVIVED out of sample — next: luck check vs random entries, then the holdout."
               if summary["survived"] else
               "Did not survive out of sample yet — the next adjustment to try is the best 'helped in both periods' change above.")
    return out
