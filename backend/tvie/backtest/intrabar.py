"""Intrabar ("enter before the close") layer — U1.

The owner enters inside the candle: when the break or the sweep is already visible in the final
minutes of the signal candle, not after it closes. This module re-evaluates the close-based
TRIGGER detectors (BOS / CHoCH / sweep) on the PARTIAL signal candle as it stood at minute N-k,
built only from the 1-minute bars that had finished by then.

Causality:
- Swings and liquidity pools come from completed earlier bars, exactly as in the close-based detectors.
- The trigger at bar i uses the partial candle (open, high-so-far, low-so-far, last price) at minute N-k.
- Structure / pool STATE after bar i is updated from the full candle, because that is what really happened
  and what the trader sees from the next candle on. An early trigger whose candle later closes back is
  still a trade (that is the cost of entering early).
- Entry is a market order at the OPEN of the 1-minute bar that starts at minute N-k, and the exit path
  is walked from that minute (no credit for price movement before the entry).
"""
from __future__ import annotations

import copy
from dataclasses import replace

import numpy as np
import pandas as pd

from tvie.backtest.random_exits import Trades
from tvie.detectors.core import FeatureSet, MEvent, Pool

TRIGGERS = ("bos", "choch", "sweep")


def partial_bars(df: pd.DataFrame, m1_ns: np.ndarray, m1_o: np.ndarray, m1_h: np.ndarray, m1_l: np.ndarray,
                 m1_c: np.ndarray, k_min: int) -> dict[str, np.ndarray]:
    """Partial candle of every signal bar at minute N-k. Returns ph, pl, pc (NaN if no 1m data in the
    window), t_ns (start of the 1m bar at minute N-k = entry time) and ep (its open = entry price)."""
    ns = df.index.as_unit("ns").asi8
    n = len(ns)
    bar_ns = int(np.median(np.diff(ns[:5000])))
    cut_ns = np.int64(bar_ns - k_min * 60_000_000_000)
    if cut_ns <= 0:
        raise ValueError("k must be shorter than the signal bar")
    out = {k: np.full(n, np.nan) for k in ("ph", "pl", "pc", "ep")}
    t_ns = np.full(n, -1, dtype=np.int64)
    j0 = np.searchsorted(m1_ns, ns, side="left")
    j1 = np.searchsorted(m1_ns, ns + cut_ns, side="left")          # 1m bars finished by minute N-k
    has = j1 > j0
    # vectorised group reductions over [j0, j1)
    idx = np.flatnonzero(has)
    if len(idx):
        starts, ends = j0[idx], j1[idx]
        out["ph"][idx] = _seg(np.maximum, m1_h, starts, ends)
        out["pl"][idx] = _seg(np.minimum, m1_l, starts, ends)
        out["pc"][idx] = m1_c[ends - 1]
        nxt = ends                                                   # the 1m bar starting at minute N-k
        ok = (nxt < len(m1_ns)) & (m1_ns[np.minimum(nxt, len(m1_ns) - 1)] < ns[idx] + bar_ns)
        sel = idx[ok]
        t_ns[sel] = m1_ns[nxt[ok]]
        out["ep"][sel] = m1_o[nxt[ok]]
    return {**out, "t_ns": t_ns}


def _seg(fn, arr: np.ndarray, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """fn-reduce arr over each [start, end) segment (segments may be non-contiguous)."""
    res = np.empty(len(starts))
    for i, (a, b) in enumerate(zip(starts, ends)):
        res[i] = fn.reduce(arr[a:b])
    return res


def early_structure(df: pd.DataFrame, sw: list[MEvent], P: dict[str, np.ndarray]) -> list[MEvent]:
    """BOS / CHoCH triggered when the PARTIAL close is beyond the last unbroken swing. State follows full closes."""
    c = df["close"].to_numpy()
    pc = P["pc"]
    by_known: dict[int, list[MEvent]] = {}
    for s in sw:
        by_known.setdefault(s.known_bar, []).append(s)
    last_hi = last_lo = None
    hi_broken = lo_broken = True
    trend = 0
    out: list[MEvent] = []
    for i in range(len(df)):
        for s in by_known.get(i, []):
            if s.kind == "swing_high":
                last_hi, hi_broken = s, False
            else:
                last_lo, lo_broken = s, False
        if np.isfinite(pc[i]) and P["t_ns"][i] >= 0:
            if last_hi is not None and not hi_broken and pc[i] > last_hi.attrs["price"] and i > last_hi.known_bar - 1:
                out.append(MEvent("choch" if trend == -1 else "bos", i, i, "bullish",
                                  {"level": last_hi.attrs["price"], "swing_bar": last_hi.bar, "early": True}))
            if last_lo is not None and not lo_broken and pc[i] < last_lo.attrs["price"]:
                out.append(MEvent("choch" if trend == 1 else "bos", i, i, "bearish",
                                  {"level": last_lo.attrs["price"], "swing_bar": last_lo.bar, "early": True}))
        # real structure from the full candle
        if last_hi is not None and not hi_broken and c[i] > last_hi.attrs["price"] and i > last_hi.known_bar - 1:
            trend, hi_broken = 1, True
        if last_lo is not None and not lo_broken and c[i] < last_lo.attrs["price"]:
            trend, lo_broken = -1, True
    return out


def early_sweeps(df: pd.DataFrame, pools: list[Pool], P: dict[str, np.ndarray]) -> list[MEvent]:
    """Sweep triggered when, by minute N-k, the wick went through the pool and the last price is back on the
    original side. Pool consumption follows the full candle (a pool is gone once the full high/low crossed it)."""
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    ph, pl, pc, t_ns = P["ph"], P["pl"], P["pc"], P["t_ns"]
    n = len(df)
    by_start: dict[int, list[int]] = {}
    for k, p in enumerate(pools):
        if p.available_from < n:
            by_start.setdefault(p.available_from, []).append(k)
    active: set[int] = set()
    out: list[MEvent] = []
    for i in range(n):
        active.update(by_start.get(i, []))
        if not active:
            continue
        ok = np.isfinite(pc[i]) and t_ns[i] >= 0
        hits_bs, hits_ss, done = [], [], []
        for k in active:
            p = pools[k]
            if i > p.expires:
                done.append(k)
                continue
            if p.side == "BUY_SIDE":
                if ok and ph[i] > p.level and pc[i] < p.level:
                    hits_bs.append(p)
                if h[i] > p.level:
                    done.append(k)
            else:
                if ok and pl[i] < p.level and pc[i] > p.level:
                    hits_ss.append(p)
                if l[i] < p.level:
                    done.append(k)
        active.difference_update(done)
        for side, hits, extreme in (("BUY_SIDE", hits_bs, float(ph[i]) if ok else 0.0),
                                    ("SELL_SIDE", hits_ss, float(pl[i]) if ok else 0.0)):
            if hits:
                lvl = max(p.level for p in hits) if side == "BUY_SIDE" else min(p.level for p in hits)
                out.append(MEvent("sweep", i, i, side, {"pools": sorted({p.kind for p in hits}), "level": lvl,
                                                         "extreme": extreme, "n_pools": len(hits), "early": True}))
    return out


def early_featureset(df: pd.DataFrame, fs: FeatureSet, P: dict[str, np.ndarray]) -> FeatureSet:
    """Same features, with the close-based trigger detectors replaced by their partial-candle versions."""
    e = copy.copy(fs)
    e._zone_cache, e._htf_cache = dict(fs._zone_cache), dict(fs._htf_cache)
    e.structure = early_structure(df, fs.swings, P)
    e.sweeps = early_sweeps(df, fs.pools, P)
    return e


def remap_entries(df: pd.DataFrame, tr: Trades, P: dict[str, np.ndarray], horizon: int) -> Trades:
    """next_open trades fired by an early trigger at bar s-1 -> enter at minute N-k of bar s-1 instead."""
    if not len(tr):
        return tr
    trig = tr.start - 1
    ok = (trig >= 0) & (P["t_ns"][np.maximum(trig, 0)] >= 0)
    t = tr.take(ok)
    b = trig[ok]
    ns = df.index.as_unit("ns").asi8
    n = len(ns)
    return replace(t, start=b, ep=P["ep"][b].astype(float), limit=np.zeros(len(b), dtype=bool),
                   t_entry=P["t_ns"][b].astype(np.int64), t_end=ns[np.minimum(b + horizon, n - 1)])
