"""Exploratory pattern mining over extracted video knowledge (interpretable methods first).

* frequent ordered (gapped) subsequences of event types across sequences
* association rules between concepts co-occurring in claims (support / confidence / lift)

Support counts here measure how often an idea is *expressed in videos*. They are inputs to
hypothesis generation, never evidence of market edge.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations
from typing import Any


def _subsequences(seq: list[str], max_len: int) -> set[tuple[str, ...]]:
    out: set[tuple[str, ...]] = set()
    for L in range(2, min(max_len, len(seq)) + 1):
        for idx in combinations(range(len(seq)), L):
            out.add(tuple(seq[i] for i in idx))
    return out


def frequent_subsequences(sequences: list[dict], *, max_len: int = 4, min_support: int = 1, top: int = 50) -> list[dict]:
    """sequences: [{video_id, items: [token,...]}]. Support = number of distinct videos containing the
    ordered (not necessarily contiguous) subsequence."""
    by_pattern_videos: dict[tuple, set] = defaultdict(set)
    by_pattern_seqs: Counter = Counter()
    for s in sequences:
        items = s["items"][:12]  # cap combinatorics
        for pat in _subsequences(items, max_len):
            by_pattern_videos[pat].add(s["video_id"])
            by_pattern_seqs[pat] += 1
    rows = [{"pattern": list(p), "video_support": len(v), "sequence_support": by_pattern_seqs[p], "length": len(p)}
            for p, v in by_pattern_videos.items() if len(v) >= min_support]
    rows.sort(key=lambda r: (-r["video_support"], -r["length"], -r["sequence_support"]))
    return rows[:top]


def association_rules(transactions: list[set[str]], *, min_support: float = 0.05, min_confidence: float = 0.3,
                      top: int = 50) -> list[dict[str, Any]]:
    n = len(transactions)
    if not n:
        return []
    item_c: Counter = Counter(i for t in transactions for i in t)
    pair_c: Counter = Counter(p for t in transactions for p in combinations(sorted(t), 2))
    rules = []
    for (a, b), c in pair_c.items():
        sup = c / n
        if sup < min_support:
            continue
        for x, y in ((a, b), (b, a)):
            conf = c / item_c[x]
            lift = conf / (item_c[y] / n)
            if conf >= min_confidence:
                rules.append({"if": x, "then": y, "support": round(sup, 4), "confidence": round(conf, 4),
                              "lift": round(lift, 3), "count": c})
    rules.sort(key=lambda r: (-r["lift"], -r["support"]))
    return rules[:top]
