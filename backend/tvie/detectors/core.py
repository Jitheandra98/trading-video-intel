"""Deterministic market-structure detectors on OHLCV.

Every detector is a pure function of the bar DataFrame (UTC index; open/high/low/close).
Every event carries:
  bar        – index of the bar the event refers to
  known_bar  – first bar at whose CLOSE the event is knowable (no lookahead)
Definitions are versioned (DETECTOR_VERSION) and documented in docs/BACKTESTING.md.
Video interpretation never feeds into these functions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

DETECTOR_VERSION = "1.0.0"

# Session windows in America/New_York local time (start inclusive, end exclusive), hours as floats.
SESSIONS_ET = {
    "asia": (19.0, 24.0),
    "london": (2.0, 5.0),
    "ny_am": (7.0, 11.0),
    "ny_pm": (13.5, 16.0),
}
TRADING_DAY_START_ET = 18.0   # futures/FX convention: new trading day at 18:00 ET


@dataclass
class MEvent:
    kind: str
    bar: int
    known_bar: int
    direction: str | None = None   # bullish|bearish|BUY_SIDE|SELL_SIDE
    attrs: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------------ basics


def atr(df: pd.DataFrame, n: int = 14) -> np.ndarray:
    h, l, c = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    out = np.empty_like(tr)
    out[0] = tr[0]
    alpha = 1.0 / n
    for i in range(1, len(tr)):  # Wilder RMA
        out[i] = out[i - 1] + alpha * (tr[i] - out[i - 1])
    out[: min(n, len(out))] = np.nan  # warm-up
    return out


def et_hours(df: pd.DataFrame) -> tuple[np.ndarray, pd.DatetimeIndex]:
    et = df.index.tz_convert("America/New_York")
    return (et.hour + et.minute / 60.0).to_numpy(), et


def session_labels(df: pd.DataFrame) -> np.ndarray:
    hrs, _ = et_hours(df)
    lab = np.array(["none"] * len(df), dtype=object)
    for name, (a, b) in SESSIONS_ET.items():
        lab[(hrs >= a) & (hrs < b)] = name
    return lab


def trading_day_ids(df: pd.DataFrame) -> np.ndarray:
    hrs, et = et_hours(df)
    d = et.normalize().tz_localize(None)
    d = d + pd.to_timedelta((hrs >= TRADING_DAY_START_ET).astype(int), unit="D")
    return d.to_numpy()


# ------------------------------------------------------------------ swings


def swings(df: pd.DataFrame, left: int = 3, right: int = 3) -> list[MEvent]:
    """Fractal pivots. A pivot at bar i is knowable at bar i+right."""
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    n = len(df)
    out: list[MEvent] = []
    for i in range(left, n - right):
        hw = h[i - left:i + right + 1]
        lw = l[i - left:i + right + 1]
        if h[i] == hw.max() and (hw[:left] < h[i]).all():
            out.append(MEvent("swing_high", i, i + right, None, {"price": float(h[i])}))
        if l[i] == lw.min() and (lw[:left] > l[i]).all():
            out.append(MEvent("swing_low", i, i + right, None, {"price": float(l[i])}))
    return out


# ------------------------------------------------------------------ displacement / FVG


def displacements(df: pd.DataFrame, a: np.ndarray, min_atr: float = 1.2, min_body_frac: float = 0.6) -> list[MEvent]:
    """Single-bar displacement: |body| >= min_atr * ATR(previous bar) and body >= min_body_frac of range."""
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    out = []
    for i in range(1, len(df)):
        ref = a[i - 1]
        if not np.isfinite(ref) or ref <= 0:
            continue
        body = c[i] - o[i]
        rng = h[i] - l[i]
        if rng <= 0 or abs(body) < min_atr * ref or abs(body) / rng < min_body_frac:
            continue
        out.append(MEvent("displacement", i, i, "bullish" if body > 0 else "bearish",
                          {"body_atr": round(abs(body) / ref, 3), "range_atr": round(rng / ref, 3),
                           "body_frac": round(abs(body) / rng, 3)}))
    return out


def fvgs(df: pd.DataFrame, a: np.ndarray, min_atr: float = 0.0) -> list[MEvent]:
    """3-candle fair value gap, created at bar i (middle candle i-1).

    bullish: low[i] > high[i-2]   zone = [high[i-2], low[i]]
    bearish: high[i] < low[i-2]   zone = [high[i], low[i-2]]
    """
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    out = []
    for i in range(2, len(df)):
        ref = a[i - 1] if np.isfinite(a[i - 1]) else np.nan
        if l[i] > h[i - 2]:
            size = l[i] - h[i - 2]
            if not np.isfinite(ref) or size >= min_atr * ref:
                out.append(MEvent("fvg_created", i, i, "bullish", {"top": float(l[i]), "bottom": float(h[i - 2]),
                                                                    "size_atr": round(size / ref, 3) if np.isfinite(ref) else None}))
        elif h[i] < l[i - 2]:
            size = l[i - 2] - h[i]
            if not np.isfinite(ref) or size >= min_atr * ref:
                out.append(MEvent("fvg_created", i, i, "bearish", {"top": float(l[i - 2]), "bottom": float(h[i]),
                                                                    "size_atr": round(size / ref, 3) if np.isfinite(ref) else None}))
    return out


def first_touch(df: pd.DataFrame, fvg: MEvent, start: int, end: int) -> int | None:
    """First bar in [start, end] that trades back into the FVG (bullish: low <= top; bearish: high >= bottom)."""
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    for j in range(start, min(end, len(df) - 1) + 1):
        if fvg.direction == "bullish" and l[j] <= fvg.attrs["top"]:
            return j
        if fvg.direction == "bearish" and h[j] >= fvg.attrs["bottom"]:
            return j
    return None


# ------------------------------------------------------------------ structure: BOS / CHoCH


def structure_breaks(df: pd.DataFrame, sw: list[MEvent]) -> list[MEvent]:
    """Close beyond the most recent confirmed swing. CHoCH if it reverses the prevailing structure, else BOS."""
    c = df["close"].to_numpy()
    by_known: dict[int, list[MEvent]] = {}
    for s in sw:
        by_known.setdefault(s.known_bar, []).append(s)
    last_hi: MEvent | None = None
    last_lo: MEvent | None = None
    hi_broken = lo_broken = True
    trend = 0
    out = []
    for i in range(len(df)):
        for s in by_known.get(i, []):  # swings become usable at their known bar
            if s.kind == "swing_high":
                last_hi, hi_broken = s, False
            else:
                last_lo, lo_broken = s, False
        if last_hi is not None and not hi_broken and c[i] > last_hi.attrs["price"] and i > last_hi.known_bar - 1:
            kind = "choch" if trend == -1 else "bos"
            out.append(MEvent(kind, i, i, "bullish", {"level": last_hi.attrs["price"], "swing_bar": last_hi.bar}))
            trend, hi_broken = 1, True
        if last_lo is not None and not lo_broken and c[i] < last_lo.attrs["price"]:
            kind = "choch" if trend == 1 else "bos"
            out.append(MEvent(kind, i, i, "bearish", {"level": last_lo.attrs["price"], "swing_bar": last_lo.bar}))
            trend, lo_broken = -1, True
    return out


# ------------------------------------------------------------------ liquidity pools & sweeps


@dataclass
class Pool:
    side: str          # BUY_SIDE (highs) | SELL_SIDE (lows)
    level: float
    kind: str          # swing|equal|pdh|pdl|pwh|pwl|asia|prev_session
    available_from: int
    expires: int       # last bar at which the pool is considered (inclusive)
    origin_bar: int


def _period_pools(df: pd.DataFrame, groups: np.ndarray, kind_hi: str, kind_lo: str, mask: np.ndarray | None = None,
                  valid_bars: int | None = None) -> list[Pool]:
    """High/low of each completed group (day/week/session), available from the first bar after it ends
    and valid until the next group completes (or valid_bars)."""
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    n = len(df)
    pools: list[Pool] = []
    idx = np.arange(n)
    sel = idx if mask is None else idx[mask]
    if not len(sel):
        return pools
    g = groups[sel]
    change = np.r_[True, g[1:] != g[:-1]]
    starts = np.flatnonzero(change)
    ends = np.r_[starts[1:], len(sel)]
    blocks = [(sel[s:e]) for s, e in zip(starts, ends)]
    for k, b in enumerate(blocks[:-1]):
        avail = int(b[-1]) + 1
        nxt_end = int(blocks[k + 1][-1])
        exp = nxt_end if valid_bars is None else min(n - 1, avail + valid_bars)
        pools.append(Pool("BUY_SIDE", float(h[b].max()), kind_hi, avail, exp, int(b[np.argmax(h[b])])))
        pools.append(Pool("SELL_SIDE", float(l[b].min()), kind_lo, avail, exp, int(b[np.argmin(l[b])])))
    return pools


def liquidity_pools(df: pd.DataFrame, sw: list[MEvent], a: np.ndarray, *, lookback: int = 20,
                    equal_tol_atr: float = 0.1) -> list[Pool]:
    n = len(df)
    pools: list[Pool] = []
    for s in sw:  # swing pools
        side = "BUY_SIDE" if s.kind == "swing_high" else "SELL_SIDE"
        pools.append(Pool(side, s.attrs["price"], "swing", s.known_bar + 1, min(n - 1, s.bar + lookback * 3), s.bar))
    for kind, side in (("swing_high", "BUY_SIDE"), ("swing_low", "SELL_SIDE")):  # equal highs/lows
        xs = [s for s in sw if s.kind == kind]
        for j in range(1, len(xs)):
            b = xs[j]
            ref = a[b.known_bar] if b.known_bar < n and np.isfinite(a[b.known_bar]) else np.nan
            if not np.isfinite(ref):
                continue
            for k in range(j - 1, max(-1, j - 4), -1):
                p = xs[k]
                if b.bar - p.bar > lookback * 3:
                    break
                if abs(b.attrs["price"] - p.attrs["price"]) <= equal_tol_atr * ref:
                    lvl = max(b.attrs["price"], p.attrs["price"]) if side == "BUY_SIDE" else min(b.attrs["price"], p.attrs["price"])
                    pools.append(Pool(side, lvl, "equal", b.known_bar + 1, min(n - 1, b.bar + lookback * 3), b.bar))
                    break
    days = trading_day_ids(df)
    pools += _period_pools(df, days, "pdh", "pdl")
    weeks = pd.DatetimeIndex(days).to_period("W-SAT").astype(str).to_numpy()  # weeks Sun..Sat of trading days
    pools += _period_pools(df, weeks, "pwh", "pwl")
    sess = session_labels(df)
    asia_mask = sess == "asia"
    # asia range of each trading day, valid for the rest of that trading day
    asia_groups = days.astype("datetime64[D]").astype(str)
    for p in _period_pools(df, asia_groups, "asia", "asia", mask=asia_mask):
        # expire at end of the trading day the asia session belongs to
        d = days[p.available_from - 1]
        same = np.flatnonzero(days == d)
        p.expires = int(same[-1]) if len(same) else p.expires
        pools.append(p)
    # previous session (any named session), valid until the next named session ends
    sess_ids = np.array([f"{d}_{s}" for d, s in zip(asia_groups, sess)], dtype=object)
    pools += _period_pools(df, sess_ids, "prev_session", "prev_session", mask=sess != "none")
    return pools


def sweeps(df: pd.DataFrame, pools: list[Pool]) -> list[MEvent]:
    """Sweep = wick through an active pool level and CLOSE back on the original side in the same bar.
    A close through the level is a break (pool consumed, no sweep). Each pool is used at most once."""
    h, l, c = (df[k].to_numpy() for k in ("high", "low", "close"))
    n = len(df)
    by_start: dict[int, list[int]] = {}
    for k, p in enumerate(pools):
        if p.available_from < n:
            by_start.setdefault(p.available_from, []).append(k)
    active: set[int] = set()
    out: list[MEvent] = []
    for i in range(n):
        active.update(by_start.get(i, []))
        if not active:
            continue
        hits_bs, hits_ss, done = [], [], []
        for k in active:
            p = pools[k]
            if i > p.expires:
                done.append(k)
                continue
            if p.side == "BUY_SIDE" and h[i] > p.level:
                done.append(k)
                if c[i] < p.level:
                    hits_bs.append(p)
            elif p.side == "SELL_SIDE" and l[i] < p.level:
                done.append(k)
                if c[i] > p.level:
                    hits_ss.append(p)
        active.difference_update(done)
        for side, hits, extreme in (("BUY_SIDE", hits_bs, float(h[i])), ("SELL_SIDE", hits_ss, float(l[i]))):
            if hits:
                kinds = sorted({p.kind for p in hits})
                lvl = max(p.level for p in hits) if side == "BUY_SIDE" else min(p.level for p in hits)
                out.append(MEvent("sweep", i, i, side, {"pools": kinds, "level": lvl, "extreme": extreme,
                                                         "n_pools": len(hits)}))
    return out


# ------------------------------------------------------------------ higher-timeframe trend


def htf_trend(df: pd.DataFrame, tf_mult: int = 12, ema: int = 50) -> np.ndarray:
    """'bullish'/'bearish'/'none' per base bar using only COMPLETED higher-timeframe bars.

    HTF bars are built by grouping ``tf_mult`` base bars by time (base spacing * tf_mult);
    trend = HTF close above/below its EMA. A base bar sees the HTF bar that closed at or before
    the base bar's own close.
    """
    if len(df) < 3:
        return np.array(["none"] * len(df), dtype=object)
    spacing = df.index.to_series().diff().median()
    rule = spacing * tf_mult
    from tvie.market.store import resample

    htf = resample(df, rule)
    e = htf["close"].ewm(span=ema, adjust=False, min_periods=ema).mean()
    state = np.where(e.isna(), "none", np.where(htf["close"] > e, "bullish", "bearish"))
    htf_close_time = htf.index + rule
    base_close_time = df.index + spacing
    pos = np.searchsorted(htf_close_time.to_numpy(), base_close_time.to_numpy(), side="right") - 1
    out = np.array(["none"] * len(df), dtype=object)
    ok = pos >= 0
    out[ok] = state[pos[ok]]
    return out


# ------------------------------------------------------------------ bundle


@dataclass
class FeatureSet:
    atr: np.ndarray
    swings: list[MEvent]
    pools: list[Pool]
    sweeps: list[MEvent]
    displacements: list[MEvent]
    fvgs: list[MEvent]
    structure: list[MEvent]
    session: np.ndarray
    weekday: np.ndarray
    _htf_cache: dict = field(default_factory=dict)
    _zone_cache: dict = field(default_factory=dict)

    def zone(self, kind: str, df: pd.DataFrame):
        """Lazily computed zone / state detectors (tvie.detectors.zones), cached per FeatureSet."""
        if kind not in self._zone_cache:
            from tvie.detectors import zones

            self._zone_cache[kind] = zones.compute(kind, df, self)
        return self._zone_cache[kind]

    def htf(self, df: pd.DataFrame, tf_mult: int, ema: int) -> np.ndarray:
        key = (tf_mult, ema)
        if key not in self._htf_cache:
            self._htf_cache[key] = htf_trend(df, tf_mult, ema)
        return self._htf_cache[key]


def compute_features(df: pd.DataFrame, *, atr_period: int = 14, swing_left: int = 3, swing_right: int = 3,
                     displacement_min_atr: float = 0.0, pool_lookback: int = 20) -> FeatureSet:
    """Compute all base detectors once. Thresholds (e.g. displacement size) are applied later by the
    engine, so parameter sweeps do not recompute detectors."""
    a = atr(df, atr_period)
    sw = swings(df, swing_left, swing_right)
    pools = liquidity_pools(df, sw, a, lookback=pool_lookback)
    return FeatureSet(
        atr=a, swings=sw, pools=pools, sweeps=sweeps(df, pools),
        displacements=displacements(df, a, min_atr=displacement_min_atr, min_body_frac=0.0),
        fvgs=fvgs(df, a, 0.0), structure=structure_breaks(df, sw), session=session_labels(df),
        weekday=df.index.tz_convert("America/New_York").weekday.to_numpy(),
    )
