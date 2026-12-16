"""Dollar-exit backtester: a rule's signals + stop $ / target $ per contract -> a trade list in dollars.

* Signals are every entry the rule produces (overlaps allowed), extracted with a NORMALISED exit so that the exit being
  tested never removes signals (a structural target with no room, a zone stop on the wrong side, ...). Cached on disk
  per rule × dataset.
* Exits are simulated on an EXECUTION series (5m bars for 15m / 1h signals), so a stop and a target that fall inside one
  coarse bar are resolved in the order they happened whenever 5 minutes can tell. Same-5m-bar stop+target = stop.
* Stops fill at the stop price, or at the bar's open when price gapped through it (weekend / news gaps).
  Targets are limit orders: fill at the target price, never credited inside the period in which a limit ENTRY filled.
* "One position at a time" and daily loss / profit limits are applied afterwards in time order, using only trades that
  have already closed.
"""
from __future__ import annotations

import hashlib
import heapq
import json
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
import pandas as pd

from tvie.backtest.engine import ENGINE_VERSION
from tvie.backtest.random_exits import Trades, extract_trades
from tvie.config import get_settings
from tvie.detectors.core import DETECTOR_VERSION, FeatureSet, trading_day_ids
from tvie.detectors.zones import ZONE_VERSION
from tvie.hypotheses.spec import HypothesisSpec
from tvie.lab.instruments import Costs, Instrument

SIGNALS_VERSION = "10"           # 2: exit-independent extraction
PATH_BUDGET = 2_000_000         # cells per chunk (trades × path bars) on an 8 GB machine


@dataclass(frozen=True)
class DollarExit:
    stop_usd: float = 0.0            # per contract
    target_usd: float | None = None  # per contract; None = no take-profit (stop or time stop only)
    time_stop_bars: int = 48         # in bars of the SIGNAL timeframe
    contracts: int = 1
    stop_atr: float | None = None    # alternative for comparing markets: stop = k × ATR(14) of the decision bar
    target_r: float | None = None    # with stop_atr: target = R × stop (None = no target)

    def validate(self) -> None:
        if self.stop_atr is not None:
            if not self.stop_atr > 0 or (self.target_r is not None and not self.target_r > 0):
                raise ValueError("ATR stop and R target must be positive")
        elif not (self.stop_usd > 0) or (self.target_usd is not None and not self.target_usd > 0):
            raise ValueError("stop and target must be positive dollar amounts")
        if not (1 <= self.time_stop_bars <= 2000) or not (1 <= self.contracts <= 100):
            raise ValueError("time stop 1–2000 bars, contracts 1–100")


# ------------------------------------------------------------------ signals (exit-independent, cached)


def normalise(spec: HypothesisSpec) -> HypothesisSpec:
    """Same entries, neutral exit: so the exit under test can never add or remove signals."""
    return spec.model_copy(update={"allow_overlap": True, "cost_points": 0.0, "horizon_bars": 48,
                                   "stop": spec.stop.model_copy(update={"type": "atr", "atr_mult": 1.0, "min_atr": None}),
                                   "target": spec.target.model_copy(update={"type": "r_multiple", "r": 2.0})})


def signal_key(spec: HypothesisSpec, data_key: str) -> str:
    payload = json.dumps({"spec": normalise(spec).model_dump(), "data": data_key, "engine": ENGINE_VERSION,
                          "detectors": DETECTOR_VERSION, "zones": ZONE_VERSION, "signals": SIGNALS_VERSION},
                         sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


_FIELDS = ("start", "ep", "d", "atr", "limit", "t_entry", "t_end", "own_net_r", "own_net_pts")


def signals(df: pd.DataFrame, fs: FeatureSet, spec: HypothesisSpec, data_key: str | None = None,
            execution: "Exec | None" = None) -> Trades:
    """The rule's entries. With entry.timing last_k (U1), close-based triggers are re-checked on the partial candle
    k minutes before the close, built from `execution` (1-minute bars), and entries move to that minute."""
    timing = getattr(spec.entry, "timing", "close")
    if timing != "close" and spec.entry.type in ("next_open", "close"):
        if execution is None or execution.bar_ns > 60_000_000_000:
            raise ValueError("entering inside the candle needs 1-minute data of this market")
        from tvie.backtest import intrabar as ib
        k = int(timing.split("_")[1].rstrip("m"))
        P = ib.partial_bars(df, execution.ns, execution.o, execution.h, execution.l, execution.c, k)
        base = spec.model_copy(update={"entry": spec.entry.model_copy(update={"timing": "close"})})
        return ib.remap_entries(df, signals(df, ib.early_featureset(df, fs, P), base), P, normalise(base).horizon_bars)
    path = None
    if data_key:
        # every timeframe of a lake market shares one sha256 -> key the cache on the exact bars too (bug 2026-11-26:
        # 5m signals were reused on 15m data -> IndexError, or silently wrong trades when the indices happened to fit)
        if len(df):
            data_key = f"{data_key}:{len(df)}:{df.index[0].value}:{df.index[-1].value}"
        path = get_settings().path("cache", "signals") / f"{signal_key(spec, data_key)}.npz"
        if path.exists():
            z = np.load(path)
            return Trades(*(z[f] for f in _FIELDS))
    tr = extract_trades(df, fs, normalise(spec))
    if path is not None:
        np.savez_compressed(path, **{f: getattr(tr, f) for f in _FIELDS})
    return tr


def shift_latency(df: pd.DataFrame, tr: Trades, bars: int = 1) -> Trades:
    """Stress test: every entry happens `bars` signal bars later, at market (open of that bar)."""
    n = len(df)
    t = tr.take(tr.start + bars < n)
    start = t.start + bars
    o = df["open"].to_numpy()
    return replace(t, start=start, ep=o[start].astype(float), limit=np.zeros(len(start), dtype=bool),
                   t_entry=df.index.as_unit("ns").asi8[start])


# ------------------------------------------------------------------ execution series


@dataclass
class Exec:
    ns: np.ndarray
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    day: np.ndarray
    bar_ns: int
    holes: np.ndarray | None = None      # cumulative count of data holes up to each bar (audit R2-9)

    @classmethod
    def from_df(cls, df: pd.DataFrame) -> "Exec":
        ns = df.index.as_unit("ns").asi8
        step = int(np.median(np.diff(ns[: 5000]))) if len(ns) > 1 else 60_000_000_000
        x = cls(ns, *(df[k].to_numpy(float) for k in ("open", "high", "low", "close")), trading_day_ids(df), step)
        x.holes = data_holes(df, step)
        return x


def data_holes(df: pd.DataFrame, step: int) -> np.ndarray:
    """Cumulative count of MISSING-DATA gaps: a jump of more than max(5 min, 3 bars) and under 3 hours that does not
    contain the scheduled 17:00–18:00 New York break. Weekends and holidays (longer) are not holes."""
    ns = df.index.as_unit("ns").asi8
    if len(ns) < 2:
        return np.zeros(len(ns), dtype=np.int64)
    gap = np.diff(ns)
    lo = max(5 * 60_000_000_000, 3 * step)
    et = df.index.tz_convert("America/New_York")
    mins = (et.hour * 60 + et.minute).to_numpy()
    a, b = mins[:-1], mins[1:]
    spans_break = (a <= 17 * 60) & ((b >= 18 * 60) | (b < a))      # gap covers 17:00 -> 18:00 (or wraps)
    hole = (gap > lo) & (gap < 3 * 3600 * 1_000_000_000) & ~spans_break
    return np.r_[0, np.cumsum(hole)]


@lru_cache(maxsize=2)
def exec_for_dataset(dataset_id: str) -> Exec:
    from tvie.market.store import load_bars

    return Exec.from_df(load_bars(dataset_id))


def _bar_ns(df: pd.DataFrame) -> int:
    ns = df.index.as_unit("ns").asi8
    return int(np.median(np.diff(ns[: 5000]))) if len(ns) > 1 else 60_000_000_000


# ------------------------------------------------------------------ simulation


COLS = ["entry_time", "exit_time", "direction", "entry", "outcome", "bars", "gross_usd", "cost_usd", "net_usd", "r", "stop_usd", "mae_usd",
        "mfe_usd", "day", "entry_day", "start", "exit_bar", "sig", "ambiguous", "gap_fill"]


def simulate_dollar(df: pd.DataFrame, tr: Trades, inst: Instrument, ex: DollarExit, costs: Costs, *,
                    execution: Exec | None = None, one_at_a_time: bool = True, daily_loss_usd: float | None = None,
                    daily_target_usd: float | None = None) -> pd.DataFrame:
    """Trade list in dollars (one row per trade taken). `df` is the signal timeframe; `execution` (default: df itself)
    is the finer series the exit is walked on."""
    ex.validate()
    if not len(tr):
        return pd.DataFrame(columns=COLS)
    X = execution or Exec.from_df(df)
    sig_bar = _bar_ns(df)
    ratio = max(1, int(round(sig_bar / X.bar_ns)))
    W = ex.time_stop_bars * ratio + 1                         # path length in execution bars (entry bar included)
    n = len(X.ns)
    upp = inst.usd_per_point_at(tr.ep)                       # $ per point per contract, per trade
    if ex.stop_atr is not None:                              # same risk in volatility units on every market
        S_all = ex.stop_atr * np.where(np.isfinite(tr.atr) & (tr.atr > 0), tr.atr, np.nan)
        G_all = np.full(len(tr), np.inf) if ex.target_r is None else ex.target_r * S_all
    else:
        S_all = ex.stop_usd / upp
        G_all = np.full(len(tr), np.inf) if ex.target_usd is None else ex.target_usd / upp
    orig = np.arange(len(tr))                                # index into the caller's signal list ("sig")
    ok_s = np.isfinite(S_all)
    if not ok_s.all():                                       # ATR warm-up bars: no defined stop -> no trade
        tr, upp, S_all, G_all, orig = tr.take(ok_s), upp[ok_s], S_all[ok_s], G_all[ok_s], orig[ok_s]
        if not len(tr):
            return pd.DataFrame(columns=COLS)
    e0 = np.searchsorted(X.ns, tr.t_entry, side="left")      # first execution bar of the entry bar
    e0 = np.minimum(e0, n - 1)
    if ratio > 1 and tr.limit.any():                          # locate the execution bar where the limit filled (R1-B5)
        li = np.flatnonzero(tr.limit)
        idxr = np.minimum(e0[li, None] + np.arange(ratio)[None, :], n - 1)
        long_ = (tr.d[li] == 1)[:, None]
        hit = np.where(long_, X.l[idxr] <= tr.ep[li, None], X.h[idxr] >= tr.ep[li, None])
        e0[li] = e0[li] + np.where(hit.any(1), hit.argmax(1), 0)
    blind = np.where(tr.limit, 1, 0)                          # no target credit inside the fill bar itself
    T = len(tr)
    out = {k: np.empty(T) for k in ("gross", "mae", "mfe")}
    off = np.empty(T, dtype=np.int64)
    code = np.empty(T, dtype=np.int8)
    amb = np.zeros(T, dtype=bool)
    gapf = np.zeros(T, dtype=bool)
    chunk = max(1, PATH_BUDGET // W)
    cols = np.arange(W)
    for a in range(0, T, chunk):
        b = min(T, a + chunk)
        idx = np.minimum(e0[a:b, None] + cols[None, :], n - 1)
        hi, lo, op = X.h[idx], X.l[idx], X.o[idx]
        ep = tr.ep[a:b, None]
        long = (tr.d[a:b] == 1)[:, None]
        fav = np.where(long, hi - ep, ep - lo)
        adv = np.where(long, ep - lo, hi - ep)
        gap = np.where(long, ep - op, op - ep)               # adverse move already at the bar's open
        gap[:, 0] = -np.inf                                  # the entry bar opens at (or before) the fill
        fav_t = np.where(cols[None, :] < blind[a:b, None], -np.inf, fav)
        S, G = S_all[a:b], G_all[a:b]
        sh, th = adv >= S[:, None], fav_t >= G[:, None]
        fs_ = np.where(sh.any(1), sh.argmax(1), W)
        ft = np.where(th.any(1), th.argmax(1), W)
        stop_first = (fs_ < W) & (fs_ <= ft)
        tgt_first = (ft < W) & (ft < fs_)
        o_ = np.where(stop_first, fs_, np.where(tgt_first, ft, W - 1))
        rows = np.arange(b - a)
        gap_at = gap[rows, np.minimum(o_, W - 1)]
        stop_loss = np.where(stop_first & (gap_at > S), gap_at, S)
        last_close = X.c[idx[rows, o_]]
        out["gross"][a:b] = np.where(stop_first, -stop_loss, np.where(tgt_first, G, tr.d[a:b] * (last_close - tr.ep[a:b])))
        out["mae"][a:b] = np.where(stop_first, stop_loss, np.maximum.accumulate(adv, axis=1)[rows, o_])
        out["mfe"][a:b] = np.where(tgt_first, G, np.maximum.accumulate(np.maximum(fav, 0), axis=1)[rows, o_])
        off[a:b] = o_
        code[a:b] = np.where(stop_first, -1, np.where(tgt_first, 1, 0))
        amb[a:b] = (fs_ < W) & (fs_ == ft)
        gapf[a:b] = stop_first & (gap_at > S)
    k = ex.contracts
    market_exit = code != 1
    cost = costs.per_trade(inst, k, (~tr.limit).astype(float), market_exit.astype(float), tick_value=inst.tick * upp)
    gross_usd = out["gross"] * upp * k
    net = gross_usd - cost
    exit_x = np.minimum(e0 + off, n - 1)

    if X.holes is not None:                                   # paths across missing data are not real fills (R2-9)
        crossed = X.holes[exit_x] - X.holes[e0] > 0
    else:
        crossed = np.zeros(T, dtype=bool)
    # time-ordered selection: one position at a time, daily limits on CLOSED trades only (by exit day)
    order = np.lexsort((np.arange(T), e0))
    take = np.zeros(T, dtype=bool)
    pending: list[tuple[int, int, float]] = []               # (exit_x, exit_day, net) of taken, still-open trades
    realised: dict[int, float] = {}
    last_exit = -1
    per_side = one_at_a_time == "per_side"                   # 'both' rules with independent sides
    side_exit = {1: -1, -1: -1}
    dl = tr.d.tolist()
    e0l, exl, netl, dayx = e0.tolist(), exit_x.tolist(), net.tolist(), X.day[exit_x].tolist()
    day_entry = X.day[e0].tolist()
    crossl = crossed.tolist()
    for i in order.tolist():
        if crossl[i]:
            continue
        s = e0l[i]
        while pending and pending[0][0] < s:
            _, dday, pnl = heapq.heappop(pending)
            realised[dday] = realised.get(dday, 0.0) + pnl
        if per_side:
            if s <= side_exit[dl[i]]:
                continue
        elif one_at_a_time and s <= last_exit:
            continue
        today = realised.get(day_entry[i], 0.0)
        if daily_loss_usd is not None and today <= -daily_loss_usd:
            continue
        if daily_target_usd is not None and today >= daily_target_usd:
            continue
        take[i] = True
        last_exit = max(last_exit, exl[i])
        if per_side:
            side_exit[dl[i]] = max(side_exit[dl[i]], exl[i])
        heapq.heappush(pending, (exl[i], dayx[i], netl[i]))
    sel = order[take[order]]
    out_df = pd.DataFrame({
        "entry_time": pd.to_datetime(X.ns[e0[sel]], utc=True), "exit_time": pd.to_datetime(X.ns[exit_x[sel]], utc=True),
        "direction": np.where(tr.d[sel] == 1, "long", "short"), "entry": tr.ep[sel],
        "outcome": np.where(code[sel] == -1, "stop", np.where(code[sel] == 1, "target", "time")),
        "bars": off[sel], "gross_usd": gross_usd[sel], "cost_usd": cost[sel], "net_usd": net[sel],
        "mae_usd": out["mae"][sel] * upp[sel] * k, "mfe_usd": out["mfe"][sel] * upp[sel] * k,
        "day": X.day[exit_x[sel]], "entry_day": X.day[e0[sel]], "start": tr.start[sel], "exit_bar": exit_x[sel],
        "sig": orig[sel], "ambiguous": amb[sel], "gap_fill": gapf[sel],
        "stop_usd": S_all[sel] * upp[sel] * k, "r": net[sel] / (S_all[sel] * upp[sel] * k)})
    out_df.attrs["skipped_data_holes"] = int(crossed.sum())
    return out_df


def oat(rule: HypothesisSpec, one_at_a_time):
    """Position rule for the simulator: 'per_side' for a both-sides rule whose sides are independent."""
    if one_at_a_time and rule.direction == "both" and rule.both_mode == "independent":
        return "per_side"
    return one_at_a_time
