"""Bar-by-bar 'watch' of how price reacts to Station zones (exploratory, DEVELOP 2012-2020 only).

For every zone and every touch (price entering the zone from the outside) record:
  touch_no, depth (deepest penetration as a fraction of zone height before price leaves the zone or breaks it),
  outcome: REACT (left through the near side) or BREAK (traded through the far edge) or STILL (inside after 16 bars),
  bounce_atr (max excursion beyond the near edge, in ATR, within 16 bars after the touch, before any break),
  bars_in_zone, and context: zone kind, size_atr, age_bars, 4H alignment, session, approach speed.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from tvie.detectors.core import atr as atr_fn


def watch(df: pd.DataFrame, zones: pd.DataFrame, horizon=16, max_age=400, end=None) -> pd.DataFrame:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    a = atr_fn(df, 14)
    n = len(c)
    hr = df.index.hour.to_numpy()
    rows = []
    for z in zones.itertuples():
        d, top, bot, size = z.dir, z.top, z.bot, z.top - z.bot
        near, far = (top, bot) if d == 1 else (bot, top)
        j, touch_no = z.born + 1, 0
        stop_j = min(n - 1, z.born + max_age)
        while j < stop_j:
            outside_prev = (l[j - 1] > top) if d == 1 else (h[j - 1] < bot)
            entered = (l[j] <= top) if d == 1 else (h[j] >= bot)
            if not (outside_prev and entered):
                j += 1
                continue
            touch_no += 1
            k_end = min(n - 1, j + horizon)
            deepest, outcome, k_out, bounce = 0.0, "STILL", k_end, 0.0
            for k in range(j, k_end + 1):
                pen = ((top - l[k]) if d == 1 else (h[k] - bot)) / size
                deepest = max(deepest, min(pen, 1.0))
                if (d == 1 and c[k] < bot) or (d == -1 and c[k] > top):
                    outcome, k_out = "BREAK", k
                    break
                if k > j and ((d == 1 and l[k] > top) or (d == -1 and h[k] < bot)):
                    outcome = "REACT" if outcome == "STILL" else outcome
                ex = ((h[k] - top) if d == 1 else (bot - l[k])) / a[j] if np.isfinite(a[j]) and a[j] > 0 else 0
                bounce = max(bounce, ex)
            if outcome == "STILL" and bounce > 0:
                outcome = "REACT"
            approach = (c[j - 1] - c[max(0, j - 7)]) * -d / a[j] if np.isfinite(a[j]) and a[j] > 0 else np.nan
            rows.append({"zone": z.id, "kind": z.kind, "dir": d, "size_atr": z.size_atr, "score": z.score,
                         "touch_no": touch_no, "age": j - z.born, "t": df.index[j], "hour": hr[j],
                         "depth": deepest, "outcome": outcome, "bounce_atr": bounce, "approach_atr": approach,
                         "aligned4h": getattr(z, "aligned4h", np.nan)})
            if outcome == "BREAK":
                break
            j = k_out + 1 if outcome == "BREAK" else j + 1
            # skip bars still inside the zone (a new touch needs price to leave first)
            while j < stop_j and ((d == 1 and l[j - 1] <= top) or (d == -1 and h[j - 1] >= bot)):
                j += 1
    out = pd.DataFrame(rows)
    if end is not None and len(out):
        out = out[out.t < end]
    return out
