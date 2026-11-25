"""Dollar-exit backtester: a rule's signals + stop $ / target $ per contract -> a trade list in dollars.

Signals are every qualified entry of the rule (overlaps allowed, cached on disk per rule × dataset). The exit is then
simulated on the forward price path of each signal, vectorised; "one position at a time" and daily loss / profit
limits are applied afterwards in time order, so changing the exit never needs the slow event engine again.

Fill conventions (same as the engine): the path starts on the entry bar; stop and target inside the same bar = stop;
a limit-fill bar never credits the target; stop and target fill at their price; otherwise exit at the close of the
time-stop bar. Gap-through slippage beyond the stop price is not modelled (the stress test adds ticks).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from tvie.backtest.engine import ENGINE_VERSION
from tvie.backtest.random_exits import Trades, extract_trades
from tvie.config import get_settings
from tvie.detectors.core import DETECTOR_VERSION, FeatureSet, trading_day_ids
from tvie.detectors.zones import ZONE_VERSION
from tvie.hypotheses.spec import HypothesisSpec
from tvie.lab.instruments import Costs, Instrument

SIGNALS_VERSION = "1"


@dataclass(frozen=True)
class DollarExit:
    stop_usd: float                  # per contract
    target_usd: float | None = None  # per contract; None = no take-profit (stop or time stop only)
    time_stop_bars: int = 48
    contracts: int = 1

    def validate(self) -> None:
        if not (self.stop_usd > 0) or (self.target_usd is not None and not self.target_usd > 0):
            raise ValueError("stop and target must be positive dollar amounts")
        if not (1 <= self.time_stop_bars <= 2000) or not (1 <= self.contracts <= 100):
            raise ValueError("time stop 1–2000 bars, contracts 1–100")


# ------------------------------------------------------------------ signals (cached)


def signal_key(spec: HypothesisSpec, data_key: str) -> str:
    payload = json.dumps({"spec": spec.model_dump(), "data": data_key, "engine": ENGINE_VERSION,
                          "detectors": DETECTOR_VERSION, "zones": ZONE_VERSION, "signals": SIGNALS_VERSION},
                         sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


_FIELDS = ("start", "ep", "d", "atr", "limit", "t_entry", "t_end", "own_net_r", "own_net_pts")


def signals(df: pd.DataFrame, fs: FeatureSet, spec: HypothesisSpec, data_key: str | None = None) -> Trades:
    """Every qualified entry of the rule (allow_overlap=True), cached on disk when data_key is given."""
    spec = spec.model_copy(update={"allow_overlap": True})
    path = None
    if data_key:
        path = get_settings().path("cache", "signals") / f"{signal_key(spec, data_key)}.npz"
        if path.exists():
            z = np.load(path)
            return Trades(*(z[f] for f in _FIELDS))
    tr = extract_trades(df, fs, spec)
    if path is not None:
        np.savez_compressed(path, **{f: getattr(tr, f) for f in _FIELDS})
    return tr


def shift_latency(df: pd.DataFrame, tr: Trades, bars: int = 1) -> Trades:
    """Stress test: every entry happens `bars` later, at market (open of that bar)."""
    n = len(df)
    ok = tr.start + bars < n
    t = tr.take(ok)
    start = t.start + bars
    o = df["open"].to_numpy()
    return replace(t, start=start, ep=o[start].astype(float), limit=np.zeros(len(start), dtype=bool),
                   t_entry=df.index.as_unit("ns").asi8[start])


# ------------------------------------------------------------------ simulation


def simulate_dollar(df: pd.DataFrame, tr: Trades, inst: Instrument, ex: DollarExit, costs: Costs, *,
                    one_at_a_time: bool = True, daily_loss_usd: float | None = None,
                    daily_target_usd: float | None = None) -> pd.DataFrame:
    """Trade list in dollars (one row per trade actually taken)."""
    ex.validate()
    cols = ["entry_time", "exit_time", "direction", "entry", "outcome", "bars", "gross_usd", "cost_usd", "net_usd",
            "mae_usd", "mfe_usd", "day", "start", "exit_bar", "sig"]
    if not len(tr):
        return pd.DataFrame(columns=cols)
    n, H = len(df), ex.time_stop_bars
    h, l, c = (df[k].to_numpy() for k in ("high", "low", "close"))
    idx = np.minimum(tr.start[:, None] + np.arange(H + 1)[None, :], n - 1)
    hi, lo = h[idx], l[idx]
    ep = tr.ep[:, None]
    long = (tr.d == 1)[:, None]
    fav = np.where(long, hi - ep, ep - lo)
    adv = np.where(long, ep - lo, hi - ep)
    fav_t = fav.copy()
    fav_t[tr.limit, 0] = -np.inf                     # limit-fill bar never credits the target
    S = ex.stop_usd / inst.usd_per_point
    G = np.inf if ex.target_usd is None else ex.target_usd / inst.usd_per_point
    width = H + 1
    sh, th = adv >= S, fav_t >= G
    fs_ = np.where(sh.any(1), sh.argmax(1), width)
    ft = np.where(th.any(1), th.argmax(1), width)
    stop_first = (fs_ < width) & (fs_ <= ft)
    tgt_first = (ft < width) & (ft < fs_)
    off = np.where(stop_first, fs_, np.where(tgt_first, ft, H))
    last_close = c[idx[np.arange(len(tr)), off]]
    gross_pts = np.where(stop_first, -S, np.where(tgt_first, G, tr.d * (last_close - tr.ep)))
    mae = np.take_along_axis(np.maximum.accumulate(adv, axis=1), off[:, None], 1)[:, 0]
    mfe = np.take_along_axis(np.maximum.accumulate(np.maximum(fav, 0), axis=1), off[:, None], 1)[:, 0]
    mae = np.where(stop_first, np.minimum(mae, S), mae)
    mfe = np.where(tgt_first, np.minimum(mfe, G), mfe)
    k = ex.contracts
    cost = costs.per_trade(inst, k, (~tr.limit).astype(float), (~tgt_first).astype(float))
    gross_usd = gross_pts * inst.usd_per_point * k
    net = gross_usd - cost
    exit_bar = np.minimum(tr.start + off, n - 1)
    days = trading_day_ids(df)[tr.start]

    order = np.argsort(tr.start, kind="stable")
    take = np.zeros(len(tr), dtype=bool)
    last_exit, cur_day, day_pnl = -1, None, 0.0
    starts, exits, dd, nets = tr.start.tolist(), exit_bar.tolist(), days.tolist(), net.tolist()
    for i in order.tolist():
        if one_at_a_time and starts[i] <= last_exit:
            continue
        if dd[i] != cur_day:
            cur_day, day_pnl = dd[i], 0.0
        if daily_loss_usd is not None and day_pnl <= -daily_loss_usd:
            continue
        if daily_target_usd is not None and day_pnl >= daily_target_usd:
            continue
        take[i] = True
        last_exit = exits[i]
        day_pnl += nets[i]
    sel = order[take[order]]
    ix = df.index
    return pd.DataFrame({
        "entry_time": ix[tr.start[sel]], "exit_time": ix[exit_bar[sel]],
        "direction": np.where(tr.d[sel] == 1, "long", "short"), "entry": tr.ep[sel],
        "outcome": np.where(stop_first[sel], "stop", np.where(tgt_first[sel], "target", "time")),
        "bars": off[sel], "gross_usd": gross_usd[sel], "cost_usd": cost[sel], "net_usd": net[sel],
        "mae_usd": mae[sel] * inst.usd_per_point * k, "mfe_usd": mfe[sel] * inst.usd_per_point * k,
        "day": days[sel], "start": tr.start[sel], "exit_bar": exit_bar[sel], "sig": sel})
