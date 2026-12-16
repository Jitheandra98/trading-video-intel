"""U8 — news-time features. Events come from data/news/events.csv (date, time_et, kind, source).

Seeded automatically with US non-farm payrolls (NFP) by the usual rule — first Friday of the month, 08:30 New York — and
marked source="approx_rule": the real release is occasionally moved (holidays, shutdowns), so results using it are
approximate. CPI and FOMC are NOT generated: their dates follow no simple rule, so they must be added from an official
calendar (one row per event) before they are used. No date is ever guessed for them.
Filter: {"feature": "news", "op": "in" | "neq", "value": ["NFP"], "params": {"before_min": 30, "after_min": 90}}
  "in"  = the decision candle is within [event - before, event + after];  "neq" = it is not.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from tvie.config import get_settings


def _path() -> Path:
    return get_settings().path("news") / "events.csv"


def nfp_dates(start: int = 2012, end: int = 2027) -> pd.DataFrame:
    rows = []
    for y in range(start, end + 1):
        for m in range(1, 13):
            d = pd.Timestamp(y, m, 1)
            first_fri = d + pd.Timedelta(days=(4 - d.weekday()) % 7)
            rows.append({"date": first_fri.date().isoformat(), "time_et": "08:30", "kind": "NFP", "source": "approx_rule"})
    return pd.DataFrame(rows)


def events() -> pd.DataFrame:
    p = _path()
    if not p.exists():
        nfp_dates().to_csv(p, index=False)
    return pd.read_csv(p, dtype=str)


def event_times(kinds: list[str]) -> np.ndarray:
    ev = events()
    ev = ev[ev["kind"].isin(kinds)]
    ts = pd.to_datetime(ev["date"] + " " + ev["time_et"]).dt.tz_localize("America/New_York").dt.tz_convert("UTC")
    return np.sort(ts.dt.as_unit("ns").astype("int64").to_numpy())


def near_news(df: pd.DataFrame, kinds: list[str], before_min: int, after_min: int) -> np.ndarray:
    """True where the candle's OPEN is within [event - before, event + after]."""
    t = df.index.as_unit("ns").asi8
    e = event_times(kinds)
    if not len(e):
        return np.zeros(len(t), bool)
    k = np.searchsorted(e, t, side="left")
    nxt = e[np.minimum(k, len(e) - 1)]
    prv = e[np.maximum(k - 1, 0)]
    b, a = np.int64(before_min) * 60_000_000_000, np.int64(after_min) * 60_000_000_000
    return ((nxt - t) <= b) & (nxt >= t) | ((t - prv) <= a) & (t >= prv)
