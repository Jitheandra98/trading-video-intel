#!/bin/zsh
# Re-run scripts whose quarterly chunks crashed (out of memory at 1.5 GB) with a 2.5 GB heap.
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
FILES=$($PY - <<'PY'
import json, pathlib
bad = set()
for c in pathlib.Path("data/tradingview/signals/_chunks").glob("*/*.json"):
    s = json.loads(c.read_text())
    if s.get("status") != "ok" and s.get("error") == "no output":
        bad.add(c.parent.name.removesuffix("_Q") + ".pine"); c.unlink()
for f in bad:
    p = pathlib.Path("data/tradingview/signals", f.replace(".pine", ".json"))
    p.unlink(missing_ok=True)
print(" ".join(sorted(bad)))
PY
)
[ -n "$FILES" ] && PINE_STEP=M PINE_WARM_DAYS=10 PINE_WORKERS=2 $PY tools/pine_runner/run_chunked.py 2025-01-01 2026-09-25 data/tradingview/signals ${=FILES}
echo RETRY-DONE
