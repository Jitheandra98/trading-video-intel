"""Study 005 — every extracted rule, incl. previously blocked concepts. Protocol: docs/studies/STUDY_005_PROTOCOL.md."""
from __future__ import annotations

import copy
import hashlib
import json
import time

import numpy as np
import pandas as pd
from sqlalchemy import select

from tvie.backtest.engine import run_spec
from tvie.backtest.stats import benjamini_hochberg
from tvie.config import PROJECT_ROOT
from tvie.db.models import Setup, Video
from tvie.db.session import SessionLocal
from tvie.hypotheses.generator import operationalize_full
from tvie.hypotheses.spec import HypothesisSpec
from tvie.log import get_logger
from tvie.research.study002 import (COST, HTF_MULT, MIN_N, VALIDATE_END, dev_val_row, load, stats,
                                    trades_from_occ)

log = get_logger("tvie.study005")
OUT = PROJECT_ROOT / "docs" / "studies" / "study_005"


def universe() -> dict[str, dict]:
    """description -> {spec, cls, sources:{kind: n}, setups: n}. De-duplicated by compiled spec."""
    out: dict[str, dict] = {}
    with SessionLocal() as db:
        kinds = {v.id: (v.meta or {}).get("kind", "video") for v in db.scalars(select(Video))}
        for s in db.scalars(select(Setup).where(Setup.review_status != "HUMAN_REJECTED")):
            base = s.setup or {}
            variants = []
            if base.get("direction") in ("long", "short"):
                variants.append((base, "defined"))
            else:
                for d in ("long", "short"):
                    variants.append(({**copy.deepcopy(base), "direction": d}, "mirrored"))
            for setup, cls in variants:
                r = operationalize_full(setup)
                spec, c = (r.faithful, cls) if r.faithful is not None else (r.approx, "approx")
                if spec is None:
                    continue
                key = spec.describe()
                rec = out.setdefault(key, {"spec": spec, "cls": c, "sources": {}, "setups": 0,
                                           "assumptions": r.assumptions, "approximations": r.approximations})
                if c == "defined" or (c == "mirrored" and rec["cls"] == "approx"):
                    rec["cls"] = c                    # strongest class wins when the same rule arrives twice
                rec["setups"] += 1
                k = kinds.get(s.video_id, "video")
                rec["sources"][k] = rec["sources"].get(k, 0) + 1
    return out


def _for_tf(spec: HypothesisSpec, tf: str) -> HypothesisSpec:
    d = spec.model_dump()
    d["cost_points"] = COST
    for f in d["filters"]:
        if f["feature"] == "htf_trend":
            f["params"]["tf_mult"] = HTF_MULT[tf]
    return HypothesisSpec.model_validate(d)


def screen() -> pd.DataFrame:
    OUT.mkdir(parents=True, exist_ok=True)
    uni = universe()
    log.info("study5.universe", rules=len(uni), by_class={c: sum(1 for u in uni.values() if u["cls"] == c)
                                                          for c in ("defined", "mirrored", "approx")})
    rows, t0 = [], time.time()
    for tf in ("5m", "15m", "1h"):
        df, fs = load(tf)
        for i, (desc, u) in enumerate(uni.items()):
            spec = _for_tf(u["spec"], tf)
            try:
                row = dev_val_row(trades_from_occ(run_spec(df, spec, fs).occurrences, df.index))
            except Exception as exc:  # noqa: BLE001 - a broken rule is recorded, not hidden
                row = {"error": repr(exc)}
            rows.append({"tf": tf, "cls": u["cls"], "desc": desc, "setups": u["setups"],
                         "sources": json.dumps(u["sources"]), "spec": json.dumps(u["spec"].model_dump()), **row})
            if (i + 1) % 50 == 0:
                log.info("study5.screen", tf=tf, done=i + 1, of=len(uni), elapsed_min=round((time.time() - t0) / 60, 1))
    res = pd.DataFrame(rows)
    res["dev_q"] = benjamini_hochberg(res["dev_p"].fillna(1.0).tolist())
    res.to_csv(OUT / "screen_all.csv", index=False)
    return res


def select_finalists(res: pd.DataFrame):
    mins = res.tf.map(lambda t: MIN_N[t][0])
    dev_ok = res[(res.dev_n >= mins) & (res.dev_exp >= 0.05) & (res.dev_ci_low > 0) & (res.dev_sub_pos >= 2)].copy()
    v = dev_ok.tf.map(lambda t: MIN_N[t][1])
    val_ok = dev_ok[(dev_ok.val_n >= v) & (dev_ok.val_exp > 0)].copy()
    val_ok["robust"] = np.minimum(val_ok.dev_exp, val_ok.val_exp)
    fin = val_ok.sort_values("robust", ascending=False).head(10)
    if len(fin):
        payload = {"frozen_at": pd.Timestamp.now(tz="UTC").isoformat(),
                   "finalists": fin[["tf", "cls", "desc", "spec"]].to_dict("records")}
        payload["sha256"] = hashlib.sha256(json.dumps(payload["finalists"]).encode()).hexdigest()
        (OUT / "finalists_FROZEN.json").write_text(json.dumps(payload, indent=2))
    return dev_ok, val_ok, fin


def holdout() -> list[dict]:
    frozen = json.loads((OUT / "finalists_FROZEN.json").read_text())
    assert hashlib.sha256(json.dumps(frozen["finalists"]).encode()).hexdigest() == frozen["sha256"]
    out = []
    for f in frozen["finalists"]:
        df, fs = load(f["tf"])
        rec = {k: f[k] for k in ("tf", "cls", "desc")}
        for cost in (0.25, 0.40):
            d = json.loads(f["spec"])
            d["cost_points"] = cost
            for flt in d["filters"]:
                if flt["feature"] == "htf_trend":
                    flt["params"]["tf_mult"] = HTF_MULT[f["tf"]]
            tr = trades_from_occ(run_spec(df, HypothesisSpec.model_validate(d), fs).occurrences, df.index)
            rec[f"cost_{cost}"] = stats(tr[tr.t >= VALIDATE_END].r.to_numpy(), 2000)
        out.append(rec)
    from scipy import stats as sps

    ps = []
    for r in out:
        s = r["cost_0.25"]
        ps.append(1.0 if not s["n"] or s["n"] < 3 else float(sps.norm.sf(s["exp"] / max((s["ci_high"] - s["ci_low"]) / 3.92, 1e-9))))
    for r, q in zip(out, benjamini_hochberg(ps)):
        s = r["cost_0.25"]
        r["bh_q"] = round(q, 4)
        r["forward_test_candidate"] = bool((s["exp"] or -1) > 0 and (s["ci_low"] or -1) > 0 and q < 0.10)
    (OUT / "holdout_results.json").write_text(json.dumps(out, indent=2))
    return out
