"""Run every owner Pine script (data/tradingview/sources) through PineTS on XAUUSD and save its signals.

Resumable: scripts that already have an output file are skipped. 7 parallel workers.
usage: .venv/bin/python tools/pine_runner/run_all.py 2025-01-01 2026-09-25
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "data" / "tradingview" / "sources"
OUT = ROOT / "data" / "tradingview" / "signals"
RUNNER = Path(__file__).with_name("runner.mjs")
TIMEOUT_S = 4 * 3600


def chart_tf(name: str, src: str) -> int:
    if re.search(r"station|appointment|constitution|\bCE-1\b", name, re.I) or "XAUUSD 30m" in src:
        return 30
    return 15


def run_one(m: dict, start: str, end: str) -> str:
    out = OUT / (m["file"].replace(".pine", ".json"))
    if out.exists():
        return f"skip {m['file']}"
    src = (SRC / m["file"]).read_text(errors="replace")
    tf = chart_tf(m["name"], src)
    t0 = time.time()
    try:
        p = subprocess.run(["node", "--max-old-space-size=6144", str(RUNNER), str(SRC / m["file"]), str(tf), start, end, str(out)],
                           capture_output=True, text=True, timeout=TIMEOUT_S, cwd=RUNNER.parent)
        line = (p.stdout.strip().splitlines() or [""])[-1][:300]
        if not out.exists():
            out.write_text(json.dumps({"script": m["file"], "status": "crash", "error": (p.stderr or "")[-300:], "long": [], "short": [], "titles": {}}))
    except subprocess.TimeoutExpired:
        out.write_text(json.dumps({"script": m["file"], "status": "timeout", "error": f">{TIMEOUT_S}s", "long": [], "short": [], "titles": {}}))
        line = "timeout"
    return f"{round(time.time() - t0)}s {m['file']} {line}"


def main(start: str, end: str, workers: int = 4) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    man = json.loads((SRC / "manifest.json").read_text())
    todo = [m for m in man if m["signals"]]
    todo.sort(key=lambda m: m["lines"])              # quick ones first so results arrive early
    print(f"{len(todo)} scripts, window {start}..{end}", flush=True)
    with ThreadPoolExecutor(workers) as ex:
        for i, r in enumerate(ex.map(lambda m: run_one(m, start, end), todo)):
            print(f"[{i + 1}/{len(todo)}] {r}", flush=True)
    print("ALL-DONE", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
