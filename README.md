# Trading Video Intelligence Engine

A local research system that turns trading-education videos into **testable hypotheses** and validates them
against **independent OHLCV data** — keeping four kinds of evidence strictly separate:

| | Evidence | Never confused with |
|---|---|---|
| A | what the trader **says** (verbatim quotes, concept mentions) | B, C, D |
| B | what is **visible** on the chart (frames, OCR, CV detections, optional VLM) | A, C, D |
| C | what **OHLCV** shows (deterministic, lookahead-free detectors) | A, B |
| D | what **independent testing** demonstrates (baselines, CIs, OOS, walk-forward, multiple-testing) | A, B, C |

```
VIDEO → AUDIO → TRANSCRIPT → FRAMES → CHART UNDERSTANDING → EVENTS → SEQUENCES → RULES/SETUPS
      → HYPOTHESES (testable spec) → HISTORICAL TESTS → STATISTICS → human decision (SUPPORTED / FORWARD_TEST / …)
```

It is not a summarizer, and it never reports a pattern as profitable because a video says so.

* Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
* Ontology: [docs/ONTOLOGY.md](docs/ONTOLOGY.md)
* Video pipeline: [docs/VIDEO_PIPELINE.md](docs/VIDEO_PIPELINE.md)
* Hypothesis engine: [docs/HYPOTHESIS_ENGINE.md](docs/HYPOTHESIS_ENGINE.md)
* Backtesting & statistics: [docs/BACKTESTING.md](docs/BACKTESTING.md)
* Roadmap: [docs/ROADMAP.md](docs/ROADMAP.md) · Build status: [BUILD_REPORT.md](BUILD_REPORT.md)

## Requirements

* Python 3.11+
* FFmpeg — system `ffmpeg` if present, otherwise the static binary from the `imageio-ffmpeg` package (installed automatically)
* Node 18+ for the frontend (Vite needs a Node build with ICU; `npm run build:esbuild` works on any Node)
* ~1 GB disk for models (Whisper `small.en` ≈ 480 MB, RapidOCR ≈ 15 MB) — downloaded on first use
* Optional: `ANTHROPIC_API_KEY` (Claude vision + rule extraction), `OPENAI_API_KEY` (Whisper API)

## Installation

```bash
cd trading-video-intel
python3 -m venv .venv
.venv/bin/pip install -e ".[local-asr,local-ocr,anthropic,dev]"
cp .env.example .env            # optional; defaults are fully local
.venv/bin/tvie migrate          # creates data/tvie.db (Alembic migrations)
cd frontend && npm install && npm run build:esbuild && cd ..
```

## Start the app

```bash
.venv/bin/tvie serve --port 8000          # API + built frontend at http://127.0.0.1:8000
```

Frontend development with hot reload (needs a Node with ICU, ≥ 18.17):

```bash
cd frontend && npm run dev                 # http://localhost:5173 (proxies /api to :8000)
```

On Node builds without ICU use `npm run watch:esbuild` and reload the page served by `tvie serve`.

## Ingest a video

```bash
.venv/bin/tvie ingest ~/Videos/gold_lesson.mp4 --symbol XAUUSD --timeframe 5m --creator "Trader X" --process
.venv/bin/tvie videos
```

or **Videos → Ingest & process** in the UI (`.mp4 .mov .mkv .webm`). Processing status is shown per stage.
Open a video to get the synchronized player + transcript (click any line to seek), sampled frames with
their classification/OCR/detections, the event timeline, extracted rules and pipeline log.

**From a YouTube link** (video, playlist or channel; needs `pip install -e ".[youtube]"` and a Deno runtime,
which yt-dlp uses to decipher YouTube formats; it is found automatically on PATH, in `~/.deno/bin`, or set `TVIE_DENO_PATH`):

```bash
.venv/bin/tvie ingest-url "https://www.youtube.com/watch?v=VIDEO_ID" --symbol XAUUSD --process
.venv/bin/tvie ingest-url "https://www.youtube.com/@SomeTrader/videos" --limit 20 --process
```

or paste the link on the **Videos** page. Downloads are capped at 1080p (`TVIE_URL_MAX_HEIGHT`) and 180 minutes
(`TVIE_MAX_VIDEO_MINUTES`); videos already ingested are recognised by their platform ID *before* downloading;
channel name, upload date, URL and tags are kept as provenance. For age-restricted or members-only videos you
have access to, set `TVIE_YTDLP_COOKIES_BROWSER=chrome`. Only download videos you are permitted to.

A synthetic, narrated test video with known ground truth can be generated with
`python scripts/make_demo_video.py data/demo/demo_gold_setup.mp4` (uses macOS `say`).

## Load OHLCV

```bash
.venv/bin/tvie load-ohlcv xauusd_5m.csv --symbol XAUUSD --timeframe 5m --tz UTC
.venv/bin/tvie datasets
```

CSV needs a time column (`timestamp|time|datetime|date|…`, epoch or string) and `open,high,low,close[,volume]`.
JSON lists of bar objects are also accepted. Or use **Market Data → Import** in the UI; the *Detectors* button
shows the historical event reconstruction (swings, sweeps by pool, FVGs, BOS/CHoCH, sessions).

## Review extracted events

**Human Review** lists the lowest-confidence AI output first. Verify / reject / correct events, rules,
symbols and timeframes. Corrections never overwrite the AI record (original + corrected + reviewer + time
are stored) and are exportable as labelled data at `/api/reviews/export`. In the **Event Explorer**, clicking
a row opens the evidence drawer: speaker quote, the frame that was on screen, the visual observation, the
confidence breakdown and the correction form.

## Run a hypothesis test

**Hypotheses → (pick one) → Test on OHLCV**, or:

```bash
.venv/bin/tvie hypotheses
.venv/bin/tvie test hyp_XXXX --dataset mds_XXXX \
    --sensitivity steps.0.params.min_atr=0.8,1.0,1.2,1.4,1.6 --walk-forward steps.0.params.min_atr=0.8,1.0,1.2,1.4
.venv/bin/tvie test-spec spec.json --dataset mds_XXXX     # test an arbitrary HypothesisSpec
```

The result page shows the condition funnel, target-first rate vs a geometry-matched baseline, expectancy with
bootstrap CI, train/valid/test splits, parameter sensitivity (with overfitting flags), walk-forward, Monte Carlo
drawdowns, the multiple-testing q-value and every occurrence. The verdict is a *machine suggestion*; only a
human can set SUPPORTED / REJECTED / FORWARD_TEST.

## Tests

```bash
.venv/bin/python -m pytest -m "not slow"     # 61 fast tests (detectors, engine, stats, ontology, vision, API)
.venv/bin/python -m pytest -m slow           # end-to-end on the synthetic narrated video (real Whisper)
```

## Configuration

All settings are environment variables (prefix `TVIE_`) or `.env`; see [.env.example](.env.example):
providers (faster-whisper / OpenAI / none; RapidOCR; heuristic / Claude vision; Claude rule extraction),
frame sampling, confidence thresholds, minimum sample size, database URL.

## About

Built by Jitheandra Subramaniam with AI coding agents (Claude Code), directed and reviewed by me. Part of my portfolio: [github.com/Jitheandra98](https://github.com/Jitheandra98).

© 2026 Jitheandra Subramaniam. All rights reserved. This code is shared for viewing; no license to copy, modify or redistribute it is granted.

Market data, videos, frames and the database are not in this repository (they are large or licensed); `data/` is git-ignored.
