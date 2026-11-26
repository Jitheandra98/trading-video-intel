"""Human review. Corrections are stored as Review rows (original + corrected + reviewer + time);
the AI record is never overwritten. ``effective()`` overlays the latest correction per field.

Allowed actions:
  verify   – mark AI output correct (HUMAN_VERIFIED)
  correct  – change one field (HUMAN_CORRECTED); original value snapshotted
  reject   – mark wrong (HUMAN_REJECTED); excluded from setups/hypotheses
  set_status (hypotheses only) – the ONLY way to reach SUPPORTED / REJECTED / FORWARD_TEST
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.db.models import Claim, Event, FrameClassification, Hypothesis, Review, Setup, TranscriptSegment, Video

ENTITY_MODELS = {"event": Event, "claim": Claim, "setup": Setup, "segment": TranscriptSegment, "video": Video,
                 "hypothesis": Hypothesis, "frame_classification": FrameClassification}
CORRECTABLE = {
    "event": {"type", "direction", "symbol", "timeframe", "session", "timestamp_sec", "attributes"},
    "claim": {"conditions", "expectation", "claim_type", "normalized_rule"},
    "setup": {"setup", "direction"},
    "segment": {"text"},
    "video": {"symbol", "timeframe", "creator", "title"},
    "hypothesis": {"status", "conditions", "outcome", "test_spec", "notes"},
    "frame_classification": {"label", "is_chart", "chart_bbox"},
}
HYP_STATUSES = {"DISCOVERED", "READY_FOR_TEST", "TESTING", "REJECTED", "SUPPORTED", "INCONCLUSIVE", "FORWARD_TEST"}


class ReviewError(ValueError):
    pass


def submit_review(db: Session, *, entity_type: str, entity_id: str, action: str, reviewer: str,
                  field: str | None = None, corrected: Any = None, note: str | None = None) -> Review:
    model = ENTITY_MODELS.get(entity_type)
    if model is None:
        raise ReviewError(f"unknown entity_type {entity_type}")
    obj = db.get(model, entity_id)
    if obj is None:
        raise ReviewError(f"{entity_type} {entity_id} not found")
    if not reviewer or not reviewer.strip():
        raise ReviewError("reviewer is required")
    original = None
    if entity_type == "hypothesis" and action == "correct" and field == "status":
        action = "set_status"  # status changes always go through the guarded path
    if action == "correct" or action == "set_status":
        if action == "set_status":
            if entity_type != "hypothesis":
                raise ReviewError("set_status applies to hypotheses only")
            field = "status"
            if corrected not in HYP_STATUSES:
                raise ReviewError(f"status must be one of {sorted(HYP_STATUSES)}")
            if corrected in ("SUPPORTED", "FORWARD_TEST"):
                # a positive status is a claim about evidence: it needs a written reason, and it may not silently
                # contradict the tests (audit R2-8). It stays the owner's decision — an explained override is allowed.
                if not (note or "").strip():
                    raise ReviewError(f"{corrected} needs a note explaining the evidence")
                from tvie.db.models import Backtest

                latest = db.scalar(select(Backtest.verdict).where(Backtest.hypothesis_id == entity_id)
                                   .order_by(Backtest.created_at.desc()).limit(1))
                if latest in ("EVIDENCE_AGAINST", "NO_DETECTABLE_EDGE") and "override" not in (note or "").lower():
                    raise ReviewError(f"the latest test says {latest}; to set {corrected} anyway, write 'override' and why in the note")
        if field not in CORRECTABLE[entity_type]:
            raise ReviewError(f"field {field!r} is not correctable on {entity_type}")
        original = effective(db, entity_type, obj).get(field)
    elif action not in ("verify", "reject"):
        raise ReviewError(f"unknown action {action}")
    rev = Review(entity_type=entity_type, entity_id=entity_id, action=action, field=field, original=original,
                 corrected=corrected, reviewer=reviewer.strip(), note=note)
    db.add(rev)
    # review_status flag (not the AI content) is updated so filters/queues can use it
    if hasattr(obj, "review_status"):
        obj.review_status = {"verify": "HUMAN_VERIFIED", "correct": "HUMAN_CORRECTED", "reject": "HUMAN_REJECTED"}.get(
            action, getattr(obj, "review_status", None))
    if action == "set_status":
        obj.status = corrected  # hypothesis status is workflow state, not AI output; history is in Review rows
    db.commit()
    return rev


def reviews_for(db: Session, entity_type: str, entity_id: str) -> list[Review]:
    return list(db.scalars(select(Review).where(Review.entity_type == entity_type, Review.entity_id == entity_id)
                           .order_by(Review.created_at)))


def effective(db: Session, entity_type: str, obj: Any) -> dict[str, Any]:
    """Row as dict with the latest human corrections overlaid (original AI row untouched)."""
    d = {c.name: getattr(obj, c.name) for c in obj.__table__.columns}
    for r in reviews_for(db, entity_type, obj.id):
        if r.action == "correct" and r.field:
            d[r.field] = r.corrected
    return d
