# Video pipeline

`tvie ingest PATH --process` or upload in the UI. Stages run in order; each writes a `pipeline_runs` row
(status, seconds, provider/model, estimated cost, stats or error).

| Stage | What it does | Output | Notes |
|---|---|---|---|
| ingest | sanitize name, allow-list extension, size limit, probe (must have a video stream), sha256 dedupe, copy to `data/videos/<id>/` | `videos` | duplicate files return the existing video |
| audio | FFmpeg → mono 16 kHz WAV | `audio.wav` | skipped if no audio track |
| transcribe | faster-whisper `small.en` (int8, CPU) in a subprocess, VAD, word timestamps, trading glossary as `initial_prompt`; or OpenAI `whisper-1`; or none | `transcript_segments` | confidence = exp(avg_logprob); cached by audio hash |
| concepts | ontology normalizer over the full transcript | `concept_mentions` | surface phrase + span + direction + negation + rule-talk |
| frames | stream 320-px gray frames at 2 fps; select on first frame / interval / scene change / chart change (cumulative drift once motion settles) / spoken concept times; dedupe by pHash ≤6 AND pixel change <0.15% (0.05% for concept frames); extract full frames 0.25 s after detection | `frames` (`reason_selected`) | capped by `TVIE_MAX_FRAMES_PER_VIDEO` |
| vision | RapidOCR; screen classification; pane detection from OCR'd price axes; y→price calibration (Theil–Sen, outlier rejection, R²); detectors | `frame_classifications`, `ocr_results`, `detections` | per-frame savepoints |
| context | weighted votes for symbol / timeframe from OCR fields and transcript | `videos.meta.inferred` | never overwrites user metadata |
| events | narrated concept mentions → events; nearest frame (−6 s…+4 s) gives visual evidence; optional Claude vision | `events`, `evidence_links` | see confidence below |
| sequences | consecutive core events ≤90 s apart → chain; parent/child links | `sequences` | timing in seconds (video time) |
| claims | rule sentences → verbatim quote + interpreted conditions/expectation | `claims` | optional Claude extractor; non-verbatim quotes rejected |
| setups | claims and sequences → slot structure | `setups` | uses human-corrected claims |
| hypotheses | group setups across all videos → hypotheses + test specs | `hypotheses` | global; preserves human statuses |

## Screen classification (`vision/screen.py`, `heuristic_v1`)

Features: count of thin vertical green/red connected components (candles), OCR'd numeric columns that
calibrate linearly with R²→1 and price increasing upward (price axes), platform words
(TradingView/MetaTrader/…), web words, Haar-cascade face area (webcam), text area and grayscale spread.

`chart_score = 0.55·candle_evidence + 0.45·axis_evidence`; ≥0.45 ⇒ chart. Confidence is capped at 0.95.
Non-chart frames are labelled webcam / web_page / text_slide / slide / unknown. Scores are stored so a
calibrated classifier can be fit later from human labels (`frame_classification` reviews).

**Measured on this machine:** real TradingView recordings — single and dual-pane layouts detected, both
panes price-calibrated with R² ≥ 0.9999 (12–29 axis labels); synthetic slides correctly non-chart.
Not yet measured: MetaTrader, light themes, heavy webcam overlays, mobile screen recordings.

## Detectors (`vision/detectors.py`)

| Detector | Output |
|---|---|
| `zone_box_cv_v1` | filled tinted rectangles in panes, colour class, price top/bottom if calibrated |
| `hline_cv_v1` | long thin horizontal lines, price if calibrated |
| `position_tool_cv_v1` | stacked green/red boxes (TradingView position tool) → direction, entry/stop/target prices |
| `text_annotation_ocr_v1` | in-pane OCR labels; concept labels (FVG, CHoCH, OB…) and trade labels (E/SL/TP) |
| `candle_cluster_cv_v1` | candle evidence per pane (aggregate) |

Add a learned detector (YOLO, RT-DETR…) with `register_detector(name, factory)`; it receives the frame and
the `ScreenAnalysis` (panes + calibration) and returns `DetectionOut` objects.

## Event confidence

```
tq        = clip((asr_conf − 0.3) / 0.5, 0.2, 1)          # 0.7 if unknown
base      = term_match_conf × (0.6 + 0.4·tq)              # "event_classification"
combined  = base + (1 − base) × 0.5 × vision_score        # vision only raises confidence partially
combined ×= 0.7 if the vision model contradicted it ;  cap 0.95
vision_score: 0 no chart · 0.2 chart visible but unverified · ≈0.6 OCR label matches · +0.1 matching box · VLM yes → 0.9×conf
```
Each event stores the full breakdown and notes (e.g. "no chart visible at this moment").

## Measured results on the bundled synthetic demo (`scripts/make_demo_video.py`)

Ground truth is written to `*.truth.json`. Current run: 11 transcript segments (ASR confidence 0.88–0.93),
9 frames (3 non-chart, 6 chart; all chart frames calibrated), events
SWEEP(sell-side) → DISPLACEMENT(bull) → FVG(bull) → CHoCH(bull) → RETRACEMENT → FIRST_TOUCH → ENTRY →
STOP_LOSS → CONTINUATION(bull) → TARGET, with SWEEP / FVG / CHoCH corroborated by on-chart OCR labels,
and the spoken rule extracted as one conditional claim. The slow integration test asserts recall ≥ 0.8.

**Caveat:** the demo is synthetic TTS speech and clean rendering — real videos are noisier. Real-video
accuracy has not been measured against labelled ground truth yet (needs human-reviewed labels; the review
UI exports them via `/api/reviews/export`).
