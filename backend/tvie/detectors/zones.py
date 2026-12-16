"""Zone and state-change detectors that unblock source concepts (order block, breaker, IFVG, CISD, rejection,
breakaway gap, suspension block). Definitions v1 — each is ONE common reading of a loosely defined concept; the
generator records the definition as an assumption on every hypothesis that uses it.

All detectors are causal: an event's ``known_bar`` is the first bar at whose close every input was observable.
Zone events carry ``top``/``bottom`` and the direction a trader would trade FROM the zone.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from tvie.detectors.core import MEvent, first_touch

ZONE_VERSION = "1.1.0"   # 1.1.0: level_test, structure_state, dealing_range (operationalizer v4)

DEFINITIONS = {
    "ob_created": "order block = full range of the last opposite-colour candle within 5 bars before a displacement "
                  "candle (body >= 1.2 ATR, >= 60% of range); known at the displacement bar",
    "breaker_created": "breaker = an order block later closed through its far edge (within 200 bars); flips to the "
                       "opposite direction, known at the break bar",
    "ifvg_created": "inversion FVG = an FVG later closed through its far edge (within 200 bars); flips direction",
    "cisd": "CISD = close beyond the OPEN of the first candle of the preceding run of >= 2 opposite candles "
            "(within 10 bars of the run's end)",
    "rejection": "rejection = candle making a 10-bar extreme whose wick on that side is >= 60% of a >= 1 ATR range; "
                 "zone = the wick (rejection block)",
    "breakaway_gap": "breakaway gap = FVG not traded back into during the next 10 bars; known 10 bars after creation",
    "suspension_block": "suspension block = candle whose body is separated from the bodies of both neighbours by "
                        "gaps (volume imbalances) in the move's direction; zone = its body; known at the next bar",
    "reversal": "reversal (confirmation) = change of character (first close beyond the last swing against the "
                "prevailing structure)",
    "ote": "OTE entry = limit at the 70.5% retracement of the leg from the anchor bar's extreme to the most extreme "
           "price before the last confirmation; stop beyond the leg origin",
    "leg_retrace": "retracement entry without a named zone = limit at the 50% retracement of that leg",
    "range_regime": "range context = the last 20 bars span <= 4 ATR",
    "level_test": "support / resistance = an active liquidity level (prior swing high/low, equal highs/lows, previous day/"
                  "week high/low, Asia or previous-session high/low). HOLD = price trades to within 0.1 ATR of the level "
                  "(or wicks through it) and the bar CLOSES back on the level's side; BREAK = the first close through it. "
                  "Each level is used once",
    "structure_state": "market structure = the last two confirmed swing highs and swing lows (3-bar fractals) known at "
                       "the bar: HH = the last swing high is above the one before, HL / LH / LL likewise",
    "dealing_range": "premium / discount = where the close sits in the high-low range of the last 96 bars: discount = "
                     "lower half, premium = upper half, equilibrium = the middle 40-60 %",
}


def _ohlc(df: pd.DataFrame):
    return (df[k].to_numpy() for k in ("open", "high", "low", "close"))


def _flip_through(df: pd.DataFrame, zones: list[MEvent], kind: str, max_bars: int = 200) -> list[MEvent]:
    """Zones closed through their far edge become opposite-direction zones (breaker / IFVG)."""
    c = df["close"].to_numpy()
    n = len(c)
    out = []
    for z in zones:
        s, e = z.known_bar + 1, min(n, z.known_bar + 1 + max_bars)
        if s >= e:
            continue
        seg = c[s:e]
        hit = seg < z.attrs["bottom"] if z.direction == "bullish" else seg > z.attrs["top"]
        if hit.any():
            k = s + int(np.argmax(hit))
            out.append(MEvent(kind, z.bar, k, "bearish" if z.direction == "bullish" else "bullish",
                              {"top": z.attrs["top"], "bottom": z.attrs["bottom"], "source_bar": z.bar}))
    return out


def order_blocks(df: pd.DataFrame, displacements: list[MEvent], min_atr: float = 1.2, min_body_frac: float = 0.6) -> list[MEvent]:
    o, h, l, c = _ohlc(df)
    out, used = [], set()
    for d in displacements:
        if d.attrs["body_atr"] < min_atr or d.attrs.get("body_frac", 1) < min_body_frac:
            continue
        i = d.bar
        for j in range(i - 1, max(-1, i - 6), -1):
            opposite = c[j] < o[j] if d.direction == "bullish" else c[j] > o[j]
            if opposite:
                if (j, d.direction) not in used:
                    used.add((j, d.direction))
                    out.append(MEvent("ob_created", j, i, d.direction, {"top": float(h[j]), "bottom": float(l[j])}))
                break
    return out


def cisd(df: pd.DataFrame, min_run: int = 2, within: int = 10) -> list[MEvent]:
    o, _, _, c = _ohlc(df)
    out = []
    for direction, opp in (("bullish", lambda j: c[j] < o[j]), ("bearish", lambda j: c[j] > o[j])):
        j, n = 0, len(c)
        while j < n:
            if not opp(j):
                j += 1
                continue
            start = j
            while j < n and opp(j):
                j += 1
            if j - start < min_run:
                continue
            level = o[start]
            for k in range(j, min(n, j + within)):
                if (direction == "bullish" and c[k] > level) or (direction == "bearish" and c[k] < level):
                    out.append(MEvent("cisd", k, k, direction, {"level": float(level), "run_start": start}))
                    break
    return sorted(out, key=lambda e: e.known_bar)


def rejections(df: pd.DataFrame, a: np.ndarray, lookback: int = 10, wick_frac: float = 0.6, min_range_atr: float = 1.0) -> list[MEvent]:
    o, h, l, c = _ohlc(df)
    out = []
    lo_min = pd.Series(l).shift(1).rolling(lookback).min().to_numpy()
    hi_max = pd.Series(h).shift(1).rolling(lookback).max().to_numpy()
    for i in range(lookback + 1, len(c)):
        rng = h[i] - l[i]
        if not np.isfinite(a[i - 1]) or rng < min_range_atr * a[i - 1] or rng <= 0:
            continue
        lower, upper = min(o[i], c[i]) - l[i], h[i] - max(o[i], c[i])
        if l[i] < lo_min[i] and lower >= wick_frac * rng:
            out.append(MEvent("rejection", i, i, "bullish", {"top": float(min(o[i], c[i])), "bottom": float(l[i])}))
        elif h[i] > hi_max[i] and upper >= wick_frac * rng:
            out.append(MEvent("rejection", i, i, "bearish", {"top": float(h[i]), "bottom": float(max(o[i], c[i]))}))
    return out


def breakaway_gaps(df: pd.DataFrame, fvgs: list[MEvent], hold: int = 10) -> list[MEvent]:
    n = len(df)
    out = []
    for f in fvgs:
        kb = f.known_bar + hold
        if kb >= n:
            continue
        if first_touch(df, f, f.known_bar + 1, kb) is None:
            out.append(MEvent("breakaway_gap", f.bar, kb, f.direction, dict(f.attrs)))
    return out


def suspension_blocks(df: pd.DataFrame) -> list[MEvent]:
    o, _, _, c = _ohlc(df)
    lo, hi = np.minimum(o, c), np.maximum(o, c)
    out = []
    for i in range(1, len(c) - 1):
        if lo[i] > hi[i - 1] and lo[i + 1] > hi[i]:
            out.append(MEvent("suspension_block", i, i + 1, "bullish", {"top": float(hi[i]), "bottom": float(lo[i])}))
        elif hi[i] < lo[i - 1] and hi[i + 1] < lo[i]:
            out.append(MEvent("suspension_block", i, i + 1, "bearish", {"top": float(hi[i]), "bottom": float(lo[i])}))
    return out


def range_regime(df: pd.DataFrame, a: np.ndarray, window: int = 20, max_atr: float = 4.0) -> np.ndarray:
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    span = pd.Series(h).rolling(window).max().to_numpy() - pd.Series(l).rolling(window).min().to_numpy()
    return np.where(np.isfinite(span) & np.isfinite(a), span <= max_atr * a, False)


def level_tests(df: pd.DataFrame, pools, a: np.ndarray, tol_atr: float = 0.1) -> list[MEvent]:
    """Support/resistance HOLD and BREAK events on active liquidity levels (causal: known at the bar's close).
    A SELL_SIDE level (a low) held = bullish event; broken (close below) = bearish event. BUY_SIDE mirrored."""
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
        if not active or not np.isfinite(a[i]):
            continue
        tol = tol_atr * a[i]
        hold = {"bullish": [], "bearish": []}
        brk = {"bullish": [], "bearish": []}
        done = []
        for k in active:
            p = pools[k]
            if i > p.expires:
                done.append(k)
                continue
            if p.side == "SELL_SIDE":
                if c[i] < p.level:
                    brk["bearish"].append(p); done.append(k)
                elif l[i] <= p.level + tol:
                    hold["bullish"].append(p); done.append(k)
            else:
                if c[i] > p.level:
                    brk["bullish"].append(p); done.append(k)
                elif h[i] >= p.level - tol:
                    hold["bearish"].append(p); done.append(k)
        active.difference_update(done)
        for mode, grp in (("hold", hold), ("break", brk)):
            for d, hits in grp.items():
                if hits:
                    out.append(MEvent("level_test", i, i, d, {"mode": mode, "pools": sorted({p.kind for p in hits}),
                                                              "level": float(hits[0].level)}))
    return out


def structure_state(df: pd.DataFrame, swings: list[MEvent]) -> np.ndarray:
    """(n, 4) bools [HH, HL, LH, LL] from the last two swings of each side KNOWN at each bar."""
    n = len(df)
    out = np.zeros((n, 4), dtype=bool)
    his: list[float] = []
    los: list[float] = []
    evs = sorted(swings, key=lambda e: e.known_bar)
    j = 0
    for i in range(n):
        while j < len(evs) and evs[j].known_bar <= i:
            (his if evs[j].kind == "swing_high" else los).append(evs[j].attrs["price"])
            j += 1
        if len(his) >= 2:
            out[i, 0], out[i, 2] = his[-1] > his[-2], his[-1] < his[-2]
        if len(los) >= 2:
            out[i, 1], out[i, 3] = los[-1] > los[-2], los[-1] < los[-2]
    return out


def dealing_range(df: pd.DataFrame, window: int = 96) -> np.ndarray:
    """Position of the close in the high-low range of the last `window` bars (0 = low, 1 = high); NaN if flat."""
    h, l, c = (df[k].to_numpy() for k in ("high", "low", "close"))
    hi = pd.Series(h).rolling(window).max().to_numpy()
    lo = pd.Series(l).rolling(window).min().to_numpy()
    rng = hi - lo
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(rng > 0, (c - lo) / rng, np.nan)


def compute(kind: str, df: pd.DataFrame, fs) -> list[MEvent] | np.ndarray:
    if kind == "feel":                       # U5: market-feel name per candle (tvie.detectors.feel)
        from tvie.detectors.feel import feelings
        return feelings(df)
    if kind == "level_test":
        return level_tests(df, fs.pools, fs.atr)
    if kind == "structure_state":
        return structure_state(df, fs.swings)
    if kind == "dealing_range":
        return dealing_range(df)
    if kind == "ob_created":
        return order_blocks(df, fs.displacements)
    if kind == "breaker_created":
        return _flip_through(df, fs.zone("ob_created", df), "breaker_created")
    if kind == "ifvg_created":
        return _flip_through(df, fs.fvgs, "ifvg_created")
    if kind == "cisd":
        return cisd(df)
    if kind == "rejection":
        return rejections(df, fs.atr)
    if kind == "breakaway_gap":
        return breakaway_gaps(df, fs.fvgs)
    if kind == "suspension_block":
        return suspension_blocks(df)
    if kind == "range_regime":
        return range_regime(df, fs.atr)
    if kind == "et_minutes":
        et = df.index.tz_convert("America/New_York")
        return (et.hour * 60 + et.minute).to_numpy()
    raise KeyError(kind)
