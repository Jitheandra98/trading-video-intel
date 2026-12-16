"""Hypothesis-testing engine: find every historical occurrence of a HypothesisSpec and measure outcomes.

Matching (all on detector events, using ``known_bar`` so nothing is used before it is knowable):
  anchor event (+ filters at the anchor bar)
    -> each step: first matching event with known_bar in [prev + min_bars, prev + within_bars]
  entry -> stop -> target -> walk forward bar by bar up to ``horizon_bars``

Outcome conventions (conservative):
* If stop and target are both inside the same bar's range we cannot know the order from OHLC:
  outcome AMBIGUOUS, scored as a STOP (-1R).
* Limit-style FVG entries: on the fill bar, a stop hit is assumed to happen after the fill
  (counts as STOP); a target hit on the fill bar is NOT credited (unknown order).
* NEITHER (horizon reached): marked-to-market R at the horizon close.
* allow_overlap=False: while a trade is open, new anchors are recorded as OVERLAP and excluded.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from tvie.detectors.core import FeatureSet, MEvent, compute_features, first_touch
from tvie.hypotheses.spec import ZONE_EVENTS, HypothesisSpec, Step

ENGINE_VERSION = "1.8.0"
# 1.8.0 (2026-12-15): entry.timing (enter inside the candle, U1) and the "feel" filter (U5)   # 1.7.0: stop.exit_points (wide protective stop)
# 1.6.0: level_test step, structure + dealing_range filters (operationalizer v4)
# 1.0.1: prior-swing targets use only swings known at the decision bar (R1-B10)


@dataclass
class Occurrence:
    anchor_bar: int
    direction: str
    status: str                      # QUALIFIED|FILTERED|INCOMPLETE|NO_ENTRY|INVALID|OVERLAP
    outcome: str | None = None       # TARGET|STOP|AMBIGUOUS|NEITHER
    entry_bar: int | None = None
    exit_bar: int | None = None
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    r: float | None = None
    mae_r: float | None = None
    mfe_r: float | None = None
    bars_to_outcome: int | None = None
    steps: list[int] = field(default_factory=list)
    features: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunResult:
    occurrences: list[Occurrence]
    counts: dict[str, int]
    spec: HypothesisSpec


def _dir_ok(ev: MEvent, step: Step, spec: HypothesisSpec) -> bool:
    want = step.params.get("direction")
    if ev.kind == "sweep":
        side = step.params.get("side") or ("SELL_SIDE" if spec.direction == "long" else "BUY_SIDE")
        return ev.direction == side
    if want is None:
        want = "bullish" if spec.direction == "long" else "bearish"
    return ev.direction == want


def _passes(ev: MEvent, step: Step) -> bool:
    p = step.params
    if ev.kind == "sweep":
        pool = p.get("pool")
        if pool and pool not in ev.attrs.get("pools", []):
            return False
    elif ev.kind == "displacement":
        if ev.attrs["body_atr"] < p.get("min_atr", 1.2):
            return False
        if ev.attrs.get("body_frac", 1.0) < p.get("min_body_frac", 0.6):
            return False
    elif ev.kind == "level_test":
        if ev.attrs.get("mode") != p.get("mode", "hold"):
            return False
    elif ev.kind == "fvg_created":
        sz = ev.attrs.get("size_atr")
        if p.get("min_atr") and (sz is None or sz < p["min_atr"]):
            return False
        if p.get("max_atr") and (sz is None or sz > p["max_atr"]):      # Station wide-zone ban
            return False
    return True


def _events_for(fs: FeatureSet, step: Step, df: pd.DataFrame | None = None) -> list[MEvent]:
    base = {"sweep": lambda: fs.sweeps, "displacement": lambda: fs.displacements, "fvg_created": lambda: fs.fvgs,
            "bos": lambda: [e for e in fs.structure if e.kind == "bos"],
            "choch": lambda: [e for e in fs.structure if e.kind == "choch"]}
    if step.event in base:
        return base[step.event]()
    if step.event == "signal":               # volatility / Algo Trader / clock signals (tvie.detectors.signals)
        from tvie.detectors import signals
        return signals.events(fs, df, step.params)
    return fs.zone(step.event, df)


def _index(events: list[MEvent]) -> tuple[np.ndarray, list[MEvent]]:
    evs = sorted(events, key=lambda e: e.known_bar)
    return np.array([e.known_bar for e in evs], dtype=int), evs


_TFM = {"m": 1, "h": 60, "d": 1440, "w": 10080, "M": 43200}


def _tf_minutes(tf: str) -> int:
    return int(tf[:-1] or 1) * _TFM[tf[-1]]


def _bar_minutes(df: pd.DataFrame) -> float:
    ns = df.index.as_unit("ns").asi8[:2000]
    return float(np.median(np.diff(ns))) / 60e9 if len(ns) > 1 else 1.0


def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _filters_ok(spec: HypothesisSpec, fs: FeatureSet, df: pd.DataFrame, i: int) -> bool:
    for f in spec.filters:
        if f.feature == "session":
            val = fs.session[i]
        elif f.feature == "htf_trend":
            mult = f.params.get("tf_mult", 12)
            if f.params.get("tf"):        # a stated timeframe ("daily bias") -> multiple of this dataset's bars
                mult = max(1, int(round(_tf_minutes(f.params["tf"]) / _bar_minutes(df))))
            val = fs.htf(df, mult, f.params.get("ema", 50))[i]
        elif f.feature == "time_window":
            m = int(fs.zone("et_minutes", df)[i])
            ws = f.params.get("windows") or [f.params]
            val = False
            for w in ws:
                a, b = _hm(w["start"]), _hm(w["end"])
                if (a <= m < b) if a <= b else (m >= a or m < b):
                    val = True
                    break
            if not val:
                return False
            continue
        elif f.feature == "weekday":
            val = int(fs.weekday[i])
        elif f.feature == "atr_ratio":        # volatility regime: value [lo, hi] of ATR(fast)/ATR(slow)
            from tvie.detectors import signals
            x = signals.atr_ratio(fs, df, f.params.get("fast", 14), f.params.get("slow", 100))[i]
            lo, hi = (f.value if isinstance(f.value, (list, tuple)) else (None, f.value))
            if not np.isfinite(x) or (lo is not None and x < lo) or (hi is not None and x > hi):
                return False
            continue
        elif f.feature == "atr_abs":          # absolute ATR(14) in price units, value [lo, hi] (Station volatility guard)
            x = fs.atr[i]
            lo, hi = f.value
            if not np.isfinite(x) or (lo is not None and x < lo) or (hi is not None and x > hi):
                return False
            continue
        elif f.feature == "calendar":         # "turn_of_month" (last trading day .. 3rd) or params {"tdom": [a, b]}
            from tvie.detectors import signals
            cal = signals.calendar(fs, df)
            t, te = cal["tdom"][i], cal["tdom_end"][i]
            if f.value == "turn_of_month":
                ok = te >= f.params.get("before", -1) or t <= f.params.get("after", 3)
            elif "tdom_end" in f.params:      # counted from the month's end: -1 = last trading day
                a, b = f.params["tdom_end"]
                ok = a <= te <= b
            else:
                a, b = f.params.get("tdom", [1, 31])
                ok = a <= t <= b
            if not ok:
                return False
            continue
        elif f.feature == "news":              # U8: near a news release (tvie.detectors.news; NFP is rule-approximate)
            kinds = f.value if isinstance(f.value, (list, tuple)) else [f.value]
            key = ("news", tuple(kinds), f.params.get("before_min", 30), f.params.get("after_min", 90))
            if key not in fs._zone_cache:
                from tvie.detectors.news import near_news
                fs._zone_cache[key] = near_news(df, list(kinds), key[2], key[3])
            hit = bool(fs._zone_cache[key][i])
            if (f.op == "neq" and hit) or (f.op != "neq" and not hit):
                return False
            continue
        elif f.feature == "feel":              # U5: market feel in the last `lookback`+1 candles up to the decision candle
            names = fs.zone("feel", df)
            lb = int(f.params.get("lookback", 0))
            want = set(f.value if isinstance(f.value, (list, tuple)) else [f.value])
            seen = any(names[j] in want for j in range(max(0, i - lb), i + 1))
            if (f.op == "neq" and seen) or (f.op != "neq" and not seen):
                return False
            continue
        elif f.feature == "structure":         # value: list of "hh"/"hl"/"lh"/"ll" that must ALL hold
            st = fs.zone("structure_state", df)[i]
            want = f.value if isinstance(f.value, (list, tuple)) else [f.value]
            if not all(st[("hh", "hl", "lh", "ll").index(w)] for w in want):
                return False
            continue
        elif f.feature == "dealing_range":     # "discount" (< 0.5) | "premium" (> 0.5) | "equilibrium" (0.4-0.6)
            x = fs.zone("dealing_range", df)[i]
            ok = np.isfinite(x) and ((f.value == "discount" and x < 0.5) or (f.value == "premium" and x > 0.5)
                                     or (f.value == "equilibrium" and 0.4 <= x <= 0.6))
            if not ok:
                return False
            continue
        elif f.feature == "range_regime":
            val = bool(fs.zone("range_regime", df)[i])
        else:
            return False
        if f.op == "eq" and val != f.value:
            return False
        if f.op == "neq" and val == f.value:
            return False
        if f.op == "in" and val not in f.value:
            return False
    return True


def _simulate(df: pd.DataFrame, spec: HypothesisSpec, direction: str, entry_bar: int, entry: float, stop: float,
              target: float, limit_fill: bool) -> tuple[str, int, float, float, float]:
    """Return (outcome, exit_bar, r, mae_r, mfe_r)."""
    h, l, c = (df[k].to_numpy() for k in ("high", "low", "close"))
    n = len(df)
    long = direction == "long"
    risk = (entry - stop) if long else (stop - entry)
    mae = mfe = 0.0
    last = min(n - 1, entry_bar + spec.horizon_bars)
    for j in range(entry_bar, last + 1):
        adverse = (entry - l[j]) / risk if long else (h[j] - entry) / risk
        favour = (h[j] - entry) / risk if long else (entry - l[j]) / risk
        hit_stop = l[j] <= stop if long else h[j] >= stop
        hit_tgt = h[j] >= target if long else l[j] <= target
        if j == entry_bar and limit_fill:
            hit_tgt = False  # order of fill vs. target within the fill bar is unknown -> not credited
        mae = max(mae, min(adverse, 1.0) if hit_stop else adverse)
        if hit_stop and hit_tgt:
            return "AMBIGUOUS", j, -1.0, max(mae, 1.0), max(mfe, favour)
        if hit_stop:
            return "STOP", j, -1.0, max(mae, 1.0), mfe
        mfe = max(mfe, favour)
        if hit_tgt:
            r = (target - entry) / risk if long else (entry - target) / risk
            return "TARGET", j, r, mae, mfe
    r = ((c[last] - entry) / risk) if long else ((entry - c[last]) / risk)
    return "NEITHER", last, float(r), mae, mfe


def run_spec(df: pd.DataFrame, spec: HypothesisSpec, fs: FeatureSet | None = None) -> RunResult:
    fs = fs or compute_features(df, atr_period=spec.atr_period)
    if spec.direction == "both":                 # buy AND sell: run both sides, merge, one position at a time
        from tvie.hypotheses.spec import mirror
        parts = [o for side in ("long", "short") for o in run_spec(df, mirror(spec, side), fs).occurrences]
        parts.sort(key=lambda x: (x.entry_bar if x.entry_bar is not None else x.anchor_bar, x.anchor_bar))
        if not spec.allow_overlap and spec.both_mode == "one_position":
            busy = -1
            for x in parts:
                if x.status == "QUALIFIED":
                    if x.entry_bar is not None and x.entry_bar <= busy:
                        x.status = "OVERLAP"
                        x.features["reason"] = "other side already in a trade"
                    else:
                        busy = x.exit_bar if x.exit_bar is not None else busy
        counts: dict[str, int] = {}
        for x in parts:
            counts[x.status] = counts.get(x.status, 0) + 1
        return RunResult(parts, counts, spec)
    o = df["open"].to_numpy()
    c = df["close"].to_numpy()
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    n = len(df)
    long = spec.direction == "long"
    step_idx = [_index(_events_for(fs, s, df)) for s in spec.steps]
    swings_sorted = sorted(fs.swings, key=lambda e: e.known_bar)
    confirms = []          # (completion bars of the confirming rule, window)  -- confluence
    for cf in spec.confirm:
        sub = HypothesisSpec.model_validate({**cf["spec"], "allow_overlap": True, "confirm": []})
        if sub.direction != spec.direction:
            raise ValueError("a confirming rule must trade the same direction")
        done = sorted({o.steps[-1] for o in run_spec(df, sub, fs).occurrences
                       if o.status in ("QUALIFIED", "NO_ENTRY", "OVERLAP", "INVALID") and o.steps})
        confirms.append((np.array(done, dtype=int), int(cf.get("within_bars", 16))))
    occ: list[Occurrence] = []
    busy_until = -1
    for a_ev in sorted(_events_for(fs, spec.anchor, df), key=lambda e: e.known_bar):
        if not (_dir_ok(a_ev, spec.anchor, spec) and _passes(a_ev, spec.anchor)):
            continue
        ab = a_ev.known_bar
        oc = Occurrence(anchor_bar=ab, direction=spec.direction, status="QUALIFIED", steps=[ab],
                        features={"anchor": a_ev.attrs})
        if not np.isfinite(fs.atr[ab]):
            continue  # ATR warm-up
        if not _filters_ok(spec, fs, df, ab):
            oc.status = "FILTERED"
            occ.append(oc)
            continue
        # every confirming rule must have COMPLETED (its last step known) in [ab - window, ab]: no look-ahead
        if confirms and not all(np.searchsorted(cb, ab, "right") > np.searchsorted(cb, ab - w, "left") for cb, w in confirms):
            oc.status = "FILTERED"
            oc.features["reason"] = "confluence not met"
            occ.append(oc)
            continue
        if not spec.allow_overlap and ab <= busy_until:
            oc.status = "OVERLAP"
            occ.append(oc)
            continue
        prev = ab
        matched: list[MEvent] = [a_ev]
        ok = True
        for si, (s, (kb, evs)) in enumerate(zip(spec.steps, step_idx)):
            lo_b, hi_b = prev + s.min_bars, prev + s.within_bars
            k = int(np.searchsorted(kb, lo_b, side="left"))
            found = None
            while k < len(evs) and kb[k] <= hi_b:
                e = evs[k]
                if _dir_ok(e, s, spec) and _passes(e, s):
                    found = e
                    break
                k += 1
            if found is None:
                ok = False
                oc.features["failed_step"] = si
                break
            matched.append(found)
            prev = found.known_bar
            oc.steps.append(prev)
        if not ok:
            oc.status = "INCOMPLETE"
            occ.append(oc)
            continue
        last = prev
        fvg = next((e for e in reversed(matched) if e.kind in ZONE_EVENTS), None)   # most recent zone step
        sweep = next((e for e in matched if e.kind == "sweep"), None)
        # ---- entry
        limit_fill = False
        if spec.entry.type == "fvg_ce":
            if fvg is None:
                oc.status = "INVALID"
                oc.features["reason"] = "fvg_ce entry requires an fvg_created step"
                occ.append(oc)
                continue
            mid = (fvg.attrs["top"] + fvg.attrs["bottom"]) / 2.0
            tb = None
            for jj in range(last + 1, min(fvg.known_bar + spec.entry.within_bars, n - 1) + 1):
                if (long and l[jj] <= mid) or (not long and h[jj] >= mid):
                    tb = jj
                    break
            if tb is None:
                oc.status = "NO_ENTRY"
                occ.append(oc)
                continue
            entry_bar = tb
            entry = min(o[tb], mid) if long else max(o[tb], mid)  # limit at consequent encroachment
            limit_fill = True
        elif spec.entry.type == "fvg_first_touch":
            if fvg is None:
                oc.status = "INVALID"
                oc.features["reason"] = "fvg_first_touch entry requires an fvg_created step"
                occ.append(oc)
                continue
            tb = first_touch(df, fvg, last + 1, fvg.known_bar + spec.entry.within_bars)
            if tb is None:
                oc.status = "NO_ENTRY"
                occ.append(oc)
                continue
            edge = fvg.attrs["top"] if long else fvg.attrs["bottom"]
            entry_bar = tb
            entry = min(o[tb], edge) if long else max(o[tb], edge)  # gap through the edge fills at the open
            limit_fill = True
        elif spec.entry.type in ("ote", "leg_retrace"):
            seg = slice(ab, last + 1)
            origin = float(l[seg].min()) if long else float(h[seg].max())
            ext = float(h[seg].max()) if long else float(l[seg].min())
            price = ext - spec.entry.level * (ext - origin) if long else ext + spec.entry.level * (origin - ext)
            tb = None
            for jj in range(last + 1, min(last + spec.entry.within_bars, n - 1) + 1):
                if (long and l[jj] <= price) or (not long and h[jj] >= price):
                    tb = jj
                    break
            if tb is None or ext == origin:
                oc.status = "NO_ENTRY"
                occ.append(oc)
                continue
            entry_bar = tb
            entry = min(o[tb], price) if long else max(o[tb], price)
            limit_fill = True
            oc.features["leg_origin"] = origin
        elif spec.entry.type == "close":
            entry_bar, entry = last, float(c[last])
            entry_bar_sim = last + 1
        else:  # next_open
            if last + 1 >= n:
                oc.status = "NO_ENTRY"
                occ.append(oc)
                continue
            entry_bar, entry = last + 1, float(o[last + 1])
        # ---- entry window (owner 2026-11-26): the fill / first touch must happen inside this clock window.
        # For first-touch entries an earlier touch outside the window already used the zone -> no trade.
        if spec.entry.window:
            m = int(fs.zone("et_minutes", df)[entry_bar])
            ws = spec.entry.window.get("windows") or [spec.entry.window]      # one window or several (any of them)
            inside = False
            for w in ws:
                a, b = _hm(w["start"]), _hm(w["end"])
                if (a <= m < b) if a <= b else (m >= a or m < b):
                    inside = True
                    break
            if not inside:
                oc.status = "NO_ENTRY"
                oc.features["reason"] = "entry outside the entry window"
                occ.append(oc)
                continue
        # ---- stop
        a_now = fs.atr[last]
        if spec.stop.type == "sweep_extreme" and sweep is not None:
            ext = sweep.attrs["extreme"]
            stop = ext - spec.stop.buffer_atr * a_now if long else ext + spec.stop.buffer_atr * a_now
        elif spec.stop.type == "fvg_far_edge" and fvg is not None:  # also used by fvg_ce entries
            edge = fvg.attrs["bottom"] if long else fvg.attrs["top"]
            stop = edge - spec.stop.buffer_atr * a_now if long else edge + spec.stop.buffer_atr * a_now
        elif spec.stop.type == "leg_origin" and "leg_origin" in oc.features:
            org = oc.features["leg_origin"]
            stop = org - spec.stop.buffer_atr * a_now if long else org + spec.stop.buffer_atr * a_now
        else:
            stop = entry - spec.stop.atr_mult * a_now if long else entry + spec.stop.atr_mult * a_now
        risk = (entry - stop) if long else (stop - entry)
        if spec.stop.min_atr and np.isfinite(a_now) and np.isfinite(risk) and risk > 0 and risk < spec.stop.min_atr * a_now:
            stop = entry - spec.stop.min_atr * a_now if long else entry + spec.stop.min_atr * a_now
            risk = spec.stop.min_atr * a_now
            oc.features["stop_widened"] = True
        if not np.isfinite(risk) or risk <= 0:
            oc.status = "INVALID"
            oc.features["reason"] = "stop on wrong side of entry"
            occ.append(oc)
            continue
        # ---- target
        if spec.target.type == "prior_swing":
            kind = "swing_high" if long else "swing_low"
            cands = [s.attrs["price"] for s in swings_sorted if s.kind == kind and s.known_bar <= last
                     and ((s.attrs["price"] > entry) if long else (s.attrs["price"] < entry))]
            # nearest qualifying prior swing that is at least min_r away
            ok_t = [p for p in cands if ((p - entry) if long else (entry - p)) >= spec.target.min_r * risk]
            if not ok_t:
                oc.status = "NO_ENTRY"
                oc.features["reason"] = f"no prior swing >= {spec.target.min_r}R away"
                occ.append(oc)
                continue
            target = min(ok_t) if long else max(ok_t)
        elif spec.target.type == "points":       # fixed distance in price (Station v3: 10 pt = $100 / MGC)
            target = entry + spec.target.points if long else entry - spec.target.points
        else:
            target = entry + spec.target.r * risk if long else entry - spec.target.r * risk
        if spec.stop.exit_points:              # wide protective stop; target already sized from the structural risk
            oc.features["structural_stop"] = float(stop)
            stop = entry - spec.stop.exit_points if long else entry + spec.stop.exit_points
            risk = spec.stop.exit_points
        sim_start = entry_bar if spec.entry.type != "close" else entry_bar_sim
        if sim_start >= n:
            oc.status = "NO_ENTRY"
            occ.append(oc)
            continue
        outcome, exit_bar, r, mae, mfe = _simulate(df, spec, spec.direction, sim_start, entry, stop, target, limit_fill)
        oc.entry_bar, oc.exit_bar = entry_bar, exit_bar
        oc.entry, oc.stop, oc.target = float(entry), float(stop), float(target)
        cost_r = spec.cost_points / risk if spec.cost_points else 0.0
        oc.outcome, oc.r, oc.mae_r, oc.mfe_r = outcome, round(float(r - cost_r), 4), round(float(mae), 4), round(float(mfe), 4)
        oc.features["gross_r"] = round(float(r), 4)
        oc.features["cost_r"] = round(float(cost_r), 4)
        oc.bars_to_outcome = exit_bar - entry_bar
        oc.features.update(stop_atr=round(risk / a_now, 3), target_r=round(abs(target - entry) / risk, 3),
                           session=str(fs.session[ab]), matched=[{"kind": e.kind, "bar": e.bar, **{k: v for k, v in e.attrs.items() if k != "pools"}} for e in matched])
        busy_until = exit_bar
        occ.append(oc)
    counts: dict[str, int] = {}
    for x in occ:
        counts[x.status] = counts.get(x.status, 0) + 1
    return RunResult(occ, counts, spec)


def funnel(occ: list[Occurrence], spec: HypothesisSpec) -> list[dict[str, Any]]:
    """Step-by-step attrition: how many anchors survived each condition."""
    considered = [o for o in occ if o.status not in ("FILTERED", "OVERLAP")]
    rows = [{"stage": f"anchor: {spec.anchor.event}", "count": len(occ)},
            {"stage": "passed filters & not overlapping", "count": len(considered)}]
    alive = len(considered)
    for si, s in enumerate(spec.steps):
        alive -= sum(1 for o in considered if o.status == "INCOMPLETE" and o.features.get("failed_step") == si)
        rows.append({"stage": f"step {si + 1}: {s.event} within {s.within_bars} bars", "count": alive})
    entered = sum(1 for o in considered if o.status == "QUALIFIED")
    rows.append({"stage": f"entry filled ({spec.entry.type}) & valid geometry", "count": entered})
    return rows


def baseline(df: pd.DataFrame, spec: HypothesisSpec, fs: FeatureSet, stop_atr: float, target_r: float,
             every: int | None = None) -> dict[str, Any]:
    """Unconditional comparison: same direction, same stop distance (in ATR) and same R target,
    entered at the next open of every ``every``-th bar that passes only the spec's *filters*.
    Answers: is the setup better than random entries with identical geometry and context?"""
    if spec.direction == "both":                 # compare each side with its own random entries, pooled
        from tvie.hypotheses.spec import mirror
        a, b = (baseline(df, mirror(spec, s), fs, stop_atr, target_r, every) for s in ("long", "short"))
        rs_arr = np.r_[a["r_values"], b["r_values"]]
        res = (a["resolved"] or 0) + (b["resolved"] or 0)
        wins = (a["target_first_rate"] or 0) * (a["resolved"] or 0) + (b["target_first_rate"] or 0) * (b["resolved"] or 0)
        return {"n": len(rs_arr), "target_first_rate": wins / res if res else None, "resolved": res,
                "mean_r": float(rs_arr.mean()) if len(rs_arr) else None, "r_values": rs_arr, "stop_atr": stop_atr,
                "target_r": target_r, "every_bars": a["every_bars"]}
    n = len(df)
    o = df["open"].to_numpy()
    every = every or max(1, spec.horizon_bars // 4)
    long = spec.direction == "long"
    rs, outs = [], []
    for i in range(spec.atr_period + 1, n - 1, every):
        if not np.isfinite(fs.atr[i]) or not _filters_ok(spec, fs, df, i):
            continue
        entry = float(o[i + 1])
        risk = stop_atr * fs.atr[i]
        stop = entry - risk if long else entry + risk
        target = entry + target_r * risk if long else entry - target_r * risk
        outcome, _, r, _, _ = _simulate(df, spec, spec.direction, i + 1, entry, stop, target, False)
        rs.append(r - (spec.cost_points / risk if spec.cost_points else 0.0))
        outs.append(outcome)
    rs_arr = np.array(rs)
    resolved = [x for x in outs if x != "NEITHER"]
    wins = sum(1 for x in outs if x == "TARGET")
    return {"n": len(rs), "target_first_rate": (wins / len(resolved)) if resolved else None,
            "resolved": len(resolved), "mean_r": float(rs_arr.mean()) if len(rs_arr) else None,
            "r_values": rs_arr, "stop_atr": stop_atr, "target_r": target_r, "every_bars": every}
