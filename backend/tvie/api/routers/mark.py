"""U6 — "Mark it": the owner teaches the engine what he sees.

He picks a replay day, clicks a candle and says/types what he sees ("now", "watch", "no", "trap below", "heavy" …).
Each mark is stored with the exact candle and the MEASURED market state at that moment (speed vs the slot's normal,
body, wicks, close position, feeling). The engine then shows what each of his words looks like in numbers, and —
once there are enough "now" marks — trains a small model to predict HIS "now" calls and tests it on days it never saw.
Days on/after 2023-07-01 (the holdout) are blocked so the locked data stays unseen.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from tvie.config import get_settings

router = APIRouter(prefix="/api/mark", tags=["mark"])
HOLDOUT = pd.Timestamp("2023-07-01", tz="UTC")
FEATS = ["speed", "bfrac", "pos", "up_w", "dn_w", "span6", "streak_up", "streak_dn", "flips", "overlap"]
_CACHE: dict[str, pd.DataFrame] = {}


def _store():
    return get_settings().path("marks") / "marks.jsonl"


def _marks() -> list[dict]:
    p = _store()
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def _measured(tf: str) -> pd.DataFrame:
    """Gold candles before the holdout with the feel measurements (cached per timeframe)."""
    if tf not in _CACHE:
        from tvie.detectors.feel import feel, measure
        from tvie.market import lake

        df = lake.load("XAUUSD", tf)
        df = df[df.index < HOLDOUT]
        _CACHE[tf] = feel(measure(df))
    return _CACHE[tf]


def _day_slice(m: pd.DataFrame, date: str) -> pd.DataFrame:
    """NY trading day = 18:00 the previous evening → 17:00 on `date`."""
    d = pd.Timestamp(date)
    start = pd.Timestamp(d - pd.Timedelta(days=1), tz="America/New_York") + pd.Timedelta(hours=18)
    end = pd.Timestamp(d, tz="America/New_York") + pd.Timedelta(hours=17)
    return m[(m.index >= start.tz_convert("UTC")) & (m.index < end.tz_convert("UTC"))]


@router.get("/day")
def day(date: str, tf: str = "5m"):
    if pd.Timestamp(date, tz="UTC") >= HOLDOUT:
        raise HTTPException(400, "that day is in the locked holdout (Jul 2023 →); pick an earlier day")
    m = _day_slice(_measured(tf), date)
    if m.empty:
        raise HTTPException(404, "no gold data for that day (weekend or holiday?)")
    marks = [x for x in _marks() if x["date"] == date and x["tf"] == tf]
    return {"date": date, "tf": tf, "marks": marks,
            "candles": [{"t": int(i.value // 10**6), "o": r.o, "h": r.h, "l": r.l, "c": r.c, "feel": r.feel,
                         "speed": None if not np.isfinite(r.speed) else round(float(r.speed), 2)}
                        for i, r in m.iterrows()]}


class MarkIn(BaseModel):
    date: str
    tf: str = "5m"
    t: int                 # candle open time, ms since epoch (UTC)
    word: str
    note: str = ""


@router.post("")
def add(req: MarkIn):
    if pd.Timestamp(req.date, tz="UTC") >= HOLDOUT:
        raise HTTPException(400, "holdout day")
    m = _measured(req.tf)
    ts = pd.Timestamp(req.t, unit="ms", tz="UTC")
    if ts not in m.index:
        raise HTTPException(400, "unknown candle")
    r = m.loc[ts]
    state = {k: (None if not np.isfinite(float(r[k])) else round(float(r[k]), 3)) for k in FEATS}
    rec = {"date": req.date, "tf": req.tf, "t": req.t, "time_utc": ts.isoformat(),
           "time_ny": ts.tz_convert("America/New_York").strftime("%Y-%m-%d %H:%M"), "word": req.word.strip().lower(),
           "note": req.note, "feel": r["feel"], "state": state, "logged_at": datetime.now(timezone.utc).isoformat()}
    with _store().open("a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


@router.delete("")
def remove(date: str, t: int, word: str):
    keep = [x for x in _marks() if not (x["date"] == date and x["t"] == t and x["word"] == word)]
    _store().write_text("".join(json.dumps(x) + "\n" for x in keep))
    return {"ok": True}


@router.get("/summary")
def summary():
    """What each of his words looks like in numbers, and how often it coincides with each measured feeling."""
    ms = _marks()
    by: dict[str, list[dict]] = {}
    for x in ms:
        by.setdefault(x["word"], []).append(x)
    words = []
    for w, xs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        st = pd.DataFrame([x["state"] for x in xs]).astype(float)
        feels = pd.Series([x["feel"] or "(none)" for x in xs]).value_counts()
        words.append({"word": w, "n": len(xs), "days": len({x["date"] for x in xs}),
                      "median_state": {k: (None if pd.isna(v) else round(float(v), 2)) for k, v in st.median().items()},
                      "feels": {k: int(v) for k, v in feels.head(5).items()}})
    return {"marks": len(ms), "days": len({x["date"] for x in ms}), "words": words, "model": _model(ms)}


def _model(ms: list[dict], word: str = "now", min_marks: int = 40, min_days: int = 5) -> dict[str, Any]:
    """Predict his 'now' candles from the measured state; tested leave-days-out (each day predicted by a model that
    never saw that day). Needs enough marks first."""
    pos = [x for x in ms if x["word"] == word]
    days = sorted({x["date"] for x in pos})
    if len(pos) < min_marks or len(days) < min_days:
        return {"ready": False, "need": f"{max(0, min_marks - len(pos))} more '{word}' marks over at least {min_days} days "
                                         f"(now {len(pos)} marks on {len(days)} days)"}
    from sklearn.linear_model import LogisticRegression

    tf = pos[0]["tf"]
    m = _measured(tf)
    rows, ys, ds = [], [], []
    marked = {(x["date"], x["t"]) for x in pos}
    for d in days:
        sl = _day_slice(m, d)
        X = sl[FEATS].astype(float)
        ok = np.isfinite(X).all(axis=1).to_numpy()
        for (ts, r), good in zip(X.iterrows(), ok):
            if not good:
                continue
            rows.append(r.to_numpy())
            ys.append(int((d, int(ts.value // 10**6)) in marked))
            ds.append(d)
    X, y, dd = np.array(rows), np.array(ys), np.array(ds)
    hits = calls = marks_total = 0
    for d in days:
        tr, te = dd != d, dd == d
        if y[tr].sum() < 5:
            continue
        clf = LogisticRegression(max_iter=500, class_weight="balanced").fit(X[tr], y[tr])
        p = clf.predict_proba(X[te])[:, 1]
        k = max(1, int(y[te].sum()))
        top = np.argsort(-p)[:k]                                   # the model's k most likely 'now' candles that day
        yt = y[te]
        near = np.zeros(len(yt), bool)
        for j in np.flatnonzero(yt):                               # within 1 candle of his mark counts as agreeing
            near[max(0, j - 1):j + 2] = True
        hits += int(near[top].sum())
        calls += len(top)
        marks_total += int(yt.sum())
    base = marks_total / max(len(y), 1) * 3
    return {"ready": True, "word": word, "days_tested": len(days), "agreement": round(hits / max(calls, 1), 3),
            "chance": round(min(1.0, base), 3),
            "note": "agreement = share of the model's calls that land within 1 candle of your mark, on days it never saw"}
