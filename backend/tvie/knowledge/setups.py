"""Setup construction: claims / event sequences -> standardized setup objects.

setup = {context, trigger, confirmation, entry, invalidation, target, direction}
Slot assignment depends on concept *and* on whether it appeared in the condition or the
expectation part of a rule (a liquidity pool in the "then" part is a target, not a trigger).
"""
from __future__ import annotations

from typing import Any

TRIGGER = {"LIQUIDITY_SWEEP", "STOP_HUNT", "SELL_SIDE_LIQUIDITY", "BUY_SIDE_LIQUIDITY", "PDH", "PDL", "PWH", "PWL",
           "ASIA_HIGH", "ASIA_LOW", "SESSION_HIGH", "SESSION_LOW", "EQUAL_HIGHS", "EQUAL_LOWS", "SWING_HIGH", "SWING_LOW",
           "TURTLE_SOUP"}
CONFIRM = {"DISPLACEMENT", "IMPULSE", "FVG", "IFVG", "CHOCH", "BOS", "MSS", "REJECTION", "ORDER_BLOCK", "BREAKER",
           "EXPANSION", "REVERSAL", "CISD", "SIBI", "BISI", "BULLISH_OB_CANDLE", "BEARISH_OB_CANDLE", "SUSPENSION_BLOCK",
           "REJECTION_BLOCK", "PROPULSION_BLOCK", "LIQUIDITY_VOID", "BREAKAWAY_GAP"}
ENTRY = {"RETRACEMENT", "RETEST", "FIRST_TOUCH", "MITIGATION", "ENTRY", "OTE", "CONSEQUENT_ENCROACHMENT"}
CONTEXT = {"HTF_BIAS", "TREND", "ASIA", "LONDON", "NY_AM", "NY_PM", "KILLZONE", "PREMIUM", "DISCOUNT", "RANGE",
           "PD_ARRAY", "MARKET_MAKER_MODEL"}
TARGET = {"TARGET", "TAKE_PROFIT", "LIQUIDITY_RUN", "EXTERNAL_LIQUIDITY", "CONTINUATION"}
INVALID = {"INVALIDATION", "STOP_LOSS"}
SIDE_TO_DIR = {"SELL_SIDE": "long", "BUY_SIDE": "short"}   # sweeping sell-side -> bullish idea
DIR_TO_TRADE = {"BULLISH": "long", "BEARISH": "short"}
EVENT_TO_CONCEPT = {"FVG_CREATED": "FVG", "SUPPLY_ZONE": "SUPPLY", "DEMAND_ZONE": "DEMAND"}


def _item(c: dict) -> dict:
    return {"concept": c["concept"], "direction": c.get("direction"), "negated": c.get("negated", False)}


def setup_from_parts(conditions: list[dict], expectation: list[dict]) -> dict[str, Any]:
    s: dict[str, Any] = {"context": [], "trigger": [], "confirmation": [], "entry": [], "invalidation": [],
                         "target": [], "unassigned": []}
    for part, items in (("if", conditions), ("then", expectation)):
        for c in items:
            k = c["concept"]
            it = _item(c)
            if k in CONTEXT:
                s["context"].append(it)
            elif k in INVALID:
                s["invalidation"].append(it)
            elif k in TRIGGER and part == "if":
                s["trigger"].append(it)
            elif k in TRIGGER and part == "then":
                s["target"].append(it)
            elif k in ENTRY:
                s["entry"].append(it)
            elif k in CONFIRM:
                # an FVG/OB named in the expectation part ("retrace into the FVG") is the entry zone
                (s["entry"] if part == "then" and k in ("FVG", "ORDER_BLOCK", "BREAKER", "IFVG", "SIBI", "BISI", "BULLISH_OB_CANDLE",
                                                        "BEARISH_OB_CANDLE") else s["confirmation"]).append(it)
            elif k in TARGET:
                s["target"].append(it)
            else:
                s["unassigned"].append(it)
    for slot in ("context", "trigger", "confirmation", "entry", "invalidation", "target", "unassigned"):
        seen, uniq = set(), []
        for it in s[slot]:
            k = (it["concept"], it.get("direction"), it["negated"])
            if k not in seen:
                seen.add(k)
                uniq.append(it)
        s[slot] = uniq
    s["direction"] = infer_direction(s)
    return s


def infer_direction(s: dict[str, Any]) -> str | None:
    votes: dict[str, float] = {"long": 0.0, "short": 0.0}
    for it in s["trigger"]:
        if it["negated"]:
            continue
        d = SIDE_TO_DIR.get(it.get("direction") or "")
        if d:
            votes[d] += 2
    for slot in ("confirmation", "entry", "context"):
        for it in s[slot]:
            d = DIR_TO_TRADE.get(it.get("direction") or "")
            if d and not it["negated"]:
                votes[d] += 1
    for it in s["target"]:
        d = {"BUY_SIDE": "long", "SELL_SIDE": "short"}.get(it.get("direction") or "") or DIR_TO_TRADE.get(it.get("direction") or "")
        if d:
            votes[d] += 1
    if votes["long"] == votes["short"]:
        return None
    return max(votes, key=votes.get)


def setup_from_sequence(events: list[dict]) -> dict[str, Any]:
    """events: [{type, direction}] in order. The final events after an entry-type are the expectation."""
    conds, exps = [], []
    seen_entry = False
    for e in events:
        concept = EVENT_TO_CONCEPT.get(e["type"], e["type"])
        item = {"concept": concept, "direction": e.get("direction"), "negated": False}
        if concept in ENTRY:
            seen_entry = True
            conds.append(item)
        elif seen_entry and concept in TARGET | TRIGGER:
            exps.append(item)
        else:
            conds.append(item)
    return setup_from_parts(conds, exps)


def setup_fingerprint(s: dict[str, Any]) -> str:
    def keyset(slot: str) -> str:
        return ",".join(sorted({f"{i['concept']}{'!' if i['negated'] else ''}" for i in s.get(slot, [])}))

    return "|".join([s.get("direction") or "?", "T:" + keyset("trigger"), "C:" + keyset("confirmation"),
                     "E:" + keyset("entry"), "X:" + keyset("context")])


def setup_is_meaningful(s: dict[str, Any]) -> bool:
    """A setup needs at least a trigger or a confirmation plus one more structural element."""
    n_struct = len(s["trigger"]) + len(s["confirmation"]) + len(s["entry"])
    return n_struct >= 2 and (bool(s["trigger"]) or bool(s["confirmation"]))


def sequence_is_setup(events: list[dict]) -> bool:
    """A narrated event chain is a setup only if a liquidity trigger is followed by a confirmation
    (e.g. sweep -> displacement/FVG/CHoCH). Otherwise it is just the order of commentary."""
    seen_trigger = False
    for e in events:
        concept = EVENT_TO_CONCEPT.get(e["type"], e["type"])
        if concept in TRIGGER or e["type"] == "LIQUIDITY_SWEEP":
            seen_trigger = True
        elif seen_trigger and concept in CONFIRM:
            return True
    return False
