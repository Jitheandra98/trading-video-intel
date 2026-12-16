"""Operationalizer v4 (2026-12-10): support/resistance, supply/demand, premium/discount, structure and gap map onto
engine primitives under stated definitions; the new detectors are causal."""
import numpy as np
import pandas as pd

from tvie.detectors.core import compute_features
from tvie.detectors.zones import dealing_range, level_tests, structure_state
from tvie.hypotheses.generator import operationalize_full


def _setup(direction, **slots):
    base = {"direction": direction, "context": [], "trigger": [], "confirmation": [], "entry": [], "target": [],
            "invalidation": [], "unassigned": [], "values": {}}
    for k, cs in slots.items():
        base[k] = [{"concept": c, "direction": None, "negated": False} for c in cs]
    return base


def test_support_long_is_a_held_level_anchor_with_assumption():
    r = operationalize_full(_setup("long", context=["SUPPORT"], confirmation=["CHOCH"]))
    assert r.faithful is not None and r.faithful.anchor.event == "level_test"
    assert r.faithful.anchor.params["mode"] == "hold"
    assert any("SUPPORT/RESISTANCE held" in a for a in r.assumptions)


def test_resistance_in_a_long_is_a_break():
    r = operationalize_full(_setup("long", trigger=["RESISTANCE"], confirmation=["DISPLACEMENT"]))
    assert r.faithful is not None and r.faithful.anchor.params["mode"] == "break"


def test_structure_premium_and_demand_map_to_filters_and_order_block():
    r = operationalize_full(_setup("long", context=["HIGHER_LOW", "DISCOUNT"], entry=["DEMAND"],
                                   confirmation=["DISPLACEMENT"]))
    assert r.faithful is not None
    feats = {f.feature: f.value for f in r.faithful.filters}
    assert feats["structure"] == ["hl"] and feats["dealing_range"] == "discount"
    assert any(st.event == "ob_created" for st in [r.faithful.anchor, *r.faithful.steps])


def test_negated_and_unknown_concepts_still_block():
    s = _setup("long", confirmation=["CHOCH"])
    s["context"] = [{"concept": "PREMIUM", "direction": None, "negated": True}]
    assert operationalize_full(s).faithful is None
    assert operationalize_full(_setup("long", confirmation=["CHOCH", "PROPULSION_BLOCK"])).faithful is None


def _bars(n=1500, seed=3):
    rng = np.random.default_rng(seed)
    c = 1800 + np.cumsum(rng.normal(0, 1, n))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) + rng.uniform(0, 1, n)
    l = np.minimum(o, c) - rng.uniform(0, 1, n)
    idx = pd.date_range("2020-01-06", periods=n, freq="15min", tz="UTC")
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": 0.0}, index=idx)


def test_new_detectors_are_causal():
    df = _bars()
    cut = 1000
    full, part = compute_features(df), compute_features(df.iloc[:cut])
    a = [(e.bar, e.direction, e.attrs["mode"]) for e in level_tests(df, full.pools, full.atr) if e.known_bar < cut - 70]
    b = [(e.bar, e.direction, e.attrs["mode"]) for e in level_tests(df.iloc[:cut], part.pools, part.atr) if e.known_bar < cut - 70]
    assert a == b and len(a) > 10
    assert (structure_state(df, full.swings)[: cut - 10] == structure_state(df.iloc[:cut], part.swings)[: cut - 10]).all()
    x, y = dealing_range(df)[:cut], dealing_range(df.iloc[:cut])
    assert np.allclose(x[np.isfinite(x)], y[np.isfinite(y)])
