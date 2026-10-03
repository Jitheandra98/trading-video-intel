#!/bin/zsh
# usage: run_oos.sh <file.pine> ... — 2016-01-01..2025-01-01, chart TF chosen like run_all.py (15, or 30 for station scripts)
cd "$(dirname "$0")"
for f in "$@"; do
  tf=15; if echo "$f" | grep -qiE "station|appointment|constitution"; then tf=30; fi
  out="../../data/tradingview/signals_oos/$(basename "$f" .pine).json"
  [ -f "$out" ] && continue
  node --max-old-space-size=6144 runner.mjs "../../data/tradingview/sources/$f" $tf 2016-01-01 2025-01-01 "$out" | cut -c1-200
done
echo OOS-DONE
