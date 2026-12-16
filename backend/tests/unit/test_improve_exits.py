import numpy as np
import pandas as pd

from tvie.backtest.random_exits import Trades
from tvie.detectors.core import compute_features
from tvie.hypotheses.spec import HypothesisSpec
from tvie.lab.dollar import DollarExit, Exec, simulate_dollar
from tvie.lab.exits import ExitFamily, simulate_family
from tvie.lab.improve import variants
from tvie.lab.instruments import Costs, instrument_for


def _spec():
    return HypothesisSpec.model_validate({
        "direction": "long", "anchor": {"event": "sweep", "params": {"side": "SELL_SIDE", "lookback": 20}, "within_bars": 5},
        "steps": [{"event": "bos", "params": {"direction": "bullish"}, "within_bars": 12}],
        "filters": [{"feature": "htf_trend", "op": "eq", "value": "bullish", "params": {"tf_mult": 12, "ema": 50}}],
        "entry": {"type": "next_open"}, "horizon_bars": 96})


def test_variants_cover_timing_numbers_and_ablation():
    vs = variants(_spec())
    groups = {v["group"] for v in vs}
    assert {"base", "timing", "param", "ablation"} <= groups
    labels = " | ".join(v["label"] for v in vs)
    assert "entry timing = last_5m" in labels and "without step 1 (bos)" in labels and "without filter htf_trend" in labels
    for v in vs:                                       # every variant is a valid rule
        HypothesisSpec.model_validate(v["spec"])


def _market(n=60 * 24 * 20, seed=2):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2021-01-04", periods=n, freq="1min", tz="UTC")
    c = 1800 + np.cumsum(rng.normal(0, 0.3, n))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) + rng.random(n) * 0.2
    l = np.minimum(o, c) - rng.random(n) * 0.2
    m1 = pd.DataFrame({"open": o, "high": h, "low": l, "close": c}, index=idx)
    m15 = m1.resample("15min", label="left", closed="left").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return m1, m15


def test_exit_lab_fixed_matches_engine():
    m1, df = _market()
    X = Exec.from_df(m1)
    fs = compute_features(df)
    rng = np.random.default_rng(1)
    starts = np.sort(rng.choice(np.arange(20, len(df) - 120), 150, replace=False))
    ns = df.index.as_unit("ns").asi8
    tr = Trades(start=starts, ep=df["open"].to_numpy()[starts], d=rng.choice([-1, 1], len(starts)).astype(np.int8),
                atr=np.ones(len(starts)), limit=np.zeros(len(starts), bool), t_entry=ns[starts], t_end=ns[starts + 96],
                own_net_r=np.full(len(starts), np.nan), own_net_pts=np.full(len(starts), np.nan))
    inst = instrument_for("XAUUSD")
    costs = Costs.default(inst)
    a = simulate_dollar(df, tr, inst, DollarExit(60, 40, 96), costs, execution=X)
    b = simulate_family(df, fs, tr, X, inst, costs, ExitFamily("fixed", 60, 40, 96))
    assert len(a) == len(b)
    assert abs(a["net_usd"].sum() - b["net_usd"].sum()) <= 0.02 * a["net_usd"].abs().sum() + 5
