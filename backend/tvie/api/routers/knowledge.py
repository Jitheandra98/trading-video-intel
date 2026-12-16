from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tvie.api.deps import row
from tvie.db.models import (LabRun, Backtest, Claim, ConceptMention, Detection, Event, EvidenceLink, Frame, Hypothesis,
                            HypothesisSource, OCRResult, PipelineRun, Sequence, Setup, TranscriptSegment, Video)
from tvie.db.session import get_db
from tvie.mining.patterns import association_rules, frequent_subsequences
from tvie.ontology.registry import load_ontology
from tvie.review.service import effective, reviews_for

router = APIRouter(prefix="/api", tags=["knowledge"])


def _lab_rules_tested(db: Session) -> int:
    """Largest number of rules evaluated in one Lab batch (all ready hypotheses), or distinct single-rule specs."""
    best = 0
    for summ in db.scalars(select(LabRun.summary).where(LabRun.kind == "batch")):
        c = (summ or {}).get("counts") or {}
        best = max(best, sum(int(v) for v in c.values() if isinstance(v, (int, float))))
    singles = db.scalar(select(func.count(func.distinct(LabRun.spec_hash))).where(LabRun.kind != "batch")) or 0
    return int(best + singles)


@router.get("/stats")
def stats(db: Session = Depends(get_db)):
    def n(model, *where):
        return db.scalar(select(func.count()).select_from(model).where(*where))

    return {
        "videos": n(Video), "videos_processed": n(Video, Video.status.in_(["COMPLETED", "PARTIAL"])),
        "videos_failed": n(Video, Video.status == "FAILED"),
        "transcript_segments": n(TranscriptSegment), "frames": n(Frame), "events": n(Event, Event.origin == "video"),
        "sequences": n(Sequence), "claims": n(Claim), "setups": n(Setup), "hypotheses": n(Hypothesis),
        "hypotheses_ready": n(Hypothesis, Hypothesis.status == "READY_FOR_TEST"),
        "hypotheses_tested": db.scalar(select(func.count(func.distinct(Backtest.hypothesis_id)))),
        "backtests": n(Backtest),
        # U9: Strategy Lab work counts too (every variant tried is one trial for the luck checks)
        "lab_runs": n(LabRun), "lab_trials": int(db.scalar(select(func.coalesce(func.sum(LabRun.n_variants), 0))) or 0),
        "lab_rules_tested": _lab_rules_tested(db),
        "est_api_cost_usd": round(db.scalar(select(func.coalesce(func.sum(PipelineRun.est_cost_usd), 0.0))) or 0.0, 4),
        "events_by_type": dict(db.execute(select(Event.type, func.count()).group_by(Event.type)).all()),
        "hypotheses_by_status": dict(db.execute(select(Hypothesis.status, func.count()).group_by(Hypothesis.status)).all()),
    }


@router.get("/ontology")
def ontology():
    return load_ontology().model_dump()


@router.get("/events")
def events(db: Session = Depends(get_db), type: str | None = None, direction: str | None = None, symbol: str | None = None,
           timeframe: str | None = None, session: str | None = None, video_id: str | None = None,
           min_confidence: float = 0.0, review_status: str | None = None, origin: str = "video",
           limit: int = Query(500, le=5000)):
    stmt = select(Event).where(Event.origin == origin, Event.confidence >= min_confidence)
    for col, val in ((Event.type, type), (Event.direction, direction), (Event.symbol, symbol), (Event.timeframe, timeframe),
                     (Event.session, session), (Event.video_id, video_id), (Event.review_status, review_status)):
        if val:
            stmt = stmt.where(col.in_(val.split(",")))
    evs = db.scalars(stmt.order_by(Event.video_id, Event.timestamp_sec).limit(limit)).all()
    titles = {v.id: v.title for v in db.scalars(select(Video))}
    return [{**effective(db, "event", e), "video_title": titles.get(e.video_id)} for e in evs]


def _evidence(db: Session, owner_type: str, owner_id: str) -> dict:
    out: dict[str, list] = {"segments": [], "frames": [], "ocr": [], "detections": [], "mentions": []}
    for l in db.scalars(select(EvidenceLink).where(EvidenceLink.owner_type == owner_type, EvidenceLink.owner_id == owner_id)):
        model = {"segment": TranscriptSegment, "frame": Frame, "ocr": OCRResult, "detection": Detection,
                 "mention": ConceptMention}.get(l.evidence_type)
        obj = db.get(model, l.evidence_id) if model else None
        if obj is not None:
            d = row(obj, exclude={"path", "words"})
            d["role"] = l.role
            d["weight"] = l.weight
            out[l.evidence_type + ("s" if l.evidence_type != "ocr" else "")].append(d)
    return out


@router.get("/events/{event_id}")
def event_detail(event_id: str, db: Session = Depends(get_db)):
    e = db.get(Event, event_id)
    if not e:
        raise HTTPException(404)
    children = [row(c) for c in db.scalars(select(Event).where(Event.parent_event_id == e.id))]
    return {"event": effective(db, "event", e), "original": row(e), "evidence": _evidence(db, "event", e.id),
            "parent": row(db.get(Event, e.parent_event_id)) if e.parent_event_id else None, "children": children,
            "reviews": [row(r) for r in reviews_for(db, "event", e.id)]}


@router.get("/sequences")
def sequences(db: Session = Depends(get_db), video_id: str | None = None):
    stmt = select(Sequence)
    if video_id:
        stmt = stmt.where(Sequence.video_id == video_id)
    return [row(s) for s in db.scalars(stmt.order_by(Sequence.created_at.desc()))]


@router.get("/sequences/patterns")
def sequence_patterns(db: Session = Depends(get_db), max_len: int = 4, min_support: int = 1, with_direction: bool = True):
    seqs = []
    for s in db.scalars(select(Sequence)):
        toks = s.signature.split(">") if with_direction else [t.split(":")[0] for t in s.signature.split(">")]
        seqs.append({"video_id": s.video_id, "items": toks})
    sig_counts: dict[str, set] = {}
    for s in db.scalars(select(Sequence)):
        sig_counts.setdefault(s.signature, set()).add(s.video_id)
    return {"n_sequences": len(seqs),
            "recurring_signatures": sorted([{"signature": k, "videos": len(v)} for k, v in sig_counts.items()],
                                           key=lambda x: -x["videos"]),
            "frequent_subsequences": frequent_subsequences(seqs, max_len=max_len, min_support=min_support),
            "note": "Support = number of videos expressing the pattern. Not evidence of market edge."}


@router.get("/claims")
def claims(db: Session = Depends(get_db), video_id: str | None = None):
    stmt = select(Claim)
    if video_id:
        stmt = stmt.where(Claim.video_id == video_id)
    return [{**effective(db, "claim", c), "evidence": _evidence(db, "claim", c.id)} for c in db.scalars(stmt.order_by(Claim.start_sec))]


@router.get("/claims/association-rules")
def claim_rules(db: Session = Depends(get_db), min_support: float = 0.05, min_confidence: float = 0.3):
    tx = [{x["concept"] for x in c.conditions + c.expectation} for c in db.scalars(select(Claim))]
    return {"transactions": len(tx), "rules": association_rules(tx, min_support=min_support, min_confidence=min_confidence)}


@router.get("/setups")
def setups(db: Session = Depends(get_db), video_id: str | None = None):
    stmt = select(Setup)
    if video_id:
        stmt = stmt.where(Setup.video_id == video_id)
    return [effective(db, "setup", s) for s in db.scalars(stmt)]


@router.get("/hypotheses")
def hypotheses(db: Session = Depends(get_db), status: str | None = None):
    stmt = select(Hypothesis)
    if status:
        stmt = stmt.where(Hypothesis.status.in_(status.split(",")))
    out = []
    for h in db.scalars(stmt.order_by(Hypothesis.video_sample_count.desc(), Hypothesis.created_at)):
        d = row(h)
        d["backtests"] = [{"id": b.id, "verdict": b.verdict, "dataset_id": b.dataset_id,
                           "qualified": b.results.get("summary", {}).get("qualified"),
                           "expectancy_r": b.results.get("summary", {}).get("expectancy_r")}
                          for b in db.scalars(select(Backtest).where(Backtest.hypothesis_id == h.id))]
        out.append(d)
    return out


@router.get("/hypotheses/{hypothesis_id}")
def hypothesis_detail(hypothesis_id: str, db: Session = Depends(get_db)):
    """Full provenance: backward (sources -> claims/sequences -> events -> segments/frames) and
    forward (backtests -> occurrences -> statistics)."""
    h = db.get(Hypothesis, hypothesis_id)
    if not h:
        raise HTTPException(404)
    srcs = db.scalars(select(HypothesisSource).where(HypothesisSource.hypothesis_id == h.id)).all()
    videos = {v.id: v for v in db.scalars(select(Video).where(Video.id.in_(h.source_video_ids or [])))}
    backward = []
    for s in srcs:
        if s.source_type == "claim":
            c = db.get(Claim, s.source_id)
            if c:
                backward.append({"type": "claim", "claim": row(c), "video": {"id": c.video_id, "title": videos.get(c.video_id).title if videos.get(c.video_id) else None},
                                 "evidence": _evidence(db, "claim", c.id)})
        elif s.source_type == "sequence":
            sq = db.get(Sequence, s.source_id)
            if sq:
                evs = []
                for eid in sq.event_ids:
                    e = db.get(Event, eid)
                    if e:
                        evs.append({"event": row(e), "evidence": _evidence(db, "event", e.id)})
                backward.append({"type": "sequence", "sequence": row(sq), "events": evs,
                                 "video": {"id": sq.video_id, "title": videos.get(sq.video_id).title if videos.get(sq.video_id) else None}})
    forward = [{"id": b.id, "dataset_id": b.dataset_id, "verdict": b.verdict, "created_at": b.created_at.isoformat(),
                "summary": b.results.get("summary"), "spec_description": b.results.get("spec_description")}
               for b in db.scalars(select(Backtest).where(Backtest.hypothesis_id == h.id).order_by(Backtest.created_at.desc()))]
    return {"hypothesis": effective(db, "hypothesis", h), "backward": backward, "forward": forward,
            "reviews": [row(r) for r in reviews_for(db, "hypothesis", h.id)]}


@router.post("/hypotheses/regenerate")
def regenerate(db: Session = Depends(get_db)):
    from tvie.hypotheses.service import regenerate_hypotheses

    out = regenerate_hypotheses(db)
    db.commit()
    return out


@router.get("/graph/hypothesis/{hypothesis_id}")
def graph(hypothesis_id: str, db: Session = Depends(get_db)):
    from tvie.graph.knowledge_graph import hypothesis_graph, to_json

    return to_json(hypothesis_graph(db, hypothesis_id))


@router.get("/rag/search")
def rag_search_ep(q: str, k: int = 12, rerank: bool = True):
    """M1 knowledge layer: hybrid (local embeddings + BM25) search with a local reranker, over every source."""
    from tvie.search import rag

    if not (rag.OUT / "index.faiss").exists():
        return {"ready": False, "results": [], "note": "index not built: python -m tvie.search.rag build"}
    meta = __import__("json").loads((rag.OUT / "meta.json").read_text())
    return {"ready": True, "meta": meta, "results": rag.search(q, k=k, rerank=rerank)}


@router.get("/search")
def search_ep(q: str, db: Session = Depends(get_db), limit: int = 30):
    from tvie.search.service import search

    return search(db, q, limit)


@router.get("/review/queue")
def review_queue(db: Session = Depends(get_db), max_confidence: float = 0.8, limit: int = 100):
    """AI items not yet reviewed, lowest confidence first (the most useful items to correct)."""
    evs = db.scalars(select(Event).where(Event.origin == "video", Event.review_status == "AI_GENERATED",
                                         Event.confidence <= max_confidence).order_by(Event.confidence).limit(limit)).all()
    cls = db.scalars(select(Claim).where(Claim.review_status == "AI_GENERATED").order_by(Claim.confidence).limit(limit)).all()
    vids = db.scalars(select(Video).where(Video.symbol.is_(None))).all()
    return {"events": [row(e) for e in evs], "claims": [row(c) for c in cls],
            "videos_missing_symbol": [{"id": v.id, "title": v.title, "inferred": (v.meta or {}).get("inferred")} for v in vids]}
