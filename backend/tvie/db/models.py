"""ORM models.

Design rules enforced here:

* **Claims vs. observations vs. market facts stay separate.** Video-derived events keep
  ``speaker_claim`` and ``visual_observation`` as distinct JSON fields, and
  ``origin`` distinguishes ``video`` from ``market`` (deterministic detector) events.
* **Provenance is explicit.** ``EvidenceLink`` rows connect events/claims/hypotheses to
  transcript segments, frames, OCR results and detections. ``HypothesisSource`` links
  hypotheses back to the claims/sequences/events they were derived from.
* **AI output is never overwritten.** Human corrections live in ``Review`` rows
  (original + corrected + reviewer + timestamp); "effective" values are computed.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


# --------------------------------------------------------------------------- videos


class Video(Base):
    __tablename__ = "videos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("vid"))
    filename: Mapped[str] = mapped_column(String(512))              # sanitized original name
    stored_path: Mapped[str] = mapped_column(String(1024))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    duration_sec: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column(Float)
    has_audio: Mapped[bool] = mapped_column(Boolean, default=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    source: Mapped[str | None] = mapped_column(String(512))
    creator: Mapped[str | None] = mapped_column(String(256))
    title: Mapped[str | None] = mapped_column(String(512))
    symbol: Mapped[str | None] = mapped_column(String(32))
    timeframe: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="QUEUED", index=True)  # QUEUED|PROCESSING|COMPLETED|PARTIAL|FAILED
    stage_status: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    segments: Mapped[list["TranscriptSegment"]] = relationship(back_populates="video", cascade="all, delete-orphan")
    frames: Mapped[list["Frame"]] = relationship(back_populates="video", cascade="all, delete-orphan")


class PipelineRun(Base):
    """One row per (video, stage) execution: timing, model usage, cost, errors."""

    __tablename__ = "pipeline_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("run"))
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))  # COMPLETED|FAILED|SKIPPED|CACHED|PARTIAL
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    duration_sec: Mapped[float | None] = mapped_column(Float)
    provider: Mapped[str | None] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(128))
    est_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


# --------------------------------------------------------------------------- transcript


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("seg"))
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    idx: Mapped[int] = mapped_column(Integer)
    start_sec: Mapped[float] = mapped_column(Float)
    end_sec: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text)
    normalized_text: Mapped[str | None] = mapped_column(Text)  # vocabulary-corrected; original kept in `text`
    confidence: Mapped[float | None] = mapped_column(Float)    # exp(avg_logprob) for whisper; None if unknown
    no_speech_prob: Mapped[float | None] = mapped_column(Float)
    words: Mapped[list[Any] | None] = mapped_column(JSON)
    provider: Mapped[str] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(128))

    video: Mapped[Video] = relationship(back_populates="segments")


class ConceptMention(Base):
    """A span of transcript (or OCR text) that maps to an ontology concept."""

    __tablename__ = "concept_mentions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("cm"))
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    segment_id: Mapped[str | None] = mapped_column(ForeignKey("transcript_segments.id", ondelete="CASCADE"))
    ocr_id: Mapped[str | None] = mapped_column(ForeignKey("ocr_results.id", ondelete="CASCADE"))
    concept_key: Mapped[str] = mapped_column(String(64), index=True)
    surface_text: Mapped[str] = mapped_column(String(256))    # exact phrase as spoken/seen
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)
    time_sec: Mapped[float] = mapped_column(Float)
    direction: Mapped[str | None] = mapped_column(String(16))
    negated: Mapped[bool] = mapped_column(Boolean, default=False)
    hypothetical: Mapped[bool] = mapped_column(Boolean, default=False)  # "if/when ..." (rule) vs narration
    confidence: Mapped[float] = mapped_column(Float)
    match_kind: Mapped[str] = mapped_column(String(32))       # exact|synonym|asr_variant|abbreviation
    ontology_version: Mapped[str] = mapped_column(String(16))


# --------------------------------------------------------------------------- frames / vision / ocr


class Frame(Base):
    __tablename__ = "frames"
    __table_args__ = (Index("ix_frames_video_ts", "video_id", "timestamp_sec"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("frm"))
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    timestamp_sec: Mapped[float] = mapped_column(Float)
    path: Mapped[str] = mapped_column(String(1024))
    phash: Mapped[str] = mapped_column(String(32), index=True)
    reason_selected: Mapped[list[Any]] = mapped_column(JSON, default=list)  # ["interval","scene_change","transcript_concept",...]
    change_score: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)

    video: Mapped[Video] = relationship(back_populates="frames")
    classifications: Mapped[list["FrameClassification"]] = relationship(cascade="all, delete-orphan")


class FrameClassification(Base):
    __tablename__ = "frame_classifications"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("fcl"))
    frame_id: Mapped[str] = mapped_column(ForeignKey("frames.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(32))          # tradingview|metatrader|other_chart|web_page|slide|webcam|text_slide|unknown
    is_chart: Mapped[bool] = mapped_column(Boolean)
    confidence: Mapped[float] = mapped_column(Float)
    chart_bbox: Mapped[list[Any] | None] = mapped_column(JSON)  # [x0,y0,x1,y1] in frame pixels
    regions: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # price_axis, time_axis, toolbars...
    scores: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)   # raw feature scores
    price_calibration: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # y->price linear fit from OCR axis
    provider: Mapped[str] = mapped_column(String(64))


class OCRResult(Base):
    __tablename__ = "ocr_results"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ocr"))
    frame_id: Mapped[str] = mapped_column(ForeignKey("frames.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)
    bbox: Mapped[list[Any]] = mapped_column(JSON)          # [x0,y0,x1,y1]
    confidence: Mapped[float] = mapped_column(Float)
    field: Mapped[str | None] = mapped_column(String(32))  # symbol|timeframe|price_axis|time_axis|entry|stop|target|label|session|indicator|None
    parsed_value: Mapped[Any | None] = mapped_column(JSON)
    provider: Mapped[str] = mapped_column(String(64))


class Detection(Base):
    """Visual object detections (horizontal lines, boxes, labels, markers...)."""

    __tablename__ = "detections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("det"))
    frame_id: Mapped[str] = mapped_column(ForeignKey("frames.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    bbox: Mapped[list[Any]] = mapped_column(JSON)
    confidence: Mapped[float] = mapped_column(Float)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # color, price_top/bottom if calibrated...
    provider: Mapped[str] = mapped_column(String(64))


# --------------------------------------------------------------------------- knowledge


class Event(Base):
    """A standardized market event.

    origin='video'  -> extracted from a video (speaker claim and/or visual observation)
    origin='market' -> produced by a deterministic detector on OHLCV data
    """

    __tablename__ = "events"
    __table_args__ = (Index("ix_events_type_dir", "type", "direction"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("evt"))
    origin: Mapped[str] = mapped_column(String(16), default="video", index=True)
    video_id: Mapped[str | None] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[str | None] = mapped_column(ForeignKey("market_datasets.id", ondelete="CASCADE"), index=True)
    timestamp_sec: Mapped[float | None] = mapped_column(Float)      # video time
    market_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # bar time (market events / reconstructed)
    symbol: Mapped[str | None] = mapped_column(String(32))
    timeframe: Mapped[str | None] = mapped_column(String(16))
    session: Mapped[str | None] = mapped_column(String(16))
    type: Mapped[str] = mapped_column(String(64), index=True)
    direction: Mapped[str | None] = mapped_column(String(16))
    confidence: Mapped[float] = mapped_column(Float)
    confidence_breakdown: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    sources: Mapped[list[Any]] = mapped_column(JSON, default=list)   # ["transcript","chart_annotation","ai_interpretation","detector"]
    speaker_claim: Mapped[dict[str, Any] | None] = mapped_column(JSON)       # what the trader SAID
    visual_observation: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # what the AI SAW
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    parent_event_id: Mapped[str | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"))
    review_status: Mapped[str] = mapped_column(String(16), default="AI_GENERATED")  # AI_GENERATED|HUMAN_VERIFIED|HUMAN_CORRECTED|HUMAN_REJECTED
    ontology_version: Mapped[str] = mapped_column(String(16))
    extractor: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EvidenceLink(Base):
    """Generic provenance edge: (owner) -> (evidence item)."""

    __tablename__ = "evidence_links"
    __table_args__ = (Index("ix_evidence_owner", "owner_type", "owner_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_type: Mapped[str] = mapped_column(String(16))   # event|claim|setup|sequence
    owner_id: Mapped[str] = mapped_column(String(32))
    evidence_type: Mapped[str] = mapped_column(String(16))  # segment|frame|ocr|detection|mention|event
    evidence_id: Mapped[str] = mapped_column(String(32))
    role: Mapped[str | None] = mapped_column(String(32))    # speaker_claim|visual|context
    weight: Mapped[float | None] = mapped_column(Float)


class Sequence(Base):
    __tablename__ = "sequences"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("seq"))
    origin: Mapped[str] = mapped_column(String(16), default="video")
    video_id: Mapped[str | None] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    signature: Mapped[str] = mapped_column(String(512), index=True)  # "LIQUIDITY_SWEEP:SELL_SIDE>DISPLACEMENT:BULLISH>..."
    event_ids: Mapped[list[Any]] = mapped_column(JSON)
    timings: Mapped[list[Any]] = mapped_column(JSON)       # gaps between consecutive events (sec or bars)
    timing_unit: Mapped[str] = mapped_column(String(8), default="sec")
    start_sec: Mapped[float | None] = mapped_column(Float)
    end_sec: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Claim(Base):
    """An explicit or implied trading rule spoken by the trader.

    ``quote`` is verbatim transcript text; ``normalized_rule`` is an interpretation and
    must never be shown as a quote.
    """

    __tablename__ = "claims"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("clm"))
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    start_sec: Mapped[float] = mapped_column(Float)
    end_sec: Mapped[float] = mapped_column(Float)
    quote: Mapped[str] = mapped_column(Text)
    claim_type: Mapped[str] = mapped_column(String(32))     # conditional_rule|expectation|preference|observation
    conditions: Mapped[list[Any]] = mapped_column(JSON, default=list)
    expectation: Mapped[list[Any]] = mapped_column(JSON, default=list)
    normalized_rule: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    confidence: Mapped[float] = mapped_column(Float)
    extractor: Mapped[str] = mapped_column(String(64))
    review_status: Mapped[str] = mapped_column(String(16), default="AI_GENERATED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Setup(Base):
    __tablename__ = "setups"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("stp"))
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    claim_id: Mapped[str | None] = mapped_column(ForeignKey("claims.id", ondelete="SET NULL"))
    sequence_id: Mapped[str | None] = mapped_column(ForeignKey("sequences.id", ondelete="SET NULL"))
    direction: Mapped[str | None] = mapped_column(String(8))
    setup: Mapped[dict[str, Any]] = mapped_column(JSON)    # context/trigger/confirmation/entry/invalidation/target
    confidence: Mapped[float] = mapped_column(Float)
    review_status: Mapped[str] = mapped_column(String(16), default="AI_GENERATED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# --------------------------------------------------------------------------- hypotheses


class Hypothesis(Base):
    __tablename__ = "hypotheses"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("hyp"))
    title: Mapped[str] = mapped_column(String(512))
    statement: Mapped[str] = mapped_column(Text)            # human-readable, hedged
    conditions: Mapped[list[Any]] = mapped_column(JSON)      # ontology-level conditions
    outcome: Mapped[dict[str, Any]] = mapped_column(JSON)
    test_spec: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # FAITHFUL HypothesisSpec only (None if blocked)
    operationalization: Mapped[str] = mapped_column(String(16), default="blocked")  # faithful|blocked
    approx_spec: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # separately named approximate variant (never silent)
    approximations: Mapped[list[Any]] = mapped_column(JSON, default=list)  # what the variant substitutes / drops
    assumptions: Mapped[list[Any]] = mapped_column(JSON, default=list)     # defaults not stated by the source
    unoperationalized: Mapped[list[Any]] = mapped_column(JSON, default=list)  # concepts with no quantitative definition yet
    status: Mapped[str] = mapped_column(String(16), default="DISCOVERED", index=True)
    confidence: Mapped[float] = mapped_column(Float)         # confidence that the hypothesis faithfully reflects the sources (NOT that it works)
    video_sample_count: Mapped[int] = mapped_column(Integer, default=0)
    source_video_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    generator: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class HypothesisSource(Base):
    __tablename__ = "hypothesis_sources"
    __table_args__ = (UniqueConstraint("hypothesis_id", "source_type", "source_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hypothesis_id: Mapped[str] = mapped_column(ForeignKey("hypotheses.id", ondelete="CASCADE"), index=True)
    source_type: Mapped[str] = mapped_column(String(16))   # claim|sequence|event|setup
    source_id: Mapped[str] = mapped_column(String(32))


# --------------------------------------------------------------------------- market data


class MarketDataset(Base):
    __tablename__ = "market_datasets"
    __table_args__ = (UniqueConstraint("symbol", "timeframe", "sha256"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("mds"))
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(256))
    source_tz: Mapped[str] = mapped_column(String(64))
    sha256: Mapped[str] = mapped_column(String(64))
    rows: Mapped[int] = mapped_column(Integer)
    start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    has_volume: Mapped[bool] = mapped_column(Boolean, default=False)
    quality: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # gaps, duplicates, bad bars...
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    storage: Mapped[str] = mapped_column(String(16), default="sqlite")      # sqlite (bars table) | lake (Parquet)
    lake_symbol: Mapped[str | None] = mapped_column(String(32))


class Bar(Base):
    __tablename__ = "bars"
    __table_args__ = (UniqueConstraint("dataset_id", "ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("market_datasets.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # UTC bar open time
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float | None] = mapped_column(Float)


# --------------------------------------------------------------------------- experiments


class Backtest(Base):
    """One historical test of one hypothesis spec on one dataset (an *experiment*)."""

    __tablename__ = "backtests"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("bt"))
    hypothesis_id: Mapped[str | None] = mapped_column(ForeignKey("hypotheses.id", ondelete="SET NULL"), index=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("market_datasets.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32), default="single")  # single|sensitivity|walk_forward
    spec: Mapped[dict[str, Any]] = mapped_column(JSON)
    results: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)   # counts, stats per split, baseline
    robustness: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # sensitivity / walk-forward / bootstrap / flags
    verdict: Mapped[str | None] = mapped_column(String(32))   # machine suggestion only; humans set hypothesis status
    code_version: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BacktestOccurrence(Base):
    __tablename__ = "backtest_occurrences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    backtest_id: Mapped[str] = mapped_column(ForeignKey("backtests.id", ondelete="CASCADE"), index=True)
    anchor_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    entry_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    direction: Mapped[str] = mapped_column(String(8))
    qualified: Mapped[bool] = mapped_column(Boolean)       # all conditions matched AND entry filled
    entry: Mapped[float | None] = mapped_column(Float)
    stop: Mapped[float | None] = mapped_column(Float)
    target: Mapped[float | None] = mapped_column(Float)
    outcome: Mapped[str] = mapped_column(String(16))       # TARGET|STOP|NEITHER|NO_ENTRY|AMBIGUOUS
    r_multiple: Mapped[float | None] = mapped_column(Float)
    mae_r: Mapped[float | None] = mapped_column(Float)
    mfe_r: Mapped[float | None] = mapped_column(Float)
    bars_to_outcome: Mapped[int | None] = mapped_column(Integer)
    split: Mapped[str] = mapped_column(String(8))          # train|valid|test
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # matched step bar indices, features


# --------------------------------------------------------------------------- review / cache


class Review(Base):
    """Human correction. Never mutates the original AI record."""

    __tablename__ = "reviews"
    __table_args__ = (Index("ix_reviews_entity", "entity_type", "entity_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("rev"))
    entity_type: Mapped[str] = mapped_column(String(32))   # event|segment|video|claim|setup|hypothesis|frame_classification
    entity_id: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(16))         # verify|correct|reject
    field: Mapped[str | None] = mapped_column(String(64))
    original: Mapped[Any | None] = mapped_column(JSON)
    corrected: Mapped[Any | None] = mapped_column(JSON)
    reviewer: Mapped[str] = mapped_column(String(128))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CacheEntry(Base):
    __tablename__ = "cache_entries"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    value: Mapped[Any] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# --------------------------------------------------------------------------- strategy lab


class LabRun(Base):
    """Every Strategy Lab evaluation (experiment registry). Counts trials for selection-bias corrections and records
    when the protected holdout period was read."""

    __tablename__ = "lab_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("lab"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(16))                    # run | exit_map | batch
    hypothesis_id: Mapped[str | None] = mapped_column(String(32), index=True)
    rule_label: Mapped[str | None] = mapped_column(String(256))      # faithful / approximate / direction tested
    spec_hash: Mapped[str] = mapped_column(String(32), index=True)
    spec: Mapped[dict[str, Any]] = mapped_column(JSON)
    dataset_id: Mapped[str] = mapped_column(String(32), index=True)
    instrument: Mapped[str] = mapped_column(String(16))
    params: Mapped[dict[str, Any]] = mapped_column(JSON)
    n_variants: Mapped[int] = mapped_column(Integer, default=1)       # exits evaluated in this run (trials)
    periods_read: Mapped[list[Any]] = mapped_column(JSON, default=list)
    holdout_opened: Mapped[bool] = mapped_column(Boolean, default=False)
    dev_sharpe: Mapped[float | None] = mapped_column(Float)           # per-day SR in DEVELOP (for trial variance)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Job(Base):
    """Background job (Lab batch, cross-market run, market download) — persisted so a restart never loses it."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("job"))
    kind: Mapped[str] = mapped_column(String(32), index=True)
    state: Mapped[str] = mapped_column(String(16), default="queued")   # queued | running | done | error | interrupted
    done: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int | None] = mapped_column(Integer)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
