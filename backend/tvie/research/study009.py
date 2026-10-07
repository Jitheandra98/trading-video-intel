"""Study 009 — owner's reel playbook. Protocol: docs/studies/STUDY_009_PROTOCOL.md."""
from __future__ import annotations

import numpy as np
import pandas as pd

from tvie.backtest.stats import bootstrap_mean_ci
from tvie.detectors.core import atr as atr_fn
from tvie.models.owner_scripts import _pivots

COST = 0.40
USD = 10.0
DEV_END, VAL_END = pd.Timestamp("2021-01-01", tz="UTC"), pd.Timestamp("2023-07-01", tz="UTC")


def _sim(o, h, l, c, d, fill_bar, entry, stop, tgt, last_bar, limit_fill):
    for j in range(fill_bar, last_bar + 1):
        hs = l[j] <= stop if d == 1 else h[j] >= stop
        ht = (h[j] >= tgt if d == 1 else l[j] <= tgt) and not (limit_fill and j == fill_bar)
        if hs:
            px = (min(o[j], stop) if d == 1 else max(o[j], stop)) if j > fill_bar else stop
            return j, px, "STOP"
        if ht:
            return j, tgt, "TARGET"
    return last_bar, c[last_bar], "TIME"


def model_f(df: pd.DataFrame, piv=3, bos_win=20, fill_win=20, horizon=48, dest_atr=8.0) -> pd.DataFrame:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    a = atr_fn(df, 14)
    ph, pl = _pivots(h, l, piv)
    n = len(c)
    rows = []
    for d in (1, -1):
        # in "long" orientation: sweep a swing LOW, BOS above a swing HIGH; short mirrors
        lo_piv, hi_piv = (pl, ph) if d == 1 else (ph, pl)
        last_lo = last_hi = np.nan
        hist_hi: list[tuple[float, int]] = []          # confirmed opposite swings (targets)
        busy = -1
        j = 0
        while j < n - 1:
            if not np.isnan(lo_piv[j]):
                last_lo = lo_piv[j]
            if not np.isnan(hi_piv[j]):
                last_hi = hi_piv[j]
                hist_hi.append((hi_piv[j], j))
            swept = (not np.isnan(last_lo) and j > busy and np.isfinite(a[j]) and
                     ((d == 1 and l[j] < last_lo < c[j]) or (d == -1 and h[j] > last_lo > c[j])))
            if not swept:
                j += 1
                continue
            s, ext = j, (l[j] if d == 1 else h[j])
            prior_targets = [v for v, b in hist_hi if b < s]
            k_bos = None
            for k in range(s + 1, min(n - 1, s + bos_win + 1)):
                if not np.isnan(hi_piv[k]):
                    last_hi = hi_piv[k]
                ext = min(ext, l[k]) if d == 1 else max(ext, h[k])
                if not np.isnan(last_hi) and ((d == 1 and c[k] > last_hi) or (d == -1 and c[k] < last_hi)):
                    k_bos = k
                    break
            if k_bos is None:
                j += 1
                continue
            rng_hi = h[s:k_bos + 1].max() if d == 1 else l[s:k_bos + 1].min()
            entry = ext + 0.5 * (rng_hi - ext)
            stop = ext - d * 0.1 * a[k_bos]
            cands = [v for v in prior_targets if (d == 1 and rng_hi < v <= rng_hi + dest_atr * a[k_bos]) or
                     (d == -1 and rng_hi - dest_atr * a[k_bos] <= v < rng_hi)]
            tgt = (min(cands) if d == 1 else max(cands)) if cands else rng_hi
            filled = None
            for m in range(k_bos + 1, min(n - 1, k_bos + fill_win + 1)):
                if (d == 1 and l[m] < ext) or (d == -1 and h[m] > ext):
                    break
                if (d == 1 and l[m] <= entry) or (d == -1 and h[m] >= entry):
                    filled = m
                    break
            if filled is None:
                j = k_bos + 1
                continue
            px = min(o[filled], entry) if d == 1 else max(o[filled], entry)
            risk = (px - stop) * d
            if risk <= 0 or (tgt - px) * d <= 0:
                j = filled + 1
                continue
            xb, xp, out = _sim(o, h, l, c, d, filled, px, stop, tgt, min(n - 1, filled + horizon), True)
            pts = (xp - px) * d - COST
            rows.append({"t": df.index[s], "x": df.index[xb], "dir": d, "r": pts / risk, "pts": pts, "outcome": out,
                         "tgt_r": (tgt - px) * d / risk})
            busy = xb
            j = xb + 1
    return pd.DataFrame(rows).sort_values("t").reset_index(drop=True) if rows else pd.DataFrame()


def model_v(m1: pd.DataFrame, bin_pts=0.5) -> pd.DataFrame:
    """Previous-day POC (time-at-price proxy) rejection, NY 08:30-12:00 ET on 5m bars."""
    et = m1.index.tz_convert("America/New_York")
    tday = (et.tz_localize(None) + pd.Timedelta(hours=6)).normalize()
    prof = {}
    for d, g in m1.groupby(tday):
        b = np.round(g.close.to_numpy() / bin_pts) * bin_pts
        vals, cnt = np.unique(b, return_counts=True)
        i = int(cnt.argmax())
        lo = hi = i
        tot, acc = cnt.sum(), cnt[i]
        while acc < 0.7 * tot:
            up = cnt[hi + 1] if hi + 1 < len(cnt) else -1
            dn = cnt[lo - 1] if lo - 1 >= 0 else -1
            if up >= dn:
                hi += 1
                acc += up
            else:
                lo -= 1
                acc += dn
        prof[d] = (vals[i], vals[lo], vals[hi])
    days = sorted(prof)
    prev = {days[k]: prof[days[k - 1]] for k in range(1, len(days))}
    f5 = m1.resample("5min").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    a = atr_fn(f5, 14)
    e5 = f5.index.tz_convert("America/New_York")
    hr = (e5.hour + e5.minute / 60).to_numpy()
    td = (e5.tz_localize(None) + pd.Timedelta(hours=6)).normalize()
    o, h, l, c = (f5[k].to_numpy() for k in ("open", "high", "low", "close"))
    rows = []
    starts = np.r_[0, np.flatnonzero(td[1:] != td[:-1]) + 1]
    for si, s0 in enumerate(starts):
        s1 = starts[si + 1] if si + 1 < len(starts) else len(c)
        key = td[s0]
        if key not in prev:
            continue
        poc, val, vah = prev[key]
        idx = [j for j in range(s0, s1) if 8.5 <= hr[j] < 12.0]
        stop_bar = max([j for j in range(s0, s1) if hr[j] < 16.0], default=None)
        for j in idx:
            if j == 0 or not (l[j] <= poc <= h[j]):
                continue
            from_above = c[j - 1] > poc
            rej = (from_above and c[j] > poc) or ((not from_above) and c[j] < poc)
            if rej and np.isfinite(a[j]) and j + 1 < len(c) and stop_bar and j + 1 <= stop_bar:
                d = 1 if from_above else -1
                e = o[j + 1]
                stop = (l[j] - 0.25 * a[j]) if d == 1 else (h[j] + 0.25 * a[j])
                risk = (e - stop) * d
                if risk > 0:
                    tgt = vah if d == 1 else val
                    if (tgt - e) * d < risk:
                        tgt = e + d * 1.5 * risk
                    xb, xp, out = _sim(o, h, l, c, d, j + 1, e, stop, tgt, stop_bar, False)
                    pts = (xp - e) * d - COST
                    rows.append({"t": f5.index[j], "x": f5.index[xb], "dir": d, "r": pts / risk, "pts": pts, "outcome": out})
            break                                     # first touch only
    return pd.DataFrame(rows)


def summary(tr: pd.DataFrame, lo=None, hi=None) -> dict:
    if tr.empty:
        return {"n": 0}
    x = tr
    if lo is not None:
        x = x[x.t >= lo]
    if hi is not None:
        x = x[x.x < hi]
    if x.empty:
        return {"n": 0}
    ci = bootstrap_mean_ci(x.r.to_numpy(), iters=1000) if len(x) >= 10 else {"low": None, "high": None}
    return {"n": int(len(x)), "mean_r": round(float(x.r.mean()), 3), "ci_low": ci["low"], "ci_high": ci["high"],
            "win": round(float((x.pts > 0).mean()), 3), "usd_per_trade": round(float(x.pts.mean() * USD), 2),
            "net_usd": round(float(x.pts.sum() * USD), 0), "long_r": round(float(x[x.dir == 1].r.mean()), 3) if (x.dir == 1).any() else None,
            "short_r": round(float(x[x.dir == -1].r.mean()), 3) if (x.dir == -1).any() else None}
