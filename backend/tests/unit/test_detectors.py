"""Detector correctness on synthetic candles with known expected outcomes."""
import numpy as np
import pandas as pd

from tests.conftest import flat, make_bars
from tvie.detectors.core import (atr, displacements, fvgs, htf_trend, liquidity_pools, session_labels, structure_breaks,
                                 sweeps, swings, first_touch)


def test_atr_constant_range():
    df = make_bars(flat(40, 100, 1.0))  # TR = 2.0 every bar
    a = atr(df, 14)
    assert np.isnan(a[:14]).all()
    assert np.allclose(a[20:], 2.0)


def test_bullish_and_bearish_fvg():
    rows = flat(20) + [(100, 101, 99.5, 100.8),   # i-2: high 101
                       (100.8, 105, 100.7, 104.8),  # displacement candle
                       (104.8, 106, 102.0, 105.5),  # i: low 102 > 101 -> bullish FVG [101, 102]
                       ] + flat(5, 105.5) + [
                       (105.5, 106.0, 105.0, 105.2),   # j-2: low 105.0
                       (105.2, 105.3, 100.0, 100.2),   # down displacement
                       (100.2, 103.0, 99.0, 99.5)]     # j: high 103 < 105 -> bearish FVG [103, 105]
    df = make_bars(rows)
    a = atr(df, 5)
    ev = fvgs(df, a)
    bull = [e for e in ev if e.direction == "bullish" and e.bar == 22]
    bear = [e for e in ev if e.direction == "bearish"]
    assert len(bull) == 1 and bull[0].attrs["bottom"] == 101 and bull[0].attrs["top"] == 102
    assert bull[0].known_bar == 22  # knowable at the close of the third candle, not before
    assert bear[-1].attrs["top"] == 105.0 and bear[-1].attrs["bottom"] == 103.0


def test_no_fvg_when_wicks_overlap():
    df = make_bars(flat(5) + [(100, 101, 99, 100.5), (100.5, 103, 100.4, 102.8), (102.8, 103.5, 100.9, 103)])
    assert not [e for e in fvgs(df, atr(df, 3)) if e.bar == 7]  # low 100.9 < high 101 of bar 5


def test_swing_pivot_is_known_only_after_right_bars():
    rows = flat(5) + [(100, 104, 99.5, 103)] + flat(5)  # bar 5 is a clear swing high
    df = make_bars(rows)
    sh = [s for s in swings(df, 3, 3) if s.kind == "swing_high"]
    assert len(sh) == 1 and sh[0].bar == 5 and sh[0].known_bar == 8


def test_displacement_threshold_uses_previous_atr():
    rows = flat(30, 100, 0.5) + [(100, 103.1, 99.9, 103.0)]  # body 3.0, prior ATR 1.0 -> 3 ATR
    df = make_bars(rows)
    ev = displacements(df, atr(df, 14), min_atr=1.2)
    assert len(ev) == 1 and ev[0].direction == "bullish" and ev[0].attrs["body_atr"] == 3.0


def _structure_series():
    # up-leg making swing high at 110, pullback (swing low 104), new high -> BOS bullish,
    # then breakdown below the last swing low -> CHoCH bearish
    path = [100, 102, 104, 106, 108, 110, 108, 106, 104, 105, 106, 107, 108, 109, 111, 112, 111, 109, 107, 105, 103, 101, 100, 99]
    rows = []
    prev = path[0]
    for p in path:
        rows.append((prev, max(prev, p) + 0.2, min(prev, p) - 0.2, p))
        prev = p
    return make_bars(rows)


def test_bos_then_choch():
    df = _structure_series()
    sw = swings(df, 2, 2)
    br = structure_breaks(df, sw)
    kinds = [(e.kind, e.direction) for e in br]
    assert ("bos", "bullish") in kinds
    assert kinds.index(("bos", "bullish")) < kinds.index(("choch", "bearish"))
    for e in br:  # never uses a swing before it is confirmed
        assert e.bar >= df.index.get_indexer([df.index[e.attrs["swing_bar"]]])[0] + 2


def test_sweep_vs_break():
    rows = flat(10, 100, 0.5)
    rows[4] = (100, 100.5, 98.0, 99.8)  # swing low at 98.0
    rows += flat(5, 100, 0.5)
    rows += [(100, 100.4, 97.5, 99.0)]   # wick below 98, close back above -> SELL_SIDE sweep
    df = make_bars(rows)
    a = atr(df, 5)
    sw = swings(df, 3, 3)
    pools = [p for p in liquidity_pools(df, sw, a) if p.kind == "swing"]
    ev = sweeps(df, pools)
    assert len(ev) == 1 and ev[0].direction == "SELL_SIDE" and ev[0].attrs["extreme"] == 97.5 and ev[0].bar == 15

    rows2 = rows[:-1] + [(100, 100.4, 97.5, 97.7)]  # closes below the level -> break, not sweep
    df2 = make_bars(rows2)
    pools2 = [p for p in liquidity_pools(df2, swings(df2, 3, 3), atr(df2, 5)) if p.kind == "swing"]
    assert sweeps(df2, pools2) == []


def test_pool_used_once():
    rows = flat(10, 100, 0.5)
    rows[4] = (100, 100.5, 98.0, 99.8)
    rows += flat(5) + [(100, 100.4, 97.5, 99.0), (99.0, 99.5, 97.0, 99.2)]  # second wick through same level
    df = make_bars(rows)
    pools = [p for p in liquidity_pools(df, swings(df, 3, 3), atr(df, 5)) if p.kind == "swing" and p.level == 98.0]
    assert len(sweeps(df, pools)) == 1


def test_sessions_respect_new_york_dst():
    # 06:30 UTC on Mar 3 (EST, UTC-5) = 01:30 ET -> none; 07:30 UTC = 02:30 ET -> london
    winter = make_bars(flat(3), start="2026-03-03 06:30", freq="60min")
    assert list(session_labels(winter)) == ["none", "london", "london"]
    # in summer (EDT, UTC-4) 06:30 UTC = 02:30 ET -> london
    summer = make_bars(flat(1), start="2026-07-07 06:30")
    assert session_labels(summer)[0] == "london"


def test_htf_trend_uses_only_completed_bars():
    rows = [(100 + i * 0.1, 100.2 + i * 0.1, 99.9 + i * 0.1, 100.1 + i * 0.1) for i in range(600)]
    df = make_bars(rows)
    t = htf_trend(df, tf_mult=12, ema=10)
    assert t[0] == "none"
    assert t[-1] == "bullish"
    # changing the LAST bar must not change any earlier classification (no lookahead)
    rows2 = rows[:-1] + [(rows[-1][0], rows[-1][1], 50.0, 50.0)]
    t2 = htf_trend(make_bars(rows2), tf_mult=12, ema=10)
    assert (t[:-1] == t2[:-1]).all()


def test_first_touch():
    rows = flat(3) + [(100, 101, 99.5, 100.8), (100.8, 105, 100.7, 104.8), (104.8, 106, 102.0, 105.5),
                      (105.5, 106, 104, 105), (105, 105.5, 101.8, 103)]  # bar 7 trades back to 101.8 <= top 102
    df = make_bars(rows)
    f = [e for e in fvgs(df, atr(df, 2)) if e.direction == "bullish" and e.attrs["bottom"] == 101][0]
    assert first_touch(df, f, f.known_bar + 1, f.known_bar + 6) == 7
