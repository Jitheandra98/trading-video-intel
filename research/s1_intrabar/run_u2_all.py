"""U2 on every candidate: Improve this rule (walk-forward), owner exit as the base exit. Holdout untouched."""
import json, os
from tvie.db.session import SessionLocal
from tvie.lab.dollar import DollarExit
from tvie.lab.improve import improve
from tvie.lab.paper import registry, _spec
HERE = os.path.dirname(os.path.abspath(__file__)); out = {}
for c in registry()["candidates"]:
    e = c["exit"]
    with SessionLocal() as db:
        r = improve(db, dataset_id="mds_9ffdb6f7019e438b", exit=DollarExit(e["stop_usd"], e["target_usd"], e["time_bars"]),
                    spec=_spec(c).model_dump(mode="json"))
    out[c["id"]] = r
    s = r["summary"]
    print(f"== {c['id']}: {r['trials']} versions, {r['seconds']}s | walk-forward {s['stitched_oos']} | {s['positive_test_years']}/{s['test_years']} yrs + | survived {s['survived']}", flush=True)
    for line in r["report"][1:3]:
        print("   ", line[:300], flush=True)
json.dump(out, open(os.path.join(HERE, "u2_improve_all.json"), "w"), indent=1, default=str)
print("DONE")
