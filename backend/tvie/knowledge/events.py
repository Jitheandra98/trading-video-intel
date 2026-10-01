"""Event extraction: transcript mentions (+ visual evidence) -> standardized events.

Separation of evidence is preserved:
  speaker_claim       – what the trader said (verbatim clause, concept, direction)
  visual_observation  – what the frame analysis saw near that time (chart? labels? boxes? VLM?)
Neither is treated as a market fact. Market facts only come from OHLCV detectors.

Rules (deterministic, ``extractor = "rule_v1"``):
* Only *narrated* mentions (not hypothetical "if/when" rule talk, not negated) become events;
  rule talk becomes Claims (see claims.py).
* Liquidity-level mention + sweep verb in the same clause ("took sell-side liquidity",
  "swept the Asian low") -> LIQUIDITY_SWEEP with the pool as an attribute.
* Low-specificity words ("continue", "sweep", "range") need trading context in the same or
  neighbouring sentence, otherwise they are dropped (keeps casual speech from producing events).
* Same type+direction within ``MERGE_SEC`` are merged into one event with multiple mentions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from tvie.knowledge.transcript_doc import TranscriptDoc
from tvie.ontology.normalizer import Mention, _clause_bounds, _cue_regex
from tvie.ontology.registry import load_ontology

MERGE_SEC = 6.0
EXTRACTOR = "rule_v1"

# Concepts that are context, not events in a chain (kept as mentions/claims only)
CONTEXT_TYPES = {"HTF_BIAS", "TREND", "PREMIUM", "DISCOUNT", "EQUILIBRIUM"}

OCR_LABEL_MATCH = {
    "FVG_CREATED": {"FVG", "IFVG"},
    "IFVG": {"IFVG"},
    "CHOCH": {"CHOCH", "MSS"},
    "MSS": {"CHOCH", "MSS"},
    "BOS": {"BOS"},
    "ORDER_BLOCK": {"ORDER_BLOCK"},
    "BREAKER": {"BREAKER"},
    "LIQUIDITY_SWEEP": {"LIQUIDITY_SWEEP", "STOP_HUNT", "SELL_SIDE_LIQUIDITY", "BUY_SIDE_LIQUIDITY", "PDH", "PDL",
                        "EQUAL_HIGHS", "EQUAL_LOWS", "ASIA_HIGH", "ASIA_LOW"},
    "DISPLACEMENT": {"DISPLACEMENT"},
}


ZONE_CONCEPTS = {"FVG", "IFVG", "ORDER_BLOCK", "BREAKER", "MITIGATION_BLOCK"}
ENTRY_CONCEPTS = {"RETRACEMENT", "RETEST", "FIRST_TOUCH", "MITIGATION", "ENTRY"}
_LEVEL_REF = re.compile(r"\s+(low|high|level|wick|extreme)s?\b", re.I)
_INTO_REF = re.compile(r"\b(into|back to|back into|inside|at|from)\s+(the|that|this|our)?\s*$", re.I)


def _is_zone_reference(mentions: list[Mention], m: Mention, doc: TranscriptDoc) -> bool:
    c0, _ = _clause_bounds(doc.text, m.start)
    if any(o.concept_key in ENTRY_CONCEPTS and c0 <= o.start < m.start for o in mentions):
        return True
    return bool(_INTO_REF.search(doc.text[max(c0, m.start - 25):m.start]))


@dataclass
class EventCandidate:
    type: str
    direction: str | None
    t: float
    char_start: int
    char_end: int
    mentions: list[Mention]
    segment_ids: list[str]
    quote: str
    term_conf: float
    transcription_conf: float | None
    attributes: dict[str, Any] = field(default_factory=dict)


def _has_context(onto, mentions: list[Mention], m: Mention, doc: TranscriptDoc) -> bool:
    if m.confidence >= 0.75:
        return True
    for o in mentions:
        if o is m or o.negated:
            continue
        if o.confidence >= 0.75 and abs(o.start - m.start) <= 250:
            return True
    return False


def extract_speaker_events(doc: TranscriptDoc, mentions: list[Mention]) -> list[EventCandidate]:
    onto = load_ontology()
    core = set(onto.sequence_core_types)
    sweep_rx = _cue_regex(tuple(onto.sweep_actions))
    cands: list[EventCandidate] = []
    consumed: set[int] = set()

    def seg_info(c0: int, c1: int) -> tuple[list[str], float | None]:
        segs = doc.segments_between(c0, c1)
        confs = [g.confidence for g in segs if g.confidence is not None]
        return [g.id for g in segs], (min(confs) if confs else None)

    # 1) composition: liquidity level + sweep verb in same clause
    for i, m in enumerate(mentions):
        c = onto.concept(m.concept_key)
        if not c.liquidity_side or m.negated or m.hypothetical:
            continue
        c0, c1 = _clause_bounds(doc.text, m.start)
        window = doc.text[max(c0, m.start - 60): min(c1, m.end + 60)]
        if not sweep_rx.search(window):
            continue
        sids, tconf = seg_info(m.start, m.end)
        cand = EventCandidate("LIQUIDITY_SWEEP", c.liquidity_side, doc.time_at(m.start), m.start, m.end, [m], sids,
                              m.clause, min(0.92, m.confidence + 0.05), tconf,
                              {"pool": m.concept_key, "composed_from": "level+sweep_verb"})
        cands.append(cand)
        consumed.add(i)
        # absorb generic sweep words in the same clause
        for j, o in enumerate(mentions):
            if j != i and o.concept_key in ("LIQUIDITY_SWEEP", "STOP_HUNT", "LIQUIDITY") and abs(o.start - m.start) <= 80:
                consumed.add(j)
                cand.mentions.append(o)

    # 2) direct event mentions
    for i, m in enumerate(mentions):
        if i in consumed or m.negated or m.hypothetical:
            continue
        c = onto.concept(m.concept_key)
        et = c.event_type
        if not et or et not in core:
            continue
        if et == "LIQUIDITY_SWEEP" and _LEVEL_REF.match(doc.text, m.end):
            continue  # "the sweep low" refers to an earlier sweep's extreme, not a new sweep
        if c.key in ZONE_CONCEPTS and _is_zone_reference(mentions, m, doc):
            continue  # "retraces into the FVG": a reference to an existing zone, not its creation
        if not _has_context(onto, mentions, m, doc):
            continue
        sids, tconf = seg_info(m.start, m.end)
        attrs: dict[str, Any] = {}
        if et == "LIQUIDITY_SWEEP":
            attrs["pool"] = None
        cands.append(EventCandidate(et, m.direction, doc.time_at(m.start), m.start, m.end, [m], sids, m.clause,
                                    m.confidence, tconf, attrs))

    # 3) merge near-duplicates
    cands.sort(key=lambda e: e.t)
    merged: list[EventCandidate] = []
    for e in cands:
        prev = next((p for p in reversed(merged) if p.type == e.type and e.t - p.t <= MERGE_SEC
                     and (p.direction == e.direction or p.direction is None or e.direction is None)), None)
        if prev:
            prev.mentions.extend(e.mentions)
            prev.segment_ids = sorted(set(prev.segment_ids + e.segment_ids))
            prev.direction = prev.direction or e.direction
            prev.term_conf = max(prev.term_conf, e.term_conf)
            prev.char_end = max(prev.char_end, e.char_end)
            if e.attributes.get("pool") and not prev.attributes.get("pool"):
                prev.attributes["pool"] = e.attributes["pool"]
        else:
            merged.append(e)
    return merged


# ------------------------------------------------------------------ visual fusion


@dataclass
class FrameEvidence:
    frame_id: str
    t: float
    is_chart: bool
    label: str
    chart_conf: float
    ocr_concepts: list[dict]          # [{concept, direction, surface, ocr_id, confidence}]
    zone_boxes: list[dict]            # [{color, price_top, price_bottom, det_id}]
    calibrated: bool
    vlm: dict | None = None


def pick_frame(frames: list[FrameEvidence], t: float, before: float = 6.0, after: float = 4.0) -> FrameEvidence | None:
    window = [f for f in frames if t - before <= f.t <= t + after]
    if not window:
        return None
    charts = [f for f in window if f.is_chart]
    pool = charts or window
    return min(pool, key=lambda f: (abs(f.t - t) if f.t >= t - 1 else abs(f.t - t) + 2))


def visual_corroboration(ev: EventCandidate, fr: FrameEvidence | None) -> tuple[dict, float, list[str]]:
    """Return (visual_observation, extraction_support in 0..1, notes).

    Evidence kinds are kept apart (audit F6):
      * chart_annotation  - an OCR'd label or drawn box on the trader's chart. It shows the trader MARKED the
                            concept; it is NOT independent evidence that price did anything.
      * ai_interpretation - a vision model's reading of the chart (only when enabled). An interpretation, not a fact.
    Neither is a market-data fact; those come only from OHLCV detectors after chart-time alignment.
    The returned support only says how strongly the frame agrees the trader referred to this event.
    """
    notes: list[str] = []
    if fr is None:
        return {"frame_found": False}, 0.0, ["no frame near timestamp"]
    obs: dict[str, Any] = {"frame_id": fr.frame_id, "frame_t": round(fr.t, 2), "screen": fr.label,
                           "chart_visible": fr.is_chart, "chart_score": fr.chart_conf,
                           "price_axis_calibrated": fr.calibrated,
                           "evidence_note": "annotations show what the trader drew, not what price did"}
    if not fr.is_chart:
        notes.append("no chart visible at this moment")
        return obs, 0.0, notes
    support = 0.2  # chart on screen, nothing specific found
    wanted = OCR_LABEL_MATCH.get(ev.type, {ev.type})
    hits = [o for o in fr.ocr_concepts if o["concept"] in wanted]
    annotation: dict[str, Any] = {}
    if hits:
        support = max(support, 0.6 * max(h.get("confidence", 0.8) for h in hits) / 0.9)
        annotation["ocr_labels"] = [h["surface"] for h in hits]
        obs["ocr_label_match"] = annotation["ocr_labels"]          # kept for backward compatibility
    if ev.type in ("FVG_CREATED", "ORDER_BLOCK", "BREAKER") and fr.zone_boxes:
        want_color = {"BULLISH": "green", "BEARISH": "red"}.get(ev.direction or "")
        matching = [b for b in fr.zone_boxes if not want_color or b["color"] == want_color]
        if matching:
            support = min(1.0, support + 0.1)
            annotation["drawn_boxes"] = matching[:5]
            obs["zone_boxes"] = matching[:5]
    obs["chart_annotation"] = annotation or None
    obs["annotation_matches_claim"] = bool(annotation)
    if fr.vlm:
        for o in fr.vlm.get("observations", []):
            if o.get("event_type") == ev.type and (not ev.direction or not o.get("direction") or o["direction"] == ev.direction):
                obs["ai_interpretation"] = o
                obs["vlm"] = o
                if o.get("visible") == "yes":
                    support = max(support, 0.9 * float(o.get("confidence", 0.5)))
                elif o.get("visible") == "no":
                    notes.append("vision model did not see this on the chart")
                    obs["contradiction"] = True
                break
    return obs, round(min(support, 1.0), 3), notes


def combine_confidence(term_conf: float, transcription_conf: float | None, vision_score: float,
                       contradiction: bool) -> tuple[float, dict]:
    """Heuristic EXTRACTION score (uncalibrated): how likely the trader referred to this event.
    It is not the probability that the event happened in the market."""
    tq = 0.7 if transcription_conf is None else min(1.0, max(0.2, (transcription_conf - 0.3) / 0.5))
    base = term_conf * (0.6 + 0.4 * tq)
    combined = base + (1 - base) * 0.5 * vision_score
    if contradiction:
        combined *= 0.7
    combined = round(min(0.95, combined), 3)
    return combined, {"transcription": transcription_conf, "term_match": round(term_conf, 3),
                      "frame_support": vision_score, "event_classification": round(base, 3), "combined": combined,
                      "kind": "heuristic extraction score, uncalibrated - NOT a probability the event occurred",
                      "method": "base=term*(0.6+0.4*tq); combined=base+(1-base)*0.5*frame_support; x0.7 if contradicted; cap 0.95"}


# ------------------------------------------------------------------ context (symbol / timeframe / session)

_SESSION_KEYS = {"ASIA": "asia", "LONDON": "london", "NY_AM": "ny_am", "NY_PM": "ny_pm"}


def session_context(mentions: list[Mention], doc: TranscriptDoc, t: float, horizon: float = 120.0) -> str | None:
    best = None
    for m in mentions:
        if m.concept_key in _SESSION_KEYS and not m.negated and m.confidence >= 0.5:
            mt = doc.time_at(m.start)
            if t - horizon <= mt <= t + 5:
                best = _SESSION_KEYS[m.concept_key]
    return best


def timeframe_context(tf_mentions: list[tuple[float, str]], t: float) -> str | None:
    tf = None
    for mt, val in tf_mentions:
        if mt <= t + 3:
            tf = val
    return tf


def clean_quote(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()
