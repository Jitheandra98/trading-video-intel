"""Round check for the audit loop ("build entirely"): tests, frontend type-check + build, API smoke tests, and one
end-to-end Lab run — writes nothing to the experiment registry. Usage: .venv/bin/python scripts/build_check.py"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
out: dict = {}


def step(name, fn):
    t = time.time()
    try:
        out[name] = {"ok": True, **(fn() or {})}
    except Exception as exc:  # noqa: BLE001 - the report shows every failure
        out[name] = {"ok": False, "error": repr(exc)[:400]}
    out[name]["seconds"] = round(time.time() - t, 1)


def tests():
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "backend/tests"], cwd=ROOT, capture_output=True, text=True)
    last = (r.stdout.strip().splitlines() or [""])[-1]
    if r.returncode:
        raise RuntimeError(last + "\n" + r.stdout[-1500:])
    return {"summary": last}


def frontend():
    fe = ROOT / "frontend"
    import os
    env = {**os.environ, "PATH": f"{Path.home()}/anaconda3/bin:" + os.environ.get("PATH", "")}   # node lives here
    r = subprocess.run("npx tsc -b && node build.mjs", cwd=fe, shell=True, capture_output=True, text=True, env=env)
    if r.returncode:
        raise RuntimeError(r.stdout[-1500:] + r.stderr[-800:])
    return {"bundle_kb": round((fe / "dist/assets/main.js").stat().st_size / 1024)}


def api():
    sys.path.insert(0, str(ROOT / "backend"))
    from fastapi.testclient import TestClient

    from tvie.api.main import create_app

    c = TestClient(create_app())
    codes = {}
    for path in ("/api/health", "/api/datasets", "/api/hypotheses", "/api/lab/meta", "/api/lab/runs?limit=3", "/api/stats",
                 "/api/videos", "/api/events?min_confidence=0.9", "/api/backtests"):
        codes[path] = c.get(path).status_code
    hyps = c.get("/api/hypotheses").json()
    for h in hyps[:3]:
        codes[f"/api/lab/variants/{h['id']}"] = c.get(f"/api/lab/variants/{h['id']}").status_code
        codes[f"/api/hypotheses/{h['id']}"] = c.get(f"/api/hypotheses/{h['id']}").status_code
    bad = {k: v for k, v in codes.items() if v != 200}
    if bad:
        raise RuntimeError(f"non-200: {bad}")
    return {"endpoints": len(codes), "hypotheses": len(hyps)}


def lab():
    sys.path.insert(0, str(ROOT / "backend"))
    from tvie.db.session import SessionLocal
    from tvie.lab.batch import run_batch
    from tvie.lab.dollar import DollarExit
    from tvie.lab.service import exit_map, run_lab

    with SessionLocal() as db:
        from sqlalchemy import select

        from tvie.db.models import Hypothesis, MarketDataset
        ds = next(d for d in db.scalars(select(MarketDataset)) if d.symbol == "XAUUSD" and d.timeframe == "1h" and d.rows > 50000)
        h = db.scalars(select(Hypothesis).where(Hypothesis.operationalization == "faithful")).first()
        r = run_lab(db, dataset_id=ds.id, hypothesis_id=h.id, exit=DollarExit(150, 300), record=False, placebo_sets=20)
        json.dumps(r)
        m = exit_map(db, dataset_id=ds.id, hypothesis_id=h.id, stops_usd=[50, 150], targets_usd=[100, None], record=False)
        json.dumps(m)
        b = run_batch(db, dataset_id=ds.id, exit=DollarExit(150, 300), limit=3, placebo_sets=5, record=False)
        return {"run_verdict": r["advice"]["verdict"]["text"][:80], "run_dev_trades": r["periods"]["dev"]["summary"].get("n"),
                "map_cells": len(m["cells"]), "batch_rules": b["n_rules"]}


step("tests", tests)
step("frontend", frontend)
step("api", api)
step("lab_end_to_end", lab)
print(json.dumps(out, indent=2))
sys.exit(0 if all(v["ok"] for v in out.values()) else 1)
