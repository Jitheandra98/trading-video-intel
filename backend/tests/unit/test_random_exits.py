import numpy as np
import pandas as pd

from tvie.backtest.engine import run_spec
from tvie.backtest.random_exits import Paths, Trades, extract_trades, paths, period_stats, simulate, twin_trades
from tvie.detectors.core import compute_features
from tvie.hypotheses.spec import HypothesisSpec


def _df(n=3000, seed=5):
    rng = np.random.default_rng(seed)
    c = 2000 + np.cumsum(rng.normal(0, 1.0, n))
    o = np.r_[c[0], c[:-1]] + rng.normal(0, 0.2, n)
    h = np.maximum(o, c) + rng.exponential(0.6, n)
    l = np.minimum(o, c) - rng.exponential(0.6, n)
    idx = pd.date_range("2019-01-07", periods=n, freq="15min", tz="UTC")
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c}, index=idx)


SPEC = HypothesisSpec.model_validate({
    "direction": "long", "anchor": {"event": "displacement", "params": {"direction": "bullish", "min_atr": 1.0}},
    "entry": {"type": "next_open"}, "stop": {"type": "atr", "atr_mult": 1.0}, "target": {"type": "r_multiple", "r": 2.0},
    "horizon_bars": 48})


def test_same_exit_reproduces_the_engine_trade_by_trade():
    df = _df()
    fs = compute_features(df)
    occ = [o for o in run_spec(df, SPEC, fs).occurrences if o.status == "QUALIFIED" and o.outcome]
    tr = extract_trades(df, fs, SPEC)
    assert len(tr) == len(occ) > 20
    sim = simulate(paths(df, tr, 48), tr, np.array([1.0]), np.array([2.0]))
    ours = sim.gross_pts[0] / sim.stop_pts[0]
    engine = np.array([o.features["gross_r"] for o in occ])
    assert np.allclose(ours, engine, atol=2e-3)
    assert np.allclose(tr.own_net_r, [o.r for o in occ])


def _manual(fav, adv, close_pnl, limit):
    T = len(fav)
    tr = Trades(start=np.zeros(T, int), ep=np.full(T, 100.0), d=np.ones(T, np.int8), atr=np.ones(T),
                limit=np.array(limit), t_entry=np.zeros(T, np.int64), t_end=np.zeros(T, np.int64),
                own_net_r=np.full(T, np.nan), own_net_pts=np.full(T, np.nan))
    fav = np.array(fav, float)
    fav[np.array(limit), 0] = -np.inf
    return tr, Paths(fav, np.array(adv, float), np.array(close_pnl, float))


def test_same_bar_is_a_loss_and_limit_bar_never_credits_target():
    # trade 0: stop and target both inside bar 1 -> loss. trade 1: limit fill, target touched only on the fill bar,
    # then time exit. trade 2: target on bar 2, stop never.
    tr, p = _manual(fav=[[0, 3, 0], [3, 0.5, 0.5], [0, 1, 2.5]], adv=[[0, 1.5, 0], [0, 0.2, 0.2], [0.2, 0.2, 0.2]],
                    close_pnl=[0.0, 0.4, 0.0], limit=[False, True, False])
    sim = simulate(p, tr, np.array([1.0]), np.array([2.0]))
    assert list(sim.code[0]) == [-1, 0, 1]
    assert np.allclose(sim.gross_pts[0], [-1.0, 0.4, 2.0])
    st = period_stats(sim, np.ones(3, bool), cost=0.0)
    assert st["n"][0] == 3 and np.isclose(st["net_r"][0], (-1 + 0.4 + 2) / 3) and np.isclose(st["win"][0], 2 / 3)


def test_twins_keep_direction_and_clock_time_and_respect_the_cutoff():
    df = _df(n=6000)
    fs = compute_features(df)
    tr = extract_trades(df, fs, SPEC)
    cutoff = df.index[4000].value
    tw = twin_trades(df, fs, tr, horizon=48, seed=1, max_end_ns=cutoff)
    assert 0 < len(tw) <= len(tr)
    et = df.index.tz_convert("America/New_York")
    clock = et.hour * 60 + et.minute
    assert set(np.unique(tw.d)) <= {1}
    assert all(clock[s] in set(clock[tr.start]) for s in tw.start)
    assert (tw.t_end < cutoff).all() and not tw.limit.any() and np.isnan(tw.own_net_r).all()
    inner = tr.take((tr.start > 3000) & (tr.start < 5000))       # every trade here has candidates on both sides
    full = twin_trades(df, fs, inner, horizon=48, seed=2)
    assert len(full) == len(inner) and (full.start != inner.start).all()   # never the trade's own bar
    gap_days = np.abs(full.t_entry - inner.t_entry) / 86_400e9
    assert (gap_days <= 30).all() and (gap_days >= 0.99).all()         # another day, within ±30 days
