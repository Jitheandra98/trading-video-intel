"""Study 012 — random stop and take-profit on every engine hypothesis. Protocol: docs/studies/STUDY_012_PROTOCOL.md.

Stage `screen --tf X`: for every rule, the engine's own entries (pre-2023-07 only) + random-time twins, each simulated with
200 random exits + the 1 ATR / 2R reference; per-draw statistics per period go to data/study_012/cells_<tf>.csv.gz.
Stage `report`: pass criterion, response surface, exit mining, entry value -> docs/studies/study_012/.
"""
from __future__ import annotations

import hashlib
import json
import time

import numpy as np
import pandas as pd
from scipy import stats as sps

from tvie.backtest.random_exits import extract_trades, paths, period_stats, random_draws, simulate, twin_trades
from tvie.backtest.stats import benjamini_hochberg
from tvie.config import PROJECT_ROOT, get_settings
from tvie.log import get_logger
from tvie.research.study002 import DEVELOP_END, MIN_N, VALIDATE_END, load
from tvie.research.study005 import _for_tf, universe

log = get_logger("tvie.study012")
OUT = PROJECT_ROOT / "docs" / "studies" / "study_012"
COST = 0.25
N_DRAWS, SEED = 200, 12
REF = (1.0, 2.0)                    # reference exit, appended as the last draw
TF_SALT = {"5m": 5, "15m": 15, "1h": 60}
DEV_END_NS, VAL_END_NS = DEVELOP_END.value, VALIDATE_END.value


def cells_dir():
    return get_settings().path("study_012")


def draws() -> tuple[np.ndarray, np.ndarray]:
    s, k = random_draws(N_DRAWS, SEED)
    return np.r_[s, REF[0]], np.r_[k, REF[1]]


def rule_id(desc: str) -> str:
    return hashlib.sha1(desc.encode()).hexdigest()[:10]


def _masks(tr) -> dict[str, np.ndarray]:
    return {"dev": tr.t_end < DEV_END_NS, "val": (tr.t_entry >= DEV_END_NS) & (tr.t_end < VAL_END_NS)}


def _stats_by_period(df, tr, horizon, s, k, chunk: int = 50) -> dict[str, dict[str, np.ndarray]]:
    p = paths(df, tr, horizon)
    masks = _masks(tr)
    parts: dict[str, list[dict]] = {per: [] for per in masks}
    for a in range(0, len(s), chunk):
        sim = simulate(p, tr, s[a:a + chunk], k[a:a + chunk])
        for per, m in masks.items():
            parts[per].append(period_stats(sim, m, COST))
    return {per: {key: np.concatenate([x[key] for x in lst]) for key in lst[0]} for per, lst in parts.items()}


def screen(tf: str, limit: int | None = None) -> pd.DataFrame:
    OUT.mkdir(parents=True, exist_ok=True)
    df, fs = load(tf)
    s, k = draws()
    uni = list(universe().items())[:limit]
    cells, meta, t0 = [], [], time.time()
    for i, (desc, u) in enumerate(uni):
        rid = rule_id(desc)
        spec = _for_tf(u["spec"], tf)
        tr = extract_trades(df, fs, spec)
        tr = tr.take(tr.t_end < VAL_END_NS)                 # HOLDOUT never read
        tw = twin_trades(df, fs, tr, horizon=spec.horizon_bars, seed=int(rid, 16) % (2**31) + TF_SALT[tf],
                         max_end_ns=VAL_END_NS)
        m = _masks(tr)
        meta.append({"rule": rid, "tf": tf, "cls": u["cls"], "desc": desc, "setups": u["setups"],
                     "sources": json.dumps(u["sources"]), "entry": spec.entry.type, "direction": spec.direction,
                     "n_dev": int(m["dev"].sum()), "n_val": int(m["val"].sum()), "n_twin": len(tw),
                     **{f"own_{per}_net_r": float(np.mean(tr.own_net_r[mk])) if mk.any() else np.nan for per, mk in m.items()},
                     **{f"own_{per}_usd": float(np.mean(tr.own_net_pts[mk]) * 10) if mk.any() else np.nan for per, mk in m.items()}})
        if len(tr) == 0:
            continue
        for who, t in (("rule", tr), ("twin", tw)):
            if len(t) == 0:
                continue
            res = _stats_by_period(df, t, spec.horizon_bars, s, k)
            for per, st in res.items():
                block = pd.DataFrame({"draw": np.arange(len(s)), **{key: v for key, v in st.items()}})
                block.insert(0, "per", per)
                block.insert(0, "who", who)
                block.insert(0, "tf", tf)
                block.insert(0, "rule", rid)
                cells.append(block)
        if (i + 1) % 25 == 0:
            log.info("study12.screen", tf=tf, done=i + 1, of=len(uni), elapsed_min=round((time.time() - t0) / 60, 1))
    out = pd.concat(cells, ignore_index=True)
    num = out.select_dtypes("float").columns
    out[num] = out[num].astype("float32")
    out.to_csv(cells_dir() / f"cells_{tf}.csv.gz", index=False, float_format="%.5g")
    pd.DataFrame(meta).to_csv(OUT / f"rules_{tf}.csv", index=False)
    log.info("study12.done", tf=tf, rules=len(uni), minutes=round((time.time() - t0) / 60, 1))
    return out


# ------------------------------------------------------------------ report (analyses fixed in the protocol)


def _load_all(tfs=("5m", "15m", "1h")):
    cells = [pd.read_csv(cells_dir() / f"cells_{tf}.csv.gz") for tf in tfs if (cells_dir() / f"cells_{tf}.csv.gz").exists()]
    rules = [pd.read_csv(OUT / f"rules_{tf}.csv") for tf in tfs if (OUT / f"rules_{tf}.csv").exists()]
    return pd.concat(cells, ignore_index=True), pd.concat(rules, ignore_index=True)


def report(tfs=("5m", "15m", "1h")) -> dict:
    cells, rules = _load_all(tfs)
    s, k = draws()
    ex = pd.DataFrame({"draw": np.arange(len(s)), "s": s, "k": k})
    wide = cells.pivot_table(index=["rule", "tf", "draw"], columns=["who", "per"],
                             values=["n", "net_r", "gross_r", "t", "win", "usd", "pf"], aggfunc="first")
    wide.columns = [f"{w}_{p}_{v}" for v, w, p in wide.columns]
    wide = wide.reset_index().merge(ex, on="draw")
    mn_dev = wide.tf.map(lambda t: MIN_N[t][0])
    mn_val = wide.tf.map(lambda t: MIN_N[t][1])
    # one-sided t-test p for DEVELOP cells, BH across every rule x tf x exit cell with a usable sample
    n_dev = wide["rule_dev_n"].fillna(0)
    p = np.where(n_dev > 2, sps.t.sf(wide["rule_dev_t"].fillna(-np.inf), np.maximum(n_dev - 1, 1)), 1.0)
    wide["dev_p"] = p
    wide["dev_q"] = benjamini_hochberg(list(p))
    passed = wide[(n_dev >= mn_dev) & (wide.rule_dev_net_r > 0) & (wide.dev_q < 0.10)
                  & (wide.rule_dev_net_r > wide.twin_dev_net_r.fillna(np.inf))
                  & (wide.rule_val_n.fillna(0) >= mn_val) & (wide.rule_val_net_r > 0)
                  & (wide.rule_val_net_r > wide.twin_val_net_r.fillna(np.inf))]
    rnd = wide[wide.draw < N_DRAWS]

    # 1. response surface: pooled per trade (weights = trades), DEVELOP, rules only
    rnd = rnd.assign(s_bin=pd.cut(rnd.s, [0.25, 0.5, 1, 2, 4], include_lowest=True),
                     k_bin=pd.cut(rnd.k, [0.25, 0.5, 1, 2, 4, 6], include_lowest=True))
    def pooled(g, who="rule", per="dev"):
        w = g[f"{who}_{per}_n"].fillna(0)
        if w.sum() == 0:
            return pd.Series({"net_r": np.nan, "win": np.nan, "trades": 0})
        return pd.Series({"net_r": np.average(g[f"{who}_{per}_net_r"].fillna(0), weights=w),
                          "win": np.average(g[f"{who}_{per}_win"].fillna(0), weights=w), "trades": int(w.sum())})
    surface = rnd.groupby(["tf", "s_bin", "k_bin"], observed=True).apply(pooled).reset_index()
    surface.to_csv(OUT / "response_surface_dev.csv", index=False)

    # 2-4. per rule x tf
    per_rule = []
    for (rid, tf), g in rnd.groupby(["rule", "tf"]):
        g = g.sort_values("draw")
        ok_dev = g.rule_dev_n.fillna(0) >= MIN_N[tf][0]
        row = {"rule": rid, "tf": tf, "n_dev": int(g.rule_dev_n.max() if g.rule_dev_n.notna().any() else 0),
               "n_val": int(g.rule_val_n.max() if g.rule_val_n.notna().any() else 0),
               "share_exits_dev_pos": float((g.rule_dev_net_r > 0).mean()),
               "share_exits_val_pos": float((g.rule_val_net_r > 0).mean()),
               "median_dev_net_r": float(g.rule_dev_net_r.median()), "median_val_net_r": float(g.rule_val_net_r.median()),
               "win_min": float(g.rule_dev_win.min()), "win_max": float(g.rule_dev_win.max()),
               "corr_win_netr": float(g.rule_dev_win.corr(g.rule_dev_net_r)) if g.rule_dev_win.std() > 0 else np.nan,
               "entry_value_dev": float((g.rule_dev_gross_r - g.twin_dev_gross_r).mean()),
               "entry_value_val": float((g.rule_val_gross_r - g.twin_val_gross_r).mean()),
               "enough": bool(ok_dev.all())}
        if g.rule_dev_net_r.notna().any():
            b = g.loc[g.rule_dev_net_r.idxmax()]
            row.update(best_s=b.s, best_k=b.k, best_dev_net_r=b.rule_dev_net_r, best_dev_win=b.rule_dev_win,
                       best_val_net_r=b.rule_val_net_r, best_dev_usd=b.rule_dev_usd, best_val_usd=b.rule_val_usd)
        if g.twin_dev_net_r.notna().any():
            bt = g.loc[g.twin_dev_net_r.idxmax()]
            row.update(twin_best_dev_net_r=bt.twin_dev_net_r, twin_best_val_net_r=bt.twin_val_net_r)
        per_rule.append(row)
    per_rule = pd.DataFrame(per_rule).merge(rules[["rule", "tf", "cls", "desc", "setups", "entry", "direction",
                                                   "own_dev_net_r", "own_val_net_r"]], on=["rule", "tf"], how="left")
    per_rule.to_csv(OUT / "per_rule.csv", index=False)
    passed.to_csv(OUT / "passed_cells.csv", index=False)

    enough = per_rule[per_rule.enough]
    summary = {
        "cells": int(len(wide)), "dev_cells_usable": int((n_dev > 2).sum()),
        "passed_cells": int(len(passed)), "passed_rules": int(passed[["rule", "tf"]].drop_duplicates().shape[0]),
        "dev_fdr_cells": int(((wide.dev_q < 0.10) & (wide.rule_dev_net_r > 0)).sum()),
        "by_tf": {}}
    for tf, g in enough.groupby("tf"):
        cg = rnd[(rnd.tf == tf) & rnd.rule.isin(g.rule)]
        summary["by_tf"][tf] = {
            "rules_with_enough_trades": int(len(g)),
            "cells": int(len(cg)),
            "share_cells_dev_pos": float((cg.rule_dev_net_r > 0).mean()),
            "share_cells_dev_pos_and_val_pos": float(((cg.rule_dev_net_r > 0) & (cg.rule_val_net_r > 0)).mean()),
            "twin_share_cells_dev_pos": float((cg.twin_dev_net_r > 0).mean()),
            "median_best_dev_net_r": float(g.best_dev_net_r.median()),
            "median_best_val_net_r": float(g.best_val_net_r.median()),
            "median_median_val_net_r": float(g.median_val_net_r.median()),
            "share_best_val_pos": float((g.best_val_net_r > 0).mean()),
            "median_twin_best_dev_net_r": float(g.twin_best_dev_net_r.median()),
            "median_twin_best_val_net_r": float(g.twin_best_val_net_r.median()),
            "median_win_range": [float(g.win_min.median()), float(g.win_max.median())],
            "median_corr_win_netr": float(g.corr_win_netr.median()),
            "entry_value_dev_median": float(g.entry_value_dev.median()),
            "entry_value_val_median": float(g.entry_value_val.median()),
            "share_entry_value_pos_both": float(((g.entry_value_dev > 0) & (g.entry_value_val > 0)).mean()),
        }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=float))
    return summary
