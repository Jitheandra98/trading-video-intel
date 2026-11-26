"""Procedure assembler (audit R2-3 / R2-4): articles describe a setup as a RECIPE spread over many short paragraphs —
a heading ("How to Trade …"), numbered steps (#1 … #7), a "Set Stop Loss" step, a "Set Profit Target" step. Judged one
sentence at a time, the stop and target sentences never become part of any rule.

This module reads each procedure section as one unit and builds ONE setup from all of its steps:
* concepts from every step, slotted by the existing setup builder (targets from target steps),
* values (stop size, target, R:R, clock windows, timeframes, levels, management) from the step they belong to — a stop
  size is only taken from a stop step, a target only from a target step,
* direction from the document title / section headings ("Buy Model", "Bullish", "Long" …), else from the steps,
* provenance: every contributing paragraph (segment id + its text + the role it played).

Only written sources (web articles) are assembled this way; speech has no headings.
"""
from __future__ import annotations

import re
from typing import Any

from tvie.knowledge.setups import infer_direction, setup_from_parts, setup_is_meaningful
from tvie.knowledge.values import extract_values
from tvie.ontology.normalizer import extract_mentions

PROCEDURES_VERSION = "1"
_STEP = re.compile(r"^\s*(?:#\s*\d+|step\s*\d+|\d+\s*[.)]|phase\s*\d+)\b", re.I)
_START = re.compile(r"\b(how to (?:trade|use|enter|apply|identify|find)|steps?\b|entry (?:rules|strategy|setup|criteria|model)|"
                    r"trading (?:strategy|rules|setup|plan)|strategy\b|setup\b|trade setup|execution)", re.I)
_END = re.compile(r"\b(conclusion|faq|frequently asked|summary|final (?:thoughts|words)|advantages|disadvantages|pros\b|cons\b|"
                  r"difference|vs\.?\b|versus|comparison|what is|definition|history|indicator settings?|download)\b", re.I)
_ROLE = [("stop", re.compile(r"\bstop[\s-]*loss|\bstop\b|\binvalidat", re.I)),
         ("target", re.compile(r"\btake[\s-]*profit|\bprofit target|\btarget|\bexit\b|\bobjective", re.I)),
         ("entry", re.compile(r"\benter\b|\bentry\b|\bbuy (?:trade|position|order)|\bsell (?:trade|position|order)|\bgo (?:long|short)", re.I))]
_LONG = re.compile(r"\b(buy model|bullish|long|buy|uptrend|demand)\b", re.I)
_SHORT = re.compile(r"\b(sell model|bearish|short|sell|downtrend|supply)\b", re.I)


def _is_heading(text: str) -> bool:
    t = text.strip()
    words = t.split()
    return 0 < len(words) <= 12 and not t.endswith((".", ";", ",")) and not t.startswith(("-", "•", "*"))


def _role(heading: str, text: str) -> str:
    for role, rx in _ROLE:
        if rx.search(heading):
            return role
    for role, rx in _ROLE:
        if rx.search(text) and role != "entry":
            return role
    return "step"


def _side(text: str) -> str | None:
    lo, sh = len(_LONG.findall(text)), len(_SHORT.findall(text))
    if lo > sh:
        return "long"
    if sh > lo:
        return "short"
    return None


def _md(m) -> dict:
    return {"concept": m.concept_key, "direction": m.direction, "negated": m.negated, "surface": m.surface}


def assemble(segments: list[dict], title: str = "") -> list[dict[str, Any]]:
    """segments: [{id, text}] in document order (one per paragraph). Returns setup dicts (origin='procedure')."""
    out: list[dict[str, Any]] = []
    i, n = 0, len(segments)
    while i < n:
        seg = segments[i]
        text = seg["text"].strip()
        starts = (_is_heading(text) and _START.search(text) and not _END.search(text)) or _STEP.match(text)
        if not starts:
            i += 1
            continue
        section = text if _is_heading(text) else ""
        heading = text if _is_heading(text) else ""
        conds, exps, prov, stop_anchor = [], [], [], []
        vals_all: dict[str, list] = {}
        j = i if not _is_heading(text) or _STEP.match(text) else i + 1
        while j < n:
            t = segments[j]["text"].strip()
            if _is_heading(t) and not _STEP.match(t):
                if _END.search(t) or (_START.search(t) and j > i + 1 and not re.search(r"stop|target|profit|entry|enter", t, re.I)):
                    break
                heading = t
                j += 1
                continue
            if _STEP.match(t) and _is_heading(t):
                heading = t
                j += 1
                continue
            role = _role(heading, t)
            ms = [m for m in extract_mentions(t) if m.confidence >= 0.5]
            if role == "target":
                exps += [_md(m) for m in ms]
            elif role == "stop":
                stop_anchor += [_md(m) for m in ms]   # "below the last swing low" places the stop; not a trigger (R2-7)
            else:
                conds += [_md(m) for m in ms]
            v = extract_values(t)
            for k, lst in v.items():
                if not isinstance(lst, list) or not lst:
                    continue
                if k == "stops" and role != "stop":
                    continue                   # a stop size only from a stop step
                if k == "targets" and role != "target":
                    continue
                vals_all.setdefault(k, []).extend(dict(x, segment_id=segments[j]["id"]) for x in lst)
            if ms or v.get("n_values"):
                prov.append({"segment_id": segments[j]["id"], "text": t[:300], "role": role, "heading": heading[:80]})
            j += 1
        if len(prov) >= 2:
            s = setup_from_parts(conds, exps)
            side = _side(" ".join([title, section])) or _side(" ".join(p["heading"] for p in prov))
            s["direction"] = side or infer_direction(s)
            if side:
                s["direction_source"] = "document / section heading"
            if vals_all:
                vals_all["n_values"] = sum(len(v) for v in vals_all.values())
                s["values"] = vals_all
            if stop_anchor:
                s["stop_anchor"] = stop_anchor
            s["origin"] = "procedure"
            s["section"] = section[:120]
            s["provenance"] = prov
            if setup_is_meaningful(s):
                out.append(s)
        i = max(j, i + 1)
    return out
