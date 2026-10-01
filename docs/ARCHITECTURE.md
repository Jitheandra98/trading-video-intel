# Architecture

## Principle: four evidence layers that never merge

| Layer | Where it lives | Produced by |
|---|---|---|
| **A. What the trader claims** | `events.speaker_claim`, `claims.quote`, `concept_mentions` | transcript + ontology normalizer |
| **B. What is visible on the chart** | `events.visual_observation`, `frame_classifications`, `ocr_results`, `detections` | frame sampler + heuristic CV + OCR (+ optional Claude vision) |
| **C. What OHLCV shows** | detector events (computed on demand), `backtest_occurrences` | deterministic detectors on imported bars |
| **D. What independent testing demonstrates** | `backtests.results / robustness / verdict` | backtest engine + statistics |

Video content reaches the market side **only** through an explicit, versioned `HypothesisSpec`
(`backend/tvie/hypotheses/spec.py`). Detectors never read video data.

## Data flow

```
video file ──ingest──► videos (sha256 dedupe, ffprobe-style metadata)
   │
   ├─ audio ──► 16 kHz WAV
   ├─ transcribe ──► transcript_segments (faster-whisper in a subprocess; trading glossary prompt; cache by audio hash)
   ├─ concepts ──► concept_mentions (ontology normalizer: surface phrase, span, direction, negation, rule-talk flag)
   ├─ frames ──► frames (interval / scene-change / chart-change / transcript-concept; pHash + pixel dedupe)
   ├─ vision ──► frame_classifications (screen type, panes, price-axis calibration), ocr_results, detections
   ├─ context ──► videos.meta.inferred (symbol / timeframe votes; user metadata never overwritten)
   ├─ events ──► events + evidence_links (speaker claim ⟂ visual observation; confidence breakdown)
   ├─ sequences ──► sequences + events.parent_event_id (chains within 90 s)
   ├─ claims ──► claims (verbatim quote + interpretation)
   ├─ setups ──► setups (context / trigger / confirmation / entry / invalidation / target)
   └─ hypotheses ──► hypotheses + hypothesis_sources (grouped across videos; operationalized spec or DISCOVERED)

OHLCV CSV/JSON ──adapter──► market_datasets + bars (UTC, validated, quality report)
hypothesis.test_spec + dataset ──engine──► backtests + backtest_occurrences
```

## Package layout (`backend/tvie`)

| Module | Responsibility |
|---|---|
| `config.py` | Pydantic settings from env / `.env` (no keys in code) |
| `log.py` | structlog; every stage logs video_id, stage, duration, provider/model, cost |
| `db/` | SQLAlchemy 2 models, session, programmatic Alembic migrations (`backend/migrations`) |
| `ontology/` | versioned ontology JSON, loader/validator, normalizer (terms, directions, negation, timeframes, instruments) |
| `video/` | safe FFmpeg wrapper (argument lists, timeouts), probe, ingest (sanitize, dedupe) |
| `transcription/` | provider interface: faster-whisper (subprocess), OpenAI API, none |
| `frames/` | intelligent frame selection + materialisation |
| `ocr/` | provider interface (RapidOCR/ONNX), field parsing (prices, symbols, timeframes, trade labels) |
| `vision/` | screen classification, pane + price-axis calibration, pluggable detectors, optional Claude VLM |
| `knowledge/` | transcript document model, event extraction + visual fusion, claims, setups |
| `hypotheses/` | `HypothesisSpec`, generator/operationalizer, persistence |
| `market/` | adapters (CSV, JSON), validation, storage, resampling |
| `detectors/` | deterministic, lookahead-free detectors |
| `backtest/` | engine, statistics, robustness (sensitivity, walk-forward, Monte Carlo), service |
| `mining/` | frequent subsequences, association rules |
| `graph/` | networkx knowledge-graph projection |
| `search/` | ontology-aware structured search + TF-IDF |
| `review/` | human corrections (append-only) and effective-value overlay |
| `pipeline/` | stage orchestrator with per-stage status, isolation, caching |
| `api/` | FastAPI routers; serves the built frontend |
| `cli.py` | `tvie` command |

## Key decisions

1. **SQLite first, Postgres-ready.** SQLAlchemy 2 + Alembic (`render_as_batch` for SQLite). Set
   `TVIE_DATABASE_URL` for Postgres; raise `TVIE_PIPELINE_WORKERS` only then.
2. **Relational store + graph projection.** Provenance edges are rows (`evidence_links`,
   `hypothesis_sources`, FKs). The knowledge graph is built on demand with networkx — one source of truth.
3. **Deterministic extraction by default, LLMs optional.** Rule-based extraction is reproducible,
   free and inspectable. Claude providers (vision + rule extraction) plug into the same records, with
   cost tracking and verbatim-quote verification (LLM quotes that are not exact transcript substrings are rejected).
4. **Process isolation for ASR.** faster-whisper runs in a subprocess (PyAV/OpenCV dylib clash on macOS;
   model crashes cannot take down the server).
5. **Caching by content hash** (`cache_entries`): transcript by audio sha256 + model; OCR by frame-file
   sha256 + provider; VLM by frame id. Re-processing a video is cheap.
6. **Append-only human review.** `reviews` stores original + corrected + reviewer + time; the AI row
   is never modified (only its `review_status` flag). Effective values are overlays.
7. **Machine verdicts are suggestions.** The engine never sets SUPPORTED/REJECTED; a human does via
   `set_status`, which is itself a logged review.
8. **Frontend:** React + TypeScript, plain SVG charts (no chart lib), Vite config for standard Node;
   an esbuild script (`frontend/build.mjs`) builds on Node installs without ICU (this machine's).

## Failure handling

* Stage isolation: each stage commits in its own transaction; failures are recorded in `pipeline_runs`
  and the video becomes `PARTIAL` (or `FAILED` if frame extraction fails).
* Per-frame savepoints in the vision stage: a bad frame rolls back only its own rows.
* Transcription retried once; subprocess timeouts; FFmpeg timeouts.
* Upload validation: extension allow-list, size limit, media probe (must contain a video stream),
  filename sanitisation, files stored under generated IDs.

## Scaling notes (1,000+ videos)

* Frame selection streams 320-px grayscale frames through a pipe (no full-frame dumps).
* OCR dominates CPU time (~1.5–2.5 s/frame at 1600 px on an M1). Options: lower `TVIE_FRAME_MAX_WIDTH`,
  OCR only chart panes, GPU OCR, or a worker pool with Postgres.
* Detectors are computed once per dataset per test; parameter sweeps reuse the feature set.
