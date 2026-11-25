from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.api.deps import row
from tvie.config import get_settings
from tvie.db.models import Backtest, BacktestOccurrence, MarketDataset, Review
from tvie.db.session import get_db
from tvie.hypotheses.spec import HypothesisSpec
from tvie.market.store import import_ohlcv, load_bars
from tvie.review.service import ReviewError, submit_review

router = APIRouter(prefix="/api", tags=["market"])


@router.get("/datasets")
def datasets(db: Session = Depends(get_db)):
    return [row(d) for d in db.scalars(select(MarketDataset).order_by(MarketDataset.imported_at))]


@router.post("/datasets")
async def upload_dataset(file: UploadFile = File(...), symbol: str = Form(...), timeframe: str = Form(...),
                         tz: str = Form("UTC"), time_col: str | None = Form(None), db: Session = Depends(get_db)):
    suffix = Path(file.filename or "x.csv").suffix.lower()
    if suffix not in (".csv", ".json", ".txt"):
        raise HTTPException(400, "CSV or JSON required")
    tmpdir = Path(tempfile.mkdtemp(dir=get_settings().path("uploads")))
    tmp = tmpdir / f"data{suffix}"
    try:
        with open(tmp, "wb") as f:
            while chunk := await file.read(1 << 20):
                f.write(chunk)
        ds, created = import_ohlcv(db, tmp, symbol=symbol, timeframe=timeframe, source_tz=tz, time_col=time_col)
        ds.source = file.filename or ds.source
        db.commit()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return {"dataset": row(ds), "created": created}


@router.get("/datasets/{dataset_id}/bars")
def bars(dataset_id: str, start: str | None = None, end: str | None = None, limit: int = 2000):
    df = load_bars(dataset_id)
    if start:
        df = df[df.index >= start]
    if end:
        df = df[df.index <= end]
    df = df.tail(limit)
    return [{"t": ts.isoformat(), "o": r.open, "h": r.high, "l": r.low, "c": r.close} for ts, r in df.iterrows()]


@router.get("/datasets/{dataset_id}/detectors")
def detector_summary(dataset_id: str):
    """Historical event reconstruction: counts of every deterministic detector on this dataset."""
    from collections import Counter

    from tvie.detectors.core import DETECTOR_VERSION, compute_features

    df = load_bars(dataset_id)
    fs = compute_features(df)
    idx = df.index

    def sample(evs, k=20):
        return [{"t": idx[e.bar].isoformat(), "known_at": idx[min(e.known_bar, len(idx) - 1)].isoformat(), "kind": e.kind,
                 "direction": e.direction, **{a: b for a, b in e.attrs.items()}} for e in evs[-k:]]

    return {
        "detector_version": DETECTOR_VERSION, "bars": len(df),
        "counts": {
            "swing_high": sum(1 for s in fs.swings if s.kind == "swing_high"),
            "swing_low": sum(1 for s in fs.swings if s.kind == "swing_low"),
            "sweeps": dict(Counter(f"{e.direction}" for e in fs.sweeps)),
            "sweep_pools": dict(Counter(p for e in fs.sweeps for p in e.attrs["pools"])),
            "displacement>=1.2ATR": dict(Counter(e.direction for e in fs.displacements if e.attrs["body_atr"] >= 1.2 and e.attrs["body_frac"] >= 0.6)),
            "fvg": dict(Counter(e.direction for e in fs.fvgs)),
            "bos": dict(Counter(e.direction for e in fs.structure if e.kind == "bos")),
            "choch": dict(Counter(e.direction for e in fs.structure if e.kind == "choch")),
            "pools": dict(Counter(p.kind for p in fs.pools)),
            "sessions": dict(Counter(fs.session.tolist())),
        },
        "recent": {"sweeps": sample(fs.sweeps), "fvg": sample(fs.fvgs), "structure": sample(fs.structure)},
    }


class TestRequest(BaseModel):
    dataset_id: str
    sensitivity_path: str | None = None
    sensitivity_values: list[Any] | None = None
    walk_forward_path: str | None = None
    walk_forward_values: list[Any] | None = None
    folds: int = 4
    spec_overrides: dict[str, Any] | None = None


@router.post("/hypotheses/{hypothesis_id}/test")
def test_hypothesis(hypothesis_id: str, req: TestRequest, db: Session = Depends(get_db)):
    from tvie.backtest.service import run_hypothesis_test

    sens = (req.sensitivity_path, req.sensitivity_values) if req.sensitivity_path and req.sensitivity_values else None
    wf = (req.walk_forward_path, req.walk_forward_values) if req.walk_forward_path and req.walk_forward_values else None
    try:
        bt = run_hypothesis_test(db, hypothesis_id, req.dataset_id, sensitivity=sens, walk_forward=wf, folds=req.folds,
                                 spec_overrides=req.spec_overrides)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"backtest_id": bt.id, "verdict": bt.verdict}


class RandomExitRequest(BaseModel):
    dataset_id: str
    draws: int = 200
    s_min: float = 0.25
    s_max: float = 4.0
    k_min: float = 0.25
    k_max: float = 6.0
    cost: float = 0.25
    seed: int = 12
    direction: str | None = None   # only used when the source gave no trade direction


@router.post("/hypotheses/{hypothesis_id}/random-exits")
def random_exits(hypothesis_id: str, req: RandomExitRequest, db: Session = Depends(get_db)):
    """Keep the hypothesis entries, randomise stop and take-profit, compare with random-time twins (Study 012 method)."""
    from tvie.backtest.random_exits_service import run_random_exits

    try:
        return run_random_exits(db, hypothesis_id, req.dataset_id, draws=req.draws, s_min=req.s_min, s_max=req.s_max,
                                k_min=req.k_min, k_max=req.k_max, cost=req.cost, seed=req.seed, direction=req.direction)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class SpecTestRequest(BaseModel):
    dataset_id: str
    spec: HypothesisSpec


@router.post("/backtests/spec")
def test_spec(req: SpecTestRequest, db: Session = Depends(get_db)):
    from tvie.backtest.service import run_spec_test

    try:
        bt = run_spec_test(db, req.spec, req.dataset_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"backtest_id": bt.id, "verdict": bt.verdict}


@router.get("/backtests")
def backtests(db: Session = Depends(get_db), hypothesis_id: str | None = None):
    stmt = select(Backtest)
    if hypothesis_id:
        stmt = stmt.where(Backtest.hypothesis_id == hypothesis_id)
    return [{**row(b, exclude={"results", "robustness"}), "summary": b.results.get("summary"),
             "spec_description": b.results.get("spec_description"), "dataset": b.results.get("dataset")}
            for b in db.scalars(stmt.order_by(Backtest.created_at.desc()))]


@router.get("/backtests/{backtest_id}")
def backtest_detail(backtest_id: str, db: Session = Depends(get_db)):
    b = db.get(Backtest, backtest_id)
    if not b:
        raise HTTPException(404)
    occ = db.scalars(select(BacktestOccurrence).where(BacktestOccurrence.backtest_id == b.id)
                     .order_by(BacktestOccurrence.anchor_time)).all()
    return {**row(b), "occurrences": [row(o) for o in occ]}


class ReviewRequest(BaseModel):
    entity_type: str
    entity_id: str
    action: str
    reviewer: str
    field: str | None = None
    corrected: Any = None
    note: str | None = None


@router.post("/reviews")
def review(req: ReviewRequest, db: Session = Depends(get_db)):
    try:
        r = submit_review(db, **req.model_dump())
    except ReviewError as exc:
        raise HTTPException(400, str(exc)) from exc
    if req.entity_type in ("claim", "setup") and req.action in ("reject", "correct"):
        from tvie.pipeline.orchestrator import VideoPipeline

        # rebuild setups/hypotheses so corrections flow downstream (originals preserved in Review rows)
        from tvie.db.models import Claim, Setup

        o = db.get(Claim if req.entity_type == "claim" else Setup, req.entity_id)
        if o is not None:
            VideoPipeline(o.video_id, stages=["setups", "hypotheses"]).run()
    return row(r)


@router.get("/reviews")
def list_reviews(db: Session = Depends(get_db), entity_type: str | None = None, entity_id: str | None = None):
    stmt = select(Review)
    if entity_type:
        stmt = stmt.where(Review.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(Review.entity_id == entity_id)
    return [row(r) for r in db.scalars(stmt.order_by(Review.created_at.desc()))]


@router.get("/reviews/export")
def export_reviews(db: Session = Depends(get_db)):
    """Corrections as labelled training/validation data (original AI output vs human label)."""
    out = []
    for r in db.scalars(select(Review).order_by(Review.created_at)):
        out.append({"entity_type": r.entity_type, "entity_id": r.entity_id, "action": r.action, "field": r.field,
                    "ai_value": r.original, "human_value": r.corrected, "reviewer": r.reviewer,
                    "created_at": r.created_at.isoformat()})
    return out
