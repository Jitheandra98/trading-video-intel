"""General "signal" conditions for the rule builder (owner 2026-11-26: "add everything").

One builder event, ``{"event": "signal", "params": {"kind": ..., ...}}``, covers rules that are not chart-structure
patterns:
* volatility:   vol_squeeze_break, jump, em_break, em_fade
* Algo Trader:  bb_squeeze_fire, rsi_reversion, sma_cross, td9, donchian_break   (algotrader/strategies/*)
* institutional / time: opening_range_break, clock (incl. intraday momentum)
Every signal is CAUSAL: it uses only bars up to and including its own bar (known_bar = bar), so an entry at
next_open or at the bar's close is executable.

Two filters live here too: ``atr_ratio`` (volatility regime) and ``calendar`` (turn of month, day of month).
"""
from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd

from tvie.detectors.core import MEvent, atr

SIGNALS_VERSION = "2"
KINDS = ("vol_squeeze_break", "jump", "em_break", "em_fade", "bb_squeeze_fire", "rsi_reversion", "sma_cross", "td9",
         "donchian_break", "opening_range_break", "clock",
         # watch-video patterns (owner 2026-11-29: "add all these findings to the engine")
         "w_spike_fail", "w_fast_morning_fade", "w_trend_4h", "w_nfp_reverse", "w_prevlow_double_bottom", "w_displacement_follow")


def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _et(df: pd.DataFrame):
    et = df.index.tz_convert("America/New_York")
    return et, (et.hour * 60 + et.minute).to_numpy(), np.asarray(et.date)


def _sma(x: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(x).rolling(n, min_periods=n).mean().to_numpy()


def _rsi(c: np.ndarray, n: int) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    up = pd.Series(np.clip(d, 0, None)).ewm(alpha=1 / n, adjust=False).mean()
    dn = pd.Series(np.clip(-d, 0, None)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 - 100 / (1 + up / dn.replace(0, np.nan))).fillna(50).to_numpy()


def _ev(bars: np.ndarray, dirs: np.ndarray, kind: str) -> list[MEvent]:
    return [MEvent("signal", int(i), int(i), "bullish" if d > 0 else "bearish", {"signal": kind})
            for i, d in zip(bars.tolist(), dirs.tolist()) if d != 0]


def _daily_em(df: pd.DataFrame, dates: np.ndarray, lam: float = 0.94) -> np.ndarray:
    """Expected daily move (price units) known at each bar: RiskMetrics EWMA of PRIOR days' close-to-close returns
    (a GARCH(1,1) special case: omega=0, alpha=1-lam, beta=lam) x the prior day's close."""
    c = df["close"]
    daily = c.groupby(dates).last()
    r = np.log(daily).diff()
    var = (r ** 2).ewm(alpha=1 - lam, adjust=False).mean()
    em_prev = (np.sqrt(var) * daily).shift(1)          # known before the day starts
    return pd.Series(dates).map(em_prev).to_numpy(dtype=float)


def compute(kind: str, p: dict[str, Any], df: pd.DataFrame) -> list[MEvent]:
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(df)
    sgn = np.zeros(n, dtype=int)
    if kind == "vol_squeeze_break":          # quiet market (ATR fast < ratio x ATR slow recently) then a range break
        a_f, a_s = atr(df, p.get("fast", 14)), atr(df, p.get("slow", 100))
        quiet = pd.Series(a_f < p.get("ratio", 0.6) * a_s).rolling(p.get("lookback", 5), min_periods=1).max().to_numpy() > 0
        N = p.get("range", 20)
        hh = pd.Series(h).shift(1).rolling(N).max().to_numpy()
        ll = pd.Series(l).shift(1).rolling(N).min().to_numpy()
        sgn = np.where(quiet & (c > hh), 1, np.where(quiet & (c < ll), -1, 0))
    elif kind == "jump":                     # Lee-Mykland style: |return| / robust local vol >= k
        r = np.diff(c, prepend=c[0])
        sig = 1.4826 * pd.Series(np.abs(r)).shift(1).rolling(p.get("window", 60), min_periods=20).median().to_numpy()
        J = np.divide(r, sig, out=np.zeros(n), where=sig > 0)
        sgn = np.where(J >= p.get("k", 4.0), 1, np.where(J <= -p.get("k", 4.0), -1, 0))
        if p.get("fade"):
            sgn = -sgn
    elif kind in ("em_break", "em_fade", "opening_range_break", "clock"):
        et, mins, dates = _et(df)
        start = _hm(p.get("start", "09:30"))
        if kind == "clock":                  # fire at a clock time ("every_bar" for daily data); direction fixed or momentum
            fire = np.ones(n, bool) if p.get("at") in (None, "every_bar") else mins == _hm(p["at"])
            at = 0 if p.get("at") in (None, "every_bar") else _hm(p["at"])
            mom = p.get("momentum")
            if mom:
                a, b = _hm(mom["start"]), _hm(mom["end"])
                ref_b = pd.Series(np.where(mins <= b, c, np.nan)).groupby(dates).last()      # last price <= end time, same day
                ref_a = pd.Series(np.where(mins <= a, c, np.nan)).groupby(dates).last()
                if a > b:                    # start is on the PREVIOUS day (e.g. prior 16:00 close)
                    ref_a = ref_a.shift(1)
                d = np.sign(pd.Series(dates).map(ref_b - ref_a).to_numpy(dtype=float))
                sgn = np.where(fire & (mins >= b), np.nan_to_num(d).astype(int), 0)
            else:
                sgn = np.where(fire, 2, 0)   # 2 = both directions (the spec's direction picks)
        else:
            minutes = p.get("minutes", 30 if kind == "opening_range_break" else 60)
            end = _hm(p.get("end", "16:00"))
            in_or = (mins >= start) & (mins < start + minutes)
            after = (mins >= start + minutes) & (mins < end)
            orh = pd.Series(np.where(in_or, h, np.nan)).groupby(dates).cummax().groupby(dates).ffill().to_numpy()
            orl = pd.Series(np.where(in_or, l, np.nan)).groupby(dates).cummin().groupby(dates).ffill().to_numpy()
            if kind == "opening_range_break":
                raw = np.where(after & (c > orh), 1, np.where(after & (c < orl), -1, 0))
            else:
                em = _daily_em(df, dates)
                width = orh - orl
                if kind == "em_break":       # wide first hour (trend day) -> trade the break of it
                    ok = width >= p.get("k", 0.8) * em
                    raw = np.where(after & ok & (c > orh), 1, np.where(after & ok & (c < orl), -1, 0))
                else:                        # narrow first hour (range day) -> fade a touch of open +- k*EM
                    day_open = pd.Series(np.where(mins >= start, o, np.nan)).groupby(dates).transform("first").to_numpy()
                    ok = width < p.get("narrow", 0.5) * em
                    k = p.get("k", 1.0)
                    raw = np.where(after & ok & (h >= day_open + k * em), -1, np.where(after & ok & (l <= day_open - k * em), 1, 0))
            first = pd.Series(raw != 0).groupby(dates).cumsum().to_numpy() == 1     # first signal of the day only
            sgn = np.where(first & (raw != 0), raw, 0)
    elif kind == "bb_squeeze_fire":          # Algo Trader: Bollinger inside Keltner, then fires; direction = momentum
        N = p.get("length", 20)
        m = _sma(c, N)
        sd = pd.Series(c).rolling(N).std(ddof=0).to_numpy()
        a = atr(df, N)
        inside = (m + p.get("bb_mult", 2.0) * sd < m + p.get("kc_mult", 1.5) * a) & (m - p.get("bb_mult", 2.0) * sd > m - p.get("kc_mult", 1.5) * a)
        fired = np.r_[False, inside[:-1] & ~inside[1:]]
        sgn = np.where(fired, np.sign(c - m).astype(int), 0)
    elif kind == "rsi_reversion":            # Algo Trader: RSI dips below lo while above the long SMA (and mirror)
        r = _rsi(c, p.get("rsi", 14))
        t = _sma(c, p.get("trend", 200))
        lo, hi = p.get("lo", 30), p.get("hi", 70)
        cross_dn = np.r_[False, (r[1:] < lo) & (r[:-1] >= lo)]
        cross_up = np.r_[False, (r[1:] > hi) & (r[:-1] <= hi)]
        sgn = np.where(cross_dn & (c > t), 1, np.where(cross_up & (c < t), -1, 0))
    elif kind == "sma_cross":                # Algo Trader reference strategy
        f, s = _sma(c, p.get("fast", 20)), _sma(c, p.get("slow", 50))
        up = np.r_[False, (f[1:] > s[1:]) & (f[:-1] <= s[:-1])]
        dn = np.r_[False, (f[1:] < s[1:]) & (f[:-1] >= s[:-1])]
        sgn = np.where(up, 1, np.where(dn, -1, 0))
    elif kind == "td9":                      # Algo Trader: DeMark setup 9 (exhaustion -> reversal)
        lower = np.r_[np.zeros(4, bool), c[4:] < c[:-4]]
        higher = np.r_[np.zeros(4, bool), c[4:] > c[:-4]]
        def run(x):
            out = np.zeros(n, int)
            k = 0
            for i, v in enumerate(x):
                k = k + 1 if v else 0
                out[i] = k
            return out
        sgn = np.where(run(lower) == p.get("count", 9), 1, np.where(run(higher) == p.get("count", 9), -1, 0))
    elif kind == "donchian_break":           # turtle / trend-following breakout
        N = p.get("length", 55)
        hh = pd.Series(h).shift(1).rolling(N).max().to_numpy()
        ll = pd.Series(l).shift(1).rolling(N).min().to_numpy()
        sgn = np.where(c > hh, 1, np.where(c < ll, -1, 0))
    elif kind == "w_spike_fail":             # P14: spike >= k x median range, next 2 bars give back >= frac -> fade (at bar i+2)
        rng = h - l
        med = pd.Series(rng).rolling(p.get("lookback", 480), min_periods=96).median().shift(1).to_numpy()
        k, fr = p.get("k", 2.5), p.get("giveback", 0.5)
        for i in np.flatnonzero(rng >= k * med):
            j = i + 2
            if j >= n:
                continue
            up = c[i] > o[i]
            ext = h[i] if up else l[i]
            mv = abs(ext - o[i])
            give = (ext - c[j]) if up else (c[j] - ext)
            if mv > 0 and give >= fr * mv:
                sgn[j] = -1 if up else 1
    elif kind == "w_fast_morning_fade":      # P18: by 10:00 NY the session range > prior 10-day median day range -> fade the move
        et, mins, dates = _et(df)
        sess = pd.Series((et - pd.Timedelta(hours=18)).date, index=range(n))   # gold day starts 18:00 NY
        dr = pd.DataFrame({"s": sess, "h": h, "l": l}).groupby("s").agg(h=("h", "max"), l=("l", "min"))
        med = (dr.h - dr.l).rolling(p.get("days", 10)).median().shift(1)
        at = _hm(p.get("at", "10:00"))
        first = pd.Series(range(n)).groupby(sess).transform("min").to_numpy()
        for i in np.flatnonzero(mins == at):
            a = first[i]
            m = med.get(sess[i], np.nan)
            if np.isnan(m):
                continue
            if h[a:i + 1].max() - l[a:i + 1].min() > p.get("k", 1.0) * m:
                sgn[i] = -1 if c[i] > o[a] else 1
    elif kind == "w_trend_4h":               # 3 sessions of higher highs+higher lows (or lower+lower) AND last 2 days of 4h agree
        et, mins, dates = _et(df)
        sess = pd.Series((et - pd.Timedelta(hours=18)).date, index=range(n))
        dr = pd.DataFrame({"s": sess, "h": h, "l": l, "c": c}).groupby("s").agg(h=("h", "max"), l=("l", "min"), c=("c", "last"))
        up = (dr.h > dr.h.shift(1)) & (dr.h.shift(1) > dr.h.shift(2)) & (dr.l > dr.l.shift(1))
        dn = (dr.h < dr.h.shift(1)) & (dr.h.shift(1) < dr.h.shift(2)) & (dr.l < dr.l.shift(1))
        c2 = dr.c - dr.c.shift(2)                       # 2-day close change ~ the 4h direction over the last 2 days
        state = np.where(up & (c2 > 0), 1, np.where(dn & (c2 < 0), -1, 0))
        state = pd.Series(state, index=dr.index).shift(1)          # known at the NEXT session's open
        first = pd.Series(range(n)).groupby(sess).transform("min").to_numpy()
        for i in np.flatnonzero(first == np.arange(n)):
            v = state.get(sess[i], 0)
            if v == v and v != 0:
                sgn[i] = int(v)
    elif kind == "w_nfp_reverse":            # P17: NFP Friday (approx = first Friday) -> opposite of Mon->Thu; enter at 08:45 NY
        et, mins, dates = _et(df)
        for i in np.flatnonzero((et.weekday == 4) & (et.day <= 7) & (mins == _hm(p.get("at", "08:45")))):
            wk0 = np.flatnonzero((et.isocalendar().week.to_numpy() == et[i].isocalendar()[1]) & (et.year == et[i].year))
            if len(wk0) < 50:
                continue
            thu = wk0[et[wk0].weekday <= 3]
            if not len(thu):
                continue
            sgn[i] = -1 if c[thu[-1]] > o[wk0[0]] else 1
    elif kind == "w_prevlow_double_bottom":  # P15: low within tol of the PRIOR session low, close back above -> long (mirror at high)
        et, mins, dates = _et(df)
        sess = pd.Series((et - pd.Timedelta(hours=18)).date, index=range(n))
        dr = pd.DataFrame({"s": sess, "h": h, "l": l}).groupby("s").agg(h=("h", "max"), l=("l", "min"))
        pl, ph = sess.map(dr.l.shift(1)).to_numpy(float), sess.map(dr.h.shift(1)).to_numpy(float)
        tol = p.get("tol", 0.3)
        lo_hit = (np.abs(l - pl) <= tol) & (c > pl)
        hi_hit = (np.abs(h - ph) <= tol) & (c < ph)
        sgn = np.where(lo_hit, 1, np.where(hi_hit, -1, 0))
        seen = set()                                     # first touch per session only
        for i in np.flatnonzero(sgn):
            key = (sess[i], sgn[i])
            if key in seen:
                sgn[i] = 0
            seen.add(key)
    elif kind == "w_displacement_follow":    # P4 / one-way release candle: big candle closing near its extreme -> follow
        rng = h - l
        med = pd.Series(rng).rolling(p.get("lookback", 480), min_periods=96).median().shift(1).to_numpy()
        k = p.get("k", 2.5)
        big = rng >= k * med
        upc = big & (c > o) & ((h - c) <= p.get("retrace", 0.15) * rng)
        dnc = big & (c < o) & ((c - l) <= p.get("retrace", 0.15) * rng)
        sgn = np.where(upc, 1, np.where(dnc, -1, 0))
    else:
        raise ValueError(f"unknown signal kind {kind}; choose one of {', '.join(KINDS)}")
    bars = np.flatnonzero(sgn)
    out = _ev(bars, np.where(sgn[bars] == 2, 1, sgn[bars]), kind)
    if kind == "clock" and not p.get("momentum"):
        out += _ev(bars, -np.ones(len(bars), int), kind)
        out.sort(key=lambda e: e.bar)
    return out


def events(fs, df: pd.DataFrame, params: dict[str, Any]) -> list[MEvent]:
    key = "signal:" + json.dumps(params, sort_keys=True)
    if key not in fs._zone_cache:
        p = dict(params)
        p.pop("direction", None)
        fs._zone_cache[key] = compute(p.pop("kind"), p, df)
    return fs._zone_cache[key]


# ------------------------------------------------------------------ filters


def atr_ratio(fs, df: pd.DataFrame, fast: int = 14, slow: int = 100) -> np.ndarray:
    key = f"atr_ratio:{fast}:{slow}"
    if key not in fs._zone_cache:
        fs._zone_cache[key] = atr(df, fast) / atr(df, slow)
    return fs._zone_cache[key]


def calendar(fs, df: pd.DataFrame) -> dict[str, np.ndarray]:
    """Trading day of month counted from the start (1, 2, ...) and from the end (-1 = last trading day), ET dates."""
    if "calendar" not in fs._zone_cache:
        _, _, dates = _et(df)
        d = pd.Series(pd.to_datetime(dates))
        uniq = pd.Series(pd.to_datetime(np.unique(dates)))
        ym = uniq.dt.to_period("M")
        fwd = uniq.groupby(ym).cumcount() + 1
        bwd = -(uniq.groupby(ym).cumcount(ascending=False) + 1)
        fmap, bmap = dict(zip(uniq, fwd)), dict(zip(uniq, bwd))
        fs._zone_cache["calendar"] = {"tdom": d.map(fmap).to_numpy(), "tdom_end": d.map(bmap).to_numpy()}
    return fs._zone_cache["calendar"]
