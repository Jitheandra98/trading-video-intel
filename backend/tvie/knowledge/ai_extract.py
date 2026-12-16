"""AI setup extraction (pilot 2026-12-10): read each stored transcript with the local `claude` CLI (the owner's
subscription; no paid API key), return structured setups with verbatim quotes, and check every quote against the
transcript. Resumable: one JSON per item in data/ai_extract/<video_id>.json. Never changes the database.

usage: python -m tvie.knowledge.ai_extract [--kinds video,web] [--workers 3] [--limit N] [--model sonnet]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DB = ROOT / "data" / "tvie.db"
OUT = ROOT / "data" / "ai_extract"
PROMPT_VERSION = "v1-2026-12-10"


def items(kinds: set[str], min_chars: int = 300) -> list[tuple[str, str, str, str]]:
    con = sqlite3.connect(DB)
    rows = con.execute("""select v.id, coalesce(json_extract(v.meta,'$.kind'),'video') k, coalesce(v.title, v.filename),
                          group_concat(printf('[%02d:%02d] ', cast(t.start_sec/60 as int), cast(t.start_sec as int)%60) || t.text, char(10))
                          from videos v join (select * from transcript_segments order by video_id, idx) t on t.video_id = v.id
                          group by v.id""").fetchall()
    con.close()
    return [r for r in rows if r[1] in kinds and r[3] and len(r[3]) >= min_chars]


def _norm(s: str) -> str:
    return " ".join(re.sub(r"\[\d\d:\d\d\]\s*", "", s).lower().split())


def check_quotes(result: dict, transcript: str) -> dict:
    t = _norm(transcript)
    qs = [q for s in result.get("setups", []) for q in s.get("quotes", [])]
    ok = [bool(q.get("text")) and _norm(q["text"]) in t for q in qs]
    return {"quotes": len(qs), "verbatim": int(sum(ok)), "bad": [q for q, k in zip(qs, ok) if not k][:10]}


def extract_one(vid: str, kind: str, title: str, transcript: str, model: str) -> dict:
    path = OUT / f"{vid}.json"
    if path.exists():
        return {"id": vid, "skipped": True}
    prompt = (OUT / "prompt.txt").read_text() + transcript
    schema = (OUT / "schema.json").read_text()
    t0 = time.time()
    p = subprocess.run(["claude", "-p", "--model", model, "--tools", "", "--output-format", "json", "--json-schema", schema],
                       input=prompt, capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        return {"id": vid, "error": (p.stderr or p.stdout)[-500:]}
    d = json.loads(p.stdout)
    if d.get("is_error"):
        return {"id": vid, "error": str(d.get("result"))[-500:]}
    res = d.get("structured_output") or json.loads(d.get("result") or "{}")
    rec = {"video_id": vid, "kind": kind, "title": title, "model": model, "prompt_version": PROMPT_VERSION,
           "seconds": round(time.time() - t0, 1), "usage_usd_equiv": d.get("total_cost_usd"),
           "quote_check": check_quotes(res, transcript), "result": res}
    path.write_text(json.dumps(rec, indent=1))
    return {"id": vid, "setups": len(res.get("setups", [])), **rec["quote_check"], "s": rec["seconds"]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kinds", default="video,web")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--model", default="sonnet")
    a = ap.parse_args()
    todo = [r for r in items(set(a.kinds.split(","))) if not (OUT / f"{r[0]}.json").exists()][: a.limit]
    print(f"{len(todo)} items to read", flush=True)
    done = errs = 0
    with ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(extract_one, r[0], r[1], r[2], r[3], a.model): r for r in todo}
        for f in as_completed(futs):
            try:
                r = f.result()
            except Exception as e:  # keep going; the item is retried on the next run
                r = {"id": futs[f][0], "error": repr(e)[:300]}
            done += 1
            errs += "error" in r
            print(f"{done}/{len(todo)} {r}", flush=True)
            if "session limit" in str(r.get("error", "")) or "usage limit" in str(r.get("error", "")):
                print("USAGE_LIMIT: stopping; rerun the same command after the limit resets (finished items are kept)", flush=True)
                for f2 in futs:
                    f2.cancel()
                break


if __name__ == "__main__":
    main()
