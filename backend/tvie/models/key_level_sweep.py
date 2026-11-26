"""Key-level sweep model — the owner's strategy (docs/studies/STUDY_006_PROTOCOL.md).

key levels (prev day, prev sessions, last 1H / 4H candle H/L)  ->  after the open, a level is swept
  ->  lower-timeframe change in order flow (BOS | inverse FVG | close beyond 79% of the swept leg)
  ->  price trades into a continuation PD array (FVG | equilibrium | breaker | order block) and a candle closes back
      out of it in the trade direction  ->  enter next open, stop beyond the sweep extreme, target the next key level.

Causal: every level, swing, FVG, order block and breaker is used only from its known bar onward.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from tvie.detectors.core import atr as atr_fn
from tvie.detectors.core import displacements, fvgs, swings
from tvie.detectors.zones import _flip_through, order_blocks

ET = "America/New_York"
SESSIONS = {"asia": (19.0, 24.0), "london": (2.0, 5.0), "ny_am": (7.0, 11.0), "ny_pm": (13.5, 16.0)}
WINDOWS = {"ny": (9.5, 12.0), "london": (3.0, 6.0)}
DOLLARS_PER_POINT = 10.0  # MGC


@dataclass(frozen=True)
class Config:
    window: str = "ny"
    confirm: str = "any"          # any | bos | ifvg | fib
    confirm_bars: int = 30
    entry_bars: int = 60
    fib: float = 0.79
    leg_lookback: int = 20
    stop_buffer_atr: float = 0.1
    min_target_r: float = 1.0
    fallback_r: float = 2.0
    time_stop_et: float = 16.0
    max_trades_day: int = 2
    cost: float = 0.40


def _table(keys: np.ndarray, h: np.ndarray, l: np.ndarray) -> pd.DataFrame:
    """Per group (consecutive bars sharing a key): high, low, last bar index — sorted by last bar."""
    s = pd.DataFrame({"k": keys, "h": h, "l": l, "i": np.arange(len(keys))})
    g = s.groupby("k", sort=False).agg(h=("h", "max"), l=("l", "min"), end=("i", "max"))
    return g.sort_values("end").reset_index(drop=True)


class Prepared:
    """Per-dataset precomputation shared by all configs."""

    def __init__(self, df: pd.DataFrame):
        self.df = df
        self.o, self.h, self.l, self.c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
        self.n = n = len(df)
        self.idx = df.index
        et = df.index.tz_convert(ET)
        naive = et.tz_localize(None)
        self.hr = (et.hour + et.minute / 60.0).to_numpy()
        self.tday = pd.factorize((naive + pd.Timedelta(hours=6)).normalize())[0]   # trading day starts 18:00 ET
        self.atr = atr_fn(df, 14)
        # swings -> most recent confirmed swing high / low known at each bar
        self.sw_hi = np.full(n, np.nan)
        self.sw_lo = np.full(n, np.nan)
        for e in sorted(swings(df, 2, 2), key=lambda e: e.known_bar):
            (self.sw_hi if e.kind == "swing_high" else self.sw_lo)[e.known_bar] = e.attrs["price"]
        self.sw_hi = pd.Series(self.sw_hi).ffill().to_numpy()
        self.sw_lo = pd.Series(self.sw_lo).ffill().to_numpy()
        # zones by direction, sorted by known bar
        fv = fvgs(df, self.atr, 0.0)
        obs = order_blocks(df, displacements(df, self.atr, min_atr=1.2, min_body_frac=0.6))
        brk = _flip_through(df, obs, "breaker_created")
        self.zones = {}
        for name, evs in (("fvg", fv), ("ob", obs), ("breaker", brk)):
            for d in ("bullish", "bearish"):
                sel = sorted((e for e in evs if e.direction == d), key=lambda e: e.known_bar)
                self.zones[(name, d)] = (np.array([e.known_bar for e in sel], dtype=int),
                                         np.array([e.attrs["bottom"] for e in sel]), np.array([e.attrs["top"] for e in sel]))
        # level tables
        self.daily = _table(self.tday, self.h, self.l)
        h1 = (df.index.as_unit("ns").asi8 // (3600 * 10**9))      # ns explicitly: pandas 3 may store us (R1-B2)
        self.h1 = _table(h1, self.h, self.l)
        h4 = ((naive + pd.Timedelta(hours=6)).as_unit("ns").asi8 // (4 * 3600 * 10**9))      # 4H buckets aligned to 18:00 ET
        self.h4 = _table(h4, self.h, self.l)
        self.sess = {}
        for name, (a, b) in SESSIONS.items():
            m = (self.hr >= a) & (self.hr < b)
            if m.any():
                key = np.where(m, self.tday, -1)
                t = _table(key[m], self.h[m], self.l[m])
                t["end"] = np.flatnonzero(m)[t["end"].to_numpy()]
                self.sess[name] = t.sort_values("end").reset_index(drop=True)
        # day boundaries
        starts = np.r_[0, np.flatnonzero(np.diff(self.tday)) + 1]
        self.day_bounds = list(zip(starts, np.r_[starts[1:], n]))

    def zone_slice(self, name: str, direction: str, k0: int, k1: int):
        kb, bot, top = self.zones[(name, direction)]
        a, b = np.searchsorted(kb, k0, "left"), np.searchsorted(kb, k1, "right")
        return kb[a:b], bot[a:b], top[a:b]


def _latest_before(t: pd.DataFrame, bar: int, max_age_bars: int | None = None):
    k = int(np.searchsorted(t["end"].to_numpy(), bar, "left")) - 1
    if k < 0:
        return None
    r = t.iloc[k]
    if max_age_bars is not None and bar - r.end > max_age_bars:
        return None
    return float(r.h), float(r.l), int(r.end)


def run(p: Prepared, cfg: Config, *, random_dir_seed: int | None = None) -> pd.DataFrame:
    w0, w1 = WINDOWS[cfg.window]
    o, h, l, c, hr, atr = p.o, p.h, p.l, p.c, p.hr, p.atr
    spacing_min = max(1, int(round((p.idx[1] - p.idx[0]).total_seconds() / 60)))
    max_age = int(30 * 60 / spacing_min)
    rng = np.random.default_rng(random_dir_seed) if random_dir_seed is not None else None
    trades = []
    h1_end, h4_end = p.h1["end"].to_numpy(), p.h4["end"].to_numpy()
    for di, (d0, d1) in enumerate(p.day_bounds):
        win = np.flatnonzero((hr[d0:d1] >= w0) & (hr[d0:d1] < w1)) + d0
        if len(win) == 0 or di == 0:
            continue
        start, last_win = int(win[0]), int(win[-1])
        if not np.isfinite(atr[start]):
            continue
        ts = np.flatnonzero(hr[start:d1] < cfg.time_stop_et)
        tstop = start + int(ts[-1]) if len(ts) else last_win
        # ---- key levels at the open: [price, side(+1 high / -1 low), swept]
        levels: list[list] = []

        def add(hi: float, lo: float, avail: int):
            for price, side in ((hi, 1), (lo, -1)):
                seg_h, seg_l = h[avail:start], l[avail:start]
                swept = bool(len(seg_h)) and (seg_h.max() > price if side == 1 else seg_l.min() < price)
                levels.append([price, side, swept])

        pd_ = p.daily.iloc[di - 1] if di - 1 < len(p.daily) else None
        if pd_ is not None and int(pd_.end) < start:
            add(float(pd_.h), float(pd_.l), int(pd_.end) + 1)
        for t in p.sess.values():
            r = _latest_before(t, start, max_age)
            if r:
                add(r[0], r[1], r[2] + 1)
        for t in (p.h1, p.h4):
            r = _latest_before(t, start)
            if r:
                add(r[0], r[1], r[2] + 1)
        k1 = int(np.searchsorted(h1_end, start - 1, "right"))
        k4 = int(np.searchsorted(h4_end, start - 1, "right"))
        state, n_tr = "idle", 0
        j = start
        while j <= tstop:
            # new 1H / 4H candles completed at j-1 become levels from bar j
            while k1 < len(h1_end) and h1_end[k1] < j:
                if h1_end[k1] >= start - 1:
                    levels.append([float(p.h1.h.iat[k1]), 1, False]); levels.append([float(p.h1.l.iat[k1]), -1, False])
                k1 += 1
            while k4 < len(h4_end) and h4_end[k4] < j:
                if h4_end[k4] >= start - 1:
                    levels.append([float(p.h4.h.iat[k4]), 1, False]); levels.append([float(p.h4.l.iat[k4]), -1, False])
                k4 += 1
            new_sides = set()
            for lv in levels:
                if not lv[2] and ((lv[1] == 1 and h[j] > lv[0]) or (lv[1] == -1 and l[j] < lv[0])):
                    lv[2] = True
                    new_sides.add(lv[1])
            in_win = w0 <= hr[j] < w1
            if state == "idle":
                if in_win and n_tr < cfg.max_trades_day and len(new_sides) == 1 and np.isfinite(atr[j]):
                    side = new_sides.pop()
                    d = -side                                   # buy-side swept -> short
                    s = j
                    ext = h[j] if d == -1 else l[j]
                    lb = l[max(0, j - cfg.leg_lookback):j] if d == -1 else h[max(0, j - cfg.leg_lookback):j]
                    leg = (lb.min() if d == -1 else lb.max()) if len(lb) else ext
                    state = "swept"
                j += 1
                continue
            if state == "swept":
                ext = max(ext, h[j]) if d == -1 else min(ext, l[j])
                ok = {}
                ok["bos"] = (c[j] < p.sw_lo[j]) if d == -1 else (c[j] > p.sw_hi[j])
                opp = "bullish" if d == -1 else "bearish"
                _, fb, ft = p.zone_slice("fvg", opp, s - 30, j)
                ok["ifvg"] = bool(len(fb)) and bool((c[j] < fb).any() if d == -1 else (c[j] > ft).any())
                lvl = ext - cfg.fib * (ext - leg) if d == -1 else ext + cfg.fib * (leg - ext)
                ok["fib"] = (c[j] < lvl) if d == -1 else (c[j] > lvl)
                hit = any(ok.values()) if cfg.confirm == "any" else ok[cfg.confirm]
                if hit:
                    seg = l[s:j + 1] if d == -1 else h[s:j + 1]
                    conf_x = seg.min() if d == -1 else seg.max()
                    eq = (ext + conf_x) / 2.0
                    k = j
                    entered: set = set()
                    state = "armed"
                elif j - s >= cfg.confirm_bars:
                    state = "idle"
                j += 1
                continue
            # ---- armed: wait for a retrace into a trade-direction PD array and a close back out of it
            if (d == -1 and h[j] > ext) or (d == 1 and l[j] < ext) or j - k > cfg.entry_bars or not in_win:
                state = "idle"
                j += 1
                continue
            want = "bearish" if d == -1 else "bullish"
            zones = [("eq", eq, eq)]
            for name in ("fvg", "ob", "breaker"):
                kb, zb, zt = p.zone_slice(name, want, s, j)
                zones += [(f"{name}{int(x)}", float(b), float(t)) for x, b, t in zip(kb, zb, zt)]
            trig = False
            for zid, zb, zt in zones:
                if (d == -1 and h[j] >= zb) or (d == 1 and l[j] <= zt):
                    entered.add(zid)
                if zid in entered and ((d == -1 and c[j] < zb) or (d == 1 and c[j] > zt)):
                    trig = True
            if not trig or j + 1 > tstop:
                j += 1
                continue
            e = j + 1
            entry = o[e]
            stop = ext + cfg.stop_buffer_atr * atr[j] if d == -1 else ext - cfg.stop_buffer_atr * atr[j]
            risk = (stop - entry) if d == -1 else (entry - stop)
            if risk <= 0:
                state = "idle"
                j += 1
                continue
            cands = [lv[0] for lv in levels if not lv[2] and lv[1] == d and
                     ((d == -1 and lv[0] <= entry - cfg.min_target_r * risk) or (d == 1 and lv[0] >= entry + cfg.min_target_r * risk))]
            fallback = not cands
            tgt = (max(cands) if d == -1 else min(cands)) if cands else entry + d * cfg.fallback_r * risk
            tgt_r = abs(tgt - entry) / risk
            sim_d = d
            if rng is not None:
                sim_d = int(rng.choice([-1, 1]))
                stop = entry + risk if sim_d == -1 else entry - risk
                tgt = entry + sim_d * tgt_r * risk
            out, xb, xp = "TIME", tstop, c[tstop]
            for jj in range(e, tstop + 1):
                hs = h[jj] >= stop if sim_d == -1 else l[jj] <= stop
                ht = l[jj] <= tgt if sim_d == -1 else h[jj] >= tgt
                if hs:
                    out, xb, xp = ("AMBIGUOUS" if ht else "STOP"), jj, stop
                    break
                if ht:
                    out, xb, xp = "TARGET", jj, tgt
                    break
            pts = (xp - entry) * sim_d - cfg.cost
            trades.append({"t": p.idx[s], "entry_t": p.idx[e], "x": p.idx[xb], "dir": sim_d, "entry": entry, "stop": stop,
                           "target": tgt, "risk": risk, "target_r": tgt_r, "fallback": fallback, "outcome": out,
                           "r": pts / risk, "pnl": pts * DOLLARS_PER_POINT, "day": di})
            n_tr += 1
            state = "idle"
            j = xb + 1
    return pd.DataFrame(trades)
