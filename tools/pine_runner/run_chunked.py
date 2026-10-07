"""Memory-bounded PineTS runs: every script is executed in monthly chunks (30-day warm-up before each month;
higher-timeframe requests get a year of warm-up from the provider). Signals are kept only inside each chunk's own
month and merged. Chunks of all scripts share one worker pool, newest scripts first. Resumable at chunk level.

usage: .venv/bin/python tools/pine_runner/run_chunked.py <start YYYY-MM-DD> <end YYYY-MM-DD> <out_dir> [files...]
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "data" / "tradingview" / "sources"
RUNNER = Path(__file__).with_name("runner.mjs")
WORKERS = int(__import__("os").environ.get("PINE_WORKERS", "3"))
WARM = pd.Timedelta(days=int(__import__("os").environ.get("PINE_WARM_DAYS", "30")))
STEP = __import__("os").environ.get("PINE_STEP", "M")   # M = monthly chunks, Q = quarterly


def chart_tf(name: str) -> int:
    if __import__("os").environ.get("PINE_TF"):
        return int(__import__("os").environ["PINE_TF"])
    return 30 if re.search(r"station|appointment|constitution|\bCE.?1\b", name, re.I) else 15


def months(start: str, end: str):
    s = pd.Timestamp(start)
    e = pd.Timestamp(end)
    while s < e:
        n = min(s + (pd.offsets.QuarterBegin(1, startingMonth=1) if STEP == "Q" else pd.offsets.MonthBegin(1)), e)
        yield s, n
        s = n


def run_chunk(file: str, tf: int, ms: pd.Timestamp, me: pd.Timestamp, cdir: Path) -> dict:
    out = cdir / f"{ms:%Y%m}.json"
    if out.exists():
        return json.loads(out.read_text())
    tmp = cdir / f"{ms:%Y%m}.raw.json"
    try:
        subprocess.run(["node", "--max-old-space-size=2560", str(RUNNER), str(SRC / file), str(tf),
                        (ms - WARM).strftime("%Y-%m-%d"), me.strftime("%Y-%m-%d"), str(tmp)],
                       capture_output=True, text=True, timeout=3 * 3600, cwd=RUNNER.parent)
        r = json.loads(tmp.read_text()) if tmp.exists() else {"status": "crash", "error": "no output", "long": [], "short": []}
    except subprocess.TimeoutExpired:
        r = {"status": "timeout", "error": "chunk >3h", "long": [], "short": []}
    lo, hi = int(ms.tz_localize("UTC").value // 10**6), int(me.tz_localize("UTC").value // 10**6)
    r["long"] = [t for t in r.get("long", []) if lo <= t < hi]
    r["short"] = [t for t in r.get("short", []) if lo <= t < hi]
    r["label_signals"] = [x for x in r.get("label_signals", []) if lo <= x["t"] < hi]
    out.write_text(json.dumps(r))
    tmp.unlink(missing_ok=True)
    return r


def merge(file: str, tf: int, cdir: Path, out_dir: Path, n_chunks: int) -> None:
    parts = [json.loads(p.read_text()) for p in sorted(cdir.glob("??????.json"))]
    if len(parts) < n_chunks:
        return
    ok = [p for p in parts if p.get("status") == "ok"]
    errs = [p.get("error") for p in parts if p.get("status") != "ok"]
    titles: dict = {}
    for p in ok:
        for k, v in (p.get("titles") or {}).items():
            titles.setdefault(k, {"role": v["role"], "n": 0})["n"] += v["n"]
    res = {"script": file, "status": "ok" if ok and not errs else ("partial" if ok else "error"),
           "error": (errs[0] or "")[:300] if errs else None, "chart_tf": tf, "chunks": len(parts), "chunks_ok": len(ok),
           "titles": titles, "long": sorted({t for p in ok for t in p["long"]}), "short": sorted({t for p in ok for t in p["short"]}),
           "label_signals": sorted((x for p in ok for x in p.get("label_signals", [])), key=lambda x: x["t"])}
    (out_dir / file.replace(".pine", ".json")).write_text(json.dumps(res))


def main(start: str, end: str, out_dir: str, files: list[str]) -> None:
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    man = json.loads((SRC / "manifest.json").read_text())
    if files:
        todo = [m for m in man if m["file"] in files]
    else:
        todo = [m for m in man if m["signals"] and not (out / m["file"].replace(".pine", ".json")).exists()]
    todo.sort(key=lambda m: -(m["modified"] or 2e9))            # newest first (desktop files = newest)
    mlist = list(months(start, end))
    jobs = []
    for m in todo:
        tf = chart_tf(m["name"])
        cdir = out / "_chunks" / (m["file"].replace(".pine", "") + ("_Q" if STEP == "Q" else ""))
        cdir.mkdir(parents=True, exist_ok=True)
        for ms, me in mlist:
            jobs.append((m["file"], tf, ms, me, cdir))
    print(f"{len(todo)} scripts x {len(mlist)} months = {len(jobs)} chunks, {WORKERS} workers", flush=True)
    done: dict[str, int] = {}
    t0 = time.time()
    with ThreadPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(run_chunk, *j): j for j in jobs}
        for f in as_completed(futs):
            file, tf, ms, me, cdir = futs[f]
            r = f.result()
            done[file] = done.get(file, 0) + 1
            if done[file] == len(mlist):
                merge(file, tf, cdir, out, len(mlist))
                print(f"{round((time.time() - t0) / 60, 1)}m DONE {file} status={r.get('status')}", flush=True)
    print("CHUNKED-ALL-DONE", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:])
