"""Ontology schema validation, normalisation, events, claims, setups, operationalisation."""
import json

import pytest
from pydantic import ValidationError

from tvie.hypotheses.generator import operationalize
from tvie.knowledge.claims import extract_claims
from tvie.knowledge.events import extract_speaker_events
from tvie.knowledge.setups import setup_from_parts
from tvie.knowledge.transcript_doc import TranscriptDoc
from tvie.ontology.normalizer import extract_mentions, normalize_text, parse_instruments, parse_timeframes
from tvie.ontology.registry import ONTOLOGY_DIR, Ontology, load_ontology


def test_ontology_loads_and_has_required_concepts():
    o = load_ontology()
    for k in ["FVG", "ORDER_BLOCK", "LIQUIDITY_SWEEP", "CHOCH", "BOS", "MSS", "DISPLACEMENT", "PDH", "PDL", "ASIA", "LONDON",
              "NY_AM", "NY_PM", "KILLZONE", "ENTRY", "STOP_LOSS", "TAKE_PROFIT", "R_MULTIPLE", "INVALIDATION", "BPR", "IFVG"]:
        assert k in o.keys
    assert o.version


def test_ontology_rejects_duplicate_keys():
    raw = json.loads((ONTOLOGY_DIR / "ontology_v1.json").read_text())
    raw["concepts"].append(raw["concepts"][0])
    with pytest.raises(ValidationError):
        Ontology.model_validate(raw)


def test_ontology_rejects_unknown_category():
    raw = json.loads((ONTOLOGY_DIR / "ontology_v1.json").read_text())
    raw["concepts"][0]["category"] = "astrology"
    with pytest.raises(ValidationError):
        Ontology.model_validate(raw)


@pytest.mark.parametrize("text,key", [("fair value gap", "FVG"), ("an FVG here", "FVG"), ("imbalance", "FVG"),
                                      ("change of character", "CHOCH"), ("the CHoCH", "CHOCH"), ("break of structure", "BOS"),
                                      ("order block", "ORDER_BLOCK"), ("previous day high", "PDH"), ("PDL", "PDL"),
                                      ("sell side liquidity", "SELL_SIDE_LIQUIDITY"), ("London killzone", "LONDON")])
def test_term_normalisation(text, key):
    assert key in {m.concept_key for m in extract_mentions(text)}


def test_original_phrase_preserved_and_asr_variant_low_confidence():
    m = [x for x in extract_mentions("we got a chock to the upside") if x.concept_key == "CHOCH"][0]
    assert m.surface == "chock" and m.match_kind == "asr_variant" and m.confidence < 0.7 and m.direction == "BULLISH"
    assert "CHoCH" in normalize_text("we got a chock")


def test_negation_and_hypothetical():
    ms = extract_mentions("I never trade order blocks. If price sweeps the lows I buy.")
    ob = [m for m in ms if m.concept_key == "ORDER_BLOCK"][0]
    sw = [m for m in ms if m.concept_key == "LIQUIDITY_SWEEP"][0]
    assert ob.negated and not ob.hypothetical
    assert sw.hypothetical


def test_timeframe_and_instrument_parsing():
    assert ("5m", "five minute chart") in parse_timeframes("on the five minute chart")
    assert parse_timeframes("4H bias")[0][0] == "4h"
    assert parse_timeframes("the daily")[0][0] == "1d"
    assert parse_instruments("gold is moving")[0][0] == "XAUUSD"


def _doc(*texts):
    return TranscriptDoc([{"id": f"s{i}", "start": i * 5.0, "end": i * 5.0 + 5, "text": t} for i, t in enumerate(texts)])


def test_sweep_composition_and_references():
    d = _doc("We took sell-side liquidity.", "Price retraces into the fair value gap.", "My stop is below the sweep low.")
    ev = extract_speaker_events(d, extract_mentions(d.text))
    types = [(e.type, e.direction) for e in ev]
    assert ("LIQUIDITY_SWEEP", "SELL_SIDE") in types
    assert not any(t == "FVG_CREATED" for t, _ in types)          # "into the FVG" is a reference
    assert sum(1 for t, _ in types if t == "LIQUIDITY_SWEEP") == 1  # "sweep low" is not a new sweep


def test_casual_speech_produces_no_events():
    d = _doc("Please check your phone.", "I can show you my resume.", "Thank you man.")
    assert extract_speaker_events(d, extract_mentions(d.text)) == []


def test_claim_rule_and_operationalisation():
    d = _doc("When price sweeps the Asian low during London and creates bullish displacement, "
             "I look for a retracement into the FVG.", "Then I target the buy side liquidity above.")
    cl = extract_claims(d, extract_mentions(d.text))
    assert len(cl) == 1 and cl[0].claim_type == "conditional_rule"
    assert d.text.find(cl[0].quote) >= 0  # quote is verbatim
    s = setup_from_parts(cl[0].conditions, cl[0].expectation)
    assert s["direction"] == "long"
    spec, unop, notes = operationalize(s)
    assert spec.anchor.event == "sweep" and spec.anchor.params["pool"] == "asia"
    assert [x.event for x in spec.steps] == ["displacement", "fvg_created"]
    assert spec.filters[0].value == ["london"]
    assert spec.entry.type == "fvg_first_touch" and spec.target.type == "prior_swing"


def test_narration_is_not_a_claim():
    d = _doc("Price just swept the sell-side liquidity, and then closed back above.")
    assert extract_claims(d, extract_mentions(d.text)) == []


def test_unoperationalisable_setup_is_discovered_not_testable():
    s = setup_from_parts([{"concept": "PROPULSION_BLOCK", "direction": None}, {"concept": "ORDER_BLOCK", "direction": "BEARISH"}], [])  # PREMIUM maps since v4
    spec, unop, notes = operationalize(s)
    assert spec is None or "ORDER_BLOCK" in unop


def test_unpunctuated_monologue_is_not_one_giant_rule():
    words = ("i am just checking how the market moved from yesterday you can see the zones if you look at the "
             "four hour window everything reacts to zones and the asia session opens and price moves long").split()
    segs = [" ".join(words[i:i + 8]) for i in range(0, len(words), 8)] * 4
    d = _doc(*segs)
    assert all(len(c.quote.split()) <= 60 for c in extract_claims(d, extract_mentions(d.text)))


# ---- audit F1: no silent substitutions --------------------------------------------------------------
from tvie.hypotheses.generator import operationalize_full  # noqa: E402


def _s(conds, exps=()):
    return setup_from_parts([{"concept": c, "direction": d, "negated": n} for c, d, n in conds],
                            [{"concept": c, "direction": d, "negated": n} for c, d, n in exps])


def test_cisd_compiles_under_a_stated_definition():
    r = operationalize_full(_s([("LIQUIDITY_SWEEP", "SELL_SIDE", False), ("CISD", "BULLISH", False)]))
    assert r.faithful is not None and r.faithful.steps[0].event == "cisd"
    assert any(a.startswith("CISD:") for a in r.assumptions)          # definition is visible, not silent


def test_ote_and_consequent_encroachment_entries():
    ote = operationalize_full(_s([("LIQUIDITY_SWEEP", "SELL_SIDE", False), ("DISPLACEMENT", "BULLISH", False)],
                                 [("OTE", None, False)]))
    assert ote.faithful.entry.type == "ote" and ote.faithful.stop.type == "leg_origin"
    assert any(a.startswith("OTE:") for a in ote.assumptions)
    ce = operationalize_full(_s([("LIQUIDITY_SWEEP", "SELL_SIDE", False), ("DISPLACEMENT", "BULLISH", False)],
                                [("CONSEQUENT_ENCROACHMENT", None, False)]))
    assert ce.faithful is not None and ce.faithful.entry.type == "fvg_ce"


def test_retracement_without_zone_uses_leg_retrace_never_next_open():
    r = operationalize_full(_s([("LIQUIDITY_SWEEP", "SELL_SIDE", False), ("CHOCH", "BULLISH", False)],
                               [("RETRACEMENT", None, False)]))
    assert r.faithful.entry.type == "leg_retrace" and r.faithful.entry.level == 0.5
    assert any(a.startswith("RETRACEMENT:") for a in r.assumptions)


def test_order_block_compiles_and_negation_still_blocks():
    ob = operationalize_full(_s([("LIQUIDITY_SWEEP", "SELL_SIDE", False), ("ORDER_BLOCK", "BULLISH", False)]))
    assert ob.faithful is not None and ob.faithful.steps[0].event == "ob_created"
    assert any(a.startswith("ORDER_BLOCK:") for a in ob.assumptions)
    neg = operationalize_full(_s([("LIQUIDITY_SWEEP", "SELL_SIDE", False), ("DISPLACEMENT", "BULLISH", False),
                                  ("ORDER_BLOCK", None, True)]))
    assert neg.faithful is None and "NOT ORDER_BLOCK" in neg.unsupported


def test_unstated_defaults_are_recorded_as_assumptions():
    r = operationalize_full(_s([("LIQUIDITY_SWEEP", "SELL_SIDE", False), ("DISPLACEMENT", "BULLISH", False)]))
    assert r.faithful is not None
    assert any("2R" in a for a in r.assumptions) and any("displacement threshold" in a for a in r.assumptions)
