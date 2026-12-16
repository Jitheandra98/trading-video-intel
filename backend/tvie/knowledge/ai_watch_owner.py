"""Owner videos, visual pass: the watch-video skill's prepare output (timeline + contact sheets) is read by the local
`claude` CLI with only the Read tool, restricted to that video's folder. Output: data/ai_extract/<vid>.visual.json."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
W = ROOT / "data" / "watch_owner"
OUT = ROOT / "data" / "ai_extract"


def one(d: Path) -> str:
    out = OUT / f"{d.name}.visual.json"
    if out.exists() or not (d / "timeline.md").exists():
        return f"skip {d.name}"
    imgs = sorted(str(p) for sub in ("sheets", "motion", "focus") for p in (d / sub).glob("*.jpg"))[:24]
    prompt = ((OUT / "prompt_visual.txt").read_text() + f"\nTIMELINE: {d / 'timeline.md'}\nIMAGES:\n" + "\n".join(imgs))
    t0 = time.time()
    p = subprocess.run(["claude", "-p", "--model", "sonnet", "--allowedTools", "Read", "--tools", "Read", "--add-dir", str(d),
                        "--output-format", "json", "--json-schema", (OUT / "schema.json").read_text()],
                       input=prompt, capture_output=True, text=True, timeout=1200, cwd=str(d))
    if p.returncode != 0:
        return f"ERR {d.name} {(p.stderr or p.stdout)[-300:]}"
    r = json.loads(p.stdout)
    res = r.get("structured_output") or json.loads(r.get("result") or "{}")
    out.write_text(json.dumps({"video_id": d.name, "mode": "visual", "seconds": round(time.time() - t0, 1),
                               "usage_usd_equiv": r.get("total_cost_usd"), "images": len(imgs), "result": res}, indent=1))
    return f"ok {d.name} setups={len(res.get('setups', []))} imgs={len(imgs)} {time.time() - t0:.0f}s"


if __name__ == "__main__":
    dirs = sorted(p for p in W.iterdir() if p.is_dir())
    with ThreadPoolExecutor(int(sys.argv[1]) if len(sys.argv) > 1 else 2) as ex:
        for line in ex.map(one, dirs):
            print(line, flush=True)
            if "session limit" in line or "usage limit" in line:
                print("USAGE_LIMIT: stopping; rerun after the limit resets", flush=True)
                ex.shutdown(wait=False, cancel_futures=True)
                break
