"""Content-addressed cache for expensive model outputs.

Keys are derived from content hashes + provider/model/config, so the same audio is never
transcribed twice and the same frame is never OCR'd twice, even across re-ingested videos.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy.orm import Session

from tvie.db.models import CacheEntry


def make_key(kind: str, *parts: Any) -> str:
    h = hashlib.sha256(json.dumps([kind, *parts], sort_keys=True, default=str).encode()).hexdigest()
    return f"{kind}:{h[:40]}"


def cache_get(db: Session, key: str) -> Any | None:
    row = db.get(CacheEntry, key)
    return row.value if row else None


def cache_put(db: Session, key: str, kind: str, value: Any) -> None:
    row = db.get(CacheEntry, key)
    if row:
        row.value = value
    else:
        db.add(CacheEntry(key=key, kind=kind, value=value))
    db.flush()
