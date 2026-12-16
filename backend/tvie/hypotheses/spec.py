"""HypothesisSpec: the operational, testable form of a hypothesis.

This is the only contract between the *video* side (concepts, claims) and the *market* side
(deterministic detectors on OHLCV). Video interpretation never enters the backtest except
through this explicit, human-readable, versioned spec.

A spec is a time-ordered event pattern:

    anchor (e.g. sell-side sweep)
      -> step 1 within N bars (e.g. bullish displacement >= 1.2 ATR)
      -> step 2 within M bars (e.g. bullish FVG created)
    filters evaluated at the anchor bar (session, HTF trend)
    entry / stop / target / horizon define the outcome measurement.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Primitive = Literal["sweep", "displacement", "fvg_created", "bos", "choch", "ob_created", "breaker_created",
                    "ifvg_created", "cisd", "rejection", "breakaway_gap", "suspension_block", "signal", "level_test"]
ZONE_EVENTS = ("fvg_created", "ob_created", "breaker_created", "ifvg_created", "rejection", "breakaway_gap",
               "suspension_block")


class Step(BaseModel):
    event: Primitive
    params: dict[str, Any] = Field(default_factory=dict)
    within_bars: int = 5      # max bars after the previous matched step (anchor: ignored)
    min_bars: int = 0         # min bars after previous step (0 = same bar allowed)


class Filter(BaseModel):
    feature: Literal["session", "htf_trend", "weekday", "range_regime", "time_window", "atr_ratio", "calendar", "atr_abs",
                     "structure", "dealing_range", "feel", "news"]
    op: Literal["eq", "in", "neq"] = "eq"
    value: Any
    params: dict[str, Any] = Field(default_factory=dict)  # e.g. htf_trend: {"tf_mult": 12, "ema": 50}


class EntrySpec(BaseModel):
    # fvg_first_touch / fvg_ce: first touch / 50% of the most recent ZONE step (FVG, order block, breaker, ...)
    # ote / leg_retrace: limit at `level` retracement of the leg from the anchor bar to the last step
    type: Literal["next_open", "fvg_first_touch", "fvg_ce", "close", "ote", "leg_retrace"] = "next_open"
    within_bars: int = 6      # bars after the zone creation / last step allowed for the retrace
    level: float = 0.705      # ote / leg_retrace retracement fraction
    window: dict[str, Any] | None = None   # {"start": "07:00", "end": "11:00", "tz": "NY"}: the entry must fill in it
    # U1 (2026-12-15): when a close-based trigger (BOS / CHoCH / sweep) is checked. "close" = on the finished candle,
    # enter at the next open; "last_5m" / "last_2m" = on the partial candle k minutes before its close (1-minute data),
    # enter at that minute's open. Only next_open / close entries use it; zone (limit) entries already fill at the touch.
    timing: Literal["close", "last_5m", "last_2m"] = "close"


class StopSpec(BaseModel):
    type: Literal["sweep_extreme", "atr", "fvg_far_edge", "leg_origin"] = "sweep_extreme"
    atr_mult: float = 1.0
    buffer_atr: float = 0.1
    min_atr: float | None = None  # minimum stop distance in ATR; a closer structural stop is widened to it
    # wide protective stop (owner 2026-12-10: "keep a wide stop"): the structural stop above still sizes R-multiple
    # targets as the source describes them, but the trade's actual stop is placed this many PRICE points away
    exit_points: float | None = None


class TargetSpec(BaseModel):
    type: Literal["r_multiple", "prior_swing", "points"] = "r_multiple"
    points: float = 10.0      # "points" target: fixed price distance
    r: float = 2.0
    min_r: float = 1.0        # prior_swing targets closer than this (in R) are rejected -> no trade


class HypothesisSpec(BaseModel):
    spec_version: str = "1"
    direction: Literal["long", "short", "both"]   # both = buy AND sell (mirror)
    # "one_position": one trade at a time across both sides; "independent": a buy and a sell may be open together
    # (each side still one trade at a time)
    both_mode: Literal["one_position", "independent"] = "one_position"
    anchor: Step
    steps: list[Step] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)
    entry: EntrySpec = Field(default_factory=EntrySpec)
    stop: StopSpec = Field(default_factory=StopSpec)
    target: TargetSpec = Field(default_factory=TargetSpec)
    horizon_bars: int = 48
    atr_period: int = 14
    allow_overlap: bool = False   # False: one open trade at a time (independence of samples)
    cost_points: float = 0.0      # round-trip spread + commission + slippage in PRICE units, charged on every trade
    entry_tf: str | None = None   # timeframe the source says to enter on (informational: chooses the Lab dataset)
    source_exit: dict[str, Any] | None = None   # stop/target sizes the source stated (unit as stated) -> Lab defaults
    unused_values: list[str] = Field(default_factory=list)   # values the source stated that the engine cannot execute yet
    # confluence (owner 2026-11-26): only take a trade if each of these OTHER rules completed its own pattern, same
    # direction, within the last `within_bars` bars before this rule's anchor: [{"spec": {...}, "within_bars": 16, "name": ""}]
    confirm: list[dict[str, Any]] = Field(default_factory=list)

    def describe(self) -> str:
        def st(s: Step) -> str:
            p = ", ".join(f"{k}={v}" for k, v in s.params.items())
            return f"{s.event}({p})"

        parts = [f"[{self.direction.upper()}] {st(self.anchor)}"]
        parts += [f"-> within {s.within_bars} bars: {st(s)}" for s in self.steps]
        flt = "; ".join(f"{f.feature} {f.op} {f.value}" + (f" {f.params}" if f.feature in ("time_window", "htf_trend") and f.params else "")
                        for f in self.filters) or "none"
        tgt = (f"{self.target.r}R" if self.target.type == "r_multiple" else f"{self.target.points:g} pts" if self.target.type == "points"
               else f"prior swing (min {self.target.min_r}R)")
        cost = f" | cost: {self.cost_points}" if self.cost_points else ""
        if self.entry.type in ("ote", "leg_retrace"):
            cost += f" | entry level {self.entry.level:g}"
        if self.entry_tf:
            cost += f" | entry tf {self.entry_tf}"
        if self.source_exit:
            cost += f" | stated exit {self.source_exit}"
        if self.confirm:
            cost += " | confirmed by " + "; ".join(f"{c.get('name') or HypothesisSpec.model_validate(c['spec']).anchor.event}"
                                                  f" within {c.get('within_bars', 16)} bars" for c in self.confirm)
        return (f"{' '.join(parts)} | filters: {flt} | entry: {self.entry.type} | stop: {self.stop.type} | "
                f"target: {tgt} | horizon: {self.horizon_bars} bars{cost}")


def set_param(spec: HypothesisSpec, path: str, value: Any) -> HypothesisSpec:
    """Return a copy with a dotted parameter path set, e.g. 'steps.0.params.min_atr' or 'target.r'."""
    d = spec.model_dump()
    cur: Any = d
    keys = path.split(".")
    for k in keys[:-1]:
        cur = cur[int(k)] if isinstance(cur, list) else cur[k]
    last = keys[-1]
    if isinstance(cur, list):
        cur[int(last)] = value
    else:
        cur[last] = value
    return HypothesisSpec.model_validate(d)


def get_param(spec: HypothesisSpec, path: str) -> Any:
    cur: Any = spec.model_dump()
    for k in path.split("."):
        cur = cur[int(k)] if isinstance(cur, list) else cur[k]
    return cur


_FLIP = {"bullish": "bearish", "bearish": "bullish", "SELL_SIDE": "BUY_SIDE", "BUY_SIDE": "SELL_SIDE",
         "pdl": "pdh", "pdh": "pdl", "pwl": "pwh", "pwh": "pwl", "long": "short", "short": "long",
         "hh": "ll", "ll": "hh", "hl": "lh", "lh": "hl", "discount": "premium", "premium": "discount",
         # market feel (U5): mirrored for the other side
         "confident_up": "confident_down", "confident_down": "confident_up", "panic_up": "panic_down",
         "panic_down": "panic_up", "hesitation_up": "hesitation_down", "hesitation_down": "hesitation_up",
         "exhaustion_up": "exhaustion_down", "exhaustion_down": "exhaustion_up", "trap_high": "trap_low",
         "trap_low": "trap_high", "giveback_up": "giveback_down", "giveback_down": "giveback_up",
         "breathing_up": "breathing_down", "breathing_down": "breathing_up"}


def mirror(spec: "HypothesisSpec | dict", direction: str) -> "HypothesisSpec":
    """The same rule for one side (owner 2026-11-26: "it can either buy or sell"). A rule written as one side (or as
    'both' with long-side parameters) is turned into `direction`: every bullish/bearish, buy-side/sell-side and
    PDH/PDL word in its steps, filters and confirming rules is flipped when the side changes."""
    d = spec.model_dump() if isinstance(spec, HypothesisSpec) else dict(spec)
    base = d.get("direction", "long")
    base = "long" if base == "both" else base
    flip = base != direction

    def fx(v):
        if isinstance(v, dict):
            return {k: fx(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fx(x) for x in v]
        if isinstance(v, str) and flip:
            return _FLIP.get(v, v)
        return v

    out = {**d, "direction": direction}
    for k in ("anchor", "steps", "filters"):
        if k in d:
            out[k] = fx(d[k])
    out["confirm"] = [{**c, "spec": mirror(c["spec"], direction).model_dump()} for c in d.get("confirm", [])]
    return HypothesisSpec.model_validate(out)
