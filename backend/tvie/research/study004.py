"""Study 004 — trade-through zones: inversion retest. Protocol: docs/studies/STUDY_004_PROTOCOL.md."""
from __future__ import annotations

import hashlib
import itertools
import json

import numpy as np
import pandas as pd
from scipy import stats as sps

from tvie.backtest.engine import _simulate
from tvie.backtest.stats import benjamini_hochberg
from tvie.config import PROJECT_ROOT
from tvie.detectors.core import atr as atr_fn
from tvie.detectors.core import fvgs
from tvie.hypotheses.spec import HypothesisSpec
from tvie.log import get_logger
from tvie.market.store import resample
from tvie.research.study002 import DEVELOP_END, VALIDATE_END, load, stats

log = get_logger("tvie.study004")
OUT = PROJECT_ROOT / "docs" / "studies" / "study_004"
COST = 0.25
COMBOS = [("5m", "4h"), ("5m", "1h"), ("15m", "4h"), ("15m", "1h"), ("1h", "4h")]
ENTRIES = ("E1", "E2")
RS = (1.0, 2.0, 3.0)
TRENDS = ("any", "with")
MIN_N = {"5m": (150, 50), "15m": (150, 50), "1h": (100, 30)}
LIFE = pd.Timedelta(hours=120)
HORIZON = 48


def _trend_4h(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    h4 = resample(df, "4h")
    ema = h4["close"].ewm(span=100, adjust=False, min_periods=100).mean().to_numpy()
    trend = np.zeros(len(h4), dtype=int)
    slope = ema[10:] - ema[:-10]
    ok = np.isfinite(slope)
    trend[10:][ok] = np.sign(slope[ok]).astype(int)
    h4_close = (h4.index + pd.Timedelta(hours=4)).to_numpy()
    k_at = np.searchsorted(h4_close, df.index.to_numpy(), side="right") - 1
    return np.where(k_at >= 0, trend[np.maximum(k_at, 0)], 0), h4_close


def signals(df: pd.DataFrame, zone_tf: str) -> pd.DataFrame:
    """One row per inverted zone retest: bar index, direction (+1 long / -1 short), edge, stop, E2 confirmation."""
    zdf = resample(df, zone_tf)
    za = atr_fn(zdf, 14)
    zclose = (zdf.index + pd.Timedelta(zone_tf)).to_numpy()
    zones = sorted(((zclose[e.known_bar], e) for e in fvgs(zdf, za, 0.0)), key=lambda x: x[0])
    idx = df.index.to_numpy()
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    a = atr_fn(df, 14)
    trend, _ = _trend_4h(df)
    live, inv, rows, zi = [], [], [], 0
    for j in range(len(df) - 1):
        t = idx[j]
        while zi < len(zones) and zones[zi][0] <= t:
            e = zones[zi][1]
            live.append({"d": 1 if e.direction == "bullish" else -1, "top": e.attrs["top"], "bot": e.attrs["bottom"],
                         "exp": t + LIFE})
            zi += 1
        # retests of already-inverted zones (break happened on an earlier bar)
        keep = []
        for z in inv:
            if t > z["exp"]:
                continue
            d = z["d"]                       # trade direction (opposite of the original FVG)
            if (d == -1 and h[j] >= z["bot"]) or (d == 1 and l[j] <= z["top"]):
                edge = z["bot"] if d == -1 else z["top"]
                far = z["top"] if d == -1 else z["bot"]
                stop = far - d * 0.25 * a[j] if np.isfinite(a[j]) else np.nan
                confirm = (c[j] < z["bot"]) if d == -1 else (c[j] > z["top"])
                rows.append((j, d, edge, stop, bool(confirm), int(trend[j] == d), a[j]))
                continue                     # first retest only
            keep.append(z)
        inv = keep
        # breaks of live zones: execution bar closes beyond far edge
        keep = []
        for z in live:
            if t > z["exp"]:
                continue
            if (z["d"] == 1 and c[j] < z["bot"]) or (z["d"] == -1 and c[j] > z["top"]):
                inv.append({"d": -z["d"], "top": z["top"], "bot": z["bot"], "exp": t + LIFE})
                continue
            keep.append(z)
        live = keep
    return pd.DataFrame(rows, columns=["bar", "dir", "edge", "stop", "confirm", "with", "atr"])


def trades(df: pd.DataFrame, sig: pd.DataFrame, entry: str, r_mult: float, trend: str, cost: float = COST,
           random_dir: bool = False, seed: int = 7) -> pd.DataFrame:
    o = df["open"].to_numpy()
    idx = df.index
    spec = HypothesisSpec.model_validate({"direction": "long", "anchor": {"event": "sweep"}, "horizon_bars": HORIZON})
    rng = np.random.default_rng(seed)
    flips = rng.integers(0, 2, len(sig)) * 2 - 1
    rows, busy = [], -1
    for i, s in enumerate(sig.itertuples()):
        if trend == "with" and not s.with_:
            continue
        if not np.isfinite(s.stop) or s.bar <= busy:
            continue
        d = s.dir
        if entry == "E1":
            fb, px, limit = s.bar, (max(o[s.bar], s.edge) if d == -1 else min(o[s.bar], s.edge)), True
            if (d == -1 and px >= s.stop) or (d == 1 and px <= s.stop):
                continue
        else:
            if not s.confirm or s.bar + 1 >= len(df):
                continue
            fb, px, limit = s.bar + 1, o[s.bar + 1], False
        risk = (s.stop - px) if d == -1 else (px - s.stop)
        if risk < 0.2 * s.atr or risk <= 0:
            continue
        if random_dir:
            d = int(flips[i])
        stop = px + risk if d == -1 else px - risk
        tgt = px - r_mult * risk if d == -1 else px + r_mult * risk
        out, xb, r, _, _ = _simulate(df, spec, "short" if d == -1 else "long", fb, px, stop, tgt, limit)
        rows.append((idx[s.bar], idx[xb], d, r - cost / risk, out))
        busy = xb
    return pd.DataFrame(rows, columns=["t", "x", "dir", "r", "outcome"])


def _split(tr: pd.DataFrame):
    dev = tr[tr.x < DEVELOP_END]
    val = tr[(tr.t >= DEVELOP_END) & (tr.x < VALIDATE_END)]
    return dev, val


def screen() -> pd.DataFrame:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for tf, ztf in COMBOS:
        df = load(tf)[0]
        sig = signals(df, ztf).rename(columns={"with": "with_"})
        log.info("study4.signals", tf=tf, zone_tf=ztf, n=len(sig))
        for e, r, tr_ in itertools.product(ENTRIES, RS, TRENDS):
            dev, val = _split(trades(df, sig, e, r, tr_))
            bdev, bval = _split(trades(df, sig, e, r, tr_, random_dir=True))
            d, v = stats(dev.r.to_numpy()), stats(val.r.to_numpy())
            p = float(sps.ttest_1samp(dev.r, 0, alternative="greater").pvalue) if len(dev) > 2 else 1.0
            rows.append({"tf": tf, "zone_tf": ztf, "entry": e, "R": r, "trend": tr_,
                         **{f"dev_{k}": x for k, x in d.items()}, **{f"val_{k}": x for k, x in v.items()},
                         "dev_base": round(float(bdev.r.mean()), 4) if len(bdev) else None,
                         "val_base": round(float(bval.r.mean()), 4) if len(bval) else None, "dev_p": p})
    res = pd.DataFrame(rows)
    res["dev_q"] = benjamini_hochberg(res.dev_p.fillna(1).tolist())
    res.to_csv(OUT / "screen_all.csv", index=False)
    return res


def select_finalists(res: pd.DataFrame) -> pd.DataFrame:
    mn = res.tf.map(lambda t: MIN_N[t][0]); mv = res.tf.map(lambda t: MIN_N[t][1])
    ok = res[(res.dev_n >= mn) & (res.dev_exp > 0) & (res.dev_ci_low > 0) & (res.dev_exp > res.dev_base)
             & (res.val_n >= mv) & (res.val_exp > 0) & (res.val_exp > res.val_base)].copy()
    ok["robust"] = np.minimum(ok.dev_exp, ok.val_exp)
    fin = ok.sort_values("robust", ascending=False).head(3)
    if len(fin):
        keys = fin[["tf", "zone_tf", "entry", "R", "trend"]].to_dict("records")
        (OUT / "finalists_FROZEN.json").write_text(json.dumps({
            "frozen_at": pd.Timestamp.now(tz="UTC").isoformat(), "finalists": keys,
            "sha256": hashlib.sha256(json.dumps(keys, default=str).encode()).hexdigest()}, indent=2, default=str))
    return fin


def holdout() -> list[dict]:
    frozen = json.loads((OUT / "finalists_FROZEN.json").read_text())
    out = []
    for f in frozen["finalists"]:
        df = load(f["tf"])[0]
        sig = signals(df, f["zone_tf"]).rename(columns={"with": "with_"})
        rec = {**f}
        for cost in (0.25, 0.40):
            for rnd in (False, True):
                tr = trades(df, sig, f["entry"], f["R"], f["trend"], cost, random_dir=rnd)
                hold = tr[tr.t >= VALIDATE_END]
                rec[f"{'random' if rnd else 'sig'}_cost_{cost}"] = stats(hold.r.to_numpy(), 2000)
        s, s4, b = rec["sig_cost_0.25"], rec["sig_cost_0.4"], rec["random_cost_0.25"]
        rec["paper_trading_candidate"] = bool((s["exp"] or -1) > 0 and (s["ci_low"] or -1) > 0 and (s4["exp"] or -1) > 0
                                              and s["exp"] > (b["exp"] or 0))
        out.append(rec)
    (OUT / "holdout_results.json").write_text(json.dumps(out, indent=2, default=str))
    return out
