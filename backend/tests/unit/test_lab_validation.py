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


def _tr(start, ep, d, limit):
    n = len(start)
    return Trades(start=np.array(start), ep=np.array(ep, float), d=np.array(d, np.int8), atr=np.ones(n),
                  limit=np.array(limit), t_entry=np.zeros(n, np.int64), t_end=np.zeros(n, np.int64),
                  own_net_r=np.full(n, np.nan), own_net_pts=np.full(n, np.nan))


ROWS = [(100, 100.5, 99.8, 100.2), (100.2, 101, 99.9, 100.8), (100.8, 103, 100.5, 102.5), (102.5, 102.6, 101, 101.2),
        (101.2, 101.5, 98.5, 99.0), (99.0, 99.5, 98.8, 99.2)]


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
