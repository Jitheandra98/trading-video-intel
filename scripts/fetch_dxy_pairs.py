"""Download the six DXY component pairs (HistData 1m, 2016-2026) and build a 1-minute DXY series.
DXY = 50.14348112 * EURUSD^-0.576 * USDJPY^0.136 * GBPUSD^-0.119 * USDCAD^0.091 * USDSEK^0.042 * USDCHF^0.036 (ICE formula).
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from tvie.market.sources import fetch_histdata  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "data" / "raw" / "histdata"
W = {"eurusd": -0.576, "usdjpy": 0.136, "gbpusd": -0.119, "usdcad": 0.091, "usdsek": 0.042, "usdchf": 0.036}
closes = {}
for pair in W:
    f = OUT / f"{pair}_1m_2016_2026.pkl"
    if f.exists():
        df = pd.read_pickle(f)
    else:
        df = fetch_histdata(pair, 2016, 2026, pause=3.0)
        df.to_pickle(f)
    print(pair, len(df), df.index[0], df.index[-1], "failures", df.attrs.get("failures", [])[:2], flush=True)
    closes[pair] = df
idx = closes["eurusd"].index
for p in W:
    idx = idx.union(closes[p].index)
logd = np.log(50.14348112)
parts = {}
for p, w in W.items():
    df = closes[p].reindex(idx).ffill()
    parts[p] = df
dxy = pd.DataFrame(index=idx)
for col in ("open", "high", "low", "close"):
    acc = np.full(len(idx), logd)
    for p, w in W.items():
        # high/low of DXY: inverted pairs contribute their low to DXY's high
        src = col if col in ("open", "close") else (col if w > 0 else ("low" if col == "high" else "high"))
        acc = acc + w * np.log(parts[p][src].to_numpy())
    dxy[col] = np.exp(acc)
dxy["volume"] = 0.0
dxy = dxy.dropna()
dxy.to_pickle(OUT / "dxy_synthetic_1m_2016_2026.pkl")
print("DXY", len(dxy), dxy.index[0], dxy.index[-1], dxy.close.iloc[-1], "DXY-DONE", flush=True)
