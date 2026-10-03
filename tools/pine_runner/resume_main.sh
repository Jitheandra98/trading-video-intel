#!/bin/zsh
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
PINE_WORKERS=3 $PY tools/pine_runner/run_chunked.py 2025-01-01 2026-09-25 data/tradingview/signals
echo MAIN-DONE
