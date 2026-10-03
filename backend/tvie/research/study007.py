"""Study 007 — owner's TradingView models on 14 years. Protocol: docs/studies/STUDY_007_PROTOCOL.md."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from tvie.backtest.stats import bootstrap_mean_ci
from tvie.config import PROJECT_ROOT
from tvie.log import get_logger
from tvie.market.store import resample
from tvie.models import owner_scripts as M
from tvie.research.study002 import load

log = get_logger("tvie.study007")
OUT = PROJECT_ROOT / "docs" / "studies" / "study_007"
USD = 10.0


def _frame(tf: str) -> pd.DataFrame:
    if tf in ("5m", "15m", "1h"):
        return load(tf)[0]
    return resample(load("5m")[0], tf.replace("m", "min"))


MODELS = {
    "ob_react_15m": ("15m", lambda df: M.ob_react(df)),
    "asian_range_5m": ("5m", lambda df: M.asian_range_break(df)),
    "asian_range_5m_next_open": ("5m", lambda df: M.asian_range_break(df, next_open=True)),
    "station_a_30m": ("30m", lambda df: M.station_a(df)),
}


def _s(x: pd.Series) -> dict:
    x = x.dropna().to_numpy()
    if len(x) == 0:
        return {"n": 0}
    ci = bootstrap_mean_ci(x, iters=1000) if len(x) >= 10 else {"low": None, "high": None}
    return {"n": int(len(x)), "mean_r": round(float(x.mean()), 3), "ci_low": ci["low"], "ci_high": ci["high"],
            "win": round(float((x > 0).mean()), 3)}


def analyse(tr: pd.DataFrame) -> dict:
    tr = tr.copy()
    out = {"all": _s(tr.r), "usd_per_trade": round(float(tr.pts.mean() * USD), 2), "net_usd": round(float(tr.pts.sum() * USD), 0)}
    out["long"], out["short"] = _s(tr[tr.dir == 1].r), _s(tr[tr.dir == -1].r)
    o26, pre = tr[tr.t >= "2026-01-01"], tr[tr.t < "2026-01-01"]
    out["owner_period_2026"] = {"all": _s(o26.r), "long": _s(o26[o26.dir == 1].r), "short": _s(o26[o26.dir == -1].r)}
    out["before_2026"] = {"all": _s(pre.r), "long": _s(pre[pre.dir == 1].r), "short": _s(pre[pre.dir == -1].r)}
    out["by_year"] = {int(y): {"n": int(len(g)), "mean_r": round(float(g.r.mean()), 3), "long_r": round(float(g[g.dir == 1].r.mean()), 3) if (g.dir == 1).any() else None,
                               "short_r": round(float(g[g.dir == -1].r.mean()), 3) if (g.dir == -1).any() else None,
                               "net_usd": round(float(g.pts.sum() * USD), 0)} for y, g in tr.groupby("year")}
    tr["with_trend"] = np.where(tr.daily_trend == tr.dir, "with daily trend", np.where(tr.daily_trend == -tr.dir, "against daily trend", "flat"))
    tr["side"] = np.where(tr.dir == 1, "BUY", "SELL")
    tr["trend_name"] = tr.daily_trend.map({1.0: "daily uptrend", -1.0: "daily downtrend"})
    tr["vol"] = pd.cut(tr.vol_rank, [0, 1 / 3, 2 / 3, 1.0], labels=["low vol", "mid vol", "high vol"])
    tr["mom"] = np.where(tr.ret20 > 0, "20d up", "20d down")
    reg = {}
    for col in ("trend_name", "with_trend", "vol", "mom", "session"):
        reg[col] = {f"{a} / {b}": _s(g.r) for (a, b), g in tr.groupby(["side", col], observed=True)}
    out["regimes"] = reg
    out["outcomes"] = tr.outcome.value_counts().to_dict()
    for k in ("as_coded_dropped", "as_coded_touchbar_stop"):
        if k in tr:
            out[k] = int(tr[k].sum())
    return out


def run_all() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    res = {}
    cache: dict[str, pd.DataFrame] = {}
    for name, (tf, fn) in MODELS.items():
        df = cache.setdefault(tf, _frame(tf))
        tr = fn(df)
        if tr.empty:
            res[name] = {"all": {"n": 0}}
            continue
        tr["r"] = tr.pts / tr.risk
        tags = M.regime_tags(df, tr.bar.to_numpy())
        tr = pd.concat([tr.reset_index(drop=True), tags.reset_index(drop=True)], axis=1)
        tr.to_csv(OUT / f"trades_{name}.csv", index=False)
        res[name] = analyse(tr)
        log.info("study7.model", model=name, n=len(tr), mean_r=res[name]["all"].get("mean_r"))
    (OUT / "results.json").write_text(json.dumps(res, indent=2, default=str))
    return res
