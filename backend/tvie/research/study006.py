"""Study 006 — owner's key-level sweep strategy. Protocol: docs/studies/STUDY_006_PROTOCOL.md."""
from __future__ import annotations

import hashlib
import itertools
import json
from dataclasses import asdict, replace

import numpy as np
import pandas as pd

from tvie.backtest.stats import benjamini_hochberg
from tvie.config import PROJECT_ROOT
from tvie.log import get_logger
from tvie.market.store import resample
from tvie.models.key_level_sweep import Config, Prepared, run
from tvie.research.study002 import stats
from tvie.research.study003 import load_1m, ruin

log = get_logger("tvie.study006")
OUT = PROJECT_ROOT / "docs" / "studies" / "study_006"
DEVELOP_END = pd.Timestamp("2021-01-01", tz="UTC")
VALIDATE_END = pd.Timestamp("2023-07-01", tz="UTC")
PRIMARY = ("1m", Config(window="ny", confirm="any"))
VARIANTS = [(ltf, Config(window=w, confirm=cf)) for ltf, w, cf in
            itertools.product(("1m", "5m"), ("ny", "london"), ("any", "bos", "ifvg", "fib"))]
_PREP: dict[str, Prepared] = {}


def prepared(ltf: str) -> Prepared:
    if ltf not in _PREP:
        df = load_1m(2016)
        if ltf != "1m":
            df = resample(df, ltf.replace("m", "min"))
        _PREP[ltf] = Prepared(df)
        log.info("study6.prepared", ltf=ltf, bars=len(df))
    return _PREP[ltf]


def key(ltf: str, cfg: Config) -> str:
    return f"{ltf}|{cfg.window}|{cfg.confirm}"


def _window_days(p: Prepared, cfg: Config, lo, hi) -> np.ndarray:
    """Trading-day ids that have bars in the window and fall inside [lo, hi)."""
    from tvie.models.key_level_sweep import WINDOWS

    w0, w1 = WINDOWS[cfg.window]
    m = (p.hr >= w0) & (p.hr < w1) & (p.idx >= lo) & (p.idx < hi)
    return np.unique(p.tday[m])


def summarise(tr: pd.DataFrame, days: np.ndarray, iters: int = 1000) -> dict:
    r = tr.r.to_numpy() if len(tr) else np.array([])
    s = stats(r, iters)
    daily = tr.groupby("day").pnl.sum().reindex(days, fill_value=0.0).to_numpy() if len(days) else np.array([])
    eq = np.cumsum(daily)
    years = max(len(days) / 252.0, 1e-9)
    return {**s, "trades_per_year": round(len(tr) / years, 1),
            "usd_per_trade": round(float(tr.pnl.mean()), 2) if len(tr) else None,
            "usd_per_day": round(float(daily.mean()), 2) if len(daily) else None,
            "max_dd_usd": round(float((np.maximum.accumulate(np.r_[0, eq])[1:] - eq).max()), 2) if len(eq) else None,
            "worst_day_usd": round(float(daily.min()), 2) if len(daily) else None,
            "fallback_share": round(float(tr.fallback.mean()), 3) if len(tr) else None,
            "outcomes": tr.outcome.value_counts().to_dict() if len(tr) else {},
            "ruin": ruin(daily)}


def _period(tr: pd.DataFrame, lo, hi) -> pd.DataFrame:
    if tr.empty:
        return tr
    return tr[(tr.t >= lo) & (tr.x < hi)]


def screen() -> pd.DataFrame:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    lo0 = pd.Timestamp("2016-01-01", tz="UTC")
    for ltf, cfg in VARIANTS:
        p = prepared(ltf)
        tr, base = run(p, cfg), run(p, cfg, random_dir_seed=7)
        rec = {"key": key(ltf, cfg), "ltf": ltf, "window": cfg.window, "confirm": cfg.confirm,
               "primary": key(ltf, cfg) == key(*PRIMARY)}
        for name, lo, hi in (("dev", lo0, DEVELOP_END), ("val", DEVELOP_END, VALIDATE_END)):
            days = _window_days(p, cfg, lo, hi)
            m, b = summarise(_period(tr, lo, hi), days), summarise(_period(base, lo, hi), days, 200)
            rec.update({f"{name}_{k}": v for k, v in m.items()})
            rec[f"{name}_base_exp"] = b["exp"]
        rows.append(rec)
        log.info("study6.variant", key=rec["key"], dev_n=rec["dev_n"], dev_exp=rec["dev_exp"], val_n=rec["val_n"],
                 val_exp=rec["val_exp"])
    res = pd.DataFrame(rows)
    from scipy import stats as sps

    res["dev_p"] = [float(sps.norm.sf(r.dev_exp / max((r.dev_ci_high - r.dev_ci_low) / 3.92, 1e-9)))
                    if r.dev_n and r.dev_n > 2 else 1.0 for r in res.itertuples()]
    res["dev_q"] = benjamini_hochberg(res.dev_p.tolist())
    res.to_csv(OUT / "screen_all.csv", index=False)
    return res


def select_finalists(res: pd.DataFrame) -> pd.DataFrame:
    others = res[(~res.primary) & (res.dev_n >= 150) & (res.dev_exp > 0) & (res.dev_ci_low > 0) & (res.dev_exp > res.dev_base_exp)
                 & (res.val_n >= 50) & (res.val_exp > 0) & (res.val_exp > res.val_base_exp)].copy()
    others["robust"] = np.minimum(others.dev_exp, others.val_exp)
    fin = pd.concat([res[res.primary], others.sort_values("robust", ascending=False).head(3)])
    keys = fin.key.tolist()
    (OUT / "finalists_FROZEN.json").write_text(json.dumps({
        "frozen_at": pd.Timestamp.now(tz="UTC").isoformat(), "finalists": keys,
        "sha256": hashlib.sha256(json.dumps(keys).encode()).hexdigest()}, indent=2))
    return fin


def holdout() -> list[dict]:
    frozen = json.loads((OUT / "finalists_FROZEN.json").read_text())
    assert hashlib.sha256(json.dumps(frozen["finalists"]).encode()).hexdigest() == frozen["sha256"]
    out = []
    for k in frozen["finalists"]:
        ltf, w, cf = k.split("|")
        p = prepared(ltf)
        rec = {"key": k}
        for cost in (0.25, 0.40, 0.60):
            cfg = Config(window=w, confirm=cf, cost=cost)
            days = _window_days(p, cfg, VALIDATE_END, pd.Timestamp("2100-01-01", tz="UTC"))
            tr = _period(run(p, cfg), VALIDATE_END, pd.Timestamp("2100-01-01", tz="UTC"))
            rec[f"cost_{cost}"] = summarise(tr, days, 2000)
            if cost == 0.40:
                tr.to_csv(OUT / f"holdout_trades_{k.replace('|', '_')}.csv", index=False)
                b = _period(run(p, cfg, random_dir_seed=7), VALIDATE_END, pd.Timestamp("2100-01-01", tz="UTC"))
                rec["random_cost_0.4"] = summarise(b, days, 500)
        out.append(rec)
    from scipy import stats as sps

    ps = [float(sps.norm.sf(r["cost_0.4"]["exp"] / max((r["cost_0.4"]["ci_high"] - r["cost_0.4"]["ci_low"]) / 3.92, 1e-9)))
          if r["cost_0.4"]["n"] else 1.0 for r in out]
    for r, q in zip(out, benjamini_hochberg(ps)):
        h, b = r["cost_0.4"], r["random_cost_0.4"]
        r["bh_q"] = round(q, 4)
        r["paper_trading_candidate"] = bool((h["exp"] or -1) > 0 and (h["ci_low"] or -1) > 0 and h["exp"] > (b["exp"] or 0)
                                            and (h["ruin"].get("p_half") or 1) < 0.10 and q < 0.10)
    (OUT / "holdout_results.json").write_text(json.dumps(out, indent=2, default=str))
    return out
