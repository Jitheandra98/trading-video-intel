"""Study 002 — implements docs/studies/STUDY_002_PROTOCOL.md.

  screen   components A, C, E on DEVELOP+VALIDATE (HOLDOUT trades discarded unread); freeze top-10 finalists
  confirm  components B (pockets) and D (4H-zone model) — pre-specified confirmatory tests
  holdout  frozen finalists evaluated ONCE on HOLDOUT
Outputs: docs/studies/study_002/
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import time
from typing import Any, Callable

import numpy as np
import pandas as pd
from scipy import stats as sps
from sqlalchemy import select

from tvie.backtest.engine import _filters_ok, _simulate, run_spec
from tvie.backtest.stats import benjamini_hochberg, bootstrap_mean_ci, max_drawdown
from tvie.config import PROJECT_ROOT
from tvie.detectors.core import atr as atr_fn
from tvie.detectors.core import compute_features, fvgs
from tvie.hypotheses.spec import HypothesisSpec
from tvie.log import get_logger
from tvie.market.store import load_bars, resample
from tvie.research.study001 import Candidate, all_candidates

log = get_logger("tvie.study002")
OUT = PROJECT_ROOT / "docs" / "studies" / "study_002"
DATASETS = {"5m": "mds_e3292077322341bc", "15m": "mds_807c90dc5b42445c", "1h": "mds_20f6bbbea9744144"}
HTF_MULT = {"5m": 12, "15m": 4, "1h": 4}          # 1h trend for 5m/15m, 4h trend for 1h
DEVELOP_END = pd.Timestamp("2021-01-01", tz="UTC")
VALIDATE_END = pd.Timestamp("2023-07-01", tz="UTC")
SUB_BLOCKS = [("2012-01-01", "2015-01-01"), ("2015-01-01", "2018-01-01"), ("2018-01-01", "2021-01-01")]
COST = 0.25
MIN_N = {"5m": (150, 50), "15m": (150, 50), "1h": (100, 30)}
_CACHE: dict[str, tuple] = {}


def load(tf: str):
    if tf not in _CACHE:
        df = load_bars(DATASETS[tf])
        fs = compute_features(df)
        fs.htf(df, HTF_MULT[tf], 50)
        _CACHE[tf] = (df, fs)
        log.info("study2.loaded", tf=tf, bars=len(df))
    return _CACHE[tf]


def stats(rs: np.ndarray, iters: int = 400) -> dict[str, Any]:
    if len(rs) == 0:
        return {"n": 0, "exp": None, "ci_low": None, "ci_high": None, "win": None, "pf": None}
    ci = bootstrap_mean_ci(rs, iters=iters)
    w, l_ = rs[rs > 0].sum(), -rs[rs < 0].sum()
    return {"n": int(len(rs)), "exp": round(float(rs.mean()), 4), "ci_low": ci["low"], "ci_high": ci["high"],
            "win": round(float((rs > 0).mean()), 4), "pf": round(float(w / l_), 3) if l_ > 0 else None}


def trades_from_occ(occ, idx) -> pd.DataFrame:
    """t = anchor (signal) time, x = exit time. Periods are assigned with PURGING: a trade belongs to a period
    only if it is signalled in it AND closed before it ends (no outcome window crosses a cutoff)."""
    return pd.DataFrame([(idx[o.anchor_bar], idx[o.exit_bar], o.r) for o in occ if o.status == "QUALIFIED" and o.outcome],
                        columns=["t", "x", "r"])


def dev_val_row(tr: pd.DataFrame) -> dict[str, Any]:
    dev = tr[tr.x < DEVELOP_END]
    val = tr[(tr.t >= DEVELOP_END) & (tr.x < VALIDATE_END)]       # HOLDOUT rows are never read here
    subs = [float(dev[(dev.t >= pd.Timestamp(a, tz="UTC")) & (dev.t < pd.Timestamp(b, tz="UTC"))].r.mean())
            if len(dev) else np.nan for a, b in SUB_BLOCKS]
    d, v = stats(dev.r.to_numpy()), stats(val.r.to_numpy(), 200)
    p = float(sps.ttest_1samp(dev.r, 0, alternative="greater").pvalue) if len(dev) > 2 else 1.0
    return {**{f"dev_{k}": x for k, x in d.items()}, **{f"val_{k}": x for k, x in v.items()},
            "dev_sub_pos": int(sum(1 for x in subs if np.isfinite(x) and x > 0)),
            "dev_subs": [round(x, 3) if np.isfinite(x) else None for x in subs], "dev_p": p}


# ------------------------------------------------------------------ spec builders


def search_spec(c: Candidate, tf: str, cost: float = COST) -> HypothesisSpec:
    d = c.spec(cost).model_dump()
    d["stop"]["min_atr"] = 1.0
    for f in d["filters"]:
        if f["feature"] == "htf_trend":
            f["params"]["tf_mult"] = HTF_MULT[tf]
    return HypothesisSpec.model_validate(d)


def time_model_specs() -> list[tuple[str, str, HypothesisSpec]]:
    out = []
    for model, within in (("C1_first_presented_fvg", 12), ("C2_silver_bullet", 6)):
        for direction in ("long", "short"):
            for htf in ("any", "with"):
                mdir = "bullish" if direction == "long" else "bearish"
                filters = [{"feature": "htf_trend", "op": "eq", "value": mdir, "params": {"tf_mult": 12, "ema": 50}}] if htf == "with" else []
                spec = HypothesisSpec.model_validate({
                    "direction": direction, "anchor": {"event": "fvg_created", "params": {"direction": mdir}},
                    "filters": filters, "entry": {"type": "fvg_first_touch", "within_bars": within},
                    "stop": {"type": "fvg_far_edge", "buffer_atr": 0.1}, "target": {"type": "r_multiple", "r": 2.0},
                    "horizon_bars": 48, "cost_points": COST})
                out.append((model, f"{model}|{direction}|{htf}", spec))
    return out


def time_filtered_fs(df, fs, model: str):
    """FeatureSet whose FVG list only contains the FVGs the ICT time model allows."""
    et = df.index.tz_convert("America/New_York")
    hrs = (et.hour + et.minute / 60).to_numpy()
    dates = et.date
    keep = []
    if model.startswith("C1"):
        seen = set()
        for e in sorted(fs.fvgs, key=lambda e: e.known_bar):
            h = hrs[e.known_bar]
            if 9.5 <= h < 10.0 and dates[e.known_bar] not in seen:
                seen.add(dates[e.known_bar])
                keep.append(e)
    else:
        keep = [e for e in fs.fvgs if 10.0 <= hrs[e.known_bar] < 11.0]
    return dataclasses.replace(fs, fvgs=keep, _htf_cache=fs._htf_cache)


# ------------------------------------------------------------------ D: 4H-zone model


def zone4h_trades(df: pd.DataFrame, cost: float = COST, horizon: int = 48) -> pd.DataFrame:
    """Grade A rules from research/zone_reactions_full_2026-09-30_run2/strategy.md with 4H FVG zones."""
    h4 = resample(df, "4h")
    a4 = atr_fn(h4, 14)
    z4 = fvgs(h4, a4, 0.0)
    ema = h4["close"].ewm(span=100, adjust=False, min_periods=100).mean().to_numpy()
    trend = np.zeros(len(h4), dtype=int)
    slope = ema[10:] - ema[:-10]
    ok = np.isfinite(slope)
    trend[10:][ok] = np.sign(slope[ok]).astype(int)   # NaN warm-up bars stay 0 (no trend)
    h4_close = (h4.index + pd.Timedelta(hours=4)).to_numpy()
    bar_open = df.index.to_numpy()
    # last completed 4H bar visible at each test bar's open
    k_at = np.searchsorted(h4_close, bar_open, side="right") - 1
    zone_avail = sorted(((h4_close[e.known_bar], e) for e in z4), key=lambda x: x[0])
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    a = atr_fn(df, 14)
    spec = HypothesisSpec.model_validate({"direction": "long", "anchor": {"event": "sweep"}, "horizon_bars": horizon})
    live: list[dict] = []
    zi = 0
    busy_until = -1
    rows = []
    for j in range(1, len(df) - 1):
        while zi < len(zone_avail) and zone_avail[zi][0] <= bar_open[j]:
            e = zone_avail[zi][1]
            live.append({"dir": 1 if e.direction == "bullish" else -1, "top": e.attrs["top"], "bot": e.attrs["bottom"],
                         "arr": 0})
            zi += 1
        if not live:
            continue
        tr4 = trend[k_at[j]] if k_at[j] >= 0 else 0
        nxt = []
        for z in live:
            if (z["dir"] == 1 and c[j] < z["bot"]) or (z["dir"] == -1 and c[j] > z["top"]):
                continue  # broken: closed beyond far edge
            arrived = (z["dir"] == 1 and l[j] <= z["top"] and l[j - 1] > z["top"]) or \
                      (z["dir"] == -1 and h[j] >= z["bot"] and h[j - 1] < z["bot"])
            if arrived:
                z["arr"] += 1
                if z["arr"] <= 3 and z["dir"] == tr4 and j > busy_until and np.isfinite(a[j]):
                    entry = o[j + 1]
                    if z["dir"] == 1:
                        stop = min(l[j], z["bot"]) - 0.25 * a[j]; risk = entry - stop; target = entry + 2 * risk
                    else:
                        stop = max(h[j], z["top"]) + 0.25 * a[j]; risk = stop - entry; target = entry - 2 * risk
                    if risk >= 0.2 * a[j]:
                        d = "long" if z["dir"] == 1 else "short"
                        out, exit_bar, r, _, _ = _simulate(df, spec, d, j + 1, entry, stop, target, False)
                        rows.append((df.index[j], df.index[exit_bar], d, r - cost / risk, out, risk))
                        busy_until = exit_bar
            if z["arr"] < 3:
                nxt.append(z)
        live = nxt
    return pd.DataFrame(rows, columns=["t", "x", "direction", "r", "outcome", "risk"])


# ------------------------------------------------------------------ stages


def screen() -> pd.DataFrame:
    from tvie.db.models import Hypothesis
    from tvie.db.session import SessionLocal

    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    with SessionLocal() as db:
        hyp_specs = {}
        # only FAITHFUL compilations (audit F1); blocked hypotheses are not tested as if they were the source rule
        for h in db.scalars(select(Hypothesis).where(Hypothesis.test_spec.is_not(None),
                                                     Hypothesis.operationalization == "faithful")):
            s = HypothesisSpec.model_validate({**h.test_spec, "cost_points": COST})
            hyp_specs.setdefault(s.describe(), (h.id, s))
    t0 = time.time()
    for tf in ("5m", "15m", "1h"):
        df, fs = load(tf)
        # A: video hypotheses
        for desc, (hid, spec) in hyp_specs.items():
            for f in spec.filters:
                if f.feature == "htf_trend":
                    f.params["tf_mult"] = HTF_MULT[tf]
            rows.append({"component": "A", "tf": tf, "key": f"A|{hid}", "desc": desc,
                         **dev_val_row(trades_from_occ(run_spec(df, spec, fs).occurrences, df.index))})
        # C: ICT time models (not on 1h)
        if tf != "1h":
            for model, key, spec in time_model_specs():
                d = spec.model_dump()
                for f in d["filters"]:
                    f["params"]["tf_mult"] = HTF_MULT[tf]
                spec = HypothesisSpec.model_validate(d)
                fsf = time_filtered_fs(df, fs, model)
                rows.append({"component": "C", "tf": tf, "key": f"C|{key}", "desc": spec.describe(),
                             **dev_val_row(trades_from_occ(run_spec(df, spec, fsf).occurrences, df.index))})
        # E: automated search
        for i, c in enumerate(all_candidates()):
            spec = search_spec(c, tf)
            rows.append({"component": "E", "tf": tf, "key": f"E|{c.key}", "desc": spec.describe(),
                         "pool": c.pool, "confirm": c.confirm, "session": c.session, "htf": c.htf, "target": c.target,
                         "direction": c.direction,
                         **dev_val_row(trades_from_occ(run_spec(df, spec, fs).occurrences, df.index))})
            if (i + 1) % 300 == 0:
                log.info("study2.screen", tf=tf, done=i + 1, elapsed_min=round((time.time() - t0) / 60, 1))
    res = pd.DataFrame(rows)
    res["dev_q"] = benjamini_hochberg(res["dev_p"].fillna(1.0).tolist())
    res.to_csv(OUT / "screen_all.csv", index=False)
    return res


def _neighbour_ok(res: pd.DataFrame, r: pd.Series) -> bool:
    if r.component != "E" or r.confirm not in ("disp0.8", "disp1.2", "disp1.6"):
        return True
    fam = ["disp0.8", "disp1.2", "disp1.6"]
    i = fam.index(r.confirm)
    same = res[(res.component == "E") & (res.tf == r.tf) & (res.direction == r.direction) & (res.pool == r.pool)
               & (res.session == r.session) & (res.htf == r.htf) & (res.target == r.target)]
    for j in (i - 1, i + 1):
        if 0 <= j < 3:
            nb = same[same.confirm == fam[j]]
            if nb.empty or not (nb.iloc[0].dev_exp or -1) > 0:
                return False
    return True


def select_finalists(res: pd.DataFrame):
    mins = res.tf.map(lambda t: MIN_N[t][0]); vmins = res.tf.map(lambda t: MIN_N[t][1])
    dev_ok = res[(res.dev_n >= mins) & (res.dev_exp >= 0.05) & (res.dev_ci_low > 0) & (res.dev_sub_pos >= 2)].copy()
    dev_ok = dev_ok[np.array([_neighbour_ok(res, r) for _, r in dev_ok.iterrows()], dtype=bool)]
    v = dev_ok.tf.map(lambda t: MIN_N[t][1])
    val_ok = dev_ok[(dev_ok.val_n >= v) & (dev_ok.val_exp > 0)].copy()
    val_ok["robust"] = np.minimum(val_ok.dev_exp, val_ok.val_exp)
    fin = val_ok.sort_values("robust", ascending=False).head(10)
    if len(fin):
        payload = {"frozen_at": pd.Timestamp.now(tz="UTC").isoformat(), "finalists": fin[["tf", "key", "desc"]].to_dict("records")}
        payload["sha256"] = hashlib.sha256(json.dumps(payload["finalists"]).encode()).hexdigest()
        (OUT / "finalists_FROZEN.json").write_text(json.dumps(payload, indent=2))
    return dev_ok, val_ok, fin


def confirm() -> dict:
    """B (pockets) and D (4H-zone model): pre-specified rules, judged on data not used to find them."""
    OUT.mkdir(parents=True, exist_ok=True)
    out: dict[str, Any] = {}
    pockets = {"B1_pdl_sweep_long": Candidate("long", "pd", "none", "any", "any", 2.0),
               "B2_nyam_disp_short": Candidate("short", "swing", "disp1.6", "ny_am", "any", 2.0)}
    for tf in ("5m", "15m", "1h"):
        df, fs = load(tf)
        for name, c in pockets.items():
            spec = c.spec(COST)
            d = spec.model_dump()
            for f in d["filters"]:
                if f["feature"] == "htf_trend":
                    f["params"]["tf_mult"] = HTF_MULT[tf]
            tr = trades_from_occ(run_spec(df, HypothesisSpec.model_validate(d), fs).occurrences, df.index)
            oos = tr[tr.t >= DEVELOP_END].r.to_numpy()                  # signalled after DEVELOP (not used to find it)
            out[f"{name}@{tf}"] = {"confirmatory_window": "2021-01 .. 2026-09 (VALIDATE+HOLDOUT)",
                                   "oos": stats(oos, 2000), "develop_for_reference": stats(tr[tr.x < DEVELOP_END].r.to_numpy()),
                                   "confirmed": None}
            st = out[f"{name}@{tf}"]["oos"]
            out[f"{name}@{tf}"]["confirmed"] = bool((st["exp"] or -1) > 0 and (st["ci_low"] or -1) > 0)
        z = zone4h_trades(df)
        indep = z[z.x < VALIDATE_END]
        ho = z[z.t >= VALIDATE_END]
        res = {"rules": "Grade A, 4H FVG zones, with-trend, first 3 arrivals, next-open, 2R, 48 bars, cost 0.25",
               "independent_2012_2023H1": stats(indep.r.to_numpy(), 2000),
               "holdout_2023H2_2026": stats(ho.r.to_numpy(), 2000),
               "by_year": {str(y): stats(g.r.to_numpy(), 200) for y, g in z.groupby(z.t.dt.year)},
               "median_risk_points": round(float(z.risk.median()), 2) if len(z) else None}
        st = res["independent_2012_2023H1"]
        res["confirmed"] = bool((st["exp"] or -1) > 0 and (st["ci_low"] or -1) > 0)
        res["max_dd_independent"] = max_drawdown(indep.r.to_numpy())
        out[f"D_zone4h@{tf}"] = res
        z.to_csv(OUT / f"zone4h_trades_{tf}.csv", index=False)
    (OUT / "confirm_results.json").write_text(json.dumps(out, indent=2, default=str))
    return out


def holdout() -> list[dict]:
    frozen = json.loads((OUT / "finalists_FROZEN.json").read_text())
    res = pd.read_csv(OUT / "screen_all.csv")
    results = []
    for f in frozen["finalists"]:
        tf, key = f["tf"], f["key"]
        df, fs = load(tf)
        comp = key.split("|")[0]
        rec = {"tf": tf, "key": key, "desc": f["desc"]}
        for cost in (0.15, COST, 0.40):
            if comp == "E":
                _, d, pool, conf, sess, htf, tgt = key.split("|")
                spec = search_spec(Candidate(d, pool, conf, sess, htf, float(tgt)), tf, cost)
                fsx = fs
            elif comp == "C":
                _, model, d, htf = key.split("|")
                spec = next(s for m, k, s in time_model_specs() if k == f"{model}|{d}|{htf}")
                dd = spec.model_dump(); dd["cost_points"] = cost
                for fl in dd["filters"]:
                    fl["params"]["tf_mult"] = HTF_MULT[tf]
                spec = HypothesisSpec.model_validate(dd)
                fsx = time_filtered_fs(df, fs, model)
            else:
                from tvie.db.models import Hypothesis
                from tvie.db.session import SessionLocal

                with SessionLocal() as db:
                    h = db.get(Hypothesis, key.split("|")[1])
                    spec = HypothesisSpec.model_validate({**h.test_spec, "cost_points": cost})
                fsx = fs
            tr = trades_from_occ(run_spec(df, spec, fsx).occurrences, df.index)
            ho = tr[tr.t >= VALIDATE_END].r.to_numpy()
            st = stats(ho, 2000)
            st["max_dd"] = max_drawdown(ho)
            if cost == COST:
                st["p_gt_0"] = float(sps.ttest_1samp(ho, 0, alternative="greater").pvalue) if len(ho) > 2 else 1.0
                st["equity"] = np.cumsum(ho).round(3).tolist()
            rec[f"cost_{cost}"] = st
        results.append(rec)
    q = benjamini_hochberg([r[f"cost_{COST}"]["p_gt_0"] for r in results])
    for r, qq in zip(results, q):
        c = r[f"cost_{COST}"]
        r["bh_q"] = qq
        r["forward_test_candidate"] = bool((c["exp"] or -1) > 0 and (c["ci_low"] or -1) > 0 and qq < 0.10)
    (OUT / "holdout_results.json").write_text(json.dumps(results, indent=2, default=str))
    return results
