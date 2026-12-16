"""M1 knowledge layer: hybrid retrieval over every source (videos, articles, papers, books, AI-extracted setups).

* Chunks: ~120-word windows of each source's transcript (30-word overlap), keeping the start time of the first line;
  plus one chunk per AI-extracted setup and per speaker definition (data/ai_extract), linked to their source.
* Dense: local BAAI/bge-small-en-v1.5 embeddings (fastembed / ONNX, no API), cosine search in FAISS.
* Sparse: BM25 over the same chunks.
* Fusion: reciprocal-rank fusion of both lists, then a local cross-encoder reranker (ms-marco-MiniLM-L-6) on the top 40.

Everything runs on this Mac; nothing leaves it. Files: data/rag/{index.faiss, chunks.jsonl, meta.json}.
usage: python -m tvie.search.rag build | search "query" [-k 8] | eval
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
DB = ROOT / "data" / "tvie.db"
OUT = ROOT / "data" / "rag"
AI = ROOT / "data" / "ai_extract"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
WIN, OVERLAP = 120, 30
INDEX_VERSION = "1"
_TOK = re.compile(r"[a-z0-9]+")


def _tok(s: str) -> list[str]:
    return _TOK.findall(s.lower())


def _chunks() -> list[dict[str, Any]]:
    con = sqlite3.connect(DB)
    vids = {r[0]: {"title": r[1], "creator": r[2], "kind": r[3]} for r in con.execute(
        "select id, coalesce(title, filename), coalesce(creator,''), coalesce(json_extract(meta,'$.kind'),'video') from videos")}
    out: list[dict[str, Any]] = []
    cur_vid, buf = None, []

    def flush():
        if not buf:
            return
        words: list[tuple[str, float]] = [(w, t) for t, txt in buf for w in txt.split()]
        step = WIN - OVERLAP
        for i in range(0, max(1, len(words) - OVERLAP), step):
            part = words[i:i + WIN]
            if len(part) < 20 and i > 0:
                break
            v = vids.get(cur_vid, {})
            out.append({"source_id": cur_vid, "kind": v.get("kind", "video"), "type": "transcript", "title": v.get("title", ""),
                        "creator": v.get("creator", ""), "t": round(part[0][1], 1), "text": " ".join(w for w, _ in part)})

    for vid, start, text in con.execute("select video_id, start_sec, text from transcript_segments order by video_id, idx"):
        if vid != cur_vid:
            flush()
            cur_vid, buf = vid, []
        buf.append((start, text))
    flush()
    con.close()
    # AI-extracted setups and definitions (grounded summaries, linked to their source)
    for f in sorted(AI.glob("vid_*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        vid = rec.get("video_id")
        v = vids.get(vid, {})
        res = rec.get("result") or {}
        tag = "visual" if f.name.endswith(".visual.json") else "text"
        for s in res.get("setups", []):
            steps = "; ".join(f"{c.get('concept')}: {c.get('detail')}" for k in ("context", "trigger", "confirmation")
                              for c in s.get(k, []))
            e = s.get("entry") or {}
            txt = (f"SETUP {s.get('name')} ({s.get('direction')}). Conditions: {steps}. Entry: {e.get('concept')} {e.get('detail')}. "
                   f"Stop: {s.get('stop')}. Target: {s.get('target')}. Time: {s.get('session_or_time')}.")
            q0 = (s.get("quotes") or [{}])[0].get("time", "")
            out.append({"source_id": vid, "kind": v.get("kind", "video"), "type": f"setup_{tag}", "title": v.get("title", ""),
                        "creator": v.get("creator", ""), "t": _secs(q0), "text": txt})
        for d in res.get("definitions", []):
            out.append({"source_id": vid, "kind": v.get("kind", "video"), "type": "definition", "title": v.get("title", ""),
                        "creator": v.get("creator", ""), "t": _secs(d.get("time", "")),
                        "text": f"DEFINITION {d.get('concept')}: {d.get('definition')}"})
    return out


def _secs(ts: str) -> float | None:
    m = re.search(r"(\d+):(\d\d)", ts or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


@lru_cache(maxsize=1)
def _embedder():
    from fastembed import TextEmbedding
    return TextEmbedding(EMBED_MODEL)


@lru_cache(maxsize=1)
def _reranker():
    from fastembed.rerank.cross_encoder import TextCrossEncoder
    return TextCrossEncoder(RERANK_MODEL)


def build() -> dict[str, Any]:
    import faiss
    t0 = time.time()
    ch = _chunks()
    texts = [c["text"] for c in ch]
    vecs = np.array(list(_embedder().embed(texts, batch_size=64)), dtype="float32")
    faiss.normalize_L2(vecs)
    index = faiss.IndexFlatIP(vecs.shape[1])
    index.add(vecs)
    OUT.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(OUT / "index.faiss"))
    with (OUT / "chunks.jsonl").open("w") as f:
        for c in ch:
            f.write(json.dumps(c) + "\n")
    meta = {"version": INDEX_VERSION, "embed_model": EMBED_MODEL, "rerank_model": RERANK_MODEL, "chunks": len(ch),
            "by_type": {t: sum(1 for c in ch if c["type"] == t) for t in sorted({c["type"] for c in ch})},
            "built_at": time.strftime("%Y-%m-%d %H:%M"), "seconds": round(time.time() - t0, 1)}
    (OUT / "meta.json").write_text(json.dumps(meta, indent=1))
    _load.cache_clear()
    return meta


@lru_cache(maxsize=1)
def _load():
    import faiss
    from rank_bm25 import BM25Okapi
    ch = [json.loads(l) for l in (OUT / "chunks.jsonl").read_text().splitlines()]
    return faiss.read_index(str(OUT / "index.faiss")), ch, BM25Okapi([_tok(c["text"]) for c in ch])


def search(q: str, k: int = 8, rerank: bool = True, types: set[str] | None = None, pool: int = 40) -> list[dict[str, Any]]:
    import faiss
    index, ch, bm25 = _load()
    qv = np.array(list(_embedder().query_embed([q])), dtype="float32")
    faiss.normalize_L2(qv)
    _, dense = index.search(qv, 200)
    sparse = np.argsort(-bm25.get_scores(_tok(q)))[:200]
    score: dict[int, float] = {}
    for lst in (dense[0], sparse):                       # reciprocal-rank fusion
        for r, i in enumerate(lst):
            if i >= 0 and (types is None or ch[i]["type"] in types):
                score[int(i)] = score.get(int(i), 0.0) + 1.0 / (60 + r)
    cand = sorted(score, key=score.get, reverse=True)[:pool]
    if rerank and cand:
        rs = list(_reranker().rerank(q, [ch[i]["text"] for i in cand]))
        cand = [i for _, i in sorted(zip(rs, cand), key=lambda x: -x[0])]
    out = []
    for i in cand[:k]:
        c = ch[i]
        out.append({**c, "score": round(score[i], 4), "time": None if c.get("t") is None else f"{int(c['t'] // 60):02d}:{int(c['t'] % 60):02d}"})
    return out


# ---------------------------------------------------------------- eval
def eval_set(n: int = 50) -> list[dict[str, Any]]:
    """SILVER eval set (labelled automatically, not by a human): each AI-extracted setup's name is the question and its
    source video is the relevant answer. Measures 'can we find the video that teaches X'."""
    items, seen = [], set()
    for f in sorted(AI.glob("vid_*.json")):
        rec = json.loads(f.read_text())
        for s in (rec.get("result") or {}).get("setups", []):
            vid = rec["video_id"]
            if vid in seen or not s.get("name"):
                continue
            seen.add(vid)
            items.append({"q": re.sub(r"\(.*?\)|\[.*?\]", "", s["name"]).strip(), "relevant": vid})
    return items[:n]


def evaluate(rerank: bool = True, transcripts_only: bool = True) -> dict[str, Any]:
    """Questions are answered against TRANSCRIPT chunks only (the setup chunks contain the question text itself)."""
    items = eval_set()
    types = {"transcript"} if transcripts_only else None
    hits5 = rr = 0.0
    for it in items:
        res = search(it["q"], k=10, rerank=rerank, types=types)
        ids = []
        for r in res:
            if r["source_id"] not in ids:
                ids.append(r["source_id"])
        if it["relevant"] in ids[:5]:
            hits5 += 1
        if it["relevant"] in ids:
            rr += 1.0 / (ids.index(it["relevant"]) + 1)
    n = len(items)
    return {"questions": n, "recall_at_5": round(hits5 / n, 3), "mrr_at_10": round(rr / n, 3), "rerank": rerank,
            "label": "silver (auto-labelled from AI setups)"}


def main() -> None:
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("build")
    s = sp.add_parser("search"); s.add_argument("q"); s.add_argument("-k", type=int, default=8)
    sp.add_parser("eval")
    a = ap.parse_args()
    if a.cmd == "build":
        print(json.dumps(build(), indent=1))
    elif a.cmd == "search":
        for r in search(a.q, a.k):
            print(f"[{r['type']}] {r['title'][:60]} @ {r['time']}  {r['text'][:160]}")
    else:
        print(json.dumps({"hybrid+rerank": evaluate(True), "hybrid": evaluate(False)}, indent=1))


if __name__ == "__main__":
    main()
