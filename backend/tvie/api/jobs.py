"""Persistent background jobs: state lives in the `jobs` table, work runs on a small per-kind thread pool.

A server restart marks unfinished jobs "interrupted" (never silently lost); the page shows that and the owner can
start the job again. Market downloads, Lab batches and cross-market runs get separate workers so one never blocks
the other.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from sqlalchemy import update

from tvie.db.models import Job
from tvie.db.session import SessionLocal

_pools: dict[str, ThreadPoolExecutor] = {}
_lock = threading.Lock()


def _pool(kind: str) -> ThreadPoolExecutor:
    with _lock:
        if kind not in _pools:
            _pools[kind] = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"job-{kind}")
        return _pools[kind]


def _set(job_id: str, **fields: Any) -> None:
    with SessionLocal() as db:
        j = db.get(Job, job_id)
        if j is not None:
            for k, v in fields.items():
                setattr(j, k, v)
            db.commit()


def submit(kind: str, params: dict[str, Any], work: Callable[[Callable[[int, int], None]], dict[str, Any]]) -> str:
    """Run `work(progress)` in the background; its returned dict is stored as the job result."""
    with SessionLocal() as db:
        j = Job(kind=kind, state="queued", params=params, result={})
        db.add(j)
        db.commit()
        job_id = j.id

    def run():
        _set(job_id, state="running")
        try:
            res = work(lambda d, t: _set(job_id, done=d, total=t))
            _set(job_id, state="done", result=res or {})
        except Exception as exc:  # noqa: BLE001 - shown on the page
            _set(job_id, state="error", error=repr(exc)[:500])

    _pool(kind).submit(run)
    return job_id


def get(job_id: str) -> dict[str, Any] | None:
    with SessionLocal() as db:
        j = db.get(Job, job_id)
        if j is None:
            return None
        return {"id": j.id, "kind": j.kind, "state": j.state, "done": j.done, "total": j.total, "params": j.params,
                "error": j.error, **(j.result or {})}


def mark_interrupted() -> int:
    """At startup: anything still queued/running belonged to a previous server process."""
    with SessionLocal() as db:
        n = db.execute(update(Job).where(Job.state.in_(["queued", "running"]))
                       .values(state="interrupted", error="the server restarted while this job was running — start it again")).rowcount
        db.commit()
        return n or 0
