#!/usr/bin/env bash
# End-to-end demo: synthetic narrated video -> pipeline -> hypothesis -> test on OHLCV (if provided).
# Usage: scripts/demo.sh [OHLCV.csv SYMBOL TIMEFRAME]
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python; TVIE=.venv/bin/tvie
$TVIE migrate
$PY scripts/make_demo_video.py data/demo/demo_gold_setup.mp4
$TVIE ingest data/demo/demo_gold_setup.mp4 --title "SYNTHETIC demo: gold London model" --creator synthetic --process
$TVIE hypotheses
if [ $# -ge 3 ]; then
  $TVIE load-ohlcv "$1" --symbol "$2" --timeframe "$3"
  DS=$($TVIE datasets | tail -1 | awk '{print $1}')
  for H in $($TVIE hypotheses | awk '$2=="READY_FOR_TEST"{print $1}'); do $TVIE test "$H" --dataset "$DS"; done
fi
echo "Open the UI: $TVIE serve  ->  http://127.0.0.1:8000"
