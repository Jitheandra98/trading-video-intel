"""U4 — the candidate pipeline and the paper scorecard. Research only: nothing here can place an order.

Pipeline stages, each with a pass bar WRITTEN BEFORE the test runs (rules/candidates.json holds the evidence):
  idea → tested → tuned → walk_forward → beats_random → holdout → paper

Paper scorecard:
  scan()   pulls recent gold bars from Yahoo (GC=F, read-only), finds each candidate's signals, and LOGS every new
           signal with the wall-clock time it was logged and its planned stop / target / time stop. A signal first
           seen more than LATE_MIN minutes after its entry is logged as "late" and never counted (no hindsight).
  settle() walks each open signal forward on 1-minute (else 5-minute) bars and records the outcome.
  card()   counted trades vs the backtest expectation; raises a drift flag when the live average falls outside the
           95 % band the backtest predicts for that many trades.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tvie.config import get_settings
from tvie.hypotheses.spec import HypothesisSpec

STAGES = ["idea", "tested", "tuned", "walk_forward", "beats_random", "holdout", "paper"]
BARS = {
    "tested": "Run on 2012–2020 and 2021–Jun 2023 gold 15m with real costs; at least 30 / 15 trades.",
    "tuned": "'Improve this rule' run; the change kept must improve BOTH periods.",
    "walk_forward": "Stitched blind years: avg $/trade > 0, PF ≥ 1.1, at least 60 % of test years positive.",
    "beats_random": "Beats ≥ 95 % of 200 random-time entry sets (same exit) in BOTH periods, after counting tries.",
    "holdout": "One run on Jul 2023 → latest data, settings frozen beforehand; avg $/trade > 0 and PF ≥ 1.1.",
    "paper": "≥ 30 live paper signals logged before their outcome; live avg inside the backtest's 95 % band.",
}
LATE_MIN = 30
REGISTRY = Path(__file__).resolve().parents[3] / "rules" / "candidates.json"


def registry() -> dict[str, Any]:
    if REGISTRY.exists():
        return json.loads(REGISTRY.read_text())
    return {"candidates": []}


def _paper_dir() -> Path:
    p = get_settings().path("paper")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _log_path(cid: str) -> Path:
    return _paper_dir() / f"{cid}.jsonl"


def _read(cid: str) -> list[dict]:
    p = _log_path(cid)
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def _write(cid: str, rows: list[dict]) -> None:
    _log_path(cid).write_text("".join(json.dumps(r) + "\n" for r in rows))


def _spec(c: dict) -> HypothesisSpec:
    s = json.loads((REGISTRY.parent / c["rule_file"]).read_text())
    for k in ("source_exit", "unused_values", "spec_version", "entry_tf"):
        s.pop(k, None)
    if c.get("timing"):
        s["entry"]["timing"] = c["timing"]
    return HypothesisSpec.model_validate(s)


def _recent() -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """15m bars (from Yahoo 5m, ~60 days) and 1m bars (~7 days) for gold futures. Read-only."""
    from tvie.market.sources import fetch_yahoo
    from tvie.market.store import resample

    m5 = fetch_yahoo("GC=F", "5m")
    try:
        m1 = fetch_yahoo("GC=F", "1m")
    except Exception:  # noqa: BLE001 - 1m is a bonus
        m1 = None
    return resample(m5, "15min"), m1


def scan(now: datetime | None = None) -> dict[str, Any]:
    from tvie.detectors.core import compute_features
    from tvie.lab.dollar import Exec, signals

    now = now or datetime.now(timezone.utc)
    reg = registry()
    live = [c for c in reg["candidates"] if c.get("stage") == "paper"]
    if not live:
        return {"scanned": 0, "note": "no candidate has reached the paper stage yet (holdout test comes first)"}
    df, m1 = _recent()
    fs = compute_features(df)
    X = Exec.from_df(m1) if m1 is not None else None
    out = {}
    for c in live:
        spec = _spec(c)
        tr = signals(df, fs, spec, execution=X if spec.entry.timing != "close" else None)
        rows = _read(c["id"])
        seen = {r["entry_ns"] for r in rows}
        start = pd.Timestamp(c.get("paper_start", now.isoformat())).value
        added = 0
        for i in range(len(tr)):
            ens = int(tr.t_entry[i])
            if ens < start or ens in seen:
                continue
            late = (now.timestamp() * 1e9 - ens) / 6e10 > LATE_MIN
            rows.append({"entry_ns": ens, "entry_time": pd.Timestamp(ens, tz="UTC").isoformat(), "direction": int(tr.d[i]),
                         "entry": float(tr.ep[i]), "stop_usd": c["exit"]["stop_usd"], "target_usd": c["exit"]["target_usd"],
                         "time_bars": c["exit"]["time_bars"], "logged_at": now.isoformat(),
                         "status": "late" if late else "open", "counted": not late})
            added += 1
        _write(c["id"], rows)
        out[c["id"]] = {"new": added, "total": len(rows)}
    return {"scanned": len(live), "per_candidate": out}


def settle(now: datetime | None = None) -> dict[str, Any]:
    from tvie.market.sources import fetch_yahoo

    reg = registry()
    try:
        bars = fetch_yahoo("GC=F", "1m")
        step_min = 1
    except Exception:  # noqa: BLE001
        bars = fetch_yahoo("GC=F", "5m")
        step_min = 5
    ns = bars.index.as_unit("ns").asi8
    h, l, c = (bars[k].to_numpy(float) for k in ("high", "low", "close"))
    res = {}
    for cand in reg["candidates"]:
        rows = _read(cand["id"])
        done = 0
        for r in rows:
            if r["status"] != "open":
                continue
            j0 = int(np.searchsorted(ns, r["entry_ns"]))
            W = int(r["time_bars"] * 15 / step_min)
            if j0 >= len(ns):
                continue
            seg = slice(j0, min(len(ns), j0 + W + 1))
            d, ep = r["direction"], r["entry"]
            S, G = r["stop_usd"] / 10.0, (r["target_usd"] or 1e9) / 10.0
            adv = (ep - l[seg]) if d == 1 else (h[seg] - ep)
            fav = (h[seg] - ep) if d == 1 else (ep - l[seg])
            js = np.flatnonzero(adv >= S)
            jt = np.flatnonzero(fav >= G)
            a, b = (js[0] if len(js) else 10**9), (jt[0] if len(jt) else 10**9)
            if a <= b and a < 10**9:
                pts, why = -S, "stop"
            elif b < 10**9:
                pts, why = G, "target"
            elif seg.stop - seg.start >= W + 1:
                pts, why = (c[seg][-1] - ep) * d, "time"
            else:
                continue                                         # still running
            r.update(status="closed", outcome=why, net_usd=round(pts * 10.0 - 3.5, 2))
            done += 1
        _write(cand["id"], rows)
        res[cand["id"]] = done
    return {"settled": res}


def card(c: dict) -> dict[str, Any]:
    rows = _read(c["id"])
    counted = [r for r in rows if r.get("counted") and r["status"] == "closed"]
    net = np.array([r["net_usd"] for r in counted], float)
    exp = c.get("expect") or {}
    out = {"logged": len(rows), "late_not_counted": sum(1 for r in rows if r["status"] == "late"),
           "open": sum(1 for r in rows if r["status"] == "open"), "counted": len(net)}
    if len(net):
        w, lo = net[net > 0].sum(), -net[net < 0].sum()
        out.update(win=round(float((net > 0).mean()), 3), pf=round(float(w / lo), 2) if lo > 0 else None,
                   avg=round(float(net.mean()), 2), net=round(float(net.sum()), 2))
        if exp.get("avg") is not None and exp.get("sd"):
            band = 1.96 * exp["sd"] / math.sqrt(len(net))
            out["expected_band"] = [round(exp["avg"] - band, 2), round(exp["avg"] + band, 2)]
            out["drift"] = bool(len(net) >= 10 and not (exp["avg"] - band <= net.mean() <= exp["avg"] + band))
    return out


def pipeline() -> dict[str, Any]:
    reg = registry()
    return {"stages": STAGES, "bars": BARS,
            "candidates": [{**c, "paper": card(c) if c.get("stage") == "paper" else None} for c in reg["candidates"]]}
