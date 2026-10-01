# BUILD_REPORT

Build date: 2026-10-01 · Repository: `trading-video-intel/` (git) · Machine: Apple M1, macOS, Python 3.11, Node 18.16 (no ICU)

## What was implemented

| Phase | Status | Where |
|---|---|---|
| 1 Foundation — repo, config (.env), structured logging, SQLite + Alembic migrations (21 tables, FKs), versioned ontology (74 concepts), video ingestion | **done** | `backend/tvie/{config,log,db,ontology,video}`, `backend/migrations` |
| 2 Video intelligence — audio, local Whisper transcription with trading glossary, intelligent frame sampling + dedupe, OCR, screen/chart classification, pane + price-axis calibration, pluggable CV detectors, optional Claude vision | **done** (heuristic CV; VLM untested live) | `transcription/`, `frames/`, `ocr/`, `vision/`, `llm/` |
| 3 Structured knowledge — concept normalisation, events (claim ⟂ visual), parent/child chains, sequences, rule claims (verbatim quotes), setups, provenance links, human review (append-only) | **done** | `knowledge/`, `review/`, `pipeline/` |
| 4 Quant engine — CSV/JSON OHLCV adapters with validation, UTC normalisation, deterministic lookahead-free detectors (ATR, swings, displacement, FVG, BOS/CHoCH, equal highs/lows, liquidity pools incl. PDH/PDL/PWH/PWL/Asia/session, sweeps, sessions, HTF trend, first touch, target-before-stop) | **done** | `market/`, `detectors/` |
| 5 Hypothesis engine — hypothesis generation + operationalisation into `HypothesisSpec`, backtest engine, baseline, Wilson/bootstrap CIs, binomial test, effect size, chronological train/valid/test, funnel | **done** | `hypotheses/`, `backtest/` |
| 6 Advanced — parameter sensitivity with fragility flags, anchored walk-forward, Monte Carlo drawdown, Benjamini–Hochberg across experiments, frequent-subsequence mining, association rules, knowledge graph (networkx), ontology-aware search | **done (interpretable methods)**; ML models not started | `backtest/robustness.py`, `mining/`, `graph/`, `search/` |
| API — FastAPI, 38 API endpoints incl. range-request video streaming, frame images, full backward/forward provenance | **done** | `api/` |
| UI — Dashboard, Videos (upload), Video detail (synced player/transcript/frames/timeline/claims/pipeline log), Event Explorer (+ evidence drawer, corrections), Sequences, Hypotheses (+ provenance tree, run test, human status), Backtests (+ funnel, equity, IS/OOS, sensitivity, walk-forward), Market Data (+ detector reconstruction), Human Review, Search | **done** | `frontend/` |
| URL ingest — YouTube video / playlist / channel via yt-dlp (1080p cap, pre-download dedupe by platform ID, per-video failure isolation, channel/date/URL provenance); CLI `tvie ingest-url`, API `POST /api/videos/url`, UI field | **done** (download verified on a public video; playlist logic unit-tested with mocks) | `video/youtube.py` |
| CLI — `tvie migrate/ingest/ingest-url/process/videos/load-ohlcv/datasets/hypotheses/test/test-spec/serve` | **done** | `backend/tvie/cli.py` |
| Tests — 61 fast (unit + API integration) + 1 slow end-to-end | **all passing** | `backend/tests/` |
| Docs — README, ARCHITECTURE, ONTOLOGY, VIDEO_PIPELINE, HYPOTHESIS_ENGINE, BACKTESTING, ROADMAP | **done** | `docs/` |

## What works (verified during the build, not assumed)

* **First vertical slice, end to end** (`scripts/make_demo_video.py` synthetic narrated video with ground truth;
  slow test asserts it): audio → transcript (11 segments, ASR confidence 0.88–0.93) → 9 intelligently selected
  frames (3 non-chart, 6 chart, all price-calibrated R² ≥ 0.99998) → events
  `SWEEP(sell-side) → DISPLACEMENT(bull) → FVG(bull) → CHoCH(bull) → RETRACEMENT → FIRST_TOUCH → ENTRY → STOP_LOSS → CONTINUATION(bull) → TARGET`
  (SWEEP, FVG, CHoCH corroborated by on-chart OCR labels) → the spoken rule extracted verbatim as a conditional
  claim → hypotheses `READY_FOR_TEST` with an operational spec → clickable timestamps open the video at the
  evidence moment; the event drawer shows speaker claim and visual observation separately.
* **Real TradingView recordings** (`../recording.mov`, `../trade.mov`): frame selection, OCR (0.9+ confidence on
  axis labels and trade tags), single- and dual-pane detection with price calibration R² ≥ 0.9999, zone boxes and
  lines mapped to prices, trade labels parsed (entry/SL/target). See "Real-video results" below.
* **Real-video results (final DB):**
  * `recording.mov` (6:23, 2560×1440, user narrating a gold replay): 20 transcript segments, 75 frames selected
    (not 16k), **75/75 classified TradingView**, both panes price-calibrated (R² 0.99998–0.99999, 26–39 axis labels),
    695 zone boxes / 1,359 lines / 78 trade labels detected. **0 events, 0 rules** — correct: the narration
    describes zones and moves without ICT terminology or stated rules. A bug found here (unpunctuated ASR made the
    whole talk one "sentence", yielding a bogus 300-word "rule") was fixed and regression-tested.
  * `trade.mov` (1:06, off-topic audio — negative control): 34 chart frames, all calibrated; **0 events, 0 claims**.
  * Processing time on M1 CPU: ~5.3 min for the 6.4-min video (OCR 246 s, frames 48 s, ASR 26 s).
* **Historical validation on real XAUUSD data** (6 months of 30m bars + 1 week of 5m bars from the user's
  TradingView exports): detectors reconstruct 999 swings, 491 sweeps (by pool type), 1,017 FVGs, 184 BOS,
  155 CHoCH. Hypothesis tests run with funnel, baseline, CIs, splits, sensitivity, walk-forward, Monte Carlo,
  BH q-values. A random-walk dataset is tested in CI and is never labelled CANDIDATE_SUPPORT.
* **Human review:** corrections stored as original + corrected + reviewer + time; AI rows never modified;
  hypothesis status SUPPORTED/REJECTED/FORWARD_TEST reachable only by a logged human action; corrections flow
  into setups/hypotheses; export as labelled data.
* **Caching:** re-processing reuses transcripts (audio hash) and OCR (frame hash).
* **Fault isolation:** a failing stage marks the video PARTIAL and later stages still run (observed during the
  build when an insert-ordering bug broke the vision stage).

## Honest results so far (research, not marketing)

| Test | Data | Result |
|---|---|---|
| Rule from demo video: Asian-low sweep in London → displacement ≥1.2 ATR → FVG → first-touch entry, prior-swing target | XAUUSD 30m, Jan 29 – Aug 4 2026 (5,174 bars) | 40 anchors, 32 outside London, 8 incomplete → **0 trades, INSUFFICIENT_SAMPLE** |
| Narrated sequence: swing sell-side sweep → displacement ≥1.2 ATR → FVG → CHoCH → first touch, 2R | same | 181 anchors → 3 complete patterns → 0 filled → **INSUFFICIENT_SAMPLE** |
| Looser variant: sweep → displacement ≥1.0 ATR → FVG → first touch, 2R | same | funnel 181→175→29→17→**9 trades**; 3 target / 5 stop / 1 neither; target-first 37.5% (CI 13.7–69.4%) vs baseline 27.2% (p = 0.38); expectancy +0.14R (CI −0.67…+1.00) → **INSUFFICIENT_SAMPLE** |

**No edge is claimed.** The available independent data is far too small for these patterns.

## What is partial

* **Visual understanding is heuristic.** Chart/non-chart classification, panes, axis calibration, boxes, lines
  and labels work on clean TradingView dark-theme frames. Not validated on MetaTrader, light themes, webcams,
  phone recordings, or compressed YouTube video. No per-candle extraction from pixels (interface ready).
* **Visual corroboration is shallow without a VLM.** Unless an on-chart label (FVG, CHoCH, SSL…) or a coloured
  box supports an event, its `vision` score is 0.2 ("chart visible, not verified"). The Claude vision provider is
  implemented (`vision/vlm.py`, structured JSON output, cost tracking, caching, refusal handling) but was **not
  run** — no API key on this machine.
* **LLM rule extraction** (`knowledge/claims.extract_claims_llm`, verbatim-quote verification) is implemented
  but **untested live** for the same reason. OpenAI Whisper API provider likewise untested.
* **Rule extraction is lexical** (rule_v1). It reliably catches "when/if … I look for …" statements and rejects
  plain narration; it will miss rules spread over several sentences or stated implicitly.
* **Search** is ontology-normalised structured search + TF-IDF, not neural embeddings.
* **Backtests are gross R** (no spread/commission/slippage). Same-bar ambiguity is scored conservatively.
* **Video events have no market time.** Linking "the sweep at 13:38 in the video" to a specific bar in the
  OHLCV dataset (chart-time alignment) is not implemented; video and market sides meet only through
  hypotheses, which is sufficient for hypothesis testing but not for checking individual claims.
* **ML pattern models** (gradient boosting, sequence models) not started — deliberately, until there is enough
  labelled data.

## What failed / was changed during the build

* System FFmpeg/ffprobe absent → uses the `imageio-ffmpeg` static binary; metadata parsed from `ffmpeg -i`.
* Tesseract absent → RapidOCR (ONNX) instead.
* PyAV (faster-whisper) and OpenCV ship conflicting libav dylibs on macOS → transcription runs in a subprocess.
* The anaconda Node 18.16 lacks ICU → Vite cannot run; an esbuild build script is provided (Vite config kept).
* The desktop app's preview launcher is denied execution inside `~/Desktop` by macOS privacy controls; the server
  was run from the shell instead.
* Bugs found by checking against ground truth and fixed: "retraces into the FVG" counted as FVG creation;
  "the sweep low" counted as a sweep; narration with "then" classified as a rule; sweep-verb window crossing
  sentence boundaries; near-duplicate threshold too coarse for small chart changes; frames grabbed exactly at a
  scene boundary showed the previous scene; OCR rows inserted after the mentions that reference them; a
  `numpy.bool` breaking JSON; long vision transactions locking SQLite for other writers (now per-frame commits;
  API returns 503 "busy" instead of 500).

## Remaining dependencies

| Missing | Effect | How to supply |
|---|---|---|
| Multi-year XAUUSD 1m/5m OHLCV | every test is sample-limited | CSV export from broker/vendor → `tvie load-ohlcv` |
| A corpus of real trading videos | the video side is validated on 1 synthetic + 2 real recordings only | `tvie ingest` each file (batch-friendly) |
| `ANTHROPIC_API_KEY` | VLM chart interpretation and LLM rule extraction off | set in `.env`, `TVIE_VISION_PROVIDER=anthropic`, `TVIE_LLM_PROVIDER=anthropic` |
| Human labels | no measured precision/recall on real videos | review 20–50 videos in the UI; export labels |
| Node with ICU (≥18.17) | only needed for Vite dev server | `npm run build:esbuild` works meanwhile |
| GPU (optional) | larger Whisper models / faster OCR | `TVIE_WHISPER_DEVICE=cuda` |

## Known limitations

* SQLite with one background worker; for parallel processing switch to PostgreSQL (`TVIE_DATABASE_URL`).
* Hypotheses from one video have `video_sample_count = 1`; that is not evidence, and the UI says so.
* Session windows are fixed ET definitions (configurable in code); broker-specific day boundaries are not modelled.
* Re-processing a video deletes and rebuilds its AI-derived rows; past human reviews are kept (with snapshots
  of the original values) but may point at replaced IDs.
* Event confidence weights are hand-set, not calibrated (calibration needs reviewed labels).

## Recommended next steps

1. Load multi-year 5m XAUUSD and rerun the three tests above; add spread/commission.
2. Ingest 20–50 real videos from one or two educators; review in the UI; measure precision/recall per event type.
3. Enable Claude vision on event frames (batch mode) and compare visual-corroboration rates with/without it on
   the reviewed set before trusting it.
4. Implement chart-time alignment so individual video claims can be checked against the bar data
   ("claim vs. market fact" per event).
5. Only then: feature-importance models on occurrence features with purged time-series CV, and forward tests for
   anything that survives OOS + walk-forward + multiple-testing correction.
