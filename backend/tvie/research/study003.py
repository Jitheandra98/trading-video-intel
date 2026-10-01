"""Study 003 — $100/day MGC scalper (docs/studies/STUDY_003_PROTOCOL.md).

Per-signal trade outcomes are computed vectorised for each (signal, stop k, target R, cost); the daily rules
(one position at a time, max 5 trades, stop after daily target or daily loss limit) are then applied day by day.
HOLDOUT days are excluded from screening and only read by `holdout()` for frozen finalists.
"""
from __future__ import annotations

import hashlib
import itertools
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as sps

from tvie.config import get_settings, PROJECT_ROOT
from tvie.detectors.core import atr as atr_fn
from tvie.log import get_logger
from tvie.market.sources import _parse_histdata_zip

log = get_logger("tvie.study003")
OUT = PROJECT_ROOT / "docs" / "studies" / "study_003"
DOLLARS_PER_POINT = 10.0          # MGC
COST = 0.40
WIN = (8.5, 11.5)                 # ET hours for signals
TIME_STOP = 15
MAX_TRADES = 5
DEVELOP_END = pd.Timestamp("2021-01-01", tz="UTC")
VALIDATE_END = pd.Timestamp("2023-07-01", tz="UTC")
SIGNALS = ["S0", "S1", "S2", "S3", "S4"]
KS, RS, LOSSES, TARGETS = [3, 5, 8], [1.0, 1.5, 2.0], [100, 150, 200], [100, 200]


# ------------------------------------------------------------------ data


def load_1m(start_year: int = 2016) -> pd.DataFrame:
    raw = get_settings().path("raw", "histdata", "xauusd")
    files = sorted(p for p in raw.glob("XAUUSD_*.zip") if int(p.stem.split("_")[1][:4]) >= start_year)
    df = pd.concat([_parse_histdata_zip(p) for p in files]).sort_index()
    return df[~df.index.duplicated(keep="last")]


class Bars:
    def __init__(self, df: pd.DataFrame):
        self.df = df
        self.o, self.h, self.l, self.c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
        self.n = len(df)
        et = df.index.tz_convert("America/New_York")
        self.hr = (et.hour + et.minute / 60.0).to_numpy()
        self.day = et.normalize().tz_localize(None).to_numpy()
        self.atr = atr_fn(df, 14)
        self.idx = df.index
        self.ph = pd.Series(self.h).rolling(15).max().shift(1).to_numpy()
        self.pl = pd.Series(self.l).rolling(15).min().shift(1).to_numpy()
        self.inwin = (self.hr >= WIN[0]) & (self.hr < WIN[1]) & np.isfinite(self.atr) & (self.atr > 0)


# ------------------------------------------------------------------ signals: arrays (decision_bar, dir, limit_price or nan, fill_bar)


def signals(b: Bars, sid: str, seed: int = 7) -> pd.DataFrame:
    n = b.n
    i = np.arange(n - 1)
    if sid == "S0":
        rng = np.random.default_rng(seed)
        cand = np.flatnonzero(b.inwin[:-1])
        pick = cand[rng.random(len(cand)) < 0.06]               # ~10 random minutes per window
        d = rng.choice([1, -1], size=len(pick))
        return pd.DataFrame({"bar": pick, "dir": d, "limit": np.nan, "fill": pick + 1})
    if sid in ("S1", "S2"):
        w = b.inwin[:-1] & np.isfinite(b.ph[:-1])
        if sid == "S1":
            lg = w & (b.c[:-1] > b.ph[:-1]); sh = w & (b.c[:-1] < b.pl[:-1])
        else:
            sh = w & (b.h[:-1] > b.ph[:-1]) & (b.c[:-1] < b.ph[:-1]); lg = w & (b.l[:-1] < b.pl[:-1]) & (b.c[:-1] > b.pl[:-1])
        bars = np.r_[i[lg], i[sh]]
        d = np.r_[np.ones(lg.sum(), int), -np.ones(sh.sum(), int)]
        o = np.argsort(bars, kind="stable")
        return pd.DataFrame({"bar": bars[o], "dir": d[o], "limit": np.nan, "fill": bars[o] + 1})
    if sid == "S4":
        rows = []
        days = pd.Series(np.arange(n)).groupby(b.day)
        for _, ix in days:
            ix = ix.to_numpy()
            orb = ix[(b.hr[ix] >= 9.5) & (b.hr[ix] < 9.75)]
            after = ix[(b.hr[ix] >= 9.75) & (b.hr[ix] < WIN[1])]
            if len(orb) < 10 or not len(after):
                continue
            hi, lo = b.h[orb].max(), b.l[orb].min()
            for j in after:
                if j + 1 >= n or not b.inwin[j]:
                    continue
                if b.c[j] > hi:
                    rows.append((j, 1)); break
                if b.c[j] < lo:
                    rows.append((j, -1)); break
        a = np.array(rows, dtype=int).reshape(-1, 2)
        return pd.DataFrame({"bar": a[:, 0], "dir": a[:, 1], "limit": np.nan, "fill": a[:, 0] + 1})
    if sid == "S3":
        rows = []
        bull = np.r_[False, False, b.l[2:] > b.h[:-2]]
        bear = np.r_[False, False, b.h[2:] < b.l[:-2]]
        seen = set()
        for j in np.flatnonzero((bull | bear) & (b.hr >= 9.5) & (b.hr < 10.0)):
            if b.day[j] in seen or not np.isfinite(b.atr[j]):
                continue
            seen.add(b.day[j])
            d = 1 if bull[j] else -1
            edge = b.l[j] if d == 1 else b.h[j]              # bullish FVG top = low[j]; bearish bottom = high[j]
            for t in range(j + 1, min(j + 11, n - 1)):
                if (d == 1 and b.l[t] <= edge) or (d == -1 and b.h[t] >= edge):
                    rows.append((j, d, float(min(b.o[t], edge) if d == 1 else max(b.o[t], edge)), t))
                    break
        a = pd.DataFrame(rows, columns=["bar", "dir", "limit", "fill"])
        return a
    raise ValueError(sid)


# ------------------------------------------------------------------ vectorised trade outcomes


def outcomes(b: Bars, sig: pd.DataFrame, k: float, r: float, cost: float) -> pd.DataFrame:
    if sig.empty:
        return sig.assign(pnl=[], exit=[])
    bar = sig.bar.to_numpy(); d = sig.dir.to_numpy(); fill = sig.fill.to_numpy()
    lim = sig.limit.to_numpy()
    entry = np.where(np.isfinite(lim), lim, b.o[np.minimum(fill, b.n - 1)])
    stop_d = k * b.atr[bar]
    cols = fill[:, None] + np.arange(TIME_STOP)[None, :]
    cols = np.minimum(cols, b.n - 1)
    H, L = b.h[cols], b.l[cols]
    long = d == 1
    stop_px = np.where(long, entry - stop_d, entry + stop_d)
    tgt_px = np.where(long, entry + r * stop_d, entry - r * stop_d)
    s_hit = np.where(long[:, None], L <= stop_px[:, None], H >= stop_px[:, None])
    t_hit = np.where(long[:, None], H >= tgt_px[:, None], L <= tgt_px[:, None])
    t_hit[np.isfinite(lim), 0] = False                     # limit fill bar: target not credited
    big = TIME_STOP + 1
    s_first = np.where(s_hit.any(1), s_hit.argmax(1), big)
    t_first = np.where(t_hit.any(1), t_hit.argmax(1), big)
    loss = (s_first <= t_first) & (s_first < big)
    win = (~loss) & (t_first < big)
    last_close = b.c[cols[:, -1]]
    pts = np.where(loss, -stop_d, np.where(win, r * stop_d, np.where(long, last_close - entry, entry - last_close)))
    exit_col = np.where(loss, s_first, np.where(win, t_first, TIME_STOP - 1))
    out = sig.copy()
    out["pnl"] = (pts - cost) * DOLLARS_PER_POINT
    out["exit"] = fill + exit_col
    out["day"] = b.day[bar]
    return out


# ------------------------------------------------------------------ daily rules


def apply_day_rules(tr: pd.DataFrame, daily_loss: float, daily_target: float) -> pd.DataFrame:
    """Walk signals in time order; one position at a time, <= 5 trades/day, stop after target/loss."""
    taken = []
    if tr.empty:
        return tr.iloc[0:0]
    bar = tr.bar.to_numpy(); ex = tr.exit.to_numpy(); pnl = tr.pnl.to_numpy(); day = tr.day.to_numpy()
    fill = tr.fill.to_numpy()
    busy, cur_day, n_day, pnl_day = -1, None, 0, 0.0
    for j in range(len(tr)):
        if day[j] != cur_day:
            cur_day, n_day, pnl_day = day[j], 0, 0.0
        if n_day >= MAX_TRADES or pnl_day >= daily_target or pnl_day <= -daily_loss:
            continue
        if bar[j] < busy:
            continue
        taken.append(j)
        n_day += 1
        pnl_day += pnl[j]
        busy = ex[j] + 1
    return tr.iloc[taken]


# ------------------------------------------------------------------ metrics


def day_series(trades: pd.DataFrame, all_days: np.ndarray) -> pd.Series:
    s = trades.groupby("day").pnl.sum() if len(trades) else pd.Series(dtype=float)
    return s.reindex(all_days, fill_value=0.0)


def block_bootstrap_mean(x: np.ndarray, block: int = 5, iters: int = 2000, seed: int = 7) -> tuple[float, float]:
    if len(x) < block * 4:
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    nb = len(x) // block
    starts = rng.integers(0, len(x) - block, size=(iters, nb))
    m = x[starts[:, :, None] + np.arange(block)].reshape(iters, -1).mean(1)
    return float(np.quantile(m, 0.025)), float(np.quantile(m, 0.975))


def ruin(x: np.ndarray, start: float = 2000.0, days: int = 252, iters: int = 4000, seed: int = 7) -> dict:
    if len(x) < 30:
        return {"p_half": None, "p_zero": None}
    rng = np.random.default_rng(seed)
    nb = days // 5 + 1
    starts = rng.integers(0, len(x) - 5, size=(iters, nb))
    path = start + np.cumsum(x[starts[:, :, None] + np.arange(5)].reshape(iters, -1)[:, :days], axis=1)
    mn = path.min(1)
    return {"p_half": round(float((mn <= start / 2).mean()), 4), "p_zero": round(float((mn <= 0).mean()), 4),
            "median_end": round(float(np.median(path[:, -1])), 0)}


def metrics(trades: pd.DataFrame, days: np.ndarray, loss: float, target: float) -> dict:
    ds = day_series(trades, days)
    x = ds.to_numpy()
    lo, hi = block_bootstrap_mean(x)
    traded = ds[ds != 0]
    eq = np.cumsum(x)
    return {"trades": int(len(trades)), "days": int(len(x)), "days_traded": int((x != 0).sum()),
            "mean_day": round(float(x.mean()), 2) if len(x) else None, "ci_low": round(lo, 2), "ci_high": round(hi, 2),
            "median_traded_day": round(float(traded.median()), 2) if len(traded) else None,
            "pct_days_target": round(float((x >= target).mean()), 4), "pct_days_loss_limit": round(float((x <= -loss).mean()), 4),
            "worst_day": round(float(x.min()), 2) if len(x) else None,
            "max_dd": round(float((np.maximum.accumulate(np.r_[0, eq])[1:] - eq).max()), 2) if len(x) else None,
            "per_trade": round(float(trades.pnl.mean()), 2) if len(trades) else None,
            "p_day_gt0": float(sps.ttest_1samp(x, 0, alternative="greater").pvalue) if len(x) > 2 else 1.0,
            "ruin": ruin(x)}


# ------------------------------------------------------------------ stages


def _periods(b: Bars):
    t = pd.DatetimeIndex(b.day).tz_localize("America/New_York").tz_convert("UTC")
    days = np.unique(b.day[b.inwin])
    tdays = pd.DatetimeIndex(days).tz_localize("America/New_York").tz_convert("UTC")
    return {"dev": days[tdays < DEVELOP_END], "val": days[(tdays >= DEVELOP_END) & (tdays < VALIDATE_END)],
            "hold": days[tdays >= VALIDATE_END]}


def _purge(tr: pd.DataFrame, b: Bars, days: np.ndarray, end: pd.Timestamp | None) -> pd.DataFrame:
    t = tr[np.isin(tr.day.to_numpy(), days)]
    if end is not None and len(t):
        t = t[b.idx[np.minimum(t.exit.to_numpy(), b.n - 1)] < end]
    return t


def screen(b: Bars | None = None) -> pd.DataFrame:
    OUT.mkdir(parents=True, exist_ok=True)
    b = b or Bars(load_1m())
    per = _periods(b)
    sigs = {s: signals(b, s) for s in SIGNALS}
    log.info("study3.signals", **{s: len(v) for s, v in sigs.items()})
    rows = []
    for s, k, r in itertools.product(SIGNALS, KS, RS):
        tr_all = outcomes(b, sigs[s], k, r, COST)
        for L, T in itertools.product(LOSSES, TARGETS):
            taken = apply_day_rules(tr_all, L, T)
            dev = metrics(_purge(taken, b, per["dev"], DEVELOP_END), per["dev"], L, T)
            val = metrics(_purge(taken, b, per["val"], VALIDATE_END), per["val"], L, T)
            rows.append({"signal": s, "k": k, "R": r, "loss": L, "target": T,
                         **{f"dev_{a}": v for a, v in dev.items()}, **{f"val_{a}": v for a, v in val.items()}})
    res = pd.DataFrame(rows)
    nonrand = res.signal != "S0"
    from tvie.backtest.stats import benjamini_hochberg

    res.loc[nonrand, "dev_q"] = benjamini_hochberg(res.loc[nonrand, "dev_p_day_gt0"].fillna(1).tolist())
    res.to_csv(OUT / "screen_all.csv", index=False)
    return res


def select_finalists(res: pd.DataFrame) -> pd.DataFrame:
    base = res[res.signal == "S0"].set_index(["k", "R", "loss", "target"])
    cand = res[res.signal != "S0"].copy()
    cand["dev_s0"] = [base.loc[(r.k, r.R, r.loss, r.target), "dev_mean_day"] for r in cand.itertuples()]
    cand["val_s0"] = [base.loc[(r.k, r.R, r.loss, r.target), "val_mean_day"] for r in cand.itertuples()]
    ok = cand[(cand.dev_trades >= 300) & (cand.dev_mean_day > 0) & (cand.dev_ci_low > 0) & (cand.dev_mean_day > cand.dev_s0)
              & (cand.val_trades >= 100) & (cand.val_mean_day > 0) & (cand.val_mean_day > cand.val_s0)].copy()
    ok["robust"] = np.minimum(ok.dev_mean_day, ok.val_mean_day)
    fin = ok.sort_values("robust", ascending=False).head(5)
    if len(fin):
        keys = fin[["signal", "k", "R", "loss", "target"]].to_dict("records")
        (OUT / "finalists_FROZEN.json").write_text(json.dumps({"frozen_at": pd.Timestamp.now(tz="UTC").isoformat(),
                                                                "finalists": keys,
                                                                "sha256": hashlib.sha256(json.dumps(keys, default=str).encode()).hexdigest()},
                                                               indent=2, default=str))
    return fin


def holdout(b: Bars | None = None) -> list[dict]:
    frozen = json.loads((OUT / "finalists_FROZEN.json").read_text())
    b = b or Bars(load_1m())
    per = _periods(b)
    out = []
    for f in frozen["finalists"]:
        rec = {**f}
        for cost in (0.25, COST, 0.60):
            for sid in (f["signal"], "S0"):
                tr = apply_day_rules(outcomes(b, signals(b, sid), f["k"], f["R"], cost), f["loss"], f["target"])
                m = metrics(_purge(tr, b, per["hold"], None), per["hold"], f["loss"], f["target"])
                rec[f"{'sig' if sid != 'S0' else 'random'}_cost_{cost}"] = m
        h = rec[f"sig_cost_{COST}"]
        rec["paper_trading_candidate"] = bool((h["mean_day"] or -1) > 0 and (h["ci_low"] or -1) > 0
                                              and h["mean_day"] > rec[f"random_cost_{COST}"]["mean_day"]
                                              and (h["ruin"]["p_half"] or 1) < 0.10)
        out.append(rec)
    (OUT / "holdout_results.json").write_text(json.dumps(out, indent=2, default=str))
    return out
