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

from tvie.detectors.zones import DEFINITIONS
from tvie.hypotheses.spec import ZONE_EVENTS, EntrySpec, Filter, HypothesisSpec, Step, StopSpec, TargetSpec
from tvie.ontology.registry import load_ontology

GENERATOR = "setup_operationalizer_v4"   # v4 (2026-12-10): S/R, supply/demand, premium/discount, HH/HL/LH/LL, gap

SESSION_CONCEPTS = {"ASIA": "asia", "LONDON": "london", "NY_AM": "ny_am", "NY_PM": "ny_pm"}
# Liquidity pools with a deterministic detector. (Definitional mappings, recorded as assumptions where interpretive.)
POOL_FROM_CONCEPT = {"PDH": "pdh", "PDL": "pdl", "PWH": "pwh", "PWL": "pwl", "ASIA_HIGH": "asia", "ASIA_LOW": "asia",
                     "SESSION_HIGH": "prev_session", "SESSION_LOW": "prev_session", "EQUAL_HIGHS": "equal",
                     "EQUAL_LOWS": "equal", "SELL_SIDE_LIQUIDITY": "swing", "BUY_SIDE_LIQUIDITY": "swing",
                     "SWING_HIGH": "swing", "SWING_LOW": "swing", "LIQUIDITY_SWEEP": "swing", "STOP_HUNT": "swing",
                     "TURTLE_SOUP": "swing"}
INTERPRETIVE_POOLS = {"TURTLE_SOUP": "turtle soup read as a swing-level sweep (wick through, close back)",
                      "STOP_HUNT": "stop hunt read as a swing-level sweep"}
# Narrative order used when the source does not give one (audit F7): leg -> zones it creates -> state change ->
# later zone transformations.
CONFIRM_ORDER = ["DISPLACEMENT", "IMPULSE", "EXPANSION", "ORDER_BLOCK", "FVG", "SIBI", "BISI", "LIQUIDITY_VOID",
                 "SUSPENSION_BLOCK", "REJECTION", "REJECTION_BLOCK", "CISD", "REVERSAL", "CHOCH", "MSS", "BOS",
                 "BREAKAWAY_GAP", "BREAKER", "IFVG"]
# Detector mappings. Anything not here BLOCKS the faithful rule. Concepts the sources use loosely are compiled under
# a stated definition (tvie.detectors.zones.DEFINITIONS), recorded as an assumption on the hypothesis.
CONFIRM_PRIMITIVE = {"DISPLACEMENT": "displacement", "IMPULSE": "displacement", "EXPANSION": "displacement",
                     "FVG": "fvg_created", "SIBI": "fvg_created", "BISI": "fvg_created", "LIQUIDITY_VOID": "fvg_created",
                     "CHOCH": "choch", "MSS": "choch", "REVERSAL": "choch", "BOS": "bos",
                     "ORDER_BLOCK": "ob_created", "BREAKER": "breaker_created", "IFVG": "ifvg_created", "CISD": "cisd",
                     "REJECTION": "rejection", "REJECTION_BLOCK": "rejection", "BREAKAWAY_GAP": "breakaway_gap",
                     "SUSPENSION_BLOCK": "suspension_block"}
DEFINED_BY = {"ORDER_BLOCK": "ob_created", "BREAKER": "breaker_created", "IFVG": "ifvg_created", "CISD": "cisd",
              "REJECTION": "rejection", "REJECTION_BLOCK": "rejection", "BREAKAWAY_GAP": "breakaway_gap",
              "SUSPENSION_BLOCK": "suspension_block", "REVERSAL": "reversal"}
EXTRA_PARAMS = {"LIQUIDITY_VOID": {"min_atr": 1.0}}
# Named approximations, used ONLY in the separately labelled approximate variant.
APPROX_CONFIRM: dict[str, tuple[str, str]] = {}
DEFAULT_WITHIN = {"displacement": 3, "fvg_created": 2, "choch": 12, "bos": 12, "ob_created": 3, "breaker_created": 30,
                  "ifvg_created": 30, "cisd": 12, "rejection": 6, "breakaway_gap": 15, "suspension_block": 3}
ZONE_ENTRY = {"ORDER_BLOCK": "ob_created", "BREAKER": "breaker_created", "IFVG": "ifvg_created",
              "REJECTION_BLOCK": "rejection", "SUSPENSION_BLOCK": "suspension_block"}
RETRACE_ENTRIES = {"RETRACEMENT", "RETEST", "FIRST_TOUCH", "MITIGATION"}
NEUTRAL = {"ENTRY", "TARGET", "TAKE_PROFIT", "STOP_LOSS", "INVALIDATION", "CONTINUATION", "LIQUIDITY_RUN",
           "EXTERNAL_LIQUIDITY", "LIQUIDITY", "RISK", "REWARD", "R_MULTIPLE", "LONG", "SHORT"}


# ---- v4 (2026-12-10): concepts the engine can now express under a STATED definition (recorded as assumptions)
STRUCT = {"HIGHER_HIGH": "hh", "HIGHER_LOW": "hl", "LOWER_HIGH": "lh", "LOWER_LOW": "ll"}
DEALING = {"PREMIUM": "premium", "DISCOUNT": "discount", "EQUILIBRIUM": "equilibrium"}
ZONE_LIKE = {"ZONE", "SUPPLY", "DEMAND", "PD_ARRAY"}       # read as an order block (the engine's supply/demand zone)
LEVELS = {"SUPPORT", "RESISTANCE"}
SLOTS = ("context", "trigger", "confirmation", "entry", "unassigned")


def _v4_rewrite(setup: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Map v4 concepts onto engine primitives. Returns the rewritten setup and what to add (filters, level step,
    assumptions). Negated items are left alone (still blocking)."""
    import copy
    s = copy.deepcopy(setup)
    bull = s.get("direction") == "long"
    add: dict[str, Any] = {"struct": set(), "dealing": None, "level": None, "assumptions": []}
    for slot in SLOTS:
        keep = []
        for i in s.get(slot, []):
            k = i.get("concept")
            if i.get("negated"):
                keep.append(i); continue
            if k in STRUCT:
                add["struct"].add(STRUCT[k]); continue
            if k in DEALING:
                if slot == "entry" and k == "EQUILIBRIUM":
                    keep.append({**i, "concept": "RETRACEMENT"})
                    add["assumptions"].append("EQUILIBRIUM as entry = limit at the 50 % retracement of the leg")
                    continue
                add["dealing"] = add["dealing"] or DEALING[k]; continue
            if k in LEVELS:
                hold = (k == "SUPPORT") == bull
                add["level"] = add["level"] or ("hold" if hold else "break"); continue
            if k in ZONE_LIKE or (k == "ORDER_BLOCK" and slot in ("trigger", "context", "unassigned")):
                new = {**i, "concept": "ORDER_BLOCK"}
                if slot == "entry":
                    keep.append(new)
                else:
                    s.setdefault("confirmation", []).append(new)
                if k != "ORDER_BLOCK":
                    add["assumptions"].append(f"{k} read as an order block zone")
                continue
            if k == "GAP":
                new = {**i, "concept": "FVG"}
                (keep if slot in ("entry", "confirmation") else s.setdefault("confirmation", [])).append(new)
                add["assumptions"].append("GAP read as a fair value gap")
                continue
            keep.append(i)
        s[slot] = keep
    return s, add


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
    setup, v4 = _v4_rewrite(setup)
    assumptions += v4["assumptions"]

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
        if k in DEFINED_BY:
            assumptions.append(f"{k}: {DEFINITIONS[DEFINED_BY[k]]}")
        if prim in seen:
            continue
        seen.add(prim)
        params: dict[str, Any] = {"direction": mdir, **EXTRA_PARAMS.get(k, {})}
        if k in EXTRA_PARAMS:
            assumptions.append(f"{k} read as an FVG >= {EXTRA_PARAMS[k]['min_atr']} ATR")
        op = onto.concept(k).operational
        if prim == "displacement":
            params["min_atr"] = op.params.get("min_atr", 1.2) if op else 1.2
            assumptions.append(f"displacement threshold {params['min_atr']} ATR (ontology default, not stated by source)")
        st = Step(event=prim, params=params, within_bars=DEFAULT_WITHIN[prim])
        faithful_steps.append(st)
        approx_steps.append(st)

    if v4["level"]:
        lv = Step(event="level_test", params={"direction": mdir, "mode": v4["level"]}, within_bars=12)
        faithful_steps.insert(0, lv)
        approx_steps.insert(0, lv)
        assumptions.append(("SUPPORT/RESISTANCE held" if v4["level"] == "hold" else "SUPPORT/RESISTANCE broken")
                           + f": {DEFINITIONS['level_test']}")

    def first_and_rest(steps: list[Step]) -> tuple[Step | None, list[Step]]:
        if anchor is not None:
            return anchor, steps
        return (steps[0], steps[1:]) if steps else (None, [])

    vals = setup.get("values") or {}
    unused: list[str] = []
    # concepts the slot builder could not place, and invalidation conditions, are part of the stated rule:
    # a faithful compile must not silently drop them (audit R1-A4)
    for i in setup.get("unassigned", []):
        if not i.get("negated") and i["concept"] not in NEUTRAL:
            unsupported.add(i["concept"])
            approximations.append(f"dropped {i['concept']} (stated, no slot / detector yet)")
    for i in setup.get("invalidation", []):
        if i["concept"] not in ("STOP_LOSS", "INVALIDATION"):
            unsupported.add(f"invalidation:{i['concept']}")
            approximations.append(f"dropped invalidation condition {i['concept']}")
    filters: list[Filter] = []
    for i in setup.get("context", []):
        if i["negated"]:
            continue
        k = i["concept"]
        if k in SESSION_CONCEPTS:
            continue
        if k in ("HTF_BIAS", "TREND", "RANGE", "KILLZONE"):
            continue
        unsupported.add(k)
        approximations.append(f"dropped context {k} (no deterministic definition)")
    sessions = sorted({SESSION_CONCEPTS[i["concept"]] for i in setup.get("context", [])
                       if i["concept"] in SESSION_CONCEPTS and not i["negated"]})
    ctx = [i for i in setup.get("context", []) if not i["negated"]]
    if any(i["concept"] == "KILLZONE" for i in ctx) and not sessions:
        sessions = ["london", "ny_am"]
        assumptions.append("killzone without a named session read as London or NY AM")
    windows = [t for t in vals.get("times", []) if t.get("start") and t.get("end")]
    if windows:          # stated clock windows (several = any of them) beat a whole-session guess (R1-A2, R2-6)
        ws = [{"start": w["start"], "end": w["end"], "tz": w.get("tz") or "NY"} for w in windows]
        filters.append(Filter(feature="time_window", op="eq", value=True, params={"windows": ws}))
        assumptions.append("time window(s) " + ", ".join(f"{w['start']}–{w['end']}" for w in ws) + " New York time, from \""
                           + "; ".join(w["text"] for w in windows) + "\""
                           + ("" if all(w.get("tz") for w in windows) else " (time zone not stated: New York assumed)"))
        sessions = []
    if sessions:
        filters.append(Filter(feature="session", op="in", value=sessions))
    for i in ctx:
        if i["concept"] in ("HTF_BIAS", "TREND"):
            d = i.get("direction")
            want = d.lower() if d in ("BULLISH", "BEARISH") else mdir
            bias_tf = next((t["tf"] for t in vals.get("timeframes", []) if t.get("role") == "bias"), None)
            if bias_tf:
                filters.append(Filter(feature="htf_trend", op="eq", value=want, params={"tf": bias_tf, "ema": 50}))
                assumptions.append(f"trend on the stated {bias_tf} timeframe = close vs its EMA50")
            else:
                filters.append(Filter(feature="htf_trend", op="eq", value=want, params={"tf_mult": 12, "ema": 50}))
                assumptions.append("higher-timeframe trend = close vs EMA50 of 1h bars (definition chosen, not stated)")
            if d not in ("BULLISH", "BEARISH"):
                assumptions.append(f"{i['concept']} without a direction read as trend in the trade direction")
            break
    if v4["struct"]:
        want = sorted(v4["struct"])
        filters.append(Filter(feature="structure", op="eq", value=want))
        assumptions.append("structure " + "+".join(w.upper() for w in want) + f": {DEFINITIONS['structure_state']}")
    if v4["dealing"]:
        filters.append(Filter(feature="dealing_range", op="eq", value=v4["dealing"]))
        assumptions.append(f"{v4['dealing'].upper()}: {DEFINITIONS['dealing_range']}")
    if any(i["concept"] == "RANGE" for i in ctx):
        filters.append(Filter(feature="range_regime", op="eq", value=True))
        assumptions.append(f"RANGE: {DEFINITIONS['range_regime']}")

    entry_concepts = {i["concept"] for i in setup.get("entry", []) if not i["negated"]}
    fvg_named = bool(entry_concepts & {"FVG", "SIBI", "BISI", "CONSEQUENT_ENCROACHMENT"})
    if fvg_named and "fvg_created" not in seen:
        st = Step(event="fvg_created", params={"direction": mdir}, within_bars=3)
        faithful_steps.append(st); approx_steps.append(st); seen.add("fvg_created")
        notes.append("FVG named as entry zone -> FVG creation step required")
    for k in sorted(entry_concepts & set(ZONE_ENTRY)):
        prim = ZONE_ENTRY[k]
        if prim not in seen:
            st = Step(event=prim, params={"direction": mdir}, within_bars=DEFAULT_WITHIN[prim])
            faithful_steps.append(st); approx_steps.append(st); seen.add(prim)
            notes.append(f"{k} named as entry zone -> {prim} step required")
        if k in DEFINED_BY:
            assumptions.append(f"{k}: {DEFINITIONS[DEFINED_BY[k]]}")
    has_fvg = bool(seen & set(ZONE_EVENTS))
    faithful_entry = approx_entry = EntrySpec(type="next_open")
    if "CONSEQUENT_ENCROACHMENT" in entry_concepts and has_fvg:
        faithful_entry = approx_entry = EntrySpec(type="fvg_ce", within_bars=6)
    elif "OTE" in entry_concepts:
        faithful_entry = approx_entry = EntrySpec(type="ote", within_bars=12, level=0.705)
        assumptions.append(f"OTE: {DEFINITIONS['ote']}")
    elif entry_concepts & (RETRACE_ENTRIES | {"FVG", "SIBI", "BISI"} | set(ZONE_ENTRY)):
        if has_fvg:
            faithful_entry = approx_entry = EntrySpec(type="fvg_first_touch", within_bars=6)
        else:
            faithful_entry = approx_entry = EntrySpec(type="leg_retrace", within_bars=12, level=0.5)
            assumptions.append(f"RETRACEMENT: {DEFINITIONS['leg_retrace']}")
    for k in entry_concepts - RETRACE_ENTRIES - {"FVG", "SIBI", "BISI", "CONSEQUENT_ENCROACHMENT", "OTE", "ENTRY"} - set(ZONE_ENTRY):
        unsupported.add(k)
        approximations.append(f"dropped entry zone {k} (no deterministic detector)")

    pcts = [x["value"] for x in vals.get("levels_pct", [])]
    if faithful_entry.type in ("ote", "leg_retrace") and pcts:
        z = vals["levels_pct"][0]
        lv = round(pcts[0] / 100.0, 4)
        faithful_entry = approx_entry = faithful_entry.model_copy(update={"level": lv})
        assumptions.append(f"entry level {pcts[0]:g}% stated by the source"
                           + (f" (zone {z['min']:g}–{z['max']:g}%: entry at its first edge)" if z.get("range") else ""))
    elif pcts:
        unused += [f"{p:g}% level" for p in pcts]

    tgt_concepts = {i["concept"] for i in setup.get("target", [])}
    if tgt_concepts & (set(POOL_FROM_CONCEPT) | {"LIQUIDITY_RUN", "EXTERNAL_LIQUIDITY"}):
        target = TargetSpec(type="prior_swing", min_r=1.0)
        assumptions.append("liquidity target read as the nearest prior swing at least 1R away")
    else:
        target = TargetSpec(type="r_multiple", r=2.0)
        assumptions.append("no explicit target in source -> 2R (assumption)")
    rr = [x["ratio"] for x in vals.get("risk_reward", [])] + [x["value"] for x in vals.get("r_multiples", [])]
    if rr:                    # a stated risk:reward wins over any default (R1-A2: "1:3" used to compile to 2R)
        target = TargetSpec(type="r_multiple", r=float(rr[0]))
        assumptions = [a for a in assumptions if "2R" not in a and "prior swing" not in a]
        assumptions.append(f"target {rr[0]:g}R stated by the source")
    entry_tf = next((t["tf"] for t in vals.get("timeframes", []) if t.get("role") == "entry"), None)
    source_exit = None
    if vals.get("stops") or vals.get("targets"):
        source_exit = {"stop": vals["stops"][0] if vals.get("stops") else None,
                       "target": vals["targets"][0] if vals.get("targets") else None}
    unused += [f"management: {m['action']}" for m in vals.get("management", [])]

    def build(steps: list[Step], entry: EntrySpec) -> HypothesisSpec | None:
        a, rest = first_and_rest(steps)
        if a is None:
            return None
        if entry.type in ("ote", "leg_retrace"):
            stop = StopSpec(type="leg_origin")
        elif a.event == "sweep":
            stop = StopSpec(type="sweep_extreme")
        elif entry.type in ("fvg_first_touch", "fvg_ce"):
            stop = StopSpec(type="fvg_far_edge")
        else:
            stop = StopSpec(type="atr", atr_mult=1.0)
        return HypothesisSpec(direction=direction, anchor=a, steps=rest, filters=filters, entry=entry, stop=stop,
                              target=target, horizon_bars=48, entry_tf=entry_tf, source_exit=source_exit,
                              unused_values=sorted(set(unused)))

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
