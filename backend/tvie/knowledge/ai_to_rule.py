"""AI-extracted setups -> rule-builder rules -> test (owner 2026-12-10).

For every finished data/ai_extract/<id>.json (and <id>.visual.json for the owner's own videos):
  1. each setup with a direction becomes a HypothesisSpec saved in rules/videos/ (listed in the Lab's saved-rule picker);
  2. owner's exit settings: WIDE protective stop (stop.exit_points, default 100 points = $1,000 per MGC) and the
     take-profit the VIDEO states (R multiple of the structural stop, liquidity / key level -> prior swing, points);
  3. tested on gold 15m (lake), develop 2012-2020 / validate 2021-Jun 2023. The holdout (Jul 2023+) is cut off
     before anything is computed.
  4. one line per video is appended to data/ai_extract/REPORT.md and report.jsonl.

Every choice the source did not state is written into the rule's `not_modelled` / assumptions. Never touches the DB.
usage: python -m tvie.knowledge.ai_to_rule [--watch]   (--watch: keep processing new files as they appear)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tvie.hypotheses.generator import CONFIRM_PRIMITIVE, POOL_FROM_CONCEPT, SESSION_CONCEPTS, STRUCT, DEALING
from tvie.hypotheses.spec import EntrySpec, Filter, HypothesisSpec, Step, StopSpec, TargetSpec

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "data" / "ai_extract"
RULES = ROOT / "rules" / "videos"
WIDE_POINTS = 100.0          # $1,000 per MGC
USD_PER_POINT = 10.0         # MGC
COST_USD = 4.0               # round trip per MGC: commission + 1 tick slippage each side (Lab default)
HOLDOUT = pd.Timestamp("2023-07-01", tz="UTC")
DEV_END = pd.Timestamp("2021-01-01", tz="UTC")
ZONE_ENTRY = {"FVG": "fvg_created", "SIBI": "fvg_created", "BISI": "fvg_created", "IFVG": "ifvg_created",
              "ORDER_BLOCK": "ob_created", "BREAKER": "breaker_created", "REJECTION_BLOCK": "rejection",
              "SUSPENSION_BLOCK": "suspension_block", "DEMAND": "ob_created", "SUPPLY": "ob_created",
              "PD_ARRAY": "ob_created", "MITIGATION_BLOCK": "ob_created"}
WITHIN = {"displacement": 3, "fvg_created": 6, "choch": 12, "bos": 12, "ob_created": 6, "breaker_created": 30,
          "ifvg_created": 30, "cisd": 12, "rejection": 6, "breakaway_gap": 15, "suspension_block": 3, "level_test": 12}
ALT = re.compile(r"\b(alternativ|or else|option \d|either)\b", re.I)


def _tf(text: str, default: str | None = None) -> str | None:
    t = (text or "").lower()
    for pat, tf in ((r"\b(daily|d1|1d|day)\b", "1d"), (r"\b(4h|h4|four[- ]hour|240)\b", "4h"), (r"\b(1h|h1|hourly|one[- ]hour|60m)\b", "1h"),
                    (r"\b(15m|m15|15[- ]min)", "15m"), (r"\b(5m|m5|5[- ]min)", "5m"), (r"\b(1m|m1|1[- ]min)", "1m")):
        if re.search(pat, t):
            return tf
    return default


_TW = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\s*(?:-|–|—|to|and|until)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", re.I)


def time_filters(text: str) -> tuple[list[Filter], list[str]]:
    """The video's stated trading time -> time_window (New York) or session filter."""
    t = (text or "").lower()
    if not t or t.startswith("not stated"):
        return [], []
    wins = []
    for m in _TW.finditer(t):
        h1, m1, ap1, h2, m2, ap2 = m.groups()
        h1, h2 = int(h1), int(h2)
        ap1 = (ap1 or ap2 or "").replace(".", "")
        ap2 = (ap2 or ap1 or "").replace(".", "")
        if ap1 == "pm" and h1 < 12: h1 += 12
        if ap2 == "pm" and h2 < 12: h2 += 12
        if ap1 == "am" and h1 == 12: h1 = 0
        if not (0 <= h1 < 24 and 0 <= h2 <= 24) or (h1, int(m1 or 0)) == (h2, int(m2 or 0)):
            continue
        wins.append({"start": f"{h1:02d}:{int(m1 or 0):02d}", "end": f"{h2 % 24:02d}:{int(m2 or 0):02d}", "tz": "NY"})
    if wins:
        tz_note = "" if re.search(r"\b(ny|new york|est|edt|et)\b", t) else " (time zone not stated: New York assumed)"
        return ([Filter(feature="time_window", op="eq", value=True, params={"windows": wins[:3]})],
                ["time window " + ", ".join(f"{w['start']}-{w['end']}" for w in wins[:3]) + " NY" + tz_note])
    ses = set()
    if "london" in t: ses.add("london")
    if re.search(r"new york|\bny\b|us session|u\.s\. session", t): ses.update({"ny_am"} | ({"ny_pm"} if re.search(r"pm|afternoon", t) else set()))
    if re.search(r"asia|tokyo|sydney", t): ses.add("asia")
    if "kill" in t and not ses: ses.update({"london", "ny_am"})
    if ses:
        return [Filter(feature="session", op="in", value=sorted(ses))], ["sessions " + "+".join(sorted(ses))]
    if re.search(r"\d", t) or re.search(r"monday|tuesday|wednesday|thursday|friday|week|news|nfp|cpi|fomc|open", t):
        return [], [f"time '{text[:60]}' not modelled"]      # a stated time the reader could not turn into a filter
    return [], []                                               # 'any session' / 'not tied to a session': nothing to model


# custom names the readers invent (mostly the visual pass) -> engine vocabulary
ALIASES = [(r"DAILY_BIAS|HTF_TREND|HIGHER_TIMEFRAME_BIAS|\bBIAS\b|DIRECTIONAL_BIAS|WEEKLY_BIAS", "HTF_BIAS"),
           (r"PRE_LONDON|ASIA(N)?_RANGE|ASIAN_SESSION_RANGE", "ASIA_HIGH"),
           (r"LONDON_RANGE|LONDON_HIGH|LONDON_LOW|NY_OPEN_RANGE|PRE_MARKET_RANGE", "SESSION_HIGH"),
           (r"KEY_LEVEL|SESSION_LEVEL|PREVIOUS_SESSION|HOURLY_HIGH|H4_HIGH", "SESSION_HIGH"),
           (r"LIQUIDITY_ZONE|LIQUIDITY_POOL|LIQUIDITY_GRAB|LIQUIDITY_RAID|STOP_RUN", "LIQUIDITY_SWEEP"),
           (r"ORDER_FLOW_SHIFT|ORDER_FLOW_CHANGE|STRUCTURE_SHIFT|SHIFT_IN_STRUCTURE", "MSS"),
           (r"INVERSE_FVG|INVERSION_FVG|INVERTED_FVG|T_SPOT", "IFVG"),
           (r"CLOSE_ABOVE_BELOW|CANDLE_CLOSE_BEYOND|CLOSURE", "CISD"),
           (r"FIB.*(50|EQUILIBRIUM)|HALF_RETRACE", "EQUILIBRIUM"),
           (r"FIB.*(62|70|705|79|OTE)", "OTE"),
           (r"CONTINUATION_(CONFLUENCE|ZONE)|POI|POINT_OF_INTEREST|AREA_OF_INTEREST", "PD_ARRAY"),
           (r"\bBSL\b|:BSL|BUYSIDE", "BUY_SIDE_LIQUIDITY"), (r"\bSSL\b|:SSL|SELLSIDE", "SELL_SIDE_LIQUIDITY"),
           (r"INDUCEMENT|\bIDM\b", "LIQUIDITY_SWEEP"), (r"BUYING_ZONE|SELLING_ZONE|DEMAND_ZONE|SUPPLY_ZONE", "PD_ARRAY"),
           (r"ACCUMULATION|CONSOLIDATION|RANGE_BOUND|SIDEWAYS", "RANGE"),
           (r"BREAKER", "BREAKER"), (r"ORDER_?BLOCK|\bOB\b", "ORDER_BLOCK"), (r"MITIGATION", "MITIGATION_BLOCK"),
           (r"ASCENDING|UPTREND|RISING_CHANNEL|BULLISH_CHANNEL", "HIGHER_LOW"),
           (r"DESCENDING|DOWNTREND|FALLING_CHANNEL|BEARISH_CHANNEL", "LOWER_HIGH"),
           (r"IMBALANCE", "FVG"), (r"BREAK_OF_STRUCTURE", "BOS"), (r"CHANGE_OF_CHARACTER", "CHOCH")]


def _alias(k: str) -> str:
    if not k.startswith("OTHER:"):
        return k
    bare = k[6:].strip().replace(" ", "_").replace("-", "_")
    known = set(CONFIRM_PRIMITIVE) | set(ZONE_ENTRY) | set(POOL_FROM_CONCEPT) | set(SESSION_CONCEPTS) | set(STRUCT) | set(DEALING) | \
        {"SUPPORT", "RESISTANCE", "HTF_BIAS", "TREND", "RANGE", "KILLZONE", "OTE", "RETRACEMENT", "EQUILIBRIUM", "FIRST_TOUCH", "RETEST"}
    if bare in known:                       # a vocabulary word the reader still prefixed with OTHER:
        return bare
    for pat, new in ALIASES:
        if re.search(pat, k):
            return new
    return k


def to_spec(s: dict[str, Any]) -> tuple[HypothesisSpec | None, list[str]]:
    """One AI setup -> spec, plus the list of things NOT modelled / assumed."""
    notes: list[str] = []
    d = s.get("direction")
    if d not in ("long", "short", "both_mirrored"):
        return None, ["direction unclear in the source"]
    direction = "both" if d == "both_mirrored" else d
    long_side = direction != "short"                       # 'both' is written long-side and mirrored by the engine
    mdir, side = ("bullish", "SELL_SIDE") if long_side else ("bearish", "BUY_SIDE")
    conds = [("context", c) for c in s.get("context", [])] + [("trigger", c) for c in s.get("trigger", [])] + \
            [("confirmation", c) for c in s.get("confirmation", [])]
    anchor: Step | None = None
    steps: list[Step] = []
    filters: list[Filter] = []
    sessions: set[str] = set()
    struct: set[str] = set()
    level: str | None = None
    dealing: set[str] = set()
    ctx_pool: str | None = None
    seen: set[str] = set()
    prev_alt = False
    for slot, c in conds:
        k = _alias((c.get("concept") or "").upper())
        detail = c.get("detail") or ""
        is_alt = bool(ALT.search(detail))
        if is_alt and prev_alt:            # the source gave alternatives ("IFVG or BOS or a close"): engine has no OR
            notes.append(f"alternative {k} not modelled (first option used)")
            continue
        prev_alt = is_alt
        if k in POOL_FROM_CONCEPT and slot != "context":
            if anchor is None:
                pool = POOL_FROM_CONCEPT[k]
                anchor = Step(event="sweep", params={"side": side, "pool": pool, **({"lookback": 20} if pool in ("swing", "equal") else {})})
            continue
        if k in POOL_FROM_CONCEPT:         # key levels marked as context: the sweep of one of them is the trigger
            ctx_pool = ctx_pool or POOL_FROM_CONCEPT[k]
            continue
        if k in SESSION_CONCEPTS:
            sessions.add(SESSION_CONCEPTS[k]); continue
        if k == "KILLZONE":
            sessions.update({"london", "ny_am"}); continue
        if k in ("HTF_BIAS", "TREND"):
            raw = (c.get("concept") or "").upper()
            tf = _tf(detail, _tf((s.get("timeframes") or {}).get("bias", ""))) or \
                ("1d" if "DAILY" in raw else "1w" if "WEEKLY" in raw else None)
            filters.append(Filter(feature="htf_trend", op="eq", value=mdir, params={"tf": tf, "ema": 50} if tf else {"tf_mult": 12, "ema": 50}))
            notes.append(f"trend/bias = close vs EMA50 on {tf or '1h-equivalent'} (definition chosen)")
            continue
        if k == "RANGE":
            filters.append(Filter(feature="range_regime", op="eq", value=True)); continue
        if k in STRUCT:
            struct.add(STRUCT[k]); continue
        if k in DEALING:
            dealing.add(DEALING[k]); continue
        if k in ("SUPPORT", "RESISTANCE"):
            level = "hold" if (k == "SUPPORT") == long_side else "break"; continue
        if re.search(r"OPENING_RANGE|RANGE_BREAK|\bORB\b", k) and "signal" not in seen:
            seen.add("signal")
            mm = re.search(r"first\s+(\d+)\s*min", (s.get("session_or_time") or "") + " " + detail, re.I)
            mins = int(mm.group(1)) if mm else 15
            steps.append(Step(event="signal", params={"kind": "opening_range_break", "start": "09:30", "minutes": mins,
                                                      "direction": mdir}, within_bars=1))
            notes.append(f"opening range = first {mins} min after 09:30 NY (US open assumed for 'market open'); "
                         "engine signal opening_range_break, first break of the day")
            continue
        if k.startswith("OTHER:") and re.search(r"OPENING_RANGE|RANGE_BREAK|ORB|MARKET_OPEN", k):   # 'market open' = timing only
            continue
        prim = CONFIRM_PRIMITIVE.get(k) or ZONE_ENTRY.get(k)
        if prim and prim not in seen:
            seen.add(prim)
            params: dict[str, Any] = {"direction": mdir}
            if prim == "displacement":
                params["min_atr"] = 1.2
            steps.append(Step(event=prim, params=params, within_bars=WITHIN.get(prim, 12)))
        elif not prim and k not in ("RETRACEMENT", "OTE", "EQUILIBRIUM", "FIRST_TOUCH", "RETEST", "EXTERNAL_LIQUIDITY",
                                    "INTERNAL_LIQUIDITY", "CONSEQUENT_ENCROACHMENT"):
            notes.append(f"{k} not modelled (no detector)")
    # sources list OPTIONS ("an IFVG or a BOS or a close", "an FVG, breaker or order block"): the engine has no OR, so
    # keep ONE state-change step and ONE zone step (the first named) instead of demanding all of them in a row
    STATE, ZONES = {"choch", "bos", "cisd"}, {"fvg_created", "ob_created", "breaker_created", "ifvg_created", "rejection", "suspension_block"}
    kept, dropped = [], []
    have_state = have_zone = False
    for st in steps:
        if st.event in STATE:
            if have_state and st.event != "bos":
                dropped.append(st.event); continue
            have_state = have_state or st.event != "bos"
        if st.event in ZONES:
            if have_zone:
                dropped.append(st.event); continue
            have_zone = True
        kept.append(st)
    if dropped:
        steps = kept
        notes.append("options read as alternatives, first kept; dropped: " + ", ".join(dropped))
    # BOS then CHoCH in the same direction can never both fire on one timeframe (after a bullish BOS the next bullish
    # break is another BOS) - sources use them as the same idea on two timeframes: keep the change of character
    evs = [st.event for st in steps]
    if "bos" in evs and "choch" in evs:
        steps = [st for st in steps if st.event != "bos"]
        notes.append("BOS + CHoCH/MSS in one direction cannot both fire on one timeframe: kept CHoCH/MSS")
    if anchor is not None and anchor.params.get("pool") == "swing" and ctx_pool and ctx_pool != "swing":
        anchor = Step(event="sweep", params={"side": side, "pool": ctx_pool})      # sweep OF the named key levels
        notes.append(f"sweep of the key levels named in the setup (pool {ctx_pool})")
    if "equilibrium" in dealing and have_zone:
        dealing.discard("equilibrium")
        notes.append("equilibrium listed with the zone options: read as an alternative zone, not a filter")
    if level:
        steps.insert(0, Step(event="level_test", params={"direction": mdir, "mode": level}, within_bars=12))
    # a mirrored ("both") setup lists both sides' conditions; the spec is written long-side (the engine mirrors it),
    # so keep only the conditions of the side the spec is written for (contradictions = never triggers)
    if struct:
        own = {"hh", "hl"} if long_side else {"lh", "ll"}
        keep = (struct & own) or struct
        if keep != struct:
            notes.append(f"structure: kept {sorted(keep)} for the {'long' if long_side else 'short'} side (mirror covers the other)")
        filters.append(Filter(feature="structure", op="eq", value=sorted(keep)))
    if dealing:
        pick = ("discount" if long_side else "premium") if {"discount", "premium"} <= dealing or len(dealing) > 1 else next(iter(dealing))
        if len(dealing) > 1:
            notes.append(f"premium/discount: kept {pick} for the {'long' if long_side else 'short'} side")
        filters.append(Filter(feature="dealing_range", op="eq", value=pick))
    if "signal" in seen:                     # 'range' in an ORB video means the opening range, not a quiet-market regime
        filters = [f for f in filters if f.feature != "range_regime"]
    uniq: list[Filter] = []
    for f in filters:                        # the same filter named twice (context + confirmation) counts once
        if f not in uniq:
            uniq.append(f)
    filters = uniq
    tf_filters, tf_notes = time_filters(s.get("session_or_time") or "")
    notes += tf_notes
    days_txt = " ".join([s.get("session_or_time") or "", s.get("name") or ""] + [c.get("detail") or "" for _, c in conds]).lower()
    days = [i for i, d in enumerate(("monday", "tuesday", "wednesday", "thursday", "friday")) if re.search(rf"\b{d}s?\b", days_txt)]
    if days and len(days) < 5:
        filters.append(Filter(feature="weekday", op="in", value=days))
        notes.append("weekday " + "/".join(("Mon", "Tue", "Wed", "Thu", "Fri")[i] for i in days) + " (named in the source)")
    if tf_filters:
        filters += tf_filters          # the stated clock window / session wins over session words in the conditions
    elif sessions:
        filters.append(Filter(feature="session", op="in", value=sorted(sessions)))
    # ---- entry
    e = s.get("entry") or {}
    ek, edet = _alias((e.get("concept") or "").upper()), (e.get("detail") or "")
    all_k = {(c.get("concept") or "").upper() for _, c in conds} | {ek}
    zone = any(st.event in ("fvg_created", "ob_created", "breaker_created", "ifvg_created", "rejection", "suspension_block") for st in steps)
    if ek in ZONE_ENTRY and ZONE_ENTRY[ek] not in seen:
        steps.append(Step(event=ZONE_ENTRY[ek], params={"direction": mdir}, within_bars=WITHIN[ZONE_ENTRY[ek]]))
        zone = True
    pct = re.search(r"(0?\.\d+|\d{2}(?:\.\d+)?\s*%)", edet + " " + " ".join(c.get("detail", "") for _, c in conds if (c.get("concept") or "").upper() == "OTE"))
    if "OTE" in all_k:
        lv = 0.705
        if pct:
            v = pct.group(1).replace("%", "").strip()
            lv = float(v) / (100 if float(v) > 1 else 1)
            lv = lv if 0.3 <= lv <= 0.95 else 0.705
        entry = EntrySpec(type="ote", within_bars=12, level=lv)
    elif ek == "CONSEQUENT_ENCROACHMENT" and zone:
        entry = EntrySpec(type="fvg_ce", within_bars=6)
    elif zone and (ek in ZONE_ENTRY or ek in ("RETEST", "FIRST_TOUCH", "RETRACEMENT", "MITIGATION")
                   or re.search(r"ZONE|PUSH_OUT|REJECTION_CANDLE|REACTION", ek)):
        entry = EntrySpec(type="fvg_first_touch", within_bars=12)
    elif ek in ("RETRACEMENT", "EQUILIBRIUM"):
        entry = EntrySpec(type="leg_retrace", within_bars=12, level=0.5)
    else:
        entry = EntrySpec(type="next_open")
        if ek and ek not in ("MSS", "CHOCH", "BOS", "DISPLACEMENT", "CISD"):
            notes.append(f"entry '{ek}' read as next-bar open")
    if anchor is None:
        if not steps:
            return None, notes + ["no detectable trigger or confirmation"]
        anchor, steps = steps[0], steps[1:]
    # ---- structural stop (sizes R targets); actual stop is the owner's wide stop
    if entry.type in ("ote", "leg_retrace"):
        stop = StopSpec(type="leg_origin")
    elif anchor.event == "sweep":
        stop = StopSpec(type="sweep_extreme")
    elif entry.type in ("fvg_first_touch", "fvg_ce"):
        stop = StopSpec(type="fvg_far_edge")
    else:
        stop = StopSpec(type="atr", atr_mult=1.0)
    stop.exit_points = WIDE_POINTS
    # ---- target as the video states it
    t = (s.get("target") or "").lower()
    rr = re.search(r"1\s*[:/]\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:r\b|rr\b|x risk|times (?:the )?risk)", t)
    rval = float(rr.group(1) or rr.group(2)) if rr else None
    if re.search(r"liquidity|key level|previous|prior|swing|opposing|session high|session low|high of|low of|equal (?:high|low)|draw on", t):
        target = TargetSpec(type="prior_swing", min_r=rval or 1.0)
        tnote = f"target = nearest prior swing in the trade direction at least {rval or 1.0:g}R away (video: liquidity/key level)"
    elif rval:
        target = TargetSpec(type="r_multiple", r=rval)
        tnote = f"target {rval:g}R of the structural stop (stated)"
    elif (m := re.search(r"(\d+(?:\.\d+)?)\s*(?:points?|pts|handles?|dollars? on gold|\$ move)", t)):
        target = TargetSpec(type="points", points=float(m.group(1)))
        tnote = f"target {m.group(1)} points (stated)"
    else:
        target = TargetSpec(type="r_multiple", r=2.0)
        tnote = "target not stated in the video -> 2R of the structural stop (assumption)"
    notes.append(tnote)
    entry_tf = _tf((s.get("timeframes") or {}).get("entry", ""), "15m")
    spec = HypothesisSpec(direction=direction, anchor=anchor, steps=steps, filters=filters, entry=entry, stop=stop,
                          target=target, horizon_bars=96, entry_tf=entry_tf)
    return spec, notes


_DF: dict[str, tuple] = {}


def _market(tf: str):
    if tf not in _DF:
        from tvie.detectors.core import compute_features
        from tvie.market import lake
        df = lake.load("XAUUSD", tf)
        df = df[df.index < HOLDOUT]                      # holdout never enters the computation
        _DF[tf] = (df, compute_features(df))
    return _DF[tf]


def test(spec: HypothesisSpec) -> dict[str, Any]:
    from tvie.backtest.engine import run_spec
    tf = spec.entry_tf if spec.entry_tf in ("5m", "15m", "1h") else "15m"
    df, fs = _market(tf)
    sp = spec.model_copy(update={"entry_tf": tf})
    res = run_spec(df, sp, fs)
    rows = []
    for oc in res.occurrences:
        if oc.outcome is None or oc.entry is None or oc.entry_bar is None:
            continue
        risk = abs(oc.entry - oc.stop)
        usd = oc.features.get("gross_r", oc.r) * risk * USD_PER_POINT - COST_USD
        rows.append((df.index[oc.entry_bar], usd, oc.outcome))
    out: dict[str, Any] = {"tf": tf}
    if not rows:
        return {**out, "dev": {"n": 0}, "val": {"n": 0}, "verdict": "never triggers"}
    r = pd.DataFrame(rows, columns=["t", "usd", "outcome"])
    for key, part in (("dev", r[r.t < DEV_END]), ("val", r[r.t >= DEV_END])):
        x = part.usd.to_numpy()
        w, lo = x[x > 0].sum(), -x[x < 0].sum()
        out[key] = {"n": int(len(x)), "win": round(float((x > 0).mean()), 3) if len(x) else None,
                    "pf": round(float(w / lo), 2) if lo > 0 else None, "avg_usd": round(float(x.mean()), 2) if len(x) else None,
                    "total_usd": round(float(x.sum()), 0), "stops": int((part.outcome == "STOP").sum())}
    d, v = out["dev"], out["val"]
    if d["n"] < 30 or v["n"] < 15:
        verdict = "too few trades" + (" (develop)" if d["n"] < 30 else " (validate)")
        if (d.get("avg_usd") or 0) > 0 and (v.get("avg_usd") or 0) > 0:
            verdict += " - positive in both, watch list"
    elif (d["avg_usd"] or 0) > 0 and (v.get("avg_usd") or 0) > 0 and (d["pf"] or 0) >= 1.1 and (v.get("pf") or 0) >= 1.1 and v["n"] >= 15:
        verdict = "PROMISING - positive in both periods; next: Lab luck checks"
    elif (d["avg_usd"] or 0) > 0 or (v.get("avg_usd") or 0) > 0:
        verdict = "mixed - positive in one period only"
    else:
        verdict = "fails - loses in both periods"
    out["verdict"] = verdict
    return out


def _safe(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:50]


def process(path: Path) -> list[dict[str, Any]]:
    rec = json.loads(path.read_text())
    vid = rec["video_id"]
    tag = "visual" if path.name.endswith(".visual.json") else "text"
    res = rec.get("result") or {}
    lines = []
    RULES.mkdir(parents=True, exist_ok=True)
    idx_path = RULES / "index.json"
    index = json.loads(idx_path.read_text()) if idx_path.exists() else []
    for k, s in enumerate(res.get("setups", [])):
        spec, notes = to_spec(s)
        line = {"video_id": vid, "pass": tag, "title": rec.get("title") or vid, "setup": s.get("name"),
                "direction": s.get("direction"), "confidence": s.get("confidence"), "notes": notes}
        if spec is None:
            line["status"] = "not convertible: " + "; ".join(notes)
        else:
            fname = f"{vid}_{tag}_{k}_{_safe(s.get('name') or 'setup')}.json"
            (RULES / fname).write_text(spec.model_dump_json(indent=2, exclude_defaults=False))
            index = [e for e in index if e.get("file") != fname] + [{"file": fname, "title": f"{s.get('name')} [{rec.get('title') or vid}]"[:160],
                                                                     "from": f"{vid} ({tag} pass, AI-read, quotes checked)",
                                                                     "not_modelled": "; ".join(notes)}]
            line["rule_file"] = f"rules/videos/{fname}"
            line["rule"] = spec.describe()
            missing = [n.split(" not modelled")[0].replace("alternative ", "") for n in notes
                       if "not modelled" in n and not n.startswith("alternative")]
            line["faithful"] = not missing
            line["missing"] = missing
            try:
                line["test"] = test(spec)
                line["status"] = ("" if not missing else f"APPROX (missing: {', '.join(missing)[:120]}) ") + line["test"]["verdict"]
            except Exception as e:  # make it work: record and keep going, the file is retried next run
                line["status"] = f"test error: {type(e).__name__}: {e}"[:300]
        lines.append(line)
    idx_path.write_text(json.dumps(index, indent=1))
    if not lines:
        lines.append({"video_id": vid, "pass": tag, "title": rec.get("title") or vid, "status": "no complete setup in this source",
                      "why": (res.get("not_setups") or "")[:300]})
    with (SRC / "report.jsonl").open("a") as f:
        for ln in lines:
            f.write(json.dumps(ln) + "\n")
    with (SRC / "REPORT.md").open("a") as f:
        for ln in lines:
            t = ln.get("test") or {}
            dv = t.get("dev") or {}
            vl = t.get("val") or {}
            perf = (f" | dev n={dv.get('n')} PF {dv.get('pf')} avg ${dv.get('avg_usd')} | val n={vl.get('n')} PF {vl.get('pf')} avg ${vl.get('avg_usd')}"
                    if dv.get("n") else "")
            f.write(f"- **{ln['title'][:70]}** ({ln['pass']}) — {ln.get('setup') or ''} [{ln.get('direction') or ''}] → {ln['status']}{perf}\n")
    (SRC / "processed").mkdir(exist_ok=True)
    (SRC / "processed" / path.name).write_text("")
    return lines


def pending() -> list[Path]:
    done = {p.name for p in (SRC / "processed").glob("*")} if (SRC / "processed").exists() else set()
    return sorted(p for p in SRC.glob("vid_*.json") if p.name not in done)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", action="store_true")
    a = ap.parse_args()
    while True:
        for p in pending():
            try:
                for ln in process(p):
                    t = ln.get("test") or {}
                    print(f"VIDEO_DONE {ln['video_id']} | {ln['title'][:60]} | {ln.get('setup') or '-'} | {ln['status']}"
                          + (f" | dev n={t['dev'].get('n')} PF {t['dev'].get('pf')} ${t['dev'].get('avg_usd')} | val n={t['val'].get('n')} PF {t['val'].get('pf')} ${t['val'].get('avg_usd')}"
                             if t.get("dev", {}).get("n") else ""), flush=True)
            except Exception as e:
                print(f"VIDEO_ERROR {p.name} {type(e).__name__}: {e}", flush=True)
        if not a.watch:
            break
        time.sleep(30)


if __name__ == "__main__":
    sys.exit(main())
