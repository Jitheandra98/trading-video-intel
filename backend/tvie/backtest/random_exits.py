"""Random-exit analysis (Study 012; also served to the hypothesis page).

Keep a rule's entries exactly as the engine finds them, replace ONLY the exit with many random stop / take-profit pairs,
and give a random-time "twin" of every trade the very same exits. Answers three questions:
* does any stop/target make the rule profitable after costs (and does that exit hold on later data)?
* what do the stop and the target change (win rate vs average result)?
* do the rule's entries beat random-time entries with identical exits?

Conventions match `engine._simulate`: the path starts on the entry bar and runs `horizon` more bars; stop and target in the
same bar = loss; a limit-fill bar never credits the target; stop/target fill at their price; otherwise exit at the close of
the last path bar. Stop distance = s × ATR(14) of the decision bar; target = k × stop.
"""
from __future__ import annotations

from dataclasses import dataclass, fields

import numpy as np
import pandas as pd

from tvie.backtest.engine import run_spec
from tvie.detectors.core import FeatureSet
from tvie.hypotheses.spec import HypothesisSpec

LIMIT_ENTRIES = ("fvg_first_touch", "fvg_ce", "ote", "leg_retrace")
USD_PER_POINT = 10.0          # MGC: $10 per $1 of gold


@dataclass
class Trades:
    start: np.ndarray       # first bar of the path (= entry bar)
    ep: np.ndarray          # entry price
    d: np.ndarray           # +1 long / -1 short
    atr: np.ndarray         # ATR(14) of the decision bar: the stop unit
    limit: np.ndarray       # limit fill -> no target credit on the entry bar
    t_entry: np.ndarray     # int64 ns UTC
    t_end: np.ndarray       # int64 ns UTC of the last path bar
    own_net_r: np.ndarray   # the rule's own exit (net R); NaN for twins
    own_net_pts: np.ndarray

    def __len__(self) -> int:
        return len(self.start)

    def take(self, mask: np.ndarray) -> "Trades":
        return Trades(*(getattr(self, f.name)[mask] for f in fields(self)))


def _ns(index: pd.DatetimeIndex) -> np.ndarray:
    """Epoch nanoseconds whatever the index resolution (pandas 3 may store s/ms/us)."""
    return index.as_unit("ns").asi8


def _empty() -> Trades:
    z = np.zeros(0)
    return Trades(z.astype(int), z, z.astype(np.int8), z, z.astype(bool), z.astype(np.int64), z.astype(np.int64), z, z)


def extract_trades(df: pd.DataFrame, fs: FeatureSet, spec: HypothesisSpec) -> Trades:
    """The rule's trades as the engine takes them (one position at a time under the rule's own exit)."""
    occ = [o for o in run_spec(df, spec, fs).occurrences if o.status == "QUALIFIED" and o.outcome]
    if not occ:
        return _empty()
    n, H = len(df), spec.horizon_bars
    tns = _ns(df.index)
    start = np.array([o.entry_bar + (1 if spec.entry.type == "close" else 0) for o in occ], dtype=int)
    risk = np.array([abs(o.entry - o.stop) for o in occ])
    own_r = np.array([o.r for o in occ], dtype=float)
    return Trades(
        start=start,
        ep=np.array([o.entry for o in occ], dtype=float),
        d=np.array([1 if o.direction == "long" else -1 for o in occ], dtype=np.int8),    # per trade ("both" rules)
        atr=np.array([fs.atr[o.steps[-1]] for o in occ], dtype=float),     # decision bar = last matched step
        limit=np.full(len(occ), spec.entry.type in LIMIT_ENTRIES),
        t_entry=tns[start], t_end=tns[np.minimum(start + H, n - 1)],
        own_net_r=own_r, own_net_pts=own_r * risk,
    )


def twin_trades(df: pd.DataFrame, fs: FeatureSet, tr: Trades, *, horizon: int, seed: int = 7, days: int = 30,
                max_end_ns: int | None = None) -> Trades:
    """One random-time twin per trade: same direction, same New York clock time, random other day within ±`days`,
    market entry at that bar's open, ATR of the previous bar. Twins never use bars whose path ends at/after max_end."""
    if not len(tr):
        return _empty()
    n = len(df)
    tns = _ns(df.index)
    et = df.index.tz_convert("America/New_York")
    key = et.hour.to_numpy() * 60 + et.minute.to_numpy()
    order = np.argsort(key, kind="stable")
    ks = key[order]
    o = df["open"].to_numpy()
    rng = np.random.default_rng(seed)
    win = np.int64(days) * 86_400 * 1_000_000_000
    out_start = np.full(len(tr), -1, dtype=int)
    for i, b in enumerate(tr.start):
        lo_k, hi_k = np.searchsorted(ks, key[b]), np.searchsorted(ks, key[b], side="right")
        cand = order[lo_k:hi_k]                                   # bars with the same clock time, time-sorted
        lo, hi = np.searchsorted(tns[cand], tns[b] - win), np.searchsorted(tns[cand], tns[b] + win, side="right")
        c = cand[lo:hi]
        c = c[(c != b) & (c > 15) & (c + horizon < n)]
        if max_end_ns is not None and len(c):
            c = c[tns[c + horizon] < max_end_ns]
        if len(c):
            out_start[i] = rng.choice(c)
    ok = out_start >= 0
    s = out_start[ok]
    nan = np.full(len(s), np.nan)
    return Trades(start=s, ep=o[s].astype(float), d=tr.d[ok].copy(), atr=fs.atr[s - 1].astype(float),
                  limit=np.zeros(len(s), dtype=bool), t_entry=tns[s], t_end=tns[np.minimum(s + horizon, n - 1)],
                  own_net_r=nan, own_net_pts=nan)


@dataclass
class Paths:
    fav: np.ndarray        # T × (H+1) favourable excursion per bar (limit fill bar: -inf)
    adv: np.ndarray        # T × (H+1) adverse excursion per bar
    close_pnl: np.ndarray  # T: pnl in points at the last path bar's close


def paths(df: pd.DataFrame, tr: Trades, horizon: int) -> Paths:
    n = len(df)
    h, l, c = (df[k].to_numpy() for k in ("high", "low", "close"))
    idx = np.minimum(tr.start[:, None] + np.arange(horizon + 1)[None, :], n - 1)
    hi, lo = h[idx], l[idx]
    ep = tr.ep[:, None]
    long = (tr.d == 1)[:, None]
    fav = np.where(long, hi - ep, ep - lo)
    adv = np.where(long, ep - lo, hi - ep)
    fav[tr.limit, 0] = -np.inf
    return Paths(fav, adv, tr.d * (c[idx[:, -1]] - tr.ep))


@dataclass
class Sim:
    gross_pts: np.ndarray  # D × T
    stop_pts: np.ndarray   # D × T
    code: np.ndarray       # D × T: 1 target, -1 stop, 0 time exit


def simulate(p: Paths, tr: Trades, s_atr: np.ndarray, k_rr: np.ndarray) -> Sim:
    D, T = len(s_atr), len(tr)
    width = p.fav.shape[1]
    gross = np.empty((D, T), dtype=np.float64)
    stop = np.empty((D, T), dtype=np.float64)
    code = np.empty((D, T), dtype=np.int8)
    for j in range(D):
        S = s_atr[j] * tr.atr
        G = k_rr[j] * S
        sh = p.adv >= S[:, None]
        th = p.fav >= G[:, None]
        fs_ = np.where(sh.any(1), sh.argmax(1), width)
        ft = np.where(th.any(1), th.argmax(1), width)
        stop_first = (fs_ < width) & (fs_ <= ft)               # same bar -> stop (conservative)
        tgt_first = (ft < width) & (ft < fs_)
        gross[j] = np.where(stop_first, -S, np.where(tgt_first, G, p.close_pnl))
        stop[j] = S
        code[j] = np.where(stop_first, -1, np.where(tgt_first, 1, 0))
    return Sim(gross, stop, code)


def random_draws(n: int = 200, seed: int = 12, s_range: tuple[float, float] = (0.25, 4.0),
                 k_range: tuple[float, float] = (0.25, 6.0)) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    s = np.exp(rng.uniform(np.log(s_range[0]), np.log(s_range[1]), n))
    k = np.exp(rng.uniform(np.log(k_range[0]), np.log(k_range[1]), n))
    return s, k


def period_stats(sim: Sim, mask: np.ndarray, cost: float) -> dict[str, np.ndarray]:
    """Per-draw statistics over the trades in `mask` (arrays of length D)."""
    D = sim.gross_pts.shape[0]
    m = int(mask.sum())
    if m == 0:
        nan = np.full(D, np.nan)
        return {"n": np.zeros(D, dtype=int), "net_r": nan, "gross_r": nan, "sd_r": nan, "t": nan, "win": nan,
                "tgt": nan, "pf": nan, "usd": nan}
    g, S, code = sim.gross_pts[:, mask], sim.stop_pts[:, mask], sim.code[:, mask]
    net = g - cost
    net_r, gross_r = net / S, g / S
    mean = net_r.mean(1)
    sd = net_r.std(1, ddof=1) if m > 1 else np.full(D, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = mean / (sd / np.sqrt(m))
        wins, losses = np.where(net > 0, net, 0).sum(1), -np.where(net < 0, net, 0).sum(1)
        pf = np.where(losses > 0, wins / losses, np.nan)
    return {"n": np.full(D, m), "net_r": mean, "gross_r": gross_r.mean(1), "sd_r": sd, "t": t,
            "win": (net > 0).mean(1), "tgt": (code == 1).mean(1), "pf": pf, "usd": net.mean(1) * USD_PER_POINT}


def twin_replicates(df: pd.DataFrame, atr: np.ndarray, tr: Trades, *, horizon: int, B: int = 100, seed: int = 7,
                    days: int = 30, max_end_ns: int | None = None) -> list[Trades]:
    """B independent random-time twin sets (same direction, same New York clock time, another day within ±`days`).
    Used for a replicate placebo p-value: p = (1 + #{twin set mean >= rule mean}) / (B + 1)."""
    if not len(tr):
        return []
    n = len(df)
    tns = _ns(df.index)
    et = df.index.tz_convert("America/New_York")
    key = et.hour.to_numpy() * 60 + et.minute.to_numpy()
    order = np.argsort(key, kind="stable")               # by clock time, then by time
    ks = key[order]
    tsorted = tns[order]
    o = df["open"].to_numpy()
    win = np.int64(days) * 86_400 * 1_000_000_000
    T = len(tr)
    lo = np.empty(T, dtype=np.int64)
    hi = np.empty(T, dtype=np.int64)
    own = np.empty(T, dtype=np.int64)
    for i, b in enumerate(tr.start):
        a, z = np.searchsorted(ks, key[b]), np.searchsorted(ks, key[b], side="right")
        seg = tsorted[a:z]
        lo[i] = a + np.searchsorted(seg, tns[b] - win)
        hi[i] = a + np.searchsorted(seg, tns[b] + win, side="right")
        own[i] = a + np.searchsorted(seg, tns[b])
    m = hi - lo - 1                                       # candidates excluding the trade's own bar
    ok = m > 0
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(B):
        r = lo + (rng.random(T) * np.maximum(m, 1)).astype(np.int64)
        r = np.where(r >= own, r + 1, r)
        s = order[np.minimum(r, len(order) - 1)]
        good = ok & (s > 15) & (s + horizon < n)
        if max_end_ns is not None:
            good &= tns[np.minimum(s + horizon, n - 1)] < max_end_ns
        s = s[good]
        nan = np.full(len(s), np.nan)
        out.append(Trades(start=s, ep=o[s].astype(float), d=tr.d[good].copy(), atr=atr[s - 1].astype(float),
                          limit=np.zeros(len(s), dtype=bool), t_entry=tns[s], t_end=tns[np.minimum(s + horizon, n - 1)],
                          own_net_r=nan, own_net_pts=nan))
    return out
