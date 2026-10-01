"""Hypothesis generation: grouped setups -> testable hypotheses.

A hypothesis records:
* ontology-level ``conditions`` and ``outcome`` (what the videos suggest),
* an operational ``test_spec`` (HypothesisSpec) when every *required* element maps to a
  deterministic detector, and the list of concepts that could NOT be operationalized,
* ``video_sample_count`` = how many video setups support it. This is NOT statistical
  evidence of edge; it only says how often the idea was expressed.

Status is DISCOVERED (not testable yet) or READY_FOR_TEST. The generator never sets
SUPPORTED; only a human can, after a historical test.
"""
from __future__ import annotations

import hashlib
from typing import Any

from tvie.hypotheses.spec import EntrySpec, Filter, HypothesisSpec, Step, StopSpec, TargetSpec
from tvie.ontology.registry import load_ontology

GENERATOR = "setup_operationalizer_v1"

SESSION_CONCEPTS = {"ASIA": "asia", "LONDON": "london", "NY_AM": "ny_am", "NY_PM": "ny_pm"}
POOL_FROM_CONCEPT = {"PDH": "pdh", "PDL": "pdl", "PWH": "pwh", "PWL": "pwl", "ASIA_HIGH": "asia", "ASIA_LOW": "asia",
                     "SESSION_HIGH": "prev_session", "SESSION_LOW": "prev_session", "EQUAL_HIGHS": "equal",
                     "EQUAL_LOWS": "equal", "SELL_SIDE_LIQUIDITY": "swing", "BUY_SIDE_LIQUIDITY": "swing",
                     "SWING_HIGH": "swing", "SWING_LOW": "swing", "LIQUIDITY_SWEEP": "swing", "STOP_HUNT": "swing",
                     "TURTLE_SOUP": "swing"}
CONFIRM_ORDER = ["DISPLACEMENT", "IMPULSE", "FVG", "SIBI", "BISI", "CHOCH", "MSS", "CISD", "BOS"]
CONFIRM_PRIMITIVE = {"DISPLACEMENT": "displacement", "IMPULSE": "displacement", "FVG": "fvg_created", "SIBI": "fvg_created",
                     "BISI": "fvg_created", "CHOCH": "choch", "MSS": "choch", "BOS": "bos",
                     "CISD": "choch"}  # CISD approximated by CHoCH (noted in docs/ONTOLOGY.md)
DEFAULT_WITHIN = {"displacement": 3, "fvg_created": 2, "choch": 12, "bos": 12}
# Concepts handled by slot logic even though they have no detector of their own
HANDLED = set(SESSION_CONCEPTS) | {"RETRACEMENT", "RETEST", "FIRST_TOUCH", "MITIGATION", "ENTRY", "TARGET", "OTE",
                                    "CONSEQUENT_ENCROACHMENT",
                                    "TAKE_PROFIT", "LIQUIDITY_RUN", "EXTERNAL_LIQUIDITY", "CONTINUATION",
                                    "INVALIDATION", "STOP_LOSS", "HTF_BIAS", "TREND"} | set(POOL_FROM_CONCEPT) | set(CONFIRM_PRIMITIVE)


def operationalize(setup: dict[str, Any]) -> tuple[HypothesisSpec | None, list[str], list[str]]:
    """Return (spec or None, unoperationalized concepts, notes)."""
    onto = load_ontology()
    notes: list[str] = []
    direction = setup.get("direction")
    all_items = [i for slot in ("context", "trigger", "confirmation", "entry", "target", "invalidation", "unassigned")
                 for i in setup.get(slot, [])]
    unop = sorted({i["concept"] for i in all_items if i["concept"] not in HANDLED and not i["negated"]})
    if direction not in ("long", "short"):
        return None, unop, ["trade direction could not be resolved from the source"]
    bull = direction == "long"
    side = "SELL_SIDE" if bull else "BUY_SIDE"
    mdir = "bullish" if bull else "bearish"

    triggers = [i for i in setup.get("trigger", []) if not i["negated"]]
    confirms = [i for i in setup.get("confirmation", []) if not i["negated"] and i["concept"] in CONFIRM_PRIMITIVE]
    confirms.sort(key=lambda i: CONFIRM_ORDER.index(i["concept"]))
    steps: list[Step] = []
    anchor: Step | None = None
    if triggers:
        pools = [POOL_FROM_CONCEPT.get(t["concept"], "swing") for t in triggers]
        specific = [p for p in pools if p != "swing"]
        pool = specific[0] if specific else "swing"
        anchor = Step(event="sweep", params={"side": side, "pool": pool, "lookback": 20 if pool in ("swing", "equal") else None})
        anchor.params = {k: v for k, v in anchor.params.items() if v is not None}
    seen = set()
    for c in confirms:
        prim = CONFIRM_PRIMITIVE[c["concept"]]
        if prim in seen:
            continue
        seen.add(prim)
        params: dict[str, Any] = {"direction": mdir}
        op = onto.concept(c["concept"]).operational
        if op and prim == "displacement":
            params["min_atr"] = op.params.get("min_atr", 1.2)
        step = Step(event=prim, params=params, within_bars=DEFAULT_WITHIN[prim])
        if anchor is None:
            anchor = step
        else:
            steps.append(step)
    if anchor is None:
        return None, unop, ["no operationalizable trigger or confirmation"]

    filters: list[Filter] = []
    sessions = sorted({SESSION_CONCEPTS[i["concept"]] for i in setup.get("context", []) if i["concept"] in SESSION_CONCEPTS
                       and not i["negated"]})
    if sessions:
        filters.append(Filter(feature="session", op="in", value=sessions))
    for i in setup.get("context", []):
        if i["concept"] in ("HTF_BIAS", "TREND") and i.get("direction") in ("BULLISH", "BEARISH") and not i["negated"]:
            filters.append(Filter(feature="htf_trend", op="eq", value=i["direction"].lower(), params={"tf_mult": 12, "ema": 50}))
            break

    entry_concepts = {i["concept"] for i in setup.get("entry", [])}
    has_fvg = "fvg_created" in seen
    wants_retrace = bool(entry_concepts & {"RETRACEMENT", "RETEST", "FIRST_TOUCH", "MITIGATION", "FVG", "SIBI", "BISI",
                                           "CONSEQUENT_ENCROACHMENT", "OTE"})
    if wants_retrace and not has_fvg and entry_concepts & {"FVG", "SIBI", "BISI", "CONSEQUENT_ENCROACHMENT"}:
        steps.append(Step(event="fvg_created", params={"direction": mdir}, within_bars=3))
        has_fvg = True
        notes.append("FVG named as entry zone -> added FVG creation step")
    if wants_retrace and has_fvg:
        entry = EntrySpec(type="fvg_first_touch", within_bars=6)
    else:
        entry = EntrySpec(type="next_open")
        if wants_retrace:
            notes.append("retracement entry requested but no FVG/zone detector available -> entry at next open")
    if "ORDER_BLOCK" in entry_concepts:
        notes.append("order-block entry is not operationalized in v1 (no OB detector)")

    stop = StopSpec(type="sweep_extreme") if anchor.event == "sweep" else (
        StopSpec(type="fvg_far_edge") if entry.type == "fvg_first_touch" else StopSpec(type="atr", atr_mult=1.0))
    tgt_concepts = {i["concept"] for i in setup.get("target", [])}
    if tgt_concepts & (set(POOL_FROM_CONCEPT) | {"LIQUIDITY_RUN", "EXTERNAL_LIQUIDITY"}):
        target = TargetSpec(type="prior_swing", min_r=1.0)
    else:
        target = TargetSpec(type="r_multiple", r=2.0)
        notes.append("no explicit target in source -> default 2R target")
    spec = HypothesisSpec(direction=direction, anchor=anchor, steps=steps, filters=filters, entry=entry, stop=stop,
                          target=target, horizon_bars=48)
    return spec, unop, notes


def _label(i: dict) -> str:
    onto = load_ontology()
    try:
        lab = onto.concept(i["concept"]).label
    except KeyError:
        lab = i["concept"]
    d = f" ({i['direction'].lower().replace('_', '-')})" if i.get("direction") else ""
    return f"{'NOT ' if i.get('negated') else ''}{lab}{d}"


def build_hypothesis_text(setup: dict[str, Any], spec: HypothesisSpec | None, n_sources: int) -> tuple[str, str, list, dict]:
    conds = []
    for slot in ("context", "trigger", "confirmation", "entry"):
        for i in setup.get(slot, []):
            conds.append({"slot": slot, **i, "label": _label(i)})
    direction = setup.get("direction") or "unresolved"
    tgt = [ _label(i) for i in setup.get("target", [])] or ["a favourable move"]
    outcome = {
        "type": "target_before_invalidation",
        "description": f"price reaches {', '.join(tgt)} before the setup invalidation level",
        "direction": direction,
    }
    when = " AND ".join(c["label"] for c in conds) or "(no conditions)"
    title = f"{direction.upper()}: " + " → ".join(c["label"] for c in conds if c["slot"] != "context")[:400]
    statement = (f"When {when}, price MAY have an increased probability of reaching {', '.join(tgt)} before "
                 f"invalidation, relative to an unconditional baseline. Derived from {n_sources} video source(s); "
                 f"video frequency is not evidence of edge. Untested.")
    return title, statement, conds, outcome


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:32]
