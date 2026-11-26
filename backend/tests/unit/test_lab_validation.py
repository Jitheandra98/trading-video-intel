import numpy as np
import pandas as pd

from tvie.backtest.random_exits import Trades
from tvie.lab.dollar import DollarExit, simulate_dollar
from tvie.lab.instruments import INSTRUMENTS, Costs
from tvie.lab.metrics import max_drawdown_usd, summarize
from tvie.validation.montecarlo import bootstrap_ci, equity_fan, placebo_test, ruin, shuffle_drawdown
from tvie.validation.overfitting import deflated_sharpe, min_track_record, pbo_cscv, psr, spa

MGC = INSTRUMENTS["MGC"]


def _df(rows):
    idx = pd.date_range("2020-03-02 14:00", periods=len(rows), freq="15min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


ROWS = [(100, 100.5, 99.8, 100.2), (100.2, 101, 99.9, 100.8), (100.8, 103, 100.5, 102.5), (102.5, 102.6, 101, 101.2),
        (101.2, 101.5, 98.5, 99.0), (99.0, 99.5, 98.8, 99.2)]


def _tr(start, ep, d, limit, df=None):
    n = len(start)
    ns = (df if df is not None else _df(ROWS)).index.as_unit("ns").asi8
    return Trades(start=np.array(start), ep=np.array(ep, float), d=np.array(d, np.int8), atr=np.ones(n),
                  limit=np.array(limit), t_entry=ns[np.array(start)], t_end=np.zeros(n, np.int64),
                  own_net_r=np.full(n, np.nan), own_net_pts=np.full(n, np.nan))


def test_stop_fills_at_the_open_when_price_gaps_through_it():
    rows = [(100, 100.4, 99.8, 100.1), (100.1, 100.3, 99.9, 100.0), (96.0, 96.5, 95.5, 96.2)]   # gap down 4 points
    df = _df(rows)
    t = simulate_dollar(df, _tr([0], [100.0], [1], [False], df), MGC, DollarExit(10, 50, 3), Costs(0, 0, 0))
    assert t.iloc[0].outcome == "stop" and np.isclose(t.iloc[0].gross_usd, -40.0) and bool(t.iloc[0].gap_fill)


def test_finer_execution_resolves_what_the_coarse_bar_cannot():
    # one 15m bar 99–101 holds both a $10 stop and a $10 target; on 5m the high came first
    coarse = _df([(100, 101, 99, 100.5), (100.5, 100.6, 100.4, 100.5)])
    idx = pd.date_range("2020-03-02 14:00", periods=6, freq="5min", tz="UTC")
    fine = pd.DataFrame([(100, 101, 99.9, 100.9), (100.9, 100.9, 99, 99.5), (99.5, 100.5, 99.4, 100.5),
                         (100.5, 100.6, 100.4, 100.5), (100.5, 100.6, 100.4, 100.5), (100.5, 100.6, 100.4, 100.5)],
                        columns=["open", "high", "low", "close"], index=idx)
    tr = _tr([0], [100.0], [1], [False], coarse)
    ex = DollarExit(10, 10, 1)
    assert simulate_dollar(coarse, tr, MGC, ex, Costs(0, 0, 0)).iloc[0].outcome == "stop"          # ambiguous -> stop
    from tvie.lab.dollar import Exec
    fine_t = simulate_dollar(coarse, tr, MGC, ex, Costs(0, 0, 0), execution=Exec.from_df(fine))
    assert fine_t.iloc[0].outcome == "target"


def test_signals_do_not_depend_on_the_exit():
    from tvie.lab.dollar import normalise, signal_key
    from tvie.hypotheses.spec import HypothesisSpec

    a = HypothesisSpec.model_validate({"direction": "long", "anchor": {"event": "sweep"},
                                       "target": {"type": "prior_swing"}, "stop": {"type": "fvg_far_edge"}})
    b = a.model_copy(update={"target": a.target.model_copy(update={"type": "r_multiple", "r": 5.0}), "horizon_bars": 9})
    assert signal_key(a, "x") == signal_key(b, "x")
    assert normalise(a).target.type == "r_multiple" and normalise(a).stop.type == "atr"


def test_dollar_target_long_with_costs():
    df = _df(ROWS)
    tr = _tr([0], [100.0], [1], [False])
    t = simulate_dollar(df, tr, MGC, DollarExit(stop_usd=10, target_usd=20, time_stop_bars=5), Costs.default(MGC))
    r = t.iloc[0]
    assert r.outcome == "target" and r.bars == 2
    assert np.isclose(r.gross_usd, 20.0) and np.isclose(r.cost_usd, 2 * 1.0 + 1.0) and np.isclose(r.net_usd, 17.0)


def test_dollar_short_stop_same_bar_and_limit_bar():
    df = _df(ROWS)
    # short from 100: stop $25 (2.5 pts) is hit on bar 2 (high 103) -> -$25, exit slippage 1 tick + entry slippage 1 tick
    t = simulate_dollar(df, _tr([0], [100.0], [-1], [False]), MGC, DollarExit(25, 10, 5), Costs.default(MGC))
    assert t.iloc[0].outcome == "stop" and np.isclose(t.iloc[0].gross_usd, -25) and np.isclose(t.iloc[0].cost_usd, 4.0)
    # bar 4 range 98.5–101.5 from an entry at 100 contains both a $10 stop and a $10 target -> stop
    t2 = simulate_dollar(df, _tr([4], [100.0], [1], [False]), MGC, DollarExit(10, 10, 1), Costs.default(MGC))
    assert t2.iloc[0].outcome == "stop"
    # limit entry on bar 2 at 101: bar 2 high 103 would hit a $10 target, but the fill bar never credits it
    t3 = simulate_dollar(df, _tr([2], [101.0], [1], [True]), MGC, DollarExit(30, 10, 3), Costs(1.0, 1.0, 1.0))
    assert t3.iloc[0].outcome == "target" and t3.iloc[0].bars == 1 and np.isclose(t3.iloc[0].cost_usd, 2.0)  # no slippage


def test_time_exit_one_at_a_time_and_daily_limit():
    df = _df(ROWS)
    tr = _tr([0, 1, 4], [100.0, 100.2, 101.2], [1, 1, -1], [False, False, False])
    t = simulate_dollar(df, tr, MGC, DollarExit(50, None, 2), Costs(0, 0, 0))
    # trade 0 exits on bar 2 at the close (102.5) -> +$25; signal at bar 1 overlaps and is skipped
    assert list(t.start) == [0, 4] and t.iloc[0].outcome == "time" and np.isclose(t.iloc[0].net_usd, 25.0)
    both = simulate_dollar(df, tr, MGC, DollarExit(50, None, 2), Costs(0, 0, 0), one_at_a_time=False)
    assert len(both) == 3
    capped = simulate_dollar(df, tr, MGC, DollarExit(50, None, 2), Costs(0, 0, 0), daily_target_usd=20)
    assert list(capped.start) == [0]           # +$25 reached the $20 daily target: rest of the day skipped


def test_drawdown_and_summary():
    assert max_drawdown_usd(np.array([10, -5, -10, 20, -30]))[0] == 30
    df = _df(ROWS)
    t = simulate_dollar(df, _tr([0], [100.0], [1], [False]), MGC, DollarExit(10, 20, 5), Costs.default(MGC))
    s = summarize(t, stop_usd=10)
    assert s["n"] == 1 and s["win_rate"] == 1.0 and np.isclose(s["cost_share_of_stop"], 0.3)


def test_psr_dsr_mintrl_properties():
    assert np.isclose(psr(0.0, 500, 0.0, 3.0), 0.5)
    rng = np.random.default_rng(1)
    x = rng.normal(0.05, 1.0, 1000)
    one, many = deflated_sharpe(x, 1), deflated_sharpe(x, 500)
    assert np.isclose(one["dsr"], one["psr"]) and many["dsr"] < one["dsr"]
    assert min_track_record(0.2, 0, 3) < min_track_record(0.05, 0, 3)


def test_pbo_noise_vs_skill():
    rng = np.random.default_rng(3)
    noise = rng.normal(0, 1, (160, 40))
    assert 0.3 < pbo_cscv(noise)["pbo"] < 0.7
    skill = noise.copy()
    skill[:, 7] += 1.0
    assert pbo_cscv(skill)["pbo"] < 0.05


def test_spa_noise_vs_skill():
    rng = np.random.default_rng(4)
    noise = rng.normal(0, 1, (600, 20))
    r = spa(noise, iters=400)
    assert r["p_spa"] > 0.05 and r["p_rc"] > 0.05
    skill = noise.copy()
    skill[:, 3] += 0.4
    s = spa(skill, iters=400)
    assert s["p_spa"] < 0.01 and s["best_variant"] == 3


def test_monte_carlo_basics():
    up = np.full(300, 10.0)
    assert ruin(up, 1000)["p_half"] == 0.0
    assert ruin(np.full(300, -50.0), 1000)["p_zero"] == 1.0
    assert shuffle_drawdown(np.full(50, 5.0))["observed"] == 0.0
    rng = np.random.default_rng(5)
    a, b = rng.normal(1, 3, 400), rng.normal(0, 3, 400)
    assert placebo_test(a, b)["p"] < 0.01 and placebo_test(b, rng.normal(0, 3, 400))["p"] > 0.01
    ci = bootstrap_ci(a)
    assert ci["low"] < a.mean() < ci["high"]
    fan = equity_fan(a, iters=300)
    assert fan["bands"]["5"][-1] < fan["bands"]["50"][-1] < fan["bands"]["95"][-1]


def test_no_edge_random_walk_gives_breakeven_win_rate_and_minus_cost():
    rng = np.random.default_rng(11)
    n = 200_000
    c = 1000 + np.cumsum(rng.normal(0, 0.5, n))
    o = np.r_[c[0], c[:-1]]
    h, l = np.maximum(o, c) + 0.05, np.minimum(o, c) - 0.05
    idx = pd.date_range("2015-01-05", periods=n, freq="5min", tz="UTC")
    df = pd.DataFrame({"open": o, "high": h, "low": l, "close": c}, index=idx)
    start = np.arange(50, n - 3000, 40)
    d = rng.choice([-1, 1], len(start))
    tr = _tr(start, o[start], d, np.zeros(len(start), bool), df)
    for S, G in ((20, 20), (20, 60), (50, 25)):
        t = simulate_dollar(df, tr, MGC, DollarExit(S, G, 2000), Costs(1.0, 0, 0), one_at_a_time=False)
        resolved = t[t.outcome != "time"]
        win = (resolved.outcome == "target").mean()
        assert abs(win - S / (S + G)) < 0.03, (S, G, win)
        se = t.gross_usd.std() / np.sqrt(len(t))
        assert abs(t.gross_usd.mean()) < 3 * se and np.isclose(t.cost_usd.mean(), 2.0)


def test_dsr_can_pass_for_a_real_edge_and_not_for_noise():
    rng = np.random.default_rng(9)
    T = 2340
    edge = rng.normal(2.0 / np.sqrt(252), 1.0, T)        # true annualised Sharpe 2
    noise = rng.normal(0.0, 1.0, T)
    assert deflated_sharpe(edge, n_trials=7566)["dsr"] > 0.9
    assert deflated_sharpe(noise, n_trials=7566)["dsr"] < 0.5


def test_stated_exit_conversion_and_fx_dollars():
    from tvie.lab.instruments import INSTRUMENTS, stated_to_usd

    assert stated_to_usd(3, "points", INSTRUMENTS["MGC"])[0] == 30
    assert stated_to_usd(10, "ticks", INSTRUMENTS["MGC"])[0] == 10
    assert abs(stated_to_usd(20, "pips", INSTRUMENTS["EURUSD"])[0] - 200) < 1e-9          # 20 pips × $10
    # USD/JPY: a 0.10 move on 100,000 units at 150 = $66.67
    assert abs(float(INSTRUMENTS["USDJPY"].usd_per_point_at(150.0)) * 0.10 - 66.6667) < 1e-3


def test_trades_across_missing_data_are_skipped():
    from tvie.lab.dollar import Exec
    rows = [(100, 100.2, 99.9, 100.1)] * 6
    idx = pd.DatetimeIndex(["2020-03-02 14:00", "2020-03-02 14:15", "2020-03-02 14:30",
                            "2020-03-02 16:00", "2020-03-02 16:15", "2020-03-02 16:30"], tz="UTC")   # 1.5 h hole
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)
    t = simulate_dollar(df, _tr([1], [100.0], [1], [False], df), MGC, DollarExit(50, 50, 4), Costs(0, 0, 0))
    assert len(t) == 0 and t.attrs["skipped_data_holes"] == 1


def test_quantum_flow_saved_rules_are_valid_builder_specs():
    from tvie.api.routers.lab import _saved_rules

    rules = _saved_rules()
    assert len(rules) >= 34                       # qf + station (+ owner, confluence)
    assert {rule["id"] for rule in rules} >= {"qf01_zone_ob_retest_buy", "qf12_killzone_choch_sell",
                                                "station01_appointment_buy", "station05_first_touch_sell"}
    assert all(rule["spec"]["direction"] in {"long", "short", "both"} for rule in rules)


def test_confluence_confirm_is_causal_and_filters():
    import numpy as np
    import pytest
    from tvie.backtest.engine import run_spec
    from tvie.hypotheses.spec import HypothesisSpec
    rng = np.random.default_rng(3)
    c = 100 + np.cumsum(rng.normal(0, 0.3, 3000))
    idx = pd.date_range("2021-01-04", periods=3000, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": c, "high": c + rng.uniform(0, .4, 3000), "low": c - rng.uniform(0, .4, 3000), "close": c + rng.normal(0, .1, 3000)}, index=idx)
    df["high"] = df[["open", "high", "close"]].max(axis=1); df["low"] = df[["open", "low", "close"]].min(axis=1)
    base = {"direction": "long", "anchor": {"event": "sweep", "params": {"side": "SELL_SIDE"}}, "entry": {"type": "next_open"}}
    plain = [o for o in run_spec(df, HypothesisSpec.model_validate(base)).occurrences if o.status == "QUALIFIED"]
    selfc = {**base, "confirm": [{"spec": base, "within_bars": 0}]}       # a rule confirms itself on its own bar
    same = [o for o in run_spec(df, HypothesisSpec.model_validate(selfc)).occurrences if o.status == "QUALIFIED"]
    assert len(plain) > 0 and len(same) == len(plain)
    later = {**base, "steps": [{"event": "displacement", "params": {"min_atr": 0.1, "min_body_frac": 0.0}, "within_bars": 50, "min_bars": 1}]}
    done = {o.steps[-1] for o in run_spec(df, HypothesisSpec.model_validate({**later, "allow_overlap": True})).occurrences
            if o.status in ("QUALIFIED", "NO_ENTRY", "OVERLAP", "INVALID") and o.steps}
    fut = {**base, "confirm": [{"spec": later, "within_bars": 0}]}        # must be COMPLETE on the anchor bar itself
    got = [o for o in run_spec(df, HypothesisSpec.model_validate(fut)).occurrences if o.status == "QUALIFIED"]
    assert len(got) < len(plain) and all(o.anchor_bar in done for o in got)   # never confirmed by a later completion
    with pytest.raises(ValueError):
        run_spec(df, HypothesisSpec.model_validate({**base, "confirm": [{"spec": {**base, "direction": "short"}}]}))


def test_new_signals_are_causal():
    """Every signal kind gives the same events on bars [0, k) whether or not later bars exist (no look-ahead)."""
    import numpy as np
    from tvie.detectors.signals import KINDS, compute
    rng = np.random.default_rng(5)
    n = 4000
    c = 100 + np.cumsum(rng.normal(0, 0.3, n)); c[1500] += 6                     # one real jump
    idx = pd.date_range("2021-03-01 13:00", periods=n, freq="5min", tz="UTC")
    df = pd.DataFrame({"open": np.r_[c[0], c[:-1]], "close": c}, index=idx)
    df["high"] = df[["open", "close"]].max(axis=1) + rng.uniform(0, .2, n)
    df["low"] = df[["open", "close"]].min(axis=1) - rng.uniform(0, .2, n)
    params = {"clock": {"at": "15:30", "momentum": {"start": "16:00", "end": "10:00"}}, "em_fade": {"start": "08:20", "k": 0.3, "narrow": 5.0},
              "em_break": {"start": "08:20", "k": 0.01}, "opening_range_break": {"start": "09:30"}}
    k = 2500
    for kind in KINDS:
        full = {(e.bar, e.direction) for e in compute(kind, params.get(kind, {}), df) if e.bar < k - 1}
        part = {(e.bar, e.direction) for e in compute(kind, params.get(kind, {}), df.iloc[:k]) if e.bar < k - 1}
        assert full == part, kind
    assert any(e.bar == 1500 and e.direction == "bullish" for e in compute("jump", {"k": 4}, df))



def test_both_directions_merge_one_position_at_a_time():
    import numpy as np
    from tvie.backtest.engine import run_spec
    from tvie.hypotheses.spec import HypothesisSpec, mirror
    rng = np.random.default_rng(11)
    n = 3000
    c = 100 + np.cumsum(rng.normal(0, 0.3, n))
    idx = pd.date_range("2021-01-04", periods=n, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": np.r_[c[0], c[:-1]], "close": c}, index=idx)
    df["high"] = df[["open", "close"]].max(axis=1) + rng.uniform(0, .3, n)
    df["low"] = df[["open", "close"]].min(axis=1) - rng.uniform(0, .3, n)
    base = {"direction": "long", "anchor": {"event": "sweep", "params": {"side": "SELL_SIDE"}}, "entry": {"type": "next_open"}}
    m = mirror(base, "short")
    assert m.anchor.params["side"] == "BUY_SIDE" and m.direction == "short"
    q = lambda sp: [o for o in run_spec(df, HypothesisSpec.model_validate(sp)).occurrences if o.status == "QUALIFIED"]
    L, S, B = q(base), q(m.model_dump()), q({**base, "direction": "both"})
    assert {o.direction for o in B} == {"long", "short"}
    assert len(B) <= len(L) + len(S) and len(B) > max(len(L), len(S))
    B.sort(key=lambda o: o.entry_bar)
    assert all(b.entry_bar > a.exit_bar for a, b in zip(B, B[1:]))          # never two positions at once


def test_signal_cache_is_keyed_on_the_bars_not_only_the_market(tmp_path, monkeypatch):
    """Bug 2026-11-26: every lake timeframe shares one sha256, so 5m signals were reused on 15m data."""
    import numpy as np
    from tvie.detectors.core import compute_features
    from tvie.hypotheses.spec import HypothesisSpec
    from tvie.lab import dollar
    rng = np.random.default_rng(2)
    n = 4000
    c = 100 + np.cumsum(rng.normal(0, 0.3, n))
    idx = pd.date_range("2021-01-04", periods=n, freq="5min", tz="UTC")
    df5 = pd.DataFrame({"open": np.r_[c[0], c[:-1]], "close": c}, index=idx)
    df5["high"] = df5[["open", "close"]].max(axis=1) + 0.1
    df5["low"] = df5[["open", "close"]].min(axis=1) - 0.1
    df15 = df5.resample("15min").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    spec = HypothesisSpec.model_validate({"direction": "long", "anchor": {"event": "sweep", "params": {"side": "SELL_SIDE"}}})
    a = dollar.signals(df5, compute_features(df5), spec, data_key="same-sha")
    b = dollar.signals(df15, compute_features(df15), spec, data_key="same-sha")
    assert len(b.start) == 0 or b.start.max() < len(df15)
    assert len(a.start) != len(b.start) or not np.array_equal(a.start, b.start)



def test_both_independent_sides_can_overlap_but_each_side_is_one_at_a_time():
    import numpy as np
    from tvie.backtest.engine import run_spec
    from tvie.hypotheses.spec import HypothesisSpec
    from tvie.lab.dollar import DollarExit, Exec, oat, simulate_dollar
    from tvie.lab.instruments import INSTRUMENTS, Costs
    from tvie.backtest.random_exits import extract_trades
    from tvie.detectors.core import compute_features
    rng = np.random.default_rng(13)
    n = 4000
    c = 100 + np.cumsum(rng.normal(0, 0.3, n))
    idx = pd.date_range("2021-01-04", periods=n, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": np.r_[c[0], c[:-1]], "close": c}, index=idx)
    df["high"] = df[["open", "close"]].max(axis=1) + rng.uniform(0, .3, n)
    df["low"] = df[["open", "close"]].min(axis=1) - rng.uniform(0, .3, n)
    base = {"direction": "both", "anchor": {"event": "sweep", "params": {}}, "entry": {"type": "next_open"}, "horizon_bars": 40}
    one = HypothesisSpec.model_validate(base)
    ind = HypothesisSpec.model_validate({**base, "both_mode": "independent"})
    q = lambda sp: [o for o in run_spec(df, sp).occurrences if o.status == "QUALIFIED"]
    assert len(q(ind)) > len(q(one))
    fs = compute_features(df)
    ex = DollarExit(200, 200, 40)
    t = simulate_dollar(df, extract_trades(df, fs, ind), INSTRUMENTS["MGC"], ex, Costs(0, 0, 0), one_at_a_time=oat(ind, True))
    for side in ("long", "short"):
        s_ = t[t.direction == side].sort_values("entry_time")
        assert (s_.entry_time.iloc[1:].to_numpy() > s_.exit_time.iloc[:-1].to_numpy()).all()   # one per side
    t = t.sort_values("entry_time")
    assert (t.entry_time.iloc[1:].to_numpy() <= t.exit_time.iloc[:-1].to_numpy()).any()           # sides overlap
