"""U3 — the exit lab, built around the owner's style.

Walks every trade minute by minute (1-minute bars) under several exit FAMILIES and splits the result into what the
ENTRY earns and what the EXIT SHAPE earns (random-time entries with the same exit = the exit shape alone).

Families (all in $ per contract, 1 MGC = $10 per point):
  fixed       stop S, target G, time stop                      (his wide-stop / small-target style lives here)
  step_trail  stop S; every +step of favourable move the stop moves up one step (first to breakeven); no target
  partial_be  half off at G1, stop to breakeven, other half to G2 (or the time stop)
  liquidity   target = the nearest confirmed swing beyond entry (the next liquidity), stop S; fixed G if none
  session_end stop S, target G, and flat at 16:00 New York at the latest
Conservative: if one minute touches both stop and target, the stop counts. Costs = commission + slippage per side.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from tvie.backtest.random_exits import Trades
from tvie.detectors.core import FeatureSet
from tvie.lab.dollar import Exec
from tvie.lab.instruments import Costs, Instrument


@dataclass(frozen=True)
class ExitFamily:
    kind: str                       # fixed | step_trail | partial_be | liquidity | session_end
    stop_usd: float = 1000.0
    target_usd: float | None = 100.0
    time_bars: int = 96             # in signal bars
    step_usd: float = 100.0         # step_trail
    target2_usd: float = 300.0      # partial_be second half

    def label(self) -> str:
        if self.kind == "fixed":
            return f"fixed ${self.stop_usd:.0f} stop / ${self.target_usd:.0f} target"
        if self.kind == "step_trail":
            return f"stepped trail ${self.stop_usd:.0f} stop, step ${self.step_usd:.0f}"
        if self.kind == "partial_be":
            return f"half at ${self.target_usd:.0f}, then breakeven, rest to ${self.target2_usd:.0f}"
        if self.kind == "liquidity":
            return f"target next swing (liquidity), ${self.stop_usd:.0f} stop"
        return f"${self.stop_usd:.0f} / ${self.target_usd:.0f}, flat by 16:00 NY"


DEFAULT_FAMILIES = [
    ExitFamily("fixed", 1000, 100), ExitFamily("fixed", 500, 100), ExitFamily("fixed", 250, 250),
    ExitFamily("step_trail", 500, None, step_usd=50), ExitFamily("step_trail", 1000, None, step_usd=100),
    ExitFamily("partial_be", 500, 100, target2_usd=300), ExitFamily("liquidity", 500, 100),
    ExitFamily("session_end", 1000, 100),
]


def _swing_targets(fs: FeatureSet, df: pd.DataFrame, tr: Trades) -> np.ndarray:
    """Distance (points) from entry to the nearest confirmed swing beyond it in the trade's direction; NaN if none."""
    hi = sorted((s.known_bar, s.attrs["price"]) for s in fs.swings if s.kind == "swing_high")
    lo = sorted((s.known_bar, s.attrs["price"]) for s in fs.swings if s.kind == "swing_low")
    out = np.full(len(tr), np.nan)
    for arr, sign in ((hi, 1), (lo, -1)):
        kb = np.array([a for a, _ in arr])
        px = np.array([b for _, b in arr])
        for i in np.flatnonzero(tr.d == sign):
            k = np.searchsorted(kb, tr.start[i], side="left")       # swings known strictly before the entry bar
            if k == 0:
                continue
            recent = px[max(0, k - 20):k]                           # the last 20 confirmed swings of that side
            beyond = recent[(recent - tr.ep[i]) * sign > 0]
            if len(beyond):
                out[i] = float(np.min((beyond - tr.ep[i]) * sign))
    return out


def simulate_family(df: pd.DataFrame, fs: FeatureSet, tr: Trades, X: Exec, inst: Instrument, costs: Costs,
                    fam: ExitFamily, *, one_at_a_time: bool = True) -> pd.DataFrame:
    if not len(tr):
        return pd.DataFrame(columns=["entry_time", "net_usd", "exit_ns"])
    upp = float(inst.usd_per_point)
    sig_ns = int(np.median(np.diff(df.index.as_unit("ns").asi8[:5000])))
    ratio = max(1, int(round(sig_ns / X.bar_ns)))
    W = fam.time_bars * ratio + 1
    liq = _swing_targets(fs, df, tr) if fam.kind == "liquidity" else None
    et_close = None
    if fam.kind == "session_end":
        et = pd.to_datetime(X.ns, utc=True).tz_convert("America/New_York")
        et_close = (et.hour.to_numpy() * 60 + et.minute.to_numpy()) >= 16 * 60
    rows, busy_until = [], -1
    order = np.argsort(tr.t_entry, kind="stable")
    for i in order:
        if one_at_a_time and tr.t_entry[i] <= busy_until:
            continue
        e0 = int(np.searchsorted(X.ns, tr.t_entry[i], side="left"))
        if e0 >= len(X.ns):
            continue
        lim = bool(tr.limit[i])
        if lim and ratio > 1:                                    # zone entry: the minute price actually reached the zone
            seg = slice(e0, min(len(X.ns), e0 + ratio))
            touch = (X.l[seg] <= tr.ep[i]) if tr.d[i] == 1 else (X.h[seg] >= tr.ep[i])
            if touch.any():
                e0 += int(np.argmax(touch))
        e1 = min(len(X.ns), e0 + W)
        d, ep = int(tr.d[i]), float(tr.ep[i])
        h, l, c, o = X.h[e0:e1], X.l[e0:e1], X.c[e0:e1], X.o[e0:e1]
        gapv = (ep - o) if d == 1 else (o - ep)                      # adverse move already at a minute's open
        gapv = gapv.copy()
        gapv[0] = -np.inf
        fav = (h - ep) if d == 1 else (ep - l)                      # best favourable excursion in each minute (points)
        if lim:
            fav = fav.copy()
            fav[0] = -np.inf                                         # no target credit inside the fill minute
        adv = (ep - l) if d == 1 else (h - ep)                      # worst adverse excursion in each minute
        S = fam.stop_usd / upp
        G = (fam.target_usd / upp) if fam.target_usd else np.inf
        if fam.kind == "liquidity":
            G = liq[i] if np.isfinite(liq[i]) and liq[i] > 0 else G
        n = len(h)
        end = n - 1
        if fam.kind == "session_end":
            sc = np.flatnonzero(et_close[e0:e1])
            if len(sc):
                end = min(end, int(sc[0]))
        pts, j_exit, market_exit = None, end, True
        if fam.kind in ("fixed", "liquidity", "session_end"):
            hs = np.flatnonzero(adv[: end + 1] >= S)
            ht = np.flatnonzero(fav[: end + 1] >= G)
            js, jt = (hs[0] if len(hs) else 10**9), (ht[0] if len(ht) else 10**9)
            if js <= jt and js < 10**9:
                pts, j_exit = -max(S, gapv[js]), js                  # a gap through the stop costs the gap
            elif jt < 10**9:
                pts, j_exit, market_exit = G, jt, False
            else:
                pts = (c[end] - ep) * d
        elif fam.kind == "step_trail":
            step = fam.step_usd / upp
            stop_lvl = -S                                            # stop as profit level (points)
            pts = None
            for j in range(end + 1):
                if -adv[j] <= stop_lvl:                              # stop first in the minute (conservative)
                    pts, j_exit = min(stop_lvl, -gapv[j]), j
                    break
                k = np.floor(fav[j] / step)
                if k >= 1:
                    stop_lvl = max(stop_lvl, (k - 1) * step)
            if pts is None:
                pts = (c[end] - ep) * d
        elif fam.kind == "partial_be":
            G1, G2 = fam.target_usd / upp, fam.target2_usd / upp
            hs = np.flatnonzero(adv[: end + 1] >= S)
            h1 = np.flatnonzero(fav[: end + 1] >= G1)
            js, j1 = (hs[0] if len(hs) else 10**9), (h1[0] if len(h1) else 10**9)
            if js <= j1 and js < 10**9:
                pts, j_exit = -max(S, gapv[js]), js
            elif j1 < 10**9:
                rest = slice(j1 + 1, end + 1)
                hb = np.flatnonzero(adv[rest] >= 0) + j1 + 1         # back to entry = breakeven stop
                h2 = np.flatnonzero(fav[rest] >= G2) + j1 + 1
                jb, j2 = (hb[0] if len(hb) else 10**9), (h2[0] if len(h2) else 10**9)
                if jb <= j2 and jb < 10**9:
                    second, j_exit = 0.0, jb
                elif j2 < 10**9:
                    second, j_exit, market_exit = G2, j2, False
                else:
                    second, j_exit = (c[end] - ep) * d, end
                pts = 0.5 * G1 + 0.5 * second
            else:
                pts = (c[end] - ep) * d
        cost = float(costs.per_trade(inst, 1, np.array(not lim), np.array(market_exit)))
        net = pts * upp - cost
        if X.holes is not None and X.holes[e0 + j_exit] - X.holes[e0] > 0:
            continue                                                 # path crosses missing data: not a real fill
        exit_ns = int(X.ns[e0 + j_exit])
        busy_until = exit_ns
        rows.append((pd.Timestamp(tr.t_entry[i], tz="UTC"), net, exit_ns, X.day[e0 + j_exit] if X.day is not None else 0))
    return pd.DataFrame(rows, columns=["entry_time", "net_usd", "exit_ns", "day"])


def risk_view(t: pd.DataFrame) -> dict[str, Any]:
    """Worst day / week, longest losing run, max drawdown, and the account it needs (2× max drawdown, plain rule)."""
    if not len(t):
        return {}
    net = t["net_usd"].to_numpy(float)
    eq = np.cumsum(net)
    dd = float((np.maximum.accumulate(eq) - eq).max())
    days = t.groupby(t["entry_time"].dt.tz_convert("America/New_York").dt.date)["net_usd"].sum()
    weeks = t.groupby(t["entry_time"].dt.tz_convert("America/New_York").dt.tz_localize(None).dt.to_period("W"))["net_usd"].sum()
    run = best = 0
    for x in net:
        run = run + 1 if x < 0 else 0
        best = max(best, run)
    return {"max_drawdown": round(dd), "worst_day": round(float(days.min())), "worst_week": round(float(weeks.min())),
            "longest_losing_run": int(best), "worst_trade": round(float(net.min())), "account_needed": round(2 * dd + 1000)}


def stats(net: np.ndarray) -> dict[str, Any]:
    if not len(net):
        return {"n": 0}
    w, l = net[net > 0].sum(), -net[net < 0].sum()
    return {"n": int(len(net)), "win": round(float((net > 0).mean()), 3), "pf": round(float(w / l), 3) if l > 0 else None,
            "avg": round(float(net.mean()), 2), "net": round(float(net.sum()))}


def exit_lab(db, *, dataset_id: str, spec: dict | None = None, hypothesis_id: str | None = None, variant: str = "auto",
             families: list[ExitFamily] | None = None, seeds: int = 5) -> dict[str, Any]:
    """Every exit family on one rule, before the holdout, split into develop / validate, each with the same exit on
    random-time entries (= what the exit shape alone earns) and a risk view. Recorded as trials."""
    from tvie.backtest.random_exits import twin_trades
    from tvie.backtest.random_exits_service import _market
    from tvie.db.models import MarketDataset
    from tvie.detectors.core import compute_features
    from tvie.lab.dollar import signals
    from tvie.lab.instruments import instrument_for
    from tvie.lab.service import _clean, _for_tf, _record, execution_for, resolve, spec_hash, timing_exec

    cut, split = pd.Timestamp("2023-07-01", tz="UTC"), pd.Timestamp("2021-01-01", tz="UTC")
    ds = db.get(MarketDataset, dataset_id)
    rule, label = resolve(db, hypothesis_id=hypothesis_id, spec=spec, variant=variant)
    rule = _for_tf(rule, ds.timeframe)
    inst = instrument_for(ds.symbol)
    costs = Costs.default(inst)
    df, _ = _market(dataset_id, rule.atr_period)
    df = df[df.index < cut]
    fs = compute_features(df, atr_period=rule.atr_period)
    X, xl = execution_for(db, ds)
    k = X.ns < cut.value
    X = Exec(X.ns[k], X.o[k], X.h[k], X.l[k], X.c[k], X.day[k], X.bar_ns, None if X.holes is None else X.holes[k])
    tr = signals(df, fs, rule, execution=X if rule.entry.timing != "close" else None)
    fams = families or DEFAULT_FAMILIES
    rows = []
    for fam in fams:
        t = simulate_family(df, fs, tr, X, inst, costs, fam)
        m = (t["entry_time"] < split).to_numpy() if len(t) else np.zeros(0, bool)
        net = t["net_usd"].to_numpy(float) if len(t) else np.zeros(0)
        rnd = {"dev": [], "val": []}
        for s in range(seeds):
            tw = twin_trades(df, fs, tr, horizon=fam.time_bars, seed=500 + s, max_end_ns=cut.value)
            rt = simulate_family(df, fs, tw, X, inst, costs, fam)
            if len(rt):
                rm = (rt["entry_time"] < split).to_numpy()
                rn = rt["net_usd"].to_numpy(float)
                if rm.any():
                    rnd["dev"].append(rn[rm].mean())
                if (~rm).any():
                    rnd["val"].append(rn[~rm].mean())
        row = {"exit": fam.label(), "family": fam.kind, "dev": stats(net[m]), "val": stats(net[~m]), "risk": risk_view(t)}
        for p in ("dev", "val"):
            ra = float(np.mean(rnd[p])) if rnd[p] else None
            row[p]["random_avg"] = round(ra, 2) if ra is not None else None
            row[p]["entry_edge"] = round(row[p]["avg"] - ra, 2) if ra is not None and row[p].get("n") else None
        rows.append(row)
    run_id = _record(db, kind="exit_lab", hypothesis_id=hypothesis_id, rule_label=label, spec_hash=spec_hash(rule),
                     spec=rule.model_dump(mode="json"), dataset_id=dataset_id, instrument=inst.symbol,
                     params={"families": [f.label() for f in fams], "seeds": seeds}, n_variants=len(fams),
                     periods_read=["dev", "val"], holdout_opened=False, summary={})
    return _clean({"run_id": run_id, "rule": rule.describe(), "execution": xl, "rows": rows})
