"""THE STATION zone engine only (STA-2.2 defaults, ported from station_audit/core.pine) — no trading rules.

Produces a zone table per timeframe: birth (known) bar/time, top, bottom, direction, kind (FVG / OB / 4H),
size in ATR, station score at birth, first-touch bar, break bar (far edge traded = state 2), inversion bar.
All causal: a zone exists from its birth bar's close; touches/breaks are evaluated bar by bar as in the Pine code.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from tvie.detectors.core import atr as atr_fn
from tvie.models.owner_scripts import _pivots


def station_zones(df: pd.DataFrame, *, atr_len=14, ema_len=100, trend_lb=10, piv=3, fvg_min=2.0, zone_max=150.0,
                  size_law=1.0, ob_lookback=20, archive=400, max_zones=60, use_4h=True) -> pd.DataFrame:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    n = len(c)
    idx = df.index
    a = atr_fn(df, atr_len)
    ema = df["close"].ewm(span=ema_len, adjust=False).mean().to_numpy()
    trend = np.where(np.r_[np.full(trend_lb, np.nan), ema[trend_lb:] - ema[:-trend_lb]] > 0, 1, -1)
    ph, pl = _pivots(h, l, piv)
    if use_4h:
        k4 = idx.floor("4h")
        h4 = df.groupby(k4).agg(high=("high", "max"), low=("low", "min"))
        h4_close = (h4.index + pd.Timedelta(hours=4)).to_numpy()
        pos4 = np.searchsorted(h4_close, idx.to_numpy(), side="right") - 1
        H4h, H4l = h4.high.to_numpy(), h4.low.to_numpy()
    live: list[dict] = []
    allz: list[dict] = []
    last_ph = last_pl = np.nan
    last4 = -1

    def add(top, bot, d, kind, j):
        if not (fvg_min <= top - bot <= zone_max) or not np.isfinite(a[j]):
            return
        for z in live:
            if z["dir"] == d and z["state"] <= 1 and min(top, z["top"]) - max(bot, z["bot"]) > 0.5 * (top - bot):
                return
        size_atr = (top - bot) / a[j]
        score = (2 if size_atr >= size_law else 0) + (1 if kind == "OB" else 0) + 1 + (1 if d == trend[j] else 0)
        z = {"id": len(allz), "born": j, "t_born": idx[j], "top": top, "bot": bot, "dir": d, "kind": kind,
             "size_atr": size_atr, "score": score, "state": 0, "touches": 0, "first_touch": -1, "break": -1,
             "invert": -1, "dead": -1}
        live.append(z)
        allz.append(z)
        if len(live) > max_zones:
            old = live.pop(0)
            if old["dead"] < 0:
                old["dead"] = j

    for j in range(n):
        if j < 50 or not np.isfinite(a[j]):
            continue
        if use_4h:
            p4 = pos4[j]
            if p4 >= 3 and p4 != last4:
                last4 = p4
                if H4l[p4] > H4h[p4 - 2]:
                    add(H4l[p4], H4h[p4 - 2], 1, "4H", j)
                if H4h[p4] < H4l[p4 - 2]:
                    add(H4l[p4 - 2], H4h[p4], -1, "4H", j)
        if l[j] > h[j - 2]:
            add(l[j], h[j - 2], 1, "FVG", j)
        if h[j] < l[j - 2]:
            add(l[j - 2], h[j], -1, "FVG", j)
        if not np.isnan(ph[j]):
            last_ph = ph[j]
        if not np.isnan(pl[j]):
            last_pl = pl[j]
        if not np.isnan(last_ph) and c[j] > last_ph:
            last_ph = np.nan
            for k in range(1, ob_lookback + 1):
                if c[j - k] < o[j - k]:
                    add(h[j - k], l[j - k], 1, "OB", j)
                    break
        elif not np.isnan(last_pl) and c[j] < last_pl:
            last_pl = np.nan
            for k in range(1, ob_lookback + 1):
                if c[j - k] > o[j - k]:
                    add(h[j - k], l[j - k], -1, "OB", j)
                    break
        for z in list(live):
            if z["born"] >= j:
                continue
            if z["state"] <= 1 or z["state"] == 3:
                touch = (l[j] <= z["top"] < l[j - 1]) if z["dir"] == 1 else (h[j] >= z["bot"] > h[j - 1])
                if touch:
                    z["touches"] += 1
                    if z["first_touch"] < 0:
                        z["first_touch"] = j
                    if z["state"] == 0:
                        z["state"] = 1
                if z["state"] <= 1 and (l[j] <= z["bot"] if z["dir"] == 1 else h[j] >= z["top"]):
                    z["state"] = 2
                    z["break"] = j
            elif z["state"] == 2:
                inv = (c[j - 1] < z["bot"] and h[j] >= z["bot"]) if z["dir"] == 1 else (c[j - 1] > z["top"] and l[j] <= z["top"])
                if inv:
                    z["state"], z["invert"] = 3, j
                elif j - z["born"] > archive:
                    z["state"] = 4
            if z["state"] == 3 and z["touches"] > 1:
                z["state"] = 4
            if z["state"] == 4:
                z["dead"] = j
                live.remove(z)
    out = pd.DataFrame(allz)
    if len(out):
        for col in ("first_touch", "break", "invert", "dead"):
            out[f"t_{col}"] = [idx[v] if v >= 0 else pd.NaT for v in out[col]]
    return out
