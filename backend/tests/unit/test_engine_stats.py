"""Backtest engine + statistics on planted patterns with known outcomes."""
import numpy as np
import pytest

from tests.conftest import flat, make_bars
from tvie.backtest.engine import _simulate, run_spec
from tvie.backtest.stats import benjamini_hochberg, summarize, verdict, wilson_ci
from tvie.hypotheses.spec import HypothesisSpec, Step, get_param, set_param


def planted(final):
    """swing low 98 -> SELL_SIDE sweep -> bullish displacement + FVG -> retrace into FVG -> `final` bars."""
    rows = flat(20, 100, 0.5)
    rows[12] = (100, 100.5, 98.0, 99.8)            # swing low (pool)
    rows += [(100, 100.4, 97.5, 99.0),             # 20 sweep (extreme 97.5)
             (99.0, 99.6, 98.8, 99.4),             # 21 (FVG left candle: high 99.6)
             (99.4, 103.5, 99.3, 103.3),           # 22 displacement
             (103.3, 104.0, 101.0, 103.8),         # 23 FVG created: low 101 > 99.6 -> [99.6, 101]
             (103.8, 104.0, 100.8, 101.2)]         # 24 retrace touches 101 -> entry at 101
    return make_bars(rows + final)


SPEC = HypothesisSpec(
    direction="long",
    anchor=Step(event="sweep", params={"side": "SELL_SIDE", "pool": "swing"}),
    steps=[Step(event="displacement", params={"min_atr": 1.2}, within_bars=3),
           Step(event="fvg_created", within_bars=2)],
    entry={"type": "fvg_first_touch", "within_bars": 6},
    stop={"type": "sweep_extreme", "buffer_atr": 0.0},
    target={"type": "r_multiple", "r": 2.0},
    horizon_bars=20,
)


def test_planted_pattern_hits_target():
    # risk = 101 - 97.5 = 3.5 ; target = 108
    df = planted([(101.2, 104, 101.0, 103.9), (103.9, 108.5, 103.5, 108.2)] + flat(5, 108))
    occ = [o for o in run_spec(df, SPEC).occurrences if o.status == "QUALIFIED"]
    assert len(occ) == 1
    o = occ[0]
    assert o.entry == 101.0 and o.stop == 97.5 and o.target == 108.0
    assert o.outcome == "TARGET" and o.r == pytest.approx(2.0)


def test_planted_pattern_hits_stop():
    df = planted([(101.2, 101.5, 97.0, 97.2)] + flat(5, 97))
    o = [x for x in run_spec(df, SPEC).occurrences if x.status == "QUALIFIED"][0]
    assert o.outcome == "STOP" and o.r == -1.0


def test_same_bar_stop_and_target_is_ambiguous_and_scored_as_loss():
    df = planted([(101.2, 109, 97.0, 100)] + flat(5, 100))
    o = [x for x in run_spec(df, SPEC).occurrences if x.status == "QUALIFIED"][0]
    assert o.outcome == "AMBIGUOUS" and o.r == -1.0


def test_horizon_mark_to_market():
    spec = SPEC.model_copy(update={"horizon_bars": 3})
    df = planted(flat(10, 102.75, 0.2))
    o = [x for x in run_spec(df, spec).occurrences if x.status == "QUALIFIED"][0]
    assert o.outcome == "NEITHER" and o.r == pytest.approx((102.75 - 101) / 3.5, abs=1e-3)


def test_filters_exclude_anchor():
    spec = HypothesisSpec.model_validate({**SPEC.model_dump(), "filters": [{"feature": "session", "op": "eq", "value": "ny_pm"}]})
    df = planted(flat(10, 105))  # bars are at 07:00 UTC = london/none, never ny_pm
    assert not [o for o in run_spec(df, spec).occurrences if o.status == "QUALIFIED"]


def test_target_not_credited_on_limit_fill_bar():
    long_spec = SPEC
    df = planted(flat(3, 101))
    entry_bar = 24
    out, _, r, _, _ = _simulate(df, long_spec, "long", entry_bar, 101.0, 97.5, 101.5, limit_fill=True)
    assert out != "TARGET" or _ != entry_bar


def test_set_and_get_param():
    s2 = set_param(SPEC, "steps.0.params.min_atr", 2.5)
    assert get_param(s2, "steps.0.params.min_atr") == 2.5 and get_param(SPEC, "steps.0.params.min_atr") == 1.2


def test_wilson_ci_known_value():
    lo, hi = wilson_ci(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-3) and hi == pytest.approx(0.7634, abs=1e-3)
    assert wilson_ci(0, 0) == (None, None)


def test_benjamini_hochberg_known_value():
    q = benjamini_hochberg([0.01, 0.04, 0.03, 0.005])
    assert q == pytest.approx([0.02, 0.04, 0.04, 0.02])


def test_verdict_refuses_small_samples():
    df = planted([(101.2, 108.5, 101.0, 108.2)] + flat(5, 108))
    s = summarize(run_spec(df, SPEC).occurrences)
    v, reasons = verdict(s, {}, {}, [], min_n=30)
    assert v == "INSUFFICIENT_SAMPLE"



def test_costs_are_charged_in_r():
    spec = HypothesisSpec.model_validate({**SPEC.model_dump(), "cost_points": 0.35})
    df = planted([(101.2, 104, 101.0, 103.9), (103.9, 108.5, 103.5, 108.2)] + flat(5, 108))
    o = [x for x in run_spec(df, spec).occurrences if x.status == "QUALIFIED"][0]
    assert o.features["gross_r"] == pytest.approx(2.0)
    assert o.r == pytest.approx(2.0 - 0.35 / 3.5)   # risk = 3.5 points



def test_min_stop_widens_close_structural_stop():
    spec = HypothesisSpec.model_validate({**SPEC.model_dump(), "stop": {"type": "sweep_extreme", "buffer_atr": 0.0, "min_atr": 50.0}})
    df = planted(flat(10, 101))
    o = [x for x in run_spec(df, spec).occurrences if x.status == "QUALIFIED"][0]
    assert o.features.get("stop_widened") and o.entry - o.stop > 3.5


def test_consequent_encroachment_entry_fills_at_fvg_midpoint():
    spec = HypothesisSpec.model_validate({**SPEC.model_dump(), "entry": {"type": "fvg_ce", "within_bars": 6},
                                          "stop": {"type": "fvg_far_edge", "buffer_atr": 0.0}})
    # FVG [99.6, 101] -> CE = 100.3 ; bar 24 low 100.8 does not reach CE, next bar does
    df = planted([(101.2, 101.4, 100.2, 100.5)] + flat(6, 100.5))
    o = [x for x in run_spec(df, spec).occurrences if x.status == "QUALIFIED"][0]
    assert o.entry == pytest.approx(100.3) and o.stop == pytest.approx(99.6) and o.entry_bar == 25
