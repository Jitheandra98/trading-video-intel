import numpy as np
import pandas as pd

from tvie.backtest import intrabar as ib
from tvie.detectors.core import compute_features, structure_breaks, sweeps


def _m1(n_min=15 * 600, seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-06 00:00", periods=n_min, freq="1min", tz="UTC")
    c = 1500 + np.cumsum(rng.normal(0, 0.4, n_min))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) + rng.random(n_min) * 0.3
    l = np.minimum(o, c) - rng.random(n_min) * 0.3
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c}, index=idx)


def _tf(m1):
    return m1.resample("15min", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()


def _arr(m1):
    return (m1.index.as_unit("ns").asi8, *(m1[k].to_numpy() for k in ("open", "high", "low", "close")))


def _key(evs):
    return sorted((e.kind, e.bar, e.direction) for e in evs)


def test_full_candle_matches_close_detectors():
    m1 = _m1()
    df = _tf(m1)
    fs = compute_features(df)
    P = {"ph": df["high"].to_numpy(), "pl": df["low"].to_numpy(), "pc": df["close"].to_numpy(),
         "t_ns": np.zeros(len(df), dtype=np.int64), "ep": df["close"].to_numpy()}
    assert _key(ib.early_structure(df, fs.swings, P)) == _key(structure_breaks(df, fs.swings))
    assert _key(ib.early_sweeps(df, fs.pools, P)) == _key(sweeps(df, fs.pools))


def test_partial_candle_ignores_unseen_minutes():
    """Scrambling the last k minutes of every candle (keeping the full 15m candles) must not change the early
    triggers or their entry prices: those minutes had not happened yet at entry time."""
    m1 = _m1()
    df = _tf(m1)
    fs = compute_features(df)
    k = 5
    P1 = ib.partial_bars(df, *_arr(m1), k_min=k)
    m2 = m1.copy()
    late = (m2.index.minute % 15) >= 15 - k + 1          # minutes strictly after the entry minute
    m2.loc[late, ["open", "high", "low", "close"]] += 7.0
    P2 = ib.partial_bars(df, *_arr(m2), k_min=k)
    for f in ("ph", "pl", "pc", "ep", "t_ns"):
        assert np.allclose(P1[f], P2[f], equal_nan=True), f
    assert _key(ib.early_structure(df, fs.swings, P1)) == _key(ib.early_structure(df, fs.swings, P2))
    assert _key(ib.early_sweeps(df, fs.pools, P1)) == _key(ib.early_sweeps(df, fs.pools, P2))


def test_entry_is_the_minute_after_the_snapshot():
    m1 = _m1()
    df = _tf(m1)
    P = ib.partial_bars(df, *_arr(m1), k_min=5)
    i = 10
    t = pd.Timestamp(P["t_ns"][i], tz="UTC")
    assert t == df.index[i] + pd.Timedelta(minutes=10)
    assert P["ep"][i] == m1.loc[t, "open"]
    assert P["pc"][i] == m1.loc[t - pd.Timedelta(minutes=1), "close"]
    assert P["ph"][i] == m1.loc[df.index[i]: t - pd.Timedelta(minutes=1), "high"].max()
