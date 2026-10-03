#!/bin/zsh
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
REPS=$($PY -c "import json,os;print(' '.join(f for f in json.load(open('data/tradingview/pending_clusters.json'))['representatives'] if not os.path.exists('data/tradingview/signals/'+f.replace('.pine','.json'))))")
PINE_STEP=M PINE_WARM_DAYS=10 PINE_WORKERS=2 $PY tools/pine_runner/run_chunked.py 2025-01-01 2026-09-25 data/tradingview/signals ${=REPS}
echo REPS-DONE
PINE_STEP=M PINE_WARM_DAYS=10 PINE_WORKERS=2 $PY tools/pine_runner/run_chunked.py 2025-01-01 2026-09-25 data/tradingview/signals
echo MAIN-DONE
tools/pine_runner/retry_crashed.sh
echo ALL-STAGES-DONE
