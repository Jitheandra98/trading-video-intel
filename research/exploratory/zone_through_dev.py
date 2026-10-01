"""EXPLORATORY (DEVELOP 2012-2020 only): how often do 4H FVG zones react vs get traded through,
and what follows a trade-through? Descriptive; not a test. Run: python ../research/exploratory/zone_through_dev.py"""
import numpy as np, pandas as pd
from tvie.research.study002 import load, DEVELOP_END
from tvie.detectors.core import atr as atr_fn, fvgs
from tvie.market.store import resample

df = load("1h")[0] if isinstance(load("1h"), tuple) else load("1h")
df = df[df.index < DEVELOP_END]
h4 = resample(df, "4h"); a4 = atr_fn(h4, 14); z4 = fvgs(h4, a4, 0.0)
ema = h4.close.ewm(span=100, adjust=False, min_periods=100).mean().to_numpy()
trend = np.zeros(len(h4), int); s = ema[10:] - ema[:-10]; ok = np.isfinite(s); trend[10:][ok] = np.sign(s[ok]).astype(int)
h4c = (h4.index + pd.Timedelta(hours=4)).to_numpy(); bo = df.index.to_numpy()
kat = np.searchsorted(h4c, bo, side="right") - 1
o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close")); a = atr_fn(df, 14)
avail = sorted(((h4c[e.known_bar], i, e) for i, e in enumerate(z4)), key=lambda x: x[0])
H, MOVE = 48, 2.0
rows, live, zi = [], [], 0
for j in range(7, len(df) - H - 1):
    while zi < len(avail) and avail[zi][0] <= bo[j]:
        e = avail[zi][2]; live.append(dict(d=1 if e.direction == "bullish" else -1, top=e.attrs["top"], bot=e.attrs["bottom"], arr=0, born=j)); zi += 1
    nxt = []
    for z in live:
        d = z["d"]
        if (d == 1 and c[j] < z["bot"]) or (d == -1 and c[j] > z["top"]): continue
        arrived = (d == 1 and l[j] <= z["top"] < l[j-1]) or (d == -1 and h[j] >= z["bot"] > h[j-1])
        if arrived and np.isfinite(a[j]):
            z["arr"] += 1
            near, far = (z["top"], z["bot"]) if d == 1 else (z["bot"], z["top"])
            react_lvl = near + d * MOVE * a[j]
            res, m = "none", None
            for k in range(j, j + H):
                if (d == 1 and c[k] < far) or (d == -1 and c[k] > far): res, m = "through", k; break
                if (d == 1 and h[k] >= react_lvl) or (d == -1 and l[k] <= react_lvl): res = "react"; break
            cont = None
            if res == "through":   # after body close through: continue 2 ATR further vs close back beyond near edge
                tgt = c[m] - d * MOVE * a[m]; cont = "none"
                for k in range(m + 1, min(m + 1 + H, len(df))):
                    if (d == 1 and l[k] <= tgt) or (d == -1 and h[k] >= tgt): cont = "continued"; break
                    if (d == 1 and c[k] > near) or (d == -1 and c[k] < near): cont = "reclaimed"; break
            tr = trend[kat[j]] if kat[j] >= 0 else 0
            rows.append(dict(t=df.index[j], dir=d, arr=z["arr"], with_trend=int(tr == d), against=int(tr == -d),
                             approach=d * (c[j-1] - c[j-7]) / a[j] * -1, size=(z["top"] - z["bot"]) / a[j],
                             age=j - z["born"], res=res, cont=cont))
        if z["arr"] < 3: nxt.append(z)
    live = nxt
r = pd.DataFrame(rows)
r.to_csv("../research/exploratory/zone_through_dev.csv", index=False)
print("arrivals", len(r)); print(r.res.value_counts(normalize=True).round(3))
r["fast"] = pd.qcut(r.approach, 3, labels=["slow", "mid", "fast"])
for col in ["with_trend", "against", "arr", "fast"]:
    print(pd.crosstab(r[col], r.res, normalize="index").round(3).assign(n=r[col].value_counts()))
t = r[r.res == "through"]
print("after trade-through:"); print(t.cont.value_counts(normalize=True).round(3))
print(pd.crosstab(t.against, t.cont, normalize="index").round(3))
