"""Claim (trading-rule) extraction from transcript sentences.

``quote`` is always a verbatim substring of the transcript. ``conditions`` /
``expectation`` / ``normalized_rule`` are interpretations and are labelled as such.

rule_v1: a sentence is a candidate rule when it contains a conditional marker
(if/when/once/...) or a first-person expectation marker (I look for / I wait for / I expect)
and at least two distinct non-trivial trading concepts. The split point between conditions
and expectation is the first expectation marker after the conditional clause (or "then").
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from tvie.knowledge.transcript_doc import TranscriptDoc
from tvie.knowledge.values import extract_values
from tvie.ontology.normalizer import Mention, _cue_regex, parse_timeframes
from tvie.ontology.registry import load_ontology

EXTRACTOR = "rule_v1"
MAX_CLAIM_WORDS = 60
TRADE_MECHANICS = {"ENTRY", "STOP_LOSS", "TAKE_PROFIT", "RISK", "REWARD", "R_MULTIPLE", "LONG", "SHORT"}
_PREFERENCE = re.compile(r"\b(i only|i always|i never|i prefer|i like to|my favorite|my favourite|i don'?t trade)\b", re.I)
_FIRST_PERSON_EXPECT = re.compile(
    r"\b(i look for|i'?m looking for|look for|i want to see|i wait for|wait for|i expect|we expect|i'?ll take|i will take|"
    r"i enter|i'?ll enter|i will enter|tends to|usually|should)\b", re.I)
_SPLIT_MARKERS = re.compile(_FIRST_PERSON_EXPECT.pattern[:-3] + r"|then)\b", re.I)


@dataclass
class ClaimCandidate:
    start_sec: float
    end_sec: float
    quote: str
    claim_type: str
    conditions: list[dict]
    expectation: list[dict]
    segment_ids: list[str]
    mention_idx: list[int]
    confidence: float
    normalized_rule: dict[str, Any] = field(default_factory=dict)


_CONTINUATION = re.compile(r"^\s*(and )?then\b", re.I)


def _next_start(doc: TranscriptDoc, s1: int) -> int:
    i = s1
    while i < len(doc.text) and doc.text[i].isspace():
        i += 1
    return i


def _mdict(m: Mention) -> dict:
    return {"concept": m.concept_key, "direction": m.direction, "surface": m.surface, "negated": m.negated,
            "match_confidence": m.confidence}


def extract_claims(doc: TranscriptDoc, mentions: list[Mention]) -> list[ClaimCandidate]:
    onto = load_ontology()
    cond_rx = _cue_regex(tuple(onto.conditional_markers))
    out: list[ClaimCandidate] = []
    last_claim_end, last_claim_start, merges = -1, -1, 0
    for s0, s1 in doc.sentences():
        sent = doc.text[s0:s1]
        idx = [i for i, m in enumerate(mentions) if s0 <= m.start < s1 and m.confidence >= 0.5]
        ms = [mentions[i] for i in idx]
        # "Then I target X." IMMEDIATELY after a rule extends that rule's expectation (audit R1-A1: only the very next
        # sentence of the last CLAIM, at most 2 extensions, at most 80 words in total)
        if (out and s0 == last_claim_end and _CONTINUATION.match(sent) and ms and out[-1].claim_type == "conditional_rule"
                and merges < 2 and len(out[-1].quote.split()) + len(sent.split()) <= 80):
            last = out[-1]
            last.expectation += [_mdict(m) for m in ms]
            last.normalized_rule["then"] += [_mdict(m) for m in ms if not m.negated]
            last.quote = doc.text[last_claim_start:s1].strip()
            last.normalized_rule["values"] = extract_values(last.quote)
            last.segment_ids = sorted(set(last.segment_ids) | {g.id for g in doc.segments_between(s0, s1)})
            last.end_sec = round(doc.segments_between(s0, s1)[-1].end_sec, 2)
            last.mention_idx += idx
            last_claim_end, merges = _next_start(doc, s1), merges + 1
            continue
        concepts = {m.concept_key for m in ms if m.concept_key not in TRADE_MECHANICS}
        if len(concepts) < 2 or len(sent.split()) > MAX_CLAIM_WORDS:
            continue  # very long spans are not a single stated rule (usually unpunctuated ASR)
        cond = cond_rx.search(sent)
        pref = _PREFERENCE.search(sent)
        expect = None
        for em in (_SPLIT_MARKERS if cond else _FIRST_PERSON_EXPECT).finditer(sent):
            if cond is None or em.start() > cond.end():
                expect = em
                break
        if not cond and not expect and not pref:
            continue
        if cond and expect:
            split = s0 + expect.start()
            ctype, base = "conditional_rule", 0.7
        elif cond:
            # "when X happens, Y" without explicit expectation verb: split at first comma after the condition
            comma = sent.find(",", cond.end())
            split = s0 + comma if comma > 0 else s1
            ctype, base = "conditional_rule", 0.55 if comma > 0 else 0.4
        elif expect:
            split = s0 + expect.start()
            ctype, base = "expectation", 0.5
        else:
            split = s1
            ctype, base = "preference", 0.45
        conditions = [_mdict(m) for m in ms if m.start < split]
        expectation = [_mdict(m) for m in ms if m.start >= split]
        if ctype == "conditional_rule" and not expectation and not conditions:
            continue
        avg_match = sum(m.confidence for m in ms) / len(ms)
        conf = round(min(0.9, base * (0.6 + 0.4 * avg_match) + 0.03 * min(len(concepts), 5)), 3)
        tfs = parse_timeframes(sent)
        segs = doc.segments_between(s0, s1)
        rule = {
            "interpretation_note": "Machine interpretation of the quote; not a quote itself.",
            "if": [c for c in conditions if not c["negated"]],
            "if_not": [c for c in conditions if c["negated"]],
            "then": [c for c in expectation if not c["negated"]],
            "then_not": [c for c in expectation if c["negated"]],
            "timeframes": sorted({t for t, _ in tfs}),
            "values": extract_values(sent),   # numbers, times, timeframe roles, management (knowledge/values.py)
        }
        last_claim_start, last_claim_end, merges = s0, _next_start(doc, s1), 0
        out.append(ClaimCandidate(
            start_sec=round(doc.time_at(s0), 2), end_sec=round(segs[-1].end_sec if segs else doc.time_at(s1), 2),
            quote=sent.strip(), claim_type=ctype, conditions=conditions, expectation=expectation,
            segment_ids=[g.id for g in segs], mention_idx=idx, confidence=conf, normalized_rule=rule,
        ))
    return out


# ------------------------------------------------------------------ optional LLM extractor

LLM_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["claims"],
    "properties": {"claims": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["quote", "claim_type", "conditions", "expectation", "confidence"],
        "properties": {
            "quote": {"type": "string", "description": "EXACT verbatim substring of the transcript"},
            "claim_type": {"type": "string", "enum": ["conditional_rule", "expectation", "preference"]},
            "conditions": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                      "required": ["concept", "direction"],
                                                      "properties": {"concept": {"type": "string"},
                                                                     "direction": {"type": ["string", "null"]}}}},
            "expectation": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                       "required": ["concept", "direction"],
                                                       "properties": {"concept": {"type": "string"},
                                                                      "direction": {"type": ["string", "null"]}}}},
            "confidence": {"type": "number"},
        }}}},
}


def extract_claims_llm(doc: TranscriptDoc) -> tuple[list[ClaimCandidate], float]:
    """Claude-based rule extraction. Quotes that are not verbatim substrings are REJECTED."""
    from tvie.llm.claude import ClaudeStructured

    onto = load_ontology()
    client = ClaudeStructured()
    system = ("Extract explicit or clearly implied trading rules from a trading-video transcript. "
              "Use ONLY these concept keys: " + ", ".join(onto.keys) + ". "
              "The quote must be copied exactly from the transcript. Do not add rules the speaker did not state.")
    cost = 0.0
    out: list[ClaimCandidate] = []
    chunk = 6000
    for start in range(0, len(doc.text), chunk - 500):
        text = doc.text[start:start + chunk]
        res = client.call(system=system, text=f"Transcript:\n{text}", schema=LLM_SCHEMA)
        cost += res.est_cost_usd
        for c in res.data["claims"]:
            pos = doc.text.find(c["quote"])
            if pos < 0:
                continue  # hallucinated / paraphrased quote -> reject
            segs = doc.segments_between(pos, pos + len(c["quote"]))
            conds = [{**x, "negated": False, "surface": None} for x in c["conditions"] if x["concept"] in onto.keys]
            exps = [{**x, "negated": False, "surface": None} for x in c["expectation"] if x["concept"] in onto.keys]
            out.append(ClaimCandidate(
                round(doc.time_at(pos), 2), round(segs[-1].end_sec if segs else doc.time_at(pos), 2), c["quote"],
                c["claim_type"], conds, exps, [g.id for g in segs], [], round(min(0.9, float(c["confidence"])), 3),
                {"interpretation_note": "LLM interpretation; quote verified verbatim.", "if": conds, "then": exps},
            ))
    return out, cost
