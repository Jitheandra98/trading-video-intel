"""Hypothesis persistence: group setups across all videos and upsert hypotheses.

Upsert is keyed by a fingerprint of the setup structure, so re-processing a video or adding
new videos adds *sources* to an existing hypothesis instead of duplicating it. Status of an
existing hypothesis is never downgraded or promoted here (TESTING/SUPPORTED/REJECTED are
preserved); only DISCOVERED <-> READY_FOR_TEST can change automatically.
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from tvie.db.models import Hypothesis, HypothesisSource, Setup
from tvie.hypotheses.generator import GENERATOR, build_hypothesis_text, fingerprint, operationalize, operationalize_full
from tvie.knowledge.setups import setup_fingerprint

AUTO_STATUSES = {"DISCOVERED", "READY_FOR_TEST"}


def regenerate_hypotheses(db: Session) -> dict:
    groups: dict[str, list[Setup]] = defaultdict(list)
    for s in db.scalars(select(Setup).where(Setup.review_status != "HUMAN_REJECTED")):
        spec = operationalize_full(s.setup).faithful
        # setups that compile to the SAME faithful test are one hypothesis (avoids testing duplicates)
        key = "spec:" + spec.describe() if spec is not None else "concepts:" + setup_fingerprint(s.setup)
        groups[key].append(s)
    created = updated = 0
    live_fps = set()
    for fp_text, setups in groups.items():
        fp = fingerprint(fp_text)
        live_fps.add(fp)
        # representative: the member that states the most values, then the most confident (audit R2-10)
        rep = max(setups, key=lambda s: ((s.setup.get("values") or {}).get("n_values", 0), s.confidence)).setup
        op = operationalize_full(rep)
        spec, unop, notes = op.faithful, op.unsupported, op.notes
        videos = sorted({s.video_id for s in setups})
        title, statement, conds, outcome = build_hypothesis_text(rep, spec, len(setups))
        coverage = 1.0 if not unop else max(0.3, 1 - 0.15 * len(unop))
        conf = round(min(0.9, (sum(s.confidence for s in setups) / len(setups)) * coverage), 3)
        h = db.scalar(select(Hypothesis).where(Hypothesis.fingerprint == fp))
        auto_status = "READY_FOR_TEST" if spec is not None else "DISCOVERED"  # only FAITHFUL specs are testable
        if h is None:
            h = Hypothesis(title=title, statement=statement, conditions=conds, outcome=outcome,
                           test_spec=spec.model_dump() if spec else None, unoperationalized=unop,
                           status=auto_status, confidence=conf, video_sample_count=len(setups),
                           source_video_ids=videos, generator=GENERATOR, fingerprint=fp,
                           notes="; ".join(notes) or None)
            h.operationalization = "faithful" if spec is not None else "blocked"
            db.add(h)
            db.flush()
            created += 1
        else:
            h.title, h.statement, h.conditions, h.outcome = title, statement, conds, outcome
            h.unoperationalized, h.confidence = unop, conf
            h.generator = GENERATOR
            h.video_sample_count, h.source_video_ids = len(setups), videos
            h.notes = "; ".join(notes) or None
            h.operationalization = "faithful" if spec is not None else "blocked"
            if h.status in AUTO_STATUSES:
                h.test_spec = spec.model_dump() if spec else None
                h.status = auto_status
            updated += 1
        h.approx_spec = op.approx.model_dump() if op.approx is not None else None
        h.approximations, h.assumptions = op.approximations, op.assumptions
        db.execute(delete(HypothesisSource).where(HypothesisSource.hypothesis_id == h.id))
        for s in setups:
            db.add(HypothesisSource(hypothesis_id=h.id, source_type="setup", source_id=s.id))
            if s.claim_id:
                db.add(HypothesisSource(hypothesis_id=h.id, source_type="claim", source_id=s.claim_id))
            if s.sequence_id:
                db.add(HypothesisSource(hypothesis_id=h.id, source_type="sequence", source_id=s.sequence_id))
    # sources disappeared: delete if untouched (no test, no review, automatic status); otherwise keep + flag
    from tvie.db.models import Backtest, Review

    orphaned = deleted = 0
    for h in db.scalars(select(Hypothesis).where(Hypothesis.generator.like("setup_operationalizer%"))):
        if h.fingerprint in live_fps:
            continue
        tested = db.scalar(select(Backtest.id).where(Backtest.hypothesis_id == h.id).limit(1))
        reviewed = db.scalar(select(Review.id).where(Review.entity_type == "hypothesis", Review.entity_id == h.id).limit(1))
        if h.status in AUTO_STATUSES and not tested and not reviewed:
            db.execute(delete(HypothesisSource).where(HypothesisSource.hypothesis_id == h.id))
            db.delete(h)
            deleted += 1
        elif h.video_sample_count:
            h.video_sample_count = 0
            h.notes = ((h.notes or "") + "; sources no longer present").strip("; ")
            orphaned += 1
    return {"groups": len(groups), "created": created, "updated": updated, "orphaned": orphaned, "deleted": deleted}
