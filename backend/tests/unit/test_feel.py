import numpy as np
import pandas as pd

from tvie.detectors.feel import FEELINGS, feelings


def _df(n=3000, seed=5):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2021-03-01", periods=n, freq="5min", tz="UTC")
    c = 1800 + np.cumsum(rng.normal(0, 0.8, n))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) + rng.random(n)
    l = np.minimum(o, c) - rng.random(n)
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c}, index=idx)


def test_feel_is_causal():
    """Cutting the future off never changes the feeling of an earlier candle."""
    df = _df()
    full = feelings(df)
    for cut in (1500, 2200, 2900):
        part = feelings(df.iloc[:cut])
        assert list(part) == list(full[:cut])


def test_names_are_known():
    names = set(feelings(_df())) - {""}
    assert names and names <= set(FEELINGS)
