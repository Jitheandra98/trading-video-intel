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

Primitive = Literal["sweep", "displacement", "fvg_created", "bos", "choch"]


class Step(BaseModel):
    event: Primitive
    params: dict[str, Any] = Field(default_factory=dict)
    within_bars: int = 5      # max bars after the previous matched step (anchor: ignored)
    min_bars: int = 0         # min bars after previous step (0 = same bar allowed)


class Filter(BaseModel):
    feature: Literal["session", "htf_trend", "weekday"]
    op: Literal["eq", "in", "neq"] = "eq"
    value: Any
    params: dict[str, Any] = Field(default_factory=dict)  # e.g. htf_trend: {"tf_mult": 12, "ema": 50}


class EntrySpec(BaseModel):
    type: Literal["next_open", "fvg_first_touch", "fvg_ce", "close"] = "next_open"   # fvg_ce: limit at FVG 50%
    within_bars: int = 6      # for fvg_first_touch: bars after FVG creation allowed for the retrace


class StopSpec(BaseModel):
    type: Literal["sweep_extreme", "atr", "fvg_far_edge"] = "sweep_extreme"
    atr_mult: float = 1.0
    buffer_atr: float = 0.1
    min_atr: float | None = None  # minimum stop distance in ATR; a closer structural stop is widened to it


class TargetSpec(BaseModel):
    type: Literal["r_multiple", "prior_swing"] = "r_multiple"
    r: float = 2.0
    min_r: float = 1.0        # prior_swing targets closer than this (in R) are rejected -> no trade


class HypothesisSpec(BaseModel):
    spec_version: str = "1"
    direction: Literal["long", "short"]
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

    def describe(self) -> str:
        def st(s: Step) -> str:
            p = ", ".join(f"{k}={v}" for k, v in s.params.items())
            return f"{s.event}({p})"

        parts = [f"[{self.direction.upper()}] {st(self.anchor)}"]
        parts += [f"-> within {s.within_bars} bars: {st(s)}" for s in self.steps]
        flt = "; ".join(f"{f.feature} {f.op} {f.value}" for f in self.filters) or "none"
        tgt = f"{self.target.r}R" if self.target.type == "r_multiple" else f"prior swing (min {self.target.min_r}R)"
        cost = f" | cost: {self.cost_points}" if self.cost_points else ""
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
