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
from dataclasses import dataclass
from typing import Any

from tvie.hypotheses.spec import EntrySpec, Filter, HypothesisSpec, Step, StopSpec, TargetSpec
from tvie.ontology.registry import load_ontology

GENERATOR = "setup_operationalizer_v2"

SESSION_CONCEPTS = {"ASIA": "asia", "LONDON": "london", "NY_AM": "ny_am", "NY_PM": "ny_pm"}
# Liquidity pools with a deterministic detector. (Definitional mappings, recorded as assumptions where interpretive.)
POOL_FROM_CONCEPT = {"PDH": "pdh", "PDL": "pdl", "PWH": "pwh", "PWL": "pwl", "ASIA_HIGH": "asia", "ASIA_LOW": "asia",
                     "SESSION_HIGH": "prev_session", "SESSION_LOW": "prev_session", "EQUAL_HIGHS": "equal",
                     "EQUAL_LOWS": "equal", "SELL_SIDE_LIQUIDITY": "swing", "BUY_SIDE_LIQUIDITY": "swing",
                     "SWING_HIGH": "swing", "SWING_LOW": "swing", "LIQUIDITY_SWEEP": "swing", "STOP_HUNT": "swing",
                     "TURTLE_SOUP": "swing"}
INTERPRETIVE_POOLS = {"TURTLE_SOUP": "turtle soup read as a swing-level sweep (wick through, close back)",
                      "STOP_HUNT": "stop hunt read as a swing-level sweep"}
CONFIRM_ORDER = ["DISPLACEMENT", "IMPULSE", "FVG", "SIBI", "BISI", "CHOCH", "MSS", "BOS"]
# Faithful detector mappings only. Anything not here BLOCKS the faithful rule.
CONFIRM_PRIMITIVE = {"DISPLACEMENT": "displacement", "IMPULSE": "displacement", "FVG": "fvg_created",
                     "SIBI": "fvg_created", "BISI": "fvg_created", "CHOCH": "choch", "MSS": "choch", "BOS": "bos"}
# Named approximations, used ONLY in the separately labelled approximate variant.
APPROX_CONFIRM = {"CISD": ("choch", "CISD approximated by a CHoCH close beyond the last swing (not ICT's CISD definition)")}
DEFAULT_WITHIN = {"displacement": 3, "fvg_created": 2, "choch": 12, "bos": 12}
RETRACE_ENTRIES = {"RETRACEMENT", "RETEST", "FIRST_TOUCH", "MITIGATION"}
NEUTRAL = {"ENTRY", "TARGET", "TAKE_PROFIT", "STOP_LOSS", "INVALIDATION", "CONTINUATION", "LIQUIDITY_RUN",
           "EXTERNAL_LIQUIDITY", "LIQUIDITY", "RISK", "REWARD", "R_MULTIPLE", "LONG", "SHORT"}


@dataclass
class Operationalization:
    faithful: HypothesisSpec | None
    approx: HypothesisSpec | None
    unsupported: list[str]
    approximations: list[str]
    assumptions: list[str]
    notes: list[str]


def operationalize(setup: dict[str, Any]) -> tuple[HypothesisSpec | None, list[str], list[str]]:
    """Backward-compatible wrapper: (FAITHFUL spec or None, unsupported concepts, notes)."""
    r = operationalize_full(setup)
    return r.faithful, r.unsupported, r.notes + r.approximations + r.assumptions


def operationalize_full(setup: dict[str, Any]) -> Operationalization:
    """Compile a setup into a testable spec WITHOUT silent substitutions.

    * Every essential (trigger / confirmation / entry / context) concept must have a faithful detector, otherwise
      the faithful spec is None (hypothesis stays DISCOVERED) and the concept is listed as unsupported.
    * A separately named approximate variant may be built; every substitution or dropped condition is listed.
    * Defaults the source did not state (e.g. 2R target) are recorded as assumptions.
    """
    onto = load_ontology()
    notes: list[str] = []
    approximations: list[str] = []
    assumptions: list[str] = []
    unsupported: set[str] = set()
    direction = setup.get("direction")
    if direction not in ("long", "short"):
        return Operationalization(None, None, [], [], [], ["trade direction could not be resolved from the source"])
    bull = direction == "long"
    side = "SELL_SIDE" if bull else "BUY_SIDE"
    mdir = "bullish" if bull else "bearish"

    # negated essential conditions cannot be expressed yet -> block, drop in the variant
    for slot in ("context", "trigger", "confirmation", "entry"):
        for i in setup.get(slot, []):
            if i.get("negated") and i["concept"] not in NEUTRAL:
                unsupported.add(f"NOT {i['concept']}")
                approximations.append(f"dropped negated condition NOT {i['concept']} (exclusion filters not implemented)")

    triggers = [i for i in setup.get("trigger", []) if not i["negated"]]
    anchor: Step | None = None
    if triggers:
        pools = [POOL_FROM_CONCEPT[t["concept"]] for t in triggers if t["concept"] in POOL_FROM_CONCEPT]
        for t in triggers:
            if t["concept"] not in POOL_FROM_CONCEPT:
                unsupported.add(t["concept"])
            if t["concept"] in INTERPRETIVE_POOLS:
                assumptions.append(INTERPRETIVE_POOLS[t["concept"]])
        specific = [p for p in pools if p != "swing"]
        pool = specific[0] if specific else "swing"
        params = {"side": side, "pool": pool}
        if pool in ("swing", "equal"):
            params["lookback"] = 20
        anchor = Step(event="sweep", params=params)

    faithful_steps: list[Step] = []
    approx_steps: list[Step] = []
    seen: set[str] = set()
    confirms = [i for i in setup.get("confirmation", []) if not i["negated"]]
    for c in sorted(confirms, key=lambda i: CONFIRM_ORDER.index(i["concept"]) if i["concept"] in CONFIRM_ORDER else 99):
        k = c["concept"]
        if k in CONFIRM_PRIMITIVE:
            prim = CONFIRM_PRIMITIVE[k]
        elif k in APPROX_CONFIRM:
            prim, why = APPROX_CONFIRM[k]
            unsupported.add(k)
            approximations.append(why)
            if prim not in seen:
                seen.add(prim)
                approx_steps.append(Step(event=prim, params={"direction": mdir}, within_bars=DEFAULT_WITHIN[prim]))
            continue
        else:
            unsupported.add(k)
            approximations.append(f"dropped {k} (no deterministic detector)")
            continue
        if prim in seen:
            continue
        seen.add(prim)
        params: dict[str, Any] = {"direction": mdir}
        op = onto.concept(k).operational
        if prim == "displacement":
            params["min_atr"] = op.params.get("min_atr", 1.2) if op else 1.2
            assumptions.append(f"displacement threshold {params['min_atr']} ATR (ontology default, not stated by source)")
        st = Step(event=prim, params=params, within_bars=DEFAULT_WITHIN[prim])
        faithful_steps.append(st)
        approx_steps.append(st)

    def first_and_rest(steps: list[Step]) -> tuple[Step | None, list[Step]]:
        if anchor is not None:
            return anchor, steps
        return (steps[0], steps[1:]) if steps else (None, [])

    filters: list[Filter] = []
    for i in setup.get("context", []):
        if i["negated"]:
            continue
        k = i["concept"]
        if k in SESSION_CONCEPTS:
            continue
        if k in ("HTF_BIAS", "TREND") and i.get("direction") in ("BULLISH", "BEARISH"):
            continue
        unsupported.add(k)
        approximations.append(f"dropped context {k} (no deterministic definition)")
    sessions = sorted({SESSION_CONCEPTS[i["concept"]] for i in setup.get("context", [])
                       if i["concept"] in SESSION_CONCEPTS and not i["negated"]})
    if sessions:
        filters.append(Filter(feature="session", op="in", value=sessions))
    for i in setup.get("context", []):
        if i["concept"] in ("HTF_BIAS", "TREND") and i.get("direction") in ("BULLISH", "BEARISH") and not i["negated"]:
            filters.append(Filter(feature="htf_trend", op="eq", value=i["direction"].lower(), params={"tf_mult": 12, "ema": 50}))
            assumptions.append("higher-timeframe trend = close vs EMA50 of 1h bars (definition chosen, not stated)")
            break

    entry_concepts = {i["concept"] for i in setup.get("entry", []) if not i["negated"]}
    fvg_named = bool(entry_concepts & {"FVG", "SIBI", "BISI", "CONSEQUENT_ENCROACHMENT"})
    if fvg_named and "fvg_created" not in seen:
        st = Step(event="fvg_created", params={"direction": mdir}, within_bars=3)
        faithful_steps.append(st); approx_steps.append(st); seen.add("fvg_created")
        notes.append("FVG named as entry zone -> FVG creation step required")
    has_fvg = "fvg_created" in seen
    faithful_entry = approx_entry = EntrySpec(type="next_open")
    if "CONSEQUENT_ENCROACHMENT" in entry_concepts and has_fvg:
        faithful_entry = approx_entry = EntrySpec(type="fvg_ce", within_bars=6)
    elif "OTE" in entry_concepts:
        unsupported.add("OTE")
        approximations.append("OTE (62-79% retracement) approximated by first touch of the FVG")
        approx_entry = EntrySpec(type="fvg_first_touch", within_bars=6) if has_fvg else EntrySpec(type="next_open")
    elif entry_concepts & (RETRACE_ENTRIES | {"FVG", "SIBI", "BISI"}):
        if has_fvg:
            faithful_entry = approx_entry = EntrySpec(type="fvg_first_touch", within_bars=6)
        else:
            unsupported.add("RETRACEMENT_ENTRY")
            approximations.append("retracement entry without a detectable zone approximated by next-bar open")
    for k in entry_concepts - RETRACE_ENTRIES - {"FVG", "SIBI", "BISI", "CONSEQUENT_ENCROACHMENT", "OTE", "ENTRY"}:
        unsupported.add(k)
        approximations.append(f"dropped entry zone {k} (no deterministic detector)")

    tgt_concepts = {i["concept"] for i in setup.get("target", [])}
    if tgt_concepts & (set(POOL_FROM_CONCEPT) | {"LIQUIDITY_RUN", "EXTERNAL_LIQUIDITY"}):
        target = TargetSpec(type="prior_swing", min_r=1.0)
        assumptions.append("liquidity target read as the nearest prior swing at least 1R away")
    else:
        target = TargetSpec(type="r_multiple", r=2.0)
        assumptions.append("no explicit target in source -> 2R (assumption)")

    def build(steps: list[Step], entry: EntrySpec) -> HypothesisSpec | None:
        a, rest = first_and_rest(steps)
        if a is None:
            return None
        stop = StopSpec(type="sweep_extreme") if a.event == "sweep" else (
            StopSpec(type="fvg_far_edge") if entry.type in ("fvg_first_touch", "fvg_ce") else StopSpec(type="atr", atr_mult=1.0))
        return HypothesisSpec(direction=direction, anchor=a, steps=rest, filters=filters, entry=entry, stop=stop,
                              target=target, horizon_bars=48)

    faithful = None if unsupported else build(faithful_steps, faithful_entry)
    approx = build(approx_steps, approx_entry) if unsupported else None
    if faithful is None and approx is None and not unsupported:
        notes.append("no operationalizable trigger or confirmation")
    return Operationalization(faithful, approx, sorted(unsupported), approximations, sorted(set(assumptions)), notes)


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
