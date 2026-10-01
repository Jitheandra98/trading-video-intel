# Roadmap

Ordered by value for the research goal (measurable > impressive).

## Next (highest leverage)

1. **More independent data.** Multi-year XAUUSD 1m/5m OHLCV (CSV from a broker/data vendor). Every current
   test is sample-limited. Add an API adapter (e.g. Databento, Polygon, Dukascopy) behind `MarketDataAdapter`.
2. **Labelled evaluation set for the video side.** Review 20–50 real videos in the UI; export via
   `/api/reviews/export`; report precision/recall per event type and per screen type. Re-fit thresholds.
3. **Costs & slippage** in the engine (spread in points, commission per trade) and session-aware fills.
4. **Chart-time alignment** ("reconstruct C from the video"): use OCR'd time-axis labels + symbol/timeframe
   + price calibration to locate the shown window in the OHLCV dataset, then run detectors on that window and
   compare to what the trader claimed (claim vs market fact per event).

## Video intelligence

* Per-candle OHLC extraction from calibrated panes (candle-body/wick geometry → bars) as a detector.
* Learned detectors (YOLO / RT-DETR) for boxes, labels, arrows, position tools; trained on reviewed frames.
* Cursor tracking (frame differencing) to know what the speaker points at.
* Speaker diarization; non-English ASR; larger Whisper models on GPU.
* Claude vision on all chart frames in batch mode (Message Batches, 50% cost) with caching.
* Embedding-based semantic search (pluggable `EmbeddingProvider`; store vectors in pgvector).

## Quant

* Order-block, breaker, IFVG, BPR, premium/discount detectors (definitions versioned).
* Multi-timeframe specs (HTF sweep + LTF confirmation) and HTF/LTF dataset pairing.
* Parameter grids over several parameters with a correction for the grid size.
* Gradient-boosted feature importance on occurrence features (sweep pool, displacement size, session,
  time-to-FVG) with purged time-series CV; then sequence models only if interpretable methods saturate.
* Forward-test tracker: frozen spec + live paper outcomes; compare with backtest distribution.

## Platform

* PostgreSQL + a real job queue (RQ/Celery/Arq) for parallel video processing; object storage for frames.
* Auth for multi-user review; reviewer agreement statistics.
* Graph visualisation (force layout) in the hypothesis page.
