#!/bin/zsh
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
REPS=$($PY -c "import json;print(' '.join(json.load(open('data/tradingview/pending_clusters.json'))['representatives']))")
PINE_STEP=Q PINE_WARM_DAYS=10 PINE_WORKERS=4 $PY tools/pine_runner/run_chunked.py 2025-01-01 2026-09-25 data/tradingview/signals ${=REPS}
echo REPS-DONE
PINE_STEP=Q PINE_WARM_DAYS=10 PINE_WORKERS=4 $PY tools/pine_runner/run_chunked.py 2025-01-01 2026-09-25 data/tradingview/signals
echo MAIN-DONE
