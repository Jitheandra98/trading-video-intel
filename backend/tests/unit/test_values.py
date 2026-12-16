from tvie.knowledge.values import extract_values, normalise_numbers


def test_spoken_numbers_are_normalised():
    assert normalise_numbers("the seventy point five percent level") == "the 70.5 percent level"
    assert "25 pips" in normalise_numbers("a twenty five pips stop")
    assert normalise_numbers("one to three") == "1 to 3"


def test_stop_target_and_risk_reward():
    v = extract_values("I put my stop loss 10 pips below the low and target 30 pips, that is a 1:3 risk to reward.")
    assert v["stops"][0]["value"] == 10 and v["stops"][0]["unit"] == "pips"
    assert v["targets"][0]["value"] == 30
    assert v["risk_reward"][0]["ratio"] == 3.0
    w = extract_values("risk reward of one to three, risking 5 points to make 15")
    assert {r["ratio"] for r in w["risk_reward"]} == {3.0}
    assert extract_values("I'm looking for 2R on this trade")["r_multiples"][0]["value"] == 2


def test_retracement_percentages_and_bare_fib_levels():
    v = extract_values("Wait for price to retrace into the seventy point five percent of the leg, the OTE.")
    assert v["levels_pct"][0]["value"] == 70.5
    assert extract_values("enter at the 62 level of the fib")["levels_pct"][0]["value"] == 62
    assert extract_values("the 50% of the fair value gap is consequent encroachment")["levels_pct"][0]["value"] == 50


def test_clock_windows_and_named_times():
    v = extract_values("Only take it between 2 and 5 am New York time.")
    assert v["times"][0]["start"] == "02:00" and v["times"][0]["end"] == "05:00" and v["times"][0]["tz"] == "NY"
    w = extract_values("the silver bullet from 10 to 11 am, after the midnight open")
    starts = {(t["start"], t["end"]) for t in w["times"]}
    assert ("10:00", "11:00") in starts and ("00:00", None) in starts
    assert extract_values("at 9:30 the market opens")["times"][0]["start"] == "09:30"
    # a ratio is not a time
    assert not extract_values("a risk to reward of 1 to 3")["times"]


def test_timeframe_roles_and_management():
    v = extract_values("Get your bias on the daily chart, then drop down to the one minute chart for your entry.")
    roles = {t["tf"]: t["role"] for t in v["timeframes"]}
    assert roles.get("1d") == "bias" and roles.get("1m") == "entry"
    m = extract_values("Move the stop to break even after the first target and take partials, then trail your stop.")
    acts = {x["action"] for x in m["management"]}
    assert {"breakeven", "partial", "trail", "move_stop"} <= acts


def test_plain_sentence_has_no_values():
    v = extract_values("Price swept the sell-side liquidity and displaced higher.")
    assert v["n_values"] == 0


def test_then_merge_only_joins_the_very_next_sentence():
    from tvie.knowledge.claims import extract_claims
    from tvie.knowledge.transcript_doc import TranscriptDoc
    from tvie.ontology.normalizer import extract_mentions

    text = ("If price sweeps the sell side liquidity then I look for a bullish fair value gap. "
            "The weather was nice today and the market was quiet. "
            "Then I target the buy side liquidity above the old high.")
    doc = TranscriptDoc([{"id": "s1", "start": 0.0, "end": 30.0, "text": text, "confidence": 1.0, "words": None}])
    claims = extract_claims(doc, extract_mentions(doc.text))
    assert claims and "target" not in claims[0].quote.lower()


def test_timeframe_words_are_not_directions():
    from tvie.ontology.normalizer import extract_mentions

    for text in ("price swept liquidity on the lower timeframe, wait for a market structure shift",
                 "as long as the fair value gap holds the order block is valid"):
        dirs = {m.direction for m in extract_mentions(text)}
        assert "BEARISH" not in dirs and "BULLISH" not in dirs, (text, dirs)


def _setup(conds, values):
    return {"direction": "long", "context": [], "trigger": [{"concept": "LIQUIDITY_SWEEP", "direction": "SELL_SIDE", "negated": False}],
            "confirmation": [{"concept": c, "direction": "BULLISH", "negated": False} for c in conds], "entry": [],
            "invalidation": [], "target": [], "unassigned": [], "values": values}


def test_stated_values_reach_the_compiled_rule():
    from tvie.hypotheses.generator import operationalize_full

    v = extract_values("After the sweep I take a 1:3 risk to reward trade between 10 and 11 am New York time.")
    r = operationalize_full(_setup(["DISPLACEMENT"], v))
    spec = r.faithful
    assert spec.target.r == 3.0
    tw = [f for f in spec.filters if f.feature == "time_window"]
    w = tw[0].params["windows"][0]
    assert w["start"] == "10:00" and w["end"] == "11:00"
    assert not any("2R" in a for a in r.assumptions)


def test_unassigned_concepts_block_the_faithful_rule_but_keep_a_variant():
    from tvie.hypotheses.generator import operationalize_full

    s = _setup(["CHOCH"], {})
    s["unassigned"] = [{"concept": "BPR", "direction": None, "negated": False}]   # SUPPORT maps since v4
    r = operationalize_full(s)
    assert r.faithful is None and "BPR" in r.unsupported and r.approx is not None


def test_a_long_or_short_trade_keeps_its_direction():
    from tvie.ontology.normalizer import extract_mentions

    m = extract_mentions("Once price retraces to the order block, take a short entry with the stop above the zone.")
    assert any(x.concept_key == "SHORT" for x in m)
    assert not any(x.concept_key == "LONG" for x in extract_mentions("this can take a long time to form"))


def test_round2_extractor_misreads():
    v = extract_values("Place the stop loss 10 to 20 pips below the last swing low.")
    assert v["stops"][0]["min"] == 10 and v["stops"][0]["max"] == 20
    m = extract_values("Move the stop to break even at 1R.")
    assert not m["stops"] and m["management"][0]["action"] == "breakeven"
    r = extract_values("I risk 10 points to make 30.")
    assert r["stops"][0]["value"] == 10 and r["risk_reward"][0]["ratio"] == 3
    t = extract_values("Trade the 9:30 to 10 window on the 1 minute chart with a 15 minute bias.")
    roles = {x["tf"]: x["role"] for x in t["timeframes"]}
    assert roles.get("15m") == "bias" and roles.get("1m") != "bias"
    z = extract_values("enter in the OTE zone between 62% to 79% of the leg")
    assert z["levels_pct"][0]["min"] == 62 and z["levels_pct"][0]["max"] == 79


def test_two_windows_become_one_filter():
    from tvie.hypotheses.generator import operationalize_full

    v = extract_values("The sweep should happen in London (3 to 6 am) or New York (8:30 to 11:30 am).")
    spec = operationalize_full(_setup(["DISPLACEMENT"], v)).faithful
    tw = [f for f in spec.filters if f.feature == "time_window"][0]
    assert len(tw.params["windows"]) == 2
