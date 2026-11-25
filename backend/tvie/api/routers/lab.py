"""Strategy Lab API: dollar-exit runs, exit maps, rule variants, the experiment registry and rule-builder vocabulary."""
from __future__ import annotations

import typing
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tvie.api.deps import row
from tvie.db.models import Hypothesis, LabRun
from tvie.db.session import get_db
from tvie.hypotheses.spec import EntrySpec, Filter, Primitive, StopSpec, TargetSpec
from tvie.lab.dollar import DollarExit
from tvie.lab.instruments import INSTRUMENTS, Costs, instrument_for
from tvie.lab.service import HOLDOUT_CONFIRM, LEDGER_PRIOR_TRIALS, exit_map, run_lab, variants_for

router = APIRouter(prefix="/api/lab", tags=["lab"])


class CostIn(BaseModel):
    commission_side: float | None = None
    slip_entry_ticks: float | None = None
    slip_exit_ticks: float | None = None


class RuleIn(BaseModel):
    dataset_id: str
    hypothesis_id: str | None = None
    spec: dict[str, Any] | None = None
    variant: str = "auto"
    instrument: str | None = None
    costs: CostIn = Field(default_factory=CostIn)


class RunIn(RuleIn):
    stop_usd: float
    target_usd: float | None = None
    time_stop_bars: int = 48
    contracts: int = 1
    one_at_a_time: bool = True
    daily_loss_usd: float | None = None
    daily_target_usd: float | None = None
    account_usd: float = 2000.0
    include_holdout: bool = False
    holdout_confirm: str | None = None


class MapIn(RuleIn):
    stops_usd: list[float]
    targets_usd: list[float | None]
    time_stop_bars: int = 48
    contracts: int = 1
    one_at_a_time: bool = True


def _costs(db: Session, req: RuleIn) -> Costs:
    from tvie.db.models import MarketDataset

    ds = db.get(MarketDataset, req.dataset_id)
    if ds is None:
        raise ValueError("unknown dataset")
    base = Costs.default(instrument_for(ds.symbol, req.instrument))
    c = req.costs
    return Costs(base.commission_side if c.commission_side is None else c.commission_side,
                 base.slip_entry_ticks if c.slip_entry_ticks is None else c.slip_entry_ticks,
                 base.slip_exit_ticks if c.slip_exit_ticks is None else c.slip_exit_ticks)


def _who(req: RuleIn) -> dict[str, Any]:
    if not req.hypothesis_id and not req.spec:
        raise ValueError("give a hypothesis or a rule")
    return {"hypothesis_id": req.hypothesis_id, "spec": req.spec, "variant": req.variant}


@router.get("/meta")
def meta(db: Session = Depends(get_db)):
    lab_trials = db.scalar(select(func.coalesce(func.sum(LabRun.n_variants), 0))) or 0
    return {"instruments": [i.to_dict() for i in INSTRUMENTS.values()], "holdout_confirm": HOLDOUT_CONFIRM,
            "lab_trials": int(lab_trials), "ledger_prior_trials": LEDGER_PRIOR_TRIALS,
            "builder": {"events": list(typing.get_args(Primitive)),
                        "entries": list(typing.get_args(EntrySpec.model_fields["type"].annotation)),
                        "stops": list(typing.get_args(StopSpec.model_fields["type"].annotation)),
                        "targets": list(typing.get_args(TargetSpec.model_fields["type"].annotation)),
                        "filters": list(typing.get_args(Filter.model_fields["feature"].annotation))}}


@router.get("/variants/{hypothesis_id}")
def variants(hypothesis_id: str, db: Session = Depends(get_db)):
    h = db.get(Hypothesis, hypothesis_id)
    if h is None:
        raise HTTPException(404)
    from tvie.hypotheses.spec import HypothesisSpec

    return [{"key": v["key"], "label": v["label"], "spec": v["spec"],
             "description": HypothesisSpec.model_validate(v["spec"]).describe()} for v in variants_for(db, h)]


@router.post("/run")
def run(req: RunIn, db: Session = Depends(get_db)):
    try:
        ex = DollarExit(req.stop_usd, req.target_usd, req.time_stop_bars, req.contracts)
        return run_lab(db, dataset_id=req.dataset_id, exit=ex, instrument=req.instrument, costs=_costs(db, req),
                       one_at_a_time=req.one_at_a_time, daily_loss_usd=req.daily_loss_usd,
                       daily_target_usd=req.daily_target_usd, account_usd=req.account_usd,
                       include_holdout=req.include_holdout, holdout_confirm=req.holdout_confirm, **_who(req))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/exit-map")
def run_exit_map(req: MapIn, db: Session = Depends(get_db)):
    try:
        return exit_map(db, dataset_id=req.dataset_id, stops_usd=req.stops_usd, targets_usd=req.targets_usd,
                        time_stop_bars=req.time_stop_bars, contracts=req.contracts, instrument=req.instrument,
                        costs=_costs(db, req), one_at_a_time=req.one_at_a_time, **_who(req))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/runs")
def runs(hypothesis_id: str | None = None, kind: str | None = None, limit: int = 100, db: Session = Depends(get_db)):
    stmt = select(LabRun).order_by(LabRun.created_at.desc()).limit(min(limit, 500))
    if hypothesis_id:
        stmt = stmt.where(LabRun.hypothesis_id == hypothesis_id)
    if kind:
        stmt = stmt.where(LabRun.kind == kind)
    return [row(r, exclude={"spec"}) for r in db.scalars(stmt)]


# ------------------------------------------------------------------ test every hypothesis (background job)


class BatchIn(BaseModel):
    dataset_id: str
    stop_usd: float
    target_usd: float | None = None
    time_stop_bars: int = 48
    contracts: int = 1
    instrument: str | None = None
    costs: CostIn = Field(default_factory=CostIn)
    one_at_a_time: bool = True


@router.post("/batch")
def start_batch(req: BatchIn, db: Session = Depends(get_db)):
    import uuid

    from tvie.api.deps import JOBS, executor
    from tvie.db.session import SessionLocal
    from tvie.lab.batch import run_batch

    ex = DollarExit(req.stop_usd, req.target_usd, req.time_stop_bars, req.contracts)
    try:
        ex.validate()
        costs = _costs(db, RuleIn(dataset_id=req.dataset_id, instrument=req.instrument, costs=req.costs, hypothesis_id="x"))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    job = f"batch_{uuid.uuid4().hex[:10]}"
    JOBS[job] = {"state": "queued", "kind": "lab_batch", "done": 0, "total": None}

    def work():
        JOBS[job]["state"] = "running"
        try:
            with SessionLocal() as s:
                res = run_batch(s, dataset_id=req.dataset_id, exit=ex, instrument=req.instrument, costs=costs,
                                one_at_a_time=req.one_at_a_time,
                                progress=lambda d, t: JOBS[job].update(done=d, total=t))
            JOBS[job].update(state="done", run_id=res["run_id"])
        except Exception as exc:  # noqa: BLE001 - reported to the page
            JOBS[job].update(state="error", error=repr(exc))

    executor().submit(work)
    return {"job_id": job}


@router.get("/jobs/{job_id}")
def job(job_id: str):
    from tvie.api.deps import JOBS

    if job_id not in JOBS:
        raise HTTPException(404, "unknown job (the server may have restarted)")
    return JOBS[job_id]


@router.get("/batch/{run_id}")
def batch_result(run_id: str):
    from tvie.lab.batch import load_batch

    try:
        return load_batch(run_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


# ------------------------------------------------------------------ one rule on every market (background job)


class AcrossIn(BaseModel):
    timeframe: str = "1h"
    hypothesis_id: str | None = None
    spec: dict[str, Any] | None = None
    variant: str = "auto"
    stop_atr: float = 1.0
    target_r: float | None = 2.0
    time_stop_bars: int = 48
    contracts: int = 1
    symbols: list[str] | None = None


@router.post("/across-markets")
def start_across(req: AcrossIn):
    import uuid

    from tvie.api.deps import JOBS, executor
    from tvie.db.session import SessionLocal
    from tvie.lab.crossmarket import across_markets

    if not req.hypothesis_id and not req.spec:
        raise HTTPException(400, "give a hypothesis or a rule")
    job = f"xmkt_{uuid.uuid4().hex[:10]}"
    JOBS[job] = {"state": "queued", "kind": "cross_market", "done": 0, "total": None}

    def work():
        JOBS[job]["state"] = "running"
        try:
            with SessionLocal() as s:
                res = across_markets(s, timeframe=req.timeframe, hypothesis_id=req.hypothesis_id, spec=req.spec,
                                     variant=req.variant, stop_atr=req.stop_atr, target_r=req.target_r,
                                     time_stop_bars=req.time_stop_bars, contracts=req.contracts, symbols=req.symbols,
                                     progress=lambda d, t: JOBS[job].update(done=d, total=t))
            JOBS[job].update(state="done", run_id=res["run_id"])
        except Exception as exc:  # noqa: BLE001 - reported to the page
            JOBS[job].update(state="error", error=repr(exc)[:300])

    executor().submit(work)
    return {"job_id": job}


@router.get("/across/{run_id}")
def across_result(run_id: str):
    from tvie.lab.crossmarket import load_cross

    try:
        return load_cross(run_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
