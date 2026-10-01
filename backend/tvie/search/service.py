"""Search: ontology-aware structured search + lexical (TF-IDF) ranking.

Honest labelling: "semantic" here means query terms are normalised into ontology concepts
(so "liquidity grab", "SSL swept" and "stop hunt" find the same events) and free text is
ranked with TF-IDF. Neural embeddings are a pluggable later step (EmbeddingProvider), not
implemented in v1.

Query forms understood:
  "sweep -> displacement -> FVG"  (arrow sequence)  -> sequences containing these in order
  "bullish FVG after sell-side sweep"               -> concept + direction filters on events/sequences
  "London" / "hypotheses about London session"      -> session filters, hypotheses with session conditions
"""
from __future__ import annotations

import re
from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer
from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.db.models import Claim, Event, Hypothesis, Sequence, TranscriptSegment, Video
from tvie.ontology.normalizer import extract_mentions
from tvie.ontology.registry import load_ontology

_ARROW = re.compile(r"\s*(?:->|→|=>|>|\bthen\b)\s*", re.I)
EVENT_KEY = {"FVG": "FVG_CREATED", "SUPPLY": "SUPPLY_ZONE", "DEMAND": "DEMAND_ZONE"}


def _concepts(text: str) -> list[dict]:
    onto = load_ontology()
    out = []
    for m in extract_mentions(text):
        c = onto.concept(m.concept_key)
        et = EVENT_KEY.get(c.key, c.event_type or c.key)
        out.append({"concept": c.key, "event_type": et, "direction": m.direction, "session": c.session, "surface": m.surface})
    return out


def parse_query(q: str) -> dict[str, Any]:
    parts = [p for p in _ARROW.split(q) if p.strip()]
    ordered = []
    if len(parts) >= 2:
        for p in parts:
            cs = _concepts(p)
            if cs:
                ordered.append(cs[-1]["event_type"])
    concepts = _concepts(q)
    directions = {c["direction"] for c in concepts if c["direction"]}
    sessions = {c["session"] for c in concepts if c["session"]}
    return {"ordered_types": ordered, "concepts": concepts, "directions": sorted(directions), "sessions": sorted(sessions),
            "wants_hypotheses": bool(re.search(r"\bhypothes", q, re.I)),
            "wants_videos": bool(re.search(r"\bvideos?\b", q, re.I))}


def _contains_in_order(signature: str, types: list[str]) -> bool:
    toks = [t.split(":")[0] for t in signature.split(">")]
    i = 0
    for t in toks:
        if i < len(types) and (t == types[i] or (types[i] == "LIQUIDITY_SWEEP" and t == "STOP_HUNT")):
            i += 1
    return i == len(types)


def search(db: Session, q: str, limit: int = 30) -> dict[str, Any]:
    parsed = parse_query(q)
    res: dict[str, Any] = {"query": q, "parsed": parsed, "method": "ontology-normalised structured match + TF-IDF ranking"}
    types = [c["event_type"] for c in parsed["concepts"]]
    # sequences
    seqs = db.scalars(select(Sequence)).all()
    want = parsed["ordered_types"] or ([t for t in types if t in load_ontology().sequence_core_types][:4] if len(types) >= 2 else [])
    res["sequences"] = [{"id": s.id, "video_id": s.video_id, "signature": s.signature, "start_sec": s.start_sec}
                        for s in seqs if want and _contains_in_order(s.signature, want)][:limit]
    # events
    ev_types = set(types) | {"LIQUIDITY_SWEEP" for c in parsed["concepts"] if c["concept"] in ("STOP_HUNT",)}
    stmt = select(Event)
    if ev_types:
        stmt = stmt.where(Event.type.in_(ev_types))
    if parsed["sessions"]:
        stmt = stmt.where(Event.session.in_(parsed["sessions"]))
    events = db.scalars(stmt.order_by(Event.confidence.desc()).limit(500)).all() if (ev_types or parsed["sessions"]) else []
    dirs = set(parsed["directions"])
    if dirs:
        events = [e for e in events if e.direction is None or e.direction in dirs] or events
    res["events"] = [{"id": e.id, "video_id": e.video_id, "t": e.timestamp_sec, "type": e.type, "direction": e.direction,
                      "confidence": e.confidence, "quote": (e.speaker_claim or {}).get("quote")} for e in events[:limit]]
    # hypotheses
    hyps = db.scalars(select(Hypothesis)).all()
    hres = []
    for h in hyps:
        hc = {c["concept"] for c in h.conditions}
        score = len(hc & {c["concept"] for c in parsed["concepts"]})
        if score or (parsed["wants_hypotheses"] and not parsed["concepts"]):
            hres.append((score, h))
    hres.sort(key=lambda x: -x[0])
    res["hypotheses"] = [{"id": h.id, "title": h.title, "status": h.status, "match": s} for s, h in hres[:limit]]
    # transcript (lexical, concept-expanded) -> videos
    segs = db.scalars(select(TranscriptSegment)).all()
    if segs:
        expanded = q + " " + " ".join(c["concept"].replace("_", " ").lower() for c in parsed["concepts"])
        docs = [(s.normalized_text or s.text) + " " + " ".join(c["concept"].replace("_", " ").lower() for c in _concepts(s.text))
                for s in segs]
        vec = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        try:
            X = vec.fit_transform(docs + [expanded])
            sims = (X[:-1] @ X[-1].T).toarray().ravel()
            top = sims.argsort()[::-1][:limit]
            res["segments"] = [{"id": segs[i].id, "video_id": segs[i].video_id, "t": segs[i].start_sec, "text": segs[i].text,
                                "score": round(float(sims[i]), 4)} for i in top if sims[i] > 0]
        except ValueError:
            res["segments"] = []
    else:
        res["segments"] = []
    vids = {}
    for item in res["segments"] + res["events"]:
        vids.setdefault(item["video_id"], 0)
        vids[item["video_id"]] += 1
    res["videos"] = [{"id": v.id, "title": v.title, "hits": vids[v.id]} for v in db.scalars(select(Video).where(Video.id.in_(list(vids))))]
    res["videos"].sort(key=lambda x: -x["hits"])
    # claims
    claims = db.scalars(select(Claim)).all()
    qc = {c["concept"] for c in parsed["concepts"]}
    res["claims"] = [{"id": c.id, "video_id": c.video_id, "t": c.start_sec, "quote": c.quote}
                     for c in claims if qc & {x["concept"] for x in c.conditions + c.expectation}][:limit]
    return res
