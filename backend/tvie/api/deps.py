from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from tvie.config import get_settings

_executor: ThreadPoolExecutor | None = None
_lock = threading.Lock()
JOBS: dict[str, dict[str, Any]] = {}


def executor() -> ThreadPoolExecutor:
    """Single background worker by default: SQLite + CPU-bound models; raise TVIE_PIPELINE_WORKERS with Postgres."""
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=max(1, get_settings().pipeline_workers), thread_name_prefix="tvie-job")
        return _executor


def row(obj: Any, exclude: set[str] | None = None) -> dict[str, Any]:
    if obj is None:
        return {}
    out = {}
    for c in obj.__table__.columns:
        if exclude and c.name in exclude:
            continue
        v = getattr(obj, c.name)
        out[c.name] = v.isoformat() if isinstance(v, datetime) else v
    return out
