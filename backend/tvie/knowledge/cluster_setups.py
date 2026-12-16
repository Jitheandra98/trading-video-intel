"""U7 — group the same setup taught by different creators (embeddings), so each idea is tested once and we can see how
many sources teach it.

Each AI-extracted setup is written as one plain sentence (direction + context + trigger + confirmation + entry concepts
and details), embedded locally (fastembed BAAI/bge-small-en-v1.5, no paid API), and grouped by single-link clustering
at cosine ≥ THRESH. Output: data/ai_extract/clusters.json, largest groups first, with every member's source.
CLI: python -m tvie.knowledge.cluster_setups [threshold]
"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "data" / "ai_extract"
THRESH = 0.90


def _sentence(s: dict) -> str:
    def parts(key):
        v = s.get(key) or []
        v = v if isinstance(v, list) else [v]
        return "; ".join(f"{x.get('concept', '')} {x.get('detail', '')}".strip() for x in v if isinstance(x, dict))
    ent = s.get("entry") or {}
    return (f"{s.get('direction', '')} setup. Context: {parts('context')}. Trigger: {parts('trigger')}. "
            f"Confirmation: {parts('confirmation')}. Entry: {ent.get('concept', '')} {ent.get('detail', '')}")


def setups() -> list[dict]:
    out = []
    for f in sorted(glob.glob(str(SRC / "*.json"))):
        if f.endswith(("clusters.json", "schema.json")):
            continue
        try:
            d = json.load(open(f))
        except Exception:  # noqa: BLE001
            continue
        for k, s in enumerate((d.get("result") or {}).get("setups") or []):
            out.append({"file": Path(f).name, "source": d.get("title") or d.get("video_id"), "kind": d.get("kind"),
                        "k": k, "name": s.get("name"), "direction": s.get("direction"), "text": _sentence(s)})
    return out


def cluster(thresh: float = THRESH) -> dict:
    from fastembed import TextEmbedding

    ss = setups()
    if not ss:
        return {"setups": 0, "clusters": []}
    model = TextEmbedding("BAAI/bge-small-en-v1.5")
    E = np.array(list(model.embed([s["text"] for s in ss])), dtype=np.float32)
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    S = E @ E.T
    # average-link agglomerative clustering: a setup joins a group only if it is similar to the group AS A WHOLE
    # (single-link chained everything into one group: A~B, B~C made A and C "the same" — fixed 2026-12-15)
    from sklearn.cluster import AgglomerativeClustering

    lab = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average",
                                  distance_threshold=1 - thresh).fit_predict(E) if len(ss) > 1 else np.zeros(1, int)
    groups: dict[int, list[int]] = {}
    for i, g in enumerate(lab):
        groups.setdefault(int(g), []).append(i)
    clusters = []
    for members in sorted(groups.values(), key=len, reverse=True):
        sub = S[np.ix_(members, members)]
        centre = members[int(sub.sum(1).argmax())]                  # the most typical member names the group
        clusters.append({"name": ss[centre]["name"], "size": len(members),
                         "sources": len({ss[m]["source"] for m in members}),
                         "members": [{k: ss[m][k] for k in ("file", "source", "kind", "k", "name", "direction")} for m in members]})
    res = {"setups": len(ss), "threshold": thresh, "groups": len(clusters),
           "groups_taught_by_2plus_sources": sum(1 for c in clusters if c["sources"] >= 2), "clusters": clusters}
    (SRC / "clusters.json").write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    r = cluster(float(sys.argv[1]) if len(sys.argv) > 1 else THRESH)
    print(f"{r['setups']} setups → {r['groups']} groups; {r['groups_taught_by_2plus_sources']} taught by 2+ sources")
    for c in r["clusters"][:15]:
        print(f"  {c['size']:3d} setups / {c['sources']:2d} sources · {c['name']}")
