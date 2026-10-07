#!/bin/zsh
# Ingest the owner's phone clips from ~/Downloads (Oct 5-6 2026) through the full pipeline.
cd "$(dirname "$0")/.."
for f in $(ls -tr ~/Downloads/*.MP4); do
  ts=$(stat -f '%Sm' -t '%Y-%m-%d' "$f")
  [[ "$ts" < "2026-10-05" ]] && continue
  echo "== $f"
  FRAME_INTERVAL=2 .venv/bin/tvie ingest "$f" --title "Owner clip $(stat -f '%Sm' -t '%m-%d %H:%M' "$f")" --creator owner --process 2>&1 | grep -v "\[info\|HTTP" | tail -2
done
echo CLIPS-DONE
