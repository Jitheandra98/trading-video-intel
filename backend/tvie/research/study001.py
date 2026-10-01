"""Study 001 — implements docs/studies/STUDY_001_PROTOCOL.md exactly.

Stages:
  screen   evaluate every candidate on DEVELOP + VALIDATE only (HOLDOUT bars are simulated but never read)
  holdout  load the frozen finalists file and evaluate them ONCE on HOLDOUT (+ cost sensitivity + baseline)
  ml       gradient-boosted filter on a broad family (train DEVELOP, threshold VALIDATE, test HOLDOUT once)
Outputs go to docs/studies/study_001/ (CSV / JSON / REPORT.md).
"""
from __future__ import annotations

import hashlib
import itertools
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as sps

from tvie.backtest.engine import Occurrence, _filters_ok, _simulate, run_spec
from tvie.backtest.stats import benjamini_hochberg, bootstrap_mean_ci, max_drawdown
from tvie.config import PROJECT_ROOT
from tvie.detectors.core import compute_features
from tvie.hypotheses.spec import HypothesisSpec
from tvie.log import get_logger
from tvie.market.store import load_bars

log = get_logger("tvie.study001")
DATASET = "mds_e3292077322341bc"
OUT = PROJECT_ROOT / "docs" / "studies" / "study_001"
DEVELOP_END = pd.Timestamp("2021-01-01", tz="UTC")
VALIDATE_END = pd.Timestamp("2023-07-01", tz="UTC")
SUB_BLOCKS = [("2012-01-01", "2015-01-01"), ("2015-01-01", "2018-01-01"), ("2018-01-01", "2021-01-01")]
COST = 0.35
POOLS_LONG = {"swing": "swing", "equal": "equal", "pd": "pdl", "asia": "asia", "prev_session": "prev_session"}
POOLS_SHORT = {"swing": "swing", "equal": "equal", "pd": "pdh", "asia": "asia", "prev_session": "prev_session"}
CONFIRMS = ["none", "disp0.8", "disp1.2", "disp1.6", "disp1.2_fvg", "choch"]
SESSIONS = ["any", "asia", "london", "ny_am", "ny_pm"]
HTF = ["any", "with", "against"]
TARGETS = [1.5, 2.0, 3.0]


@dataclass
class Candidate:
    direction: str
    pool: str
    confirm: str
    session: str
    htf: str
    target: float

    @property
    def key(self) -> str:
        return f"{self.direction}|{self.pool}|{self.confirm}|{self.session}|{self.htf}|{self.target}"

    def spec(self, cost: float = COST) -> HypothesisSpec:
        long = self.direction == "long"
        side = "SELL_SIDE" if long else "BUY_SIDE"
        mdir = "bullish" if long else "bearish"
        pool = (POOLS_LONG if long else POOLS_SHORT)[self.pool]
        steps: list[dict] = []
        entry = {"type": "next_open"}
        if self.confirm.startswith("disp"):
            thr = float(self.confirm[4:7])
            steps.append({"event": "displacement", "params": {"direction": mdir, "min_atr": thr}, "within_bars": 3})
            if self.confirm.endswith("_fvg"):
                steps.append({"event": "fvg_created", "params": {"direction": mdir}, "within_bars": 2})
                entry = {"type": "fvg_first_touch", "within_bars": 6}
        elif self.confirm == "choch":
            steps.append({"event": "choch", "params": {"direction": mdir}, "within_bars": 12})
        filters: list[dict] = []
        if self.session != "any":
            filters.append({"feature": "session", "op": "eq", "value": self.session})
        if self.htf != "any":
            want = mdir if self.htf == "with" else ("bearish" if long else "bullish")
            filters.append({"feature": "htf_trend", "op": "eq", "value": want, "params": {"tf_mult": 12, "ema": 50}})
        return HypothesisSpec.model_validate({
            "direction": self.direction, "anchor": {"event": "sweep", "params": {"side": side, "pool": pool}},
            "steps": steps, "filters": filters, "entry": entry,
            "stop": {"type": "sweep_extreme", "buffer_atr": 0.1}, "target": {"type": "r_multiple", "r": self.target},
            "horizon_bars": 48, "cost_points": cost})


def all_candidates() -> list[Candidate]:
    return [Candidate(d, p, c, s, h, t) for d, p, c, s, h, t in
            itertools.product(["long", "short"], list(POOLS_LONG), CONFIRMS, SESSIONS, HTF, TARGETS)]


def _block_stats(rs: np.ndarray, iters: int = 400) -> dict[str, Any]:
    if len(rs) == 0:
        return {"n": 0, "exp": None, "ci_low": None, "ci_high": None, "win": None, "pf": None}
    ci = bootstrap_mean_ci(rs, iters=iters)
    wins, losses = rs[rs > 0].sum(), -rs[rs < 0].sum()
    return {"n": int(len(rs)), "exp": round(float(rs.mean()), 4), "ci_low": ci["low"], "ci_high": ci["high"],
            "win": round(float((rs > 0).mean()), 4), "pf": round(float(wins / losses), 3) if losses > 0 else None}


def _traded(occ: list[Occurrence], idx: pd.DatetimeIndex) -> pd.DataFrame:
    rows = [(idx[o.anchor_bar], o.r) for o in occ if o.status == "QUALIFIED" and o.outcome]
    return pd.DataFrame(rows, columns=["t", "r"])


def load(dataset: str = DATASET):
    t = time.time()
    df = load_bars(dataset)
    fs = compute_features(df)
    for tf_mult in (12,):
        fs.htf(df, tf_mult, 50)
    log.info("study.loaded", bars=len(df), seconds=round(time.time() - t, 1))
    return df, fs


# ------------------------------------------------------------------ stage 1: screen


def screen(df=None, fs=None) -> pd.DataFrame:
    OUT.mkdir(parents=True, exist_ok=True)
    if df is None:
        df, fs = load()
    cands = all_candidates()
    rows = []
    t0 = time.time()
    for i, c in enumerate(cands):
        tr = _traded(run_spec(df, c.spec(), fs).occurrences, df.index)
        dev = tr[tr.t < DEVELOP_END]
        val = tr[(tr.t >= DEVELOP_END) & (tr.t < VALIDATE_END)]
        # HOLDOUT trades are deliberately discarded here
        d = _block_stats(dev.r.to_numpy())
        v = _block_stats(val.r.to_numpy(), iters=200)
        subs = [float(dev[(dev.t >= pd.Timestamp(a, tz="UTC")) & (dev.t < pd.Timestamp(b, tz="UTC"))].r.mean())
                if len(dev) else np.nan for a, b in SUB_BLOCKS]
        p = float(sps.ttest_1samp(dev.r, 0, alternative="greater").pvalue) if len(dev) > 2 else 1.0
        rows.append({"key": c.key, "direction": c.direction, "pool": c.pool, "confirm": c.confirm, "session": c.session,
                     "htf": c.htf, "target": c.target,
                     **{f"dev_{k}": v_ for k, v_ in d.items()}, **{f"val_{k}": v_ for k, v_ in v.items()},
                     "dev_sub_pos": int(sum(1 for x in subs if np.isfinite(x) and x > 0)),
                     "dev_subs": [round(x, 3) if np.isfinite(x) else None for x in subs], "dev_p": p})
        if (i + 1) % 100 == 0:
            log.info("study.screen", done=i + 1, of=len(cands), elapsed_min=round((time.time() - t0) / 60, 1))
    res = pd.DataFrame(rows)
    res["dev_q"] = benjamini_hochberg(res["dev_p"].fillna(1.0).tolist())
    res.to_csv(OUT / "screen_all_candidates.csv", index=False)
    return res


def _neighbours_ok(res: pd.DataFrame, row: pd.Series) -> bool:
    fam = ["disp0.8", "disp1.2", "disp1.6"]
    if row.confirm not in fam:
        return True
    i = fam.index(row.confirm)
    same = res[(res.direction == row.direction) & (res.pool == row.pool) & (res.session == row.session)
               & (res.htf == row.htf) & (res.target == row.target)]
    for j in (i - 1, i + 1):
        if 0 <= j < len(fam):
            nb = same[same.confirm == fam[j]]
            if nb.empty or not (nb.iloc[0].dev_exp or -1) > 0:
                return False
    return True


def select(res: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    dev_ok = res[(res.dev_n >= 150) & (res.dev_exp >= 0.05) & (res.dev_ci_low > 0) & (res.dev_sub_pos >= 2)].copy()
    dev_ok = dev_ok[np.array([_neighbours_ok(res, r) for _, r in dev_ok.iterrows()], dtype=bool)]
    val_ok = dev_ok[(dev_ok.val_n >= 50) & (dev_ok.val_exp > 0)].copy()
    val_ok["robust_score"] = np.minimum(val_ok.dev_exp, val_ok.val_exp)
    finalists = val_ok.sort_values("robust_score", ascending=False).head(5)
    return dev_ok, val_ok, finalists


def freeze_finalists(finalists: pd.DataFrame) -> Path:
    keys = finalists.key.tolist()
    payload = {"frozen_at": pd.Timestamp.now(tz="UTC").isoformat(), "finalists": keys,
               "sha256": hashlib.sha256(json.dumps(keys).encode()).hexdigest()}
    path = OUT / "finalists_FROZEN.json"
    path.write_text(json.dumps(payload, indent=2))
    return path


# ------------------------------------------------------------------ stage 2: holdout (once)


def _holdout_baseline(df, fs, spec: HypothesisSpec, stop_atr: float, every: int = 12) -> np.ndarray:
    o = df["open"].to_numpy()
    long = spec.direction == "long"
    start = int(np.searchsorted(df.index, VALIDATE_END))
    rs = []
    for i in range(max(start, spec.atr_period + 1), len(df) - 1, every):
        if not np.isfinite(fs.atr[i]) or not _filters_ok(spec, fs, df, i):
            continue
        entry = float(o[i + 1]); risk = stop_atr * fs.atr[i]
        stop = entry - risk if long else entry + risk
        tgt = entry + spec.target.r * risk if long else entry - spec.target.r * risk
        _, _, r, _, _ = _simulate(df, spec, spec.direction, i + 1, entry, stop, tgt, False)
        rs.append(r - spec.cost_points / risk)
    return np.array(rs)


def holdout(df=None, fs=None) -> list[dict]:
    frozen = json.loads((OUT / "finalists_FROZEN.json").read_text())
    if df is None:
        df, fs = load()
    out = []
    for key in frozen["finalists"]:
        d, pool, conf, sess, htf, tgt = key.split("|")
        c = Candidate(d, pool, conf, sess, htf, float(tgt))
        res = {"key": key}
        for cost in (0.20, COST, 0.60):
            occ = run_spec(df, c.spec(cost), fs).occurrences
            tr = _traded(occ, df.index)
            ho = tr[tr.t >= VALIDATE_END].r.to_numpy()
            st = _block_stats(ho, iters=2000)
            st["max_dd"] = max_drawdown(ho)
            if cost == COST:
                stop_atr = float(np.median([o.features["stop_atr"] for o in occ if o.status == "QUALIFIED" and o.outcome]))
                base = _holdout_baseline(df, fs, c.spec(cost), stop_atr)
                st["baseline_exp"] = round(float(base.mean()), 4) if len(base) else None
                st["baseline_n"] = int(len(base))
                st["p_vs_baseline"] = (round(float(sps.ttest_ind(ho, base, equal_var=False, alternative="greater").pvalue), 5)
                                       if len(ho) > 2 and len(base) > 2 else None)
                st["equity"] = np.cumsum(ho).round(3).tolist()
            res[f"cost_{cost}"] = st
        res["confirmed"] = bool((res[f"cost_{COST}"]["exp"] or -1) > 0 and (res[f"cost_{COST}"]["ci_low"] or -1) > 0)
        out.append(res)
    (OUT / "holdout_results.json").write_text(json.dumps(out, indent=2, default=str))
    return out


# ------------------------------------------------------------------ stage 3: ML filter


POOL_KINDS = ["swing", "equal", "pdh", "pdl", "pwh", "pwl", "asia", "prev_session"]
SESS = ["asia", "london", "ny_am", "ny_pm", "none"]


def _family_spec(direction: str) -> HypothesisSpec:
    long = direction == "long"
    return HypothesisSpec.model_validate({
        "direction": direction,
        "anchor": {"event": "sweep", "params": {"side": "SELL_SIDE" if long else "BUY_SIDE"}},
        "steps": [{"event": "displacement", "params": {"direction": "bullish" if long else "bearish", "min_atr": 0.8},
                   "within_bars": 3}],
        "entry": {"type": "next_open"}, "stop": {"type": "sweep_extreme", "buffer_atr": 0.1},
        "target": {"type": "r_multiple", "r": 2.0}, "horizon_bars": 48, "cost_points": COST})


def ml_dataset(df, fs) -> pd.DataFrame:
    """One row per family trade; every feature is known at the entry bar's open (no lookahead)."""
    c = df["close"].to_numpy()
    atr = fs.atr
    atr_med = pd.Series(atr).rolling(2000, min_periods=200).median().to_numpy()
    htf1 = fs.htf(df, 12, 50)
    htf4 = fs.htf(df, 48, 50)
    et = df.index.tz_convert("America/New_York")
    hours = (et.hour + et.minute / 60).to_numpy()
    rows = []
    for direction in ("long", "short"):
        sign = 1 if direction == "long" else -1
        for o in run_spec(df, _family_spec(direction), fs).occurrences:
            if o.status != "QUALIFIED" or not o.outcome:
                continue
            a = o.anchor_bar
            e = o.entry_bar - 1  # last fully known bar before entry
            anc = o.features["anchor"]
            disp = next((m for m in o.features["matched"] if m["kind"] == "displacement"), {})
            ref = atr[a] if np.isfinite(atr[a]) and atr[a] > 0 else np.nan
            row = {
                "t": df.index[a], "direction": sign, "r": o.r,
                "n_pools": len(anc.get("pools", [])),
                **{f"pool_{k}": int(k in anc.get("pools", [])) for k in POOL_KINDS},
                "sweep_depth_atr": abs(anc["extreme"] - anc["level"]) / ref,
                "disp_body_atr": disp.get("body_atr", np.nan), "disp_range_atr": disp.get("range_atr", np.nan),
                "disp_body_frac": disp.get("body_frac", np.nan),
                "bars_sweep_to_disp": (disp.get("bar", a) - a),
                "stop_atr": o.features["stop_atr"],
                **{f"sess_{s}": int(fs.session[a] == s) for s in SESS},
                "hour_sin": np.sin(2 * np.pi * hours[a] / 24), "hour_cos": np.cos(2 * np.pi * hours[a] / 24),
                "weekday": int(fs.weekday[a]),
                "htf1_aligned": {"bullish": 1, "bearish": -1}.get(htf1[a], 0) * sign,
                "htf4_aligned": {"bullish": 1, "bearish": -1}.get(htf4[a], 0) * sign,
                "atr_regime": atr[a] / atr_med[a] if np.isfinite(atr_med[a]) and atr_med[a] > 0 else np.nan,
                "mom20_atr": sign * (c[e] - c[max(0, e - 20)]) / ref,
                "mom100_atr": sign * (c[e] - c[max(0, e - 100)]) / ref,
            }
            rows.append(row)
    return pd.DataFrame(rows).sort_values("t").reset_index(drop=True)


def ml_stage(df=None, fs=None) -> dict:
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.inspection import permutation_importance

    if df is None:
        df, fs = load()
    data = ml_dataset(df, fs)
    feats = [c for c in data.columns if c not in ("t", "r")]
    dev = data[data.t < DEVELOP_END]
    val = data[(data.t >= DEVELOP_END) & (data.t < VALIDATE_END)]
    ho = data[data.t >= VALIDATE_END]
    model = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=300, l2_regularization=1.0,
                                           min_samples_leaf=200, random_state=7)
    model.fit(dev[feats], (dev.r > 0).astype(int))
    pv = model.predict_proba(val[feats])[:, 1]
    best = None
    for thr in np.arange(0.25, 0.71, 0.025):
        kept = val.r.to_numpy()[pv >= thr]
        if len(kept) >= 100 and (best is None or kept.mean() > best[1]):
            best = (float(round(thr, 3)), float(kept.mean()), len(kept))
    out: dict[str, Any] = {
        "family": "any sweep -> displacement >= 0.8 ATR within 3 bars -> next open, stop sweep extreme, 2R, cost 0.35",
        "n_dev": len(dev), "n_val": len(val), "n_holdout": len(ho),
        "dev_unfiltered": _block_stats(dev.r.to_numpy()), "val_unfiltered": _block_stats(val.r.to_numpy()),
        "threshold_from_validate": best,
    }
    imp = permutation_importance(model, val[feats], (val.r > 0).astype(int), n_repeats=5, random_state=7,
                                 scoring="roc_auc")
    out["feature_importance_val_auc"] = sorted(((f, round(float(m), 4)) for f, m in zip(feats, imp.importances_mean)),
                                               key=lambda x: -x[1])[:12]
    from sklearn.metrics import roc_auc_score

    out["val_auc"] = round(float(roc_auc_score((val.r > 0).astype(int), pv)), 4)
    # ---- HOLDOUT: opened once
    ph = model.predict_proba(ho[feats])[:, 1]
    out["holdout_auc"] = round(float(roc_auc_score((ho.r > 0).astype(int), ph)), 4) if len(ho) else None
    out["holdout_unfiltered"] = _block_stats(ho.r.to_numpy(), iters=2000)
    if best:
        kept = ho.r.to_numpy()[ph >= best[0]]
        out["holdout_filtered"] = _block_stats(kept, iters=2000)
        out["holdout_filtered_equity"] = np.cumsum(kept).round(3).tolist()
    (OUT / "ml_results.json").write_text(json.dumps(out, indent=2, default=str))
    return out
