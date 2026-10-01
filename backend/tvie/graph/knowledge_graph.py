"""Knowledge-graph view built on demand from the relational store (networkx).

Pragmatic choice: relations already live in SQL with foreign keys and EvidenceLink rows; the graph
is a projection used for traversal/visualisation, not a second source of truth.

Edge types: DERIVED_FROM, CAUSE_CLAIMED_BY, APPEARS_IN, PRECEDES, EVIDENCED_BY, TESTED_ON, INSTANCE_OF
"""
from __future__ import annotations

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.db.models import (Backtest, Claim, Event, EvidenceLink, Frame, Hypothesis, HypothesisSource, MarketDataset,
                            Sequence, Setup, TranscriptSegment, Video)


def hypothesis_graph(db: Session, hypothesis_id: str) -> nx.DiGraph:
    g = nx.DiGraph()
    h = db.get(Hypothesis, hypothesis_id)
    if h is None:
        return g
    g.add_node(h.id, kind="hypothesis", label=h.title[:80], status=h.status)
    for c in h.conditions:
        cid = f"concept:{c['concept']}"
        g.add_node(cid, kind="concept", label=c.get("label", c["concept"]))
        g.add_edge(h.id, cid, type="CONDITION")
    for src in db.scalars(select(HypothesisSource).where(HypothesisSource.hypothesis_id == h.id)):
        if src.source_type == "claim":
            cl = db.get(Claim, src.source_id)
            if not cl:
                continue
            g.add_node(cl.id, kind="claim", label=cl.quote[:80])
            g.add_edge(h.id, cl.id, type="DERIVED_FROM")
            _video(g, db, cl.video_id)
            g.add_edge(cl.id, cl.video_id, type="APPEARS_IN", t=cl.start_sec)
            g.add_edge(cl.id, f"trader:{db.get(Video, cl.video_id).creator or 'unknown'}", type="CAUSE_CLAIMED_BY")
            _links(g, db, "claim", cl.id)
        elif src.source_type == "sequence":
            sq = db.get(Sequence, src.source_id)
            if not sq:
                continue
            g.add_node(sq.id, kind="sequence", label=sq.signature[:80])
            g.add_edge(h.id, sq.id, type="DERIVED_FROM")
            prev = None
            for eid in sq.event_ids:
                e = db.get(Event, eid)
                if not e:
                    continue
                g.add_node(e.id, kind="event", label=f"{e.type} {e.direction or ''}".strip(), t=e.timestamp_sec,
                           confidence=e.confidence)
                g.add_edge(sq.id, e.id, type="CONTAINS")
                g.add_edge(e.id, f"concept:{e.type}", type="INSTANCE_OF")
                g.add_node(f"concept:{e.type}", kind="concept", label=e.type)
                if prev:
                    g.add_edge(prev, e.id, type="PRECEDES")
                prev = e.id
                if e.video_id:
                    _video(g, db, e.video_id)
                    g.add_edge(e.id, e.video_id, type="APPEARS_IN", t=e.timestamp_sec)
                _links(g, db, "event", e.id)
    for bt in db.scalars(select(Backtest).where(Backtest.hypothesis_id == h.id)):
        ds = db.get(MarketDataset, bt.dataset_id)
        g.add_node(bt.id, kind="backtest", label=f"{bt.verdict} n={bt.results.get('summary', {}).get('qualified')}")
        g.add_edge(h.id, bt.id, type="TESTED_BY")
        if ds:
            g.add_node(ds.id, kind="dataset", label=f"{ds.symbol} {ds.timeframe} ({ds.rows} bars)")
            g.add_edge(bt.id, ds.id, type="TESTED_ON")
    for n, d in g.nodes(data=True):
        if str(n).startswith("trader:"):
            d.update(kind="trader", label=str(n)[7:])
    return g


def _video(g: nx.DiGraph, db: Session, vid: str) -> None:
    if vid not in g:
        v = db.get(Video, vid)
        g.add_node(vid, kind="video", label=(v.title or v.filename)[:60] if v else vid)


def _links(g: nx.DiGraph, db: Session, owner_type: str, owner_id: str) -> None:
    for l in db.scalars(select(EvidenceLink).where(EvidenceLink.owner_type == owner_type, EvidenceLink.owner_id == owner_id)):
        if l.evidence_type == "segment":
            s = db.get(TranscriptSegment, l.evidence_id)
            if s:
                g.add_node(s.id, kind="segment", label=s.text[:60], t=s.start_sec)
                g.add_edge(owner_id, s.id, type="EVIDENCED_BY", role=l.role)
        elif l.evidence_type == "frame":
            f = db.get(Frame, l.evidence_id)
            if f:
                g.add_node(f.id, kind="frame", label=f"frame @ {f.timestamp_sec:.1f}s", t=f.timestamp_sec)
                g.add_edge(owner_id, f.id, type="EVIDENCED_BY", role=l.role)


def to_json(g: nx.DiGraph) -> dict:
    return {"nodes": [{"id": n, **d} for n, d in g.nodes(data=True)],
            "edges": [{"source": a, "target": b, **d} for a, b, d in g.edges(data=True)]}
