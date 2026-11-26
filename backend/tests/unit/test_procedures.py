from tvie.knowledge.procedures import assemble


def test_recipe_article_becomes_one_setup_with_its_stop_and_target():
    texts = ["What is the Buy Model?", "It is a model.",
             "How to Trade the Buy Model", "#1 Find liquidity",
             "Wait for price to sweep the sell side liquidity below the Asian low.",
             "#2 Confirm", "Look for a bullish fair value gap and a break of structure.",
             "#3 Set Stop Loss", "Place your stop loss 15 pips below the swing low.",
             "#4 Set Profit Target", "Target the buy side liquidity with a 1:3 risk to reward.",
             "Conclusion", "Practice first."]
    segs = [{"id": f"s{i}", "text": t} for i, t in enumerate(texts)]
    out = assemble(segs, "ICT Buy Model")
    assert len(out) == 1
    s = out[0]
    assert s["direction"] == "long" and s["origin"] == "procedure"
    assert s["values"]["stops"][0]["value"] == 15 and s["values"]["stops"][0]["segment_id"] == "s8"
    assert s["values"]["risk_reward"][0]["ratio"] == 3
    assert {p["segment_id"] for p in s["provenance"]} >= {"s4", "s6", "s8", "s10"}
