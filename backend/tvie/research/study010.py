"""Study 010 — 4H station location x 15m station trigger. Protocol: docs/studies/STUDY_010_PROTOCOL.md."""
from __future__ import annotations

import numpy as np
import pandas as pd

from tvie.detectors.core import atr as atr_fn
from tvie.market.store import resample
from tvie.models.station_zones import station_zones
from tvie.research.study002 import load
from tvie.research.study009 import _sim, summary

COST, USD = 0.40, 10.0


def build():
    d15 = load("15m")[0]
    d4 = resample(d15, "4h")
    z4 = station_zones(d4, use_4h=False)
    z15 = station_zones(d15, use_4h=True)
    z4["t_known"] = z4.t_born + pd.Timedelta(hours=4)
    return d15, z4, z15


def signals(d15, z4, z15):
    st = z15[(z15.score >= 3) & (z15.first_touch >= 0)].copy()
    rows = []
    z4s = z4[z4.score >= 3]
    for z in st.itertuples():
        t = d15.index[z.first_touch]
        act = z4s[(z4s.t_known <= t) & (z4s.t_break.isna() | (z4s.t_break > t)) &
                  (np.minimum(z4s.top, z.top) - np.maximum(z4s.bot, z.bot) > 0)]
        same, opp = (act.dir == z.dir).any(), (act.dir == -z.dir).any()
        grp = "A_nested_same" if same else ("C_inside_opposite" if opp else "B_no_4h")
        rows.append({"bar": z.first_touch, "t": t, "dir": z.dir, "top": z.top, "bot": z.bot, "group": grp})
    return pd.DataFrame(rows).sort_values("bar").reset_index(drop=True)


def trades(d15, sig, variant="2R"):
    o, h, l, c = (d15[k].to_numpy() for k in ("open", "high", "low", "close"))
    a = atr_fn(d15, 14)
    n = len(c)
    out = []
    for g, s in sig.groupby("group"):
        busy = -1
        for r in s.itertuples():
            j = r.bar + 1
            if j >= n - 1 or r.bar <= busy or not np.isfinite(a[r.bar]):
                continue
            d, e = r.dir, o[j]
            if variant == "2R":
                stop = (r.bot - 0.5 * a[r.bar]) if d == 1 else (r.top + 0.5 * a[r.bar])
                risk = (e - stop) * d
                if risk <= 0:
                    continue
                tgt = e + d * 2 * risk
            else:
                risk, stop, tgt = 10.0, e - d * 10.0, e + d * 15.0
            xb, xp, oc = _sim(o, h, l, c, d, j, e, stop, tgt, min(n - 1, j + 64), False)
            pts = (xp - e) * d - COST
            out.append({"group": g, "t": d15.index[r.bar], "x": d15.index[xb], "dir": d, "r": pts / risk, "pts": pts, "outcome": oc})
            busy = xb
    return pd.DataFrame(out)
