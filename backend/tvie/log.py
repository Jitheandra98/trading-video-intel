"""Structured logging.

Every pipeline log line carries ``video_id`` and ``stage`` when bound, plus timing,
model usage and estimated API cost where applicable.
"""
from __future__ import annotations

import logging
import sys
import time
from contextlib import contextmanager
from typing import Any, Iterator

import structlog

_configured = False


def configure_logging(json: bool = False, level: int = logging.INFO) -> None:
    global _configured
    if _configured:
        return
    logging.basicConfig(format="%(message)s", stream=sys.stderr, level=level)
    renderer = structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer(colors=False)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )
    _configured = True


def get_logger(name: str = "tvie", **bind: Any) -> structlog.stdlib.BoundLogger:
    if not _configured:
        configure_logging()
    return structlog.get_logger(name).bind(**bind)


@contextmanager
def stage_timer(log: Any, stage: str, **extra: Any) -> Iterator[dict]:
    """Log start/end of a stage with duration. Yields a dict callers can add fields to."""
    info: dict[str, Any] = {}
    t0 = time.perf_counter()
    log.info("stage.start", stage=stage, **extra)
    try:
        yield info
    except Exception as exc:  # re-raised; logged with duration
        log.error("stage.error", stage=stage, error=repr(exc), duration_s=round(time.perf_counter() - t0, 3), **extra)
        raise
    log.info("stage.end", stage=stage, duration_s=round(time.perf_counter() - t0, 3), **extra, **info)
