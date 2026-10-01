"""Zone detectors are causal: truncating the future never changes an event already known."""
import numpy as np
import pandas as pd

from tvie.detectors import zones
from tvie.detectors.core import compute_features


def _df(n=1500, seed=3):
    rng = np.random.default_rng(seed)
    c = 2000 + np.cumsum(rng.normal(0, 1.0, n))
    o = np.r_[c[0], c[:-1]] + rng.normal(0, 0.2, n)
    h = np.maximum(o, c) + rng.exponential(0.6, n)
    l = np.minimum(o, c) - rng.exponential(0.6, n)
    idx = pd.date_range("2020-01-06", periods=n, freq="5min", tz="UTC")
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c}, index=idx)


KINDS = ["ob_created", "breaker_created", "ifvg_created", "cisd", "rejection", "breakaway_gap", "suspension_block"]


def test_zone_detectors_are_causal():
    df = _df()
    full = compute_features(df)
    cut = 1000
    part = compute_features(df.iloc[:cut])
    for k in KINDS:
        a = {(e.bar, e.known_bar, e.direction) for e in full.zone(k, df) if e.known_bar < cut - 1}
        b = {(e.bar, e.known_bar, e.direction) for e in part.zone(k, df.iloc[:cut]) if e.known_bar < cut - 1}
        assert a == b, k
        assert all(e.known_bar >= e.bar for e in full.zone(k, df)), k


def test_breaker_flips_order_block_direction():
    df = _df()
    fs = compute_features(df)
    obs = {e.bar: e for e in fs.zone("ob_created", df)}
    for b in fs.zone("breaker_created", df):
        assert b.direction != obs[b.bar].direction and b.known_bar > obs[b.bar].known_bar


def test_every_definition_is_documented():
    for k in KINDS + ["reversal", "ote", "leg_retrace", "range_regime"]:
        assert k in zones.DEFINITIONS
