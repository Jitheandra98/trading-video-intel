"""Markets API: the free multi-market universe (forex, metals, indices, energy, crypto, stocks) and its downloads."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.db.models import MarketDataset
from tvie.db.session import get_db

router = APIRouter(prefix="/api/markets", tags=["markets"])


@router.get("")
def markets(db: Session = Depends(get_db)):
    from tvie.lab.instruments import INSTRUMENTS
    from tvie.market import universe as U

    by_sym: dict[str, list] = {}
    for d in db.scalars(select(MarketDataset).where(MarketDataset.storage == "lake")):
        by_sym.setdefault(d.symbol, []).append({"id": d.id, "timeframe": d.timeframe, "rows": d.rows,
                                                "start": d.start.isoformat() if d.start else None,
                                                "end": d.end.isoformat() if d.end else None})
    out = []
    for r in U.status():
        inst = INSTRUMENTS[r["instrument"]]
        out.append({**r, "instrument_name": inst.name, "usd_per_point": inst.usd_per_point, "tick_value": inst.tick_value,
                    "datasets": sorted(by_sym.get(r["symbol"], []), key=lambda x: x["timeframe"])})
    return out


@router.post("/{symbol}/ingest")
def ingest(symbol: str):
    from tvie.api.deps import JOBS, executor
    from tvie.market import universe as U

    sym = symbol.upper()
    if sym not in U.UNIVERSE:
        raise HTTPException(404, f"unknown market {sym}")
    job = f"mkt_{uuid.uuid4().hex[:10]}"
    JOBS[job] = {"state": "queued", "kind": "market_ingest", "symbol": sym, "done": 0, "total": None, "log": []}

    def work():
        JOBS[job]["state"] = "running"
        try:
            if sym == "XAUUSD":
                res = U.import_existing_xauusd()
            else:
                res = U.ingest(sym, on_progress=lambda s, y, n: JOBS[job]["log"].append(f"{y}: {n:,} bars"))
            JOBS[job].update(state="done", result=res)
        except Exception as exc:  # noqa: BLE001 - reported to the page
            JOBS[job].update(state="error", error=repr(exc)[:300])

    executor().submit(work)
    return {"job_id": job}
