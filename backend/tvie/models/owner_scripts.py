"""Faithful Python ports of the owner's TradingView models (docs/studies/STUDY_007_PROTOCOL.md).

Each port follows the Pine source line by line with the owner's DEFAULT inputs. Where the Pine tracker is
optimistic or silently drops trades, the port records it in a column (`as_coded_*`) instead of hiding it.
Prices in points; MGC = $10 per point.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from tvie.detectors.core import atr as atr_fn


def _ohlc(df):
    return (df[k].to_numpy() for k in ("open", "high", "low", "close"))


def _pivots(h, l, n):
    """ta.pivothigh/low(n, n): value at bar i, reported at bar i+n."""
    N = len(h)
    ph = np.full(N, np.nan)
    pl = np.full(N, np.nan)
    for i in range(n, N - n):
        hw, lw = h[i - n:i + n + 1], l[i - n:i + n + 1]
        if h[i] == hw.max() and (hw[:n] < h[i]).all() and (hw[n + 1:] <= h[i]).all():
            ph[i + n] = h[i]
        if l[i] == lw.min() and (lw[:n] > l[i]).all() and (lw[n + 1:] >= l[i]).all():
            pl[i + n] = l[i]
    return ph, pl


# ====================================================================== OB REACT v1.0 (15m)


def ob_react(df: pd.DataFrame, piv_len=3, max_age=30, min_size=1.0, max_size=30.0, r_mult=1.5, sl_pad=0.1,
             max_hold=40, cost=1.0) -> pd.DataFrame:
    o, h, l, c = _ohlc(df)
    n = len(c)
    ph, pl = _pivots(h, l, piv_len)
    last_sh = last_sl = np.nan
    last_shb = last_slb = -1
    zones: list[dict] = []
    trades = []
    for j in range(n):
        if not np.isnan(ph[j]):
            last_sh, last_shb = ph[j], j - piv_len
        if not np.isnan(pl[j]):
            last_sl, last_slb = pl[j], j - piv_len
        if not np.isnan(last_sh) and c[j] > last_sh and j - last_shb <= max_age:
            for k in range(0, min(j - last_shb, 20) + 1):
                if c[j - k] < o[j - k]:
                    t, b = h[j - k], l[j - k]
                    if min_size <= t - b <= max_size:
                        zones.append({"top": t, "bot": b, "dir": 1, "born": j, "touched": False, "dead": False, "trade": None})
                    break
            last_sh = np.nan
        if not np.isnan(last_sl) and c[j] < last_sl and j - last_slb <= max_age:
            for k in range(0, min(j - last_slb, 20) + 1):
                if c[j - k] > o[j - k]:
                    t, b = h[j - k], l[j - k]
                    if min_size <= t - b <= max_size:
                        zones.append({"top": t, "bot": b, "dir": -1, "born": j, "touched": False, "dead": False, "trade": None})
                    break
            last_sl = np.nan
        for z in reversed(zones):
            d, size = z["dir"], z["top"] - z["bot"]
            prox, far = (z["top"], z["bot"]) if d == 1 else (z["bot"], z["top"])
            tr = z["trade"]
            if tr is not None and not tr.get("done"):
                # honest management: on the touch bar too (SL-first, no target credit on the fill bar)
                hit_sl = l[j] <= tr["stop"] if d == 1 else h[j] >= tr["stop"]
                hit_tp = (h[j] >= tr["tgt"] if d == 1 else l[j] <= tr["tgt"]) and j > tr["bar"]
                stale = j - tr["bar"] >= max_hold
                if hit_sl or hit_tp or stale:
                    px = tr["stop"] if hit_sl else tr["tgt"] if hit_tp else c[j]
                    pts = (px - tr["entry"]) * d - cost
                    trades.append({"bar": tr["bar"], "exit": j, "dir": d, "entry": tr["entry"], "stop": tr["stop"],
                                   "risk": abs(tr["entry"] - tr["stop"]), "pts": pts,
                                   "outcome": "STOP" if hit_sl else "TARGET" if hit_tp else "TIME",
                                   "as_coded_dropped": tr.get("dropped", False),
                                   "as_coded_touchbar_stop": hit_sl and j == tr["bar"]})
                    tr["done"] = True
                    z["dead"] = True
                    continue
            if z["dead"]:
                continue
            if (d == 1 and c[j] < far) or (d == -1 and c[j] > far):
                z["dead"] = True
                if tr is not None and not tr.get("done"):
                    tr["dropped"] = True        # the Pine tracker stops managing this trade here (never counted)
                    z["dead"] = False          # keep managing it honestly
                    z["_zombie"] = True
                continue
            if not z["touched"] and j > z["born"]:
                if (d == 1 and l[j] <= prox) or (d == -1 and h[j] >= prox):
                    z["touched"] = True
                    stop = z["bot"] - size * sl_pad if d == 1 else z["top"] + size * sl_pad
                    z["trade"] = {"bar": j, "entry": prox, "stop": stop, "tgt": prox + d * abs(prox - stop) * r_mult}
                    hit_sl = l[j] <= stop if d == 1 else h[j] >= stop
                    if hit_sl:                  # same-bar stop: honest port counts it immediately
                        pts = (stop - prox) * d - cost
                        trades.append({"bar": j, "exit": j, "dir": d, "entry": prox, "stop": stop, "risk": abs(prox - stop),
                                       "pts": pts, "outcome": "STOP", "as_coded_dropped": False, "as_coded_touchbar_stop": True})
                        z["trade"]["done"] = True
                        z["dead"] = True
        if len(zones) > 60:
            zones.pop(0)
    return pd.DataFrame(trades)


# ====================================================================== MGC Asian-Range Break v1.0 (5m)


def asian_range_break(df: pd.DataFrame, a_start=0, a_end=7, l_end=12, eod=21, r_mult=1.5, min_range=3.0,
                      max_range=40.0, use_htf=True, htf_ema=20, comm_side=0.74, slip_pts=0.1, next_open=False) -> pd.DataFrame:
    o, h, l, c = _ohlc(df)
    idx = df.index
    hr = idx.hour.to_numpy()                                      # UTC (script default tz)
    day = idx.normalize()
    newday = np.r_[True, day[1:] != day[:-1]]
    # daily bias from COMPLETED daily bars: previous day's close vs EMA20 of daily closes
    dly = df["close"].resample("1D").last().dropna()
    ema = dly.ewm(span=htf_ema, adjust=False).mean()
    bias_d = np.sign(dly - ema).shift(1)                          # known from the next day
    bias = bias_d.reindex(day).to_numpy()
    cost_pts = (comm_side * 2) / 10.0 + slip_pts * 2
    trades = []
    a_hi = a_lo = np.nan
    traded = False
    pos, entry, stop, tgt, eb = 0, np.nan, np.nan, np.nan, -1
    for j in range(len(c)):
        if newday[j]:
            a_hi = a_lo = np.nan
            traded = False
        if a_start <= hr[j] < a_end:
            a_hi = h[j] if np.isnan(a_hi) else max(a_hi, h[j])
            a_lo = l[j] if np.isnan(a_lo) else min(a_lo, l[j])
        # exits first (bars after entry), SL first
        if pos != 0 and j > eb:
            px = np.nan
            force = hr[j] >= eod
            if pos == 1:
                px = stop if l[j] <= stop else tgt if h[j] >= tgt else c[j] if force else np.nan
            else:
                px = stop if h[j] >= stop else tgt if l[j] <= tgt else c[j] if force else np.nan
            if not np.isnan(px):
                pts = (px - entry) * pos - cost_pts
                out = "STOP" if px == stop else "TARGET" if px == tgt else "TIME"
                trades.append({"bar": eb, "exit": j, "dir": pos, "entry": entry, "stop": stop, "risk": abs(entry - stop),
                               "pts": pts, "outcome": out})
                pos = 0
        rng = a_hi - a_lo if not (np.isnan(a_hi) or np.isnan(a_lo)) else np.nan
        in_ldn = a_end <= hr[j] < l_end
        can = in_ldn and not traded and pos == 0 and not np.isnan(rng) and min_range <= rng <= max_range
        if not can:
            continue
        b = bias[j] if use_htf else 0
        long_ok = (not use_htf) or b == 1
        short_ok = (not use_htf) or b == -1
        if (c[j] > a_hi and not long_ok) or (c[j] < a_lo and not short_ok):
            traded = True
            continue
        sig = 1 if c[j] > a_hi else -1 if c[j] < a_lo else 0
        if sig == 0:
            continue
        if next_open:
            if j + 1 >= len(c):
                break
            entry, eb = o[j + 1], j + 1
        else:
            entry, eb = c[j], j                                   # as coded: fills at the signal close
        pos, traded = sig, True
        stop = a_lo if sig == 1 else a_hi
        if (entry - stop) * sig <= 0:
            pos = 0
            continue
        tgt = entry + sig * (entry - stop) * sig * r_mult if sig == 1 else entry - (stop - entry) * r_mult
    return pd.DataFrame(trades)


# ====================================================================== THE STATION APPOINTMENT STA-2.2, Appointment A (30m)


def station_a(df: pd.DataFrame, *, atr_len=14, ema_len=100, trend_lb=10, piv=3, fvg_min=2.0, zone_max=150.0,
              size_law=1.0, score_min=3, anchor_pts=15.0, max_touch=1, eq_tol=0.15, eq_window=60, ob_lookback=20,
              archive=400, max_zones=60, cost=0.5, route_reach=3.0, route_max=1, dest_atr=8.0, min_rr=2.0,
              adx_lo=20.0, adx_hi=25.0, day_budget=1.5, week_budget=6.0, clock=48, sweep_win=12, tight_pad=0.25,
              min_risk_atr=0.2) -> pd.DataFrame:
    o, h, l, c = _ohlc(df)
    n = len(c)
    idx = df.index
    a = atr_fn(df, atr_len)
    ema = df["close"].ewm(span=ema_len, adjust=False).mean().to_numpy()
    trend = np.where(np.r_[np.full(trend_lb, np.nan), ema[trend_lb:] - ema[:-trend_lb]] > 0, 1, -1)
    # ADX(14,14)
    up, dn = np.r_[0, np.diff(h)], np.r_[0, -np.diff(l)]
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    trr = np.maximum(h - l, np.maximum(abs(h - np.r_[c[0], c[:-1]]), abs(l - np.r_[c[0], c[:-1]])))
    rma = lambda x: pd.Series(x).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
    tr_s = rma(trr)
    pdi, mdi = 100 * rma(pdm) / tr_s, 100 * rma(mdm) / tr_s
    adx = rma(100 * np.abs(pdi - mdi) / np.maximum(pdi + mdi, 1e-9))
    ph, pl = _pivots(h, l, piv)
    win_lo = pd.Series(l).rolling(sweep_win + 1).min().to_numpy()
    win_hi = pd.Series(h).rolling(sweep_win + 1).max().to_numpy()
    # 4H bars (UTC buckets, like request.security "240" on a UTC chart)
    k4 = idx.floor("4h")
    h4 = df.groupby(k4).agg(high=("high", "max"), low=("low", "min"))
    h4_close = h4.index + pd.Timedelta(hours=4)
    pos4 = np.searchsorted(h4_close.to_numpy(), idx.to_numpy(), side="right") - 1   # last completed 4H bar per 30m bar
    H4h, H4l = h4.high.to_numpy(), h4.low.to_numpy()

    zones: list[dict] = []
    eqh: list[float] = []
    eql: list[float] = []
    phL: list[tuple[float, int]] = []
    plL: list[tuple[float, int]] = []
    last_ph = last_pl = np.nan
    struct = 0
    sw_lo_bar = sw_hi_bar = -10**9
    last4 = -1
    pending = None
    trade = None
    trades = []
    day_r, week_r = 0.0, 0.0
    cur_day = cur_week = None

    def add_zone(top, bot, d, kind, j):
        if not (fvg_min <= top - bot <= zone_max):
            return
        for z in zones:
            if z["dir"] == d and z["state"] <= 1 and min(top, z["top"]) - max(bot, z["bot"]) > 0.5 * (top - bot):
                return
        zones.append({"top": top, "bot": bot, "dir": d, "kind": kind, "born": j, "state": 0, "touches": 0, "route": 0})
        if len(zones) > max_zones:
            zones.pop(0)

    def score(z, j):
        return (2 if z["top"] - z["bot"] >= size_law * a[j] else 0) + (1 if z["kind"] == "OB" else 0) + \
               (1 if z["touches"] == 0 else 0) + (1 if z["dir"] == trend[j] else 0)

    def eligible(z, j):
        return z["state"] <= 1 and z["touches"] <= max_touch and score(z, j) >= score_min

    def add_pool(pools, lv):
        if lv not in pools:
            pools.append(lv)
            if len(pools) > 15:
                pools.pop(0)

    def pivot(levels, pools, value, j, upper):
        for lv, b in levels:
            if j - piv - b <= eq_window and abs(value - lv) <= eq_tol * a[j]:
                add_pool(pools, max(value, lv) if upper else min(value, lv))
                break
        levels.append((value, j - piv))
        if len(levels) > 30:
            levels.pop(0)

    for j in range(n):
        t = idx[j]
        dkey, wkey = t.normalize(), (t - pd.Timedelta(days=t.weekday() - 0)).normalize()
        if dkey != cur_day:
            cur_day, day_r = dkey, 0.0
        if wkey != cur_week:
            cur_week, week_r = wkey, 0.0
        # ---- fill pending at this open, then manage (stop first)
        if pending is not None and j > pending["born"] and trade is None:
            q = pending
            risk = q["dir"] * (o[j] - q["stop"])
            ok = risk > 0 and risk >= min_risk_atr * q["atr"] and q["dir"] * (q["target"] - o[j]) > 0 \
                and q["dir"] * (q["target"] - o[j]) >= min_rr * risk and day_r > -day_budget and week_r > -week_budget
            if ok:
                trade = {"dir": q["dir"], "entry": o[j], "stop": q["stop"], "risk": risk, "target": q["target"], "bar": j,
                         "signal": q["born"]}
            pending = None
        if trade is not None:
            d = trade["dir"]
            hs = l[j] <= trade["stop"] if d == 1 else h[j] >= trade["stop"]
            ht = h[j] >= trade["target"] if d == 1 else l[j] <= trade["target"]
            held = j - trade["bar"] + 1
            why = "STOP" if hs else "TARGET" if ht else "TIME" if held >= clock else None
            if why:
                px = (min(o[j], trade["stop"]) if d == 1 else max(o[j], trade["stop"])) if why == "STOP" else \
                    trade["target"] if why == "TARGET" else c[j]
                pts = d * (px - trade["entry"]) - cost
                r = pts / trade["risk"]
                day_r += r
                week_r += r
                trades.append({"bar": trade["signal"], "fill": trade["bar"], "exit": j, "dir": d, "entry": trade["entry"],
                               "stop": trade["stop"], "risk": trade["risk"], "pts": pts, "outcome": why})
                trade = None
        if j < 250 or not np.isfinite(a[j]) or a[j] <= 0:
            continue
        prior_lo_sweep, prior_hi_sweep = sw_lo_bar, sw_hi_bar
        # 4H FVGs from completed 4H bars
        p4 = pos4[j]
        if p4 >= 3 and p4 != last4:
            last4 = p4
            if H4l[p4] > H4h[p4 - 2]:
                add_zone(H4l[p4], H4h[p4 - 2], 1, "4H", j)
            if H4h[p4] < H4l[p4 - 2]:
                add_zone(H4l[p4 - 2], H4h[p4], -1, "4H", j)
        if l[j] > h[j - 2]:
            add_zone(l[j], h[j - 2], 1, "FVG", j)
        if h[j] < l[j - 2]:
            add_zone(l[j - 2], h[j], -1, "FVG", j)
        if not np.isnan(ph[j]):
            last_ph = ph[j]
            pivot(phL, eqh, ph[j], j, True)
        if not np.isnan(pl[j]):
            last_pl = pl[j]
            pivot(plL, eql, pl[j], j, False)
        brk, lvl = 0, np.nan
        if not np.isnan(last_ph) and c[j] > last_ph:
            brk, lvl, struct, last_ph = 1, last_ph, 1, np.nan
            for k in range(1, ob_lookback + 1):
                if c[j - k] < o[j - k]:
                    add_zone(h[j - k], l[j - k], 1, "OB", j)
                    break
        elif not np.isnan(last_pl) and c[j] < last_pl:
            brk, lvl, struct, last_pl = -1, last_pl, -1, np.nan
            for k in range(1, ob_lookback + 1):
                if c[j - k] > o[j - k]:
                    add_zone(h[j - k], l[j - k], -1, "OB", j)
                    break
        for pools, upper in ((eqh, True), (eql, False)):
            for p in list(pools):
                if (upper and h[j] > p) or (not upper and l[j] < p):
                    pools.remove(p)
                    if upper:
                        sw_hi_bar = j
                    else:
                        sw_lo_bar = j
        for z in list(zones):
            if z["born"] < j:
                if z["state"] <= 1 or z["state"] == 3:
                    touch = (l[j] <= z["top"] and l[j - 1] > z["top"]) if z["dir"] == 1 else (h[j] >= z["bot"] and h[j - 1] < z["bot"])
                    if touch:
                        z["touches"] += 1
                        if z["state"] == 0:
                            z["state"] = 1
                    if z["state"] <= 1 and (l[j] <= z["bot"] if z["dir"] == 1 else h[j] >= z["top"]):
                        z["state"] = 2
                elif z["state"] == 2:
                    inv = (c[j - 1] < z["bot"] and h[j] >= z["bot"]) if z["dir"] == 1 else (c[j - 1] > z["top"] and l[j] <= z["top"])
                    if inv:
                        z["dir"], z["state"], z["touches"] = -z["dir"], 3, 0
                    elif j - z["born"] > archive:
                        z["state"] = 4
                if z["state"] == 3 and z["touches"] > max_touch:
                    z["state"] = 4
            if z["state"] <= 1 and (l[j] <= z["bot"] if z["dir"] == 1 else h[j] >= z["top"]):
                z["state"] = 2
            if z["state"] == 4:
                zones.remove(z)
        below = sorted(eql + [z["top"] for z in zones if z["kind"] == "FVG" and z["state"] == 0 and z["dir"] == 1])
        above = sorted(eqh + [z["bot"] for z in zones if z["kind"] == "FVG" and z["state"] == 0 and z["dir"] == -1])
        reach = route_reach * a[j]
        for z in zones:
            if z["dir"] == 1:
                e = z["bot"]
                z["route"] = sum(1 for v in below if e - reach < v < e)
            else:
                e = z["top"]
                z["route"] = sum(1 for v in above if e < v < e + reach)
        if brk == 0 or pending is not None or trade is not None:
            continue
        station = None
        for z in zones:
            if z["dir"] == brk and eligible(z, j):
                dist = max(lvl - z["top"], z["bot"] - lvl, 0)
                if dist <= anchor_pts:
                    swb = prior_lo_sweep if brk == 1 else prior_hi_sweep
                    swept = 1 <= j - swb <= sweep_win
                    regime_ok = adx[j] > adx_hi or adx[j] < adx_lo or z["touches"] <= 1
                    if swept and regime_ok and z["route"] <= route_max:
                        station = z
                        break
        if station is None:
            continue
        # target: "Structure + pools (far)" — farthest objective within 8 ATR
        reach_t = dest_atr * a[j]
        tgt = np.nan
        cands = [p for p in (eqh if brk == 1 else eql)] + [lv for lv, _ in (phL if brk == 1 else plL)]
        for lv in cands:
            dist = brk * (lv - c[j])
            if 0 < dist <= reach_t and (np.isnan(tgt) or brk * lv > brk * tgt):
                tgt = lv
        if np.isnan(tgt):
            for z in zones:
                lv = z["bot"] if brk == 1 else z["top"]
                dist = brk * (lv - c[j])
                if eligible(z, j) and 0 < dist <= reach_t and (np.isnan(tgt) or brk * lv > brk * tgt):
                    tgt = lv
        if np.isnan(tgt):
            continue
        stop = win_lo[j] - tight_pad * a[j] if brk == 1 else win_hi[j] + tight_pad * a[j]
        pending = {"dir": brk, "stop": stop, "target": tgt, "atr": a[j], "born": j}
    return pd.DataFrame(trades)


# ====================================================================== regime tags (known at the signal bar)


def regime_tags(df: pd.DataFrame, bars: np.ndarray) -> pd.DataFrame:
    """Context for each signal: daily trend (prev completed day vs EMA50), 20-day return, volatility regime,
    UTC session, year."""
    idx = df.index
    dly = df["close"].resample("1D").last().dropna()
    ema50 = dly.ewm(span=50, adjust=False).mean()
    trend = np.sign(dly - ema50).shift(1)
    ret20 = (dly / dly.shift(20) - 1).shift(1)
    rng = (df["high"].resample("1D").max() - df["low"].resample("1D").min()).dropna()
    vol_rank = rng.rolling(250, min_periods=60).rank(pct=True).shift(1)
    t = idx[bars]
    day = t.normalize()
    hr = t.hour
    sess = np.select([hr < 7, hr < 12, hr < 17], ["ASIA", "LONDON", "NY"], "LATE")
    return pd.DataFrame({"t": t, "year": t.year, "daily_trend": trend.reindex(day).to_numpy(),
                         "ret20": ret20.reindex(day).to_numpy(), "vol_rank": vol_rank.reindex(day).to_numpy(),
                         "session": sess})
