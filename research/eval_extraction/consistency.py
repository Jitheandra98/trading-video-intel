"""E1 — self-consistency of the AI reader: re-read 25 sources (20 that produced setups, 5 that produced none) with the same
prompt and model, into a separate folder, and compare with the first reading.
Measures per source: same number of setups? same directions? concept overlap (Jaccard of all named concepts)?
Uses the local `claude` CLI (subscription), never a paid API."""
import glob, json, os, random, shutil, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tvie.knowledge.ai_extract as ax

HERE = Path(__file__).resolve().parent
FIRST = ax.OUT
RERUN = FIRST.parent / "ai_extract_rerun"
RERUN.mkdir(exist_ok=True)
for f in ("prompt.txt", "schema.json"):
    shutil.copy(FIRST / f, RERUN / f)

def concepts(res):
    out = set()
    for s in (res or {}).get("setups") or []:
        for k in ("context", "trigger", "confirmation"):
            for x in s.get(k) or []:
                if isinstance(x, dict) and x.get("concept"):
                    out.add(x["concept"].upper())
        e = s.get("entry") or {}
        if e.get("concept"):
            out.add(e["concept"].upper())
    return out

def main():
    random.seed(7)
    first = {}
    for f in glob.glob(str(FIRST / "vid_*.json")):
        if "visual" in f:
            continue
        d = json.load(open(f))
        if "result" in d:
            first[d["video_id"]] = d
    with_s = [v for v, d in first.items() if d["result"].get("setups")]
    without = [v for v, d in first.items() if not d["result"].get("setups")]
    sample = random.sample(with_s, 20) + random.sample(without, 5)
    items = {i[0]: i for i in ax.items({"video", "web", "paper", "book"})}
    ax.OUT = RERUN
    model = next(iter(first.values())).get("model", "sonnet")
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda v: ax.extract_one(*items[v][:4], model) if v in items else None, sample))
    rows = []
    for v in sample:
        p = RERUN / f"{v}.json"
        if not p.exists():
            rows.append({"id": v, "error": "no rerun"}); continue
        a, b = first[v]["result"], json.load(open(p))["result"]
        sa, sb = a.get("setups") or [], b.get("setups") or []
        ca, cb = concepts(a), concepts(b)
        da = sorted(s.get("direction") for s in sa); db = sorted(s.get("direction") for s in sb)
        rows.append({"id": v, "title": first[v].get("title"), "n1": len(sa), "n2": len(sb), "same_count": len(sa) == len(sb),
                     "same_directions": da == db, "jaccard": round(len(ca & cb) / len(ca | cb), 3) if (ca | cb) else 1.0,
                     "zero_both": not sa and not sb})
    ok = [r for r in rows if "error" not in r]
    summ = {"sources": len(ok), "same_count": sum(r["same_count"] for r in ok), "same_directions": sum(r["same_directions"] for r in ok),
            "mean_concept_jaccard": round(sum(r["jaccard"] for r in ok) / max(len(ok), 1), 3),
            "no_setup_sources_still_none": sum(r["zero_both"] for r in ok if r["n1"] == 0), "no_setup_sources": sum(1 for r in ok if r["n1"] == 0)}
    json.dump({"summary": summ, "rows": rows}, open(HERE / "consistency.json", "w"), indent=1)
    print(summ)

if __name__ == "__main__":
    main()
