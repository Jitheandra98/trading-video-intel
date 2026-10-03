"""Study 007 A2 — final classification of every script + the combined paper-trading system.

run():  stage 1-2 over all signal files (DEVELOP 2025 → VALIDATE 2026, frozen) → stage 3 OOS 2016-2024 for frozen
finalists that have OOS signals → per-script classification → system = WORKING scripts merged, one position at a time,
daily loss stop -$250, evaluated on VALIDATE and OOS.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from tvie.config import PROJECT_ROOT
from tvie.research import study007_grid as G

SIG_OOS = PROJECT_ROOT / "data" / "tradingview" / "signals_oos"
OUT = G.OUT


def classify() -> pd.DataFrame:
    man = {m["file"].replace(".pine", ".json"): m for m in json.loads(G.MAN.read_text())}
    cand = G.stage1_2(final=True)
    frozen = json.loads((OUT / "grid_finalists_FROZEN.json").read_text())["finalists"]
    have = [f for f in frozen if (SIG_OOS / f["file"]).exists()]
    oos = G.stage3(have, SIG_OOS) if have else pd.DataFrame()
    oos.to_csv(OUT / "grid_oos_stage3.csv", index=False)
    grid = pd.read_csv(OUT / "grid_dev_all.csv")
    rows = []
    for fname, m in man.items():
        if not m.get("signals"):
            rows.append({"file": fname, "name": m["name"], "class": "NOT TESTABLE", "detail": "no buy/sell drawing in code"})
            continue
        sf = G.SIG / fname
        if not sf.exists():
            rows.append({"file": fname, "name": m["name"], "class": "PENDING", "detail": "PineTS run not finished"})
            continue
        g = grid[grid.file == fname]
        if len(g) and (g.stage == "NOT TESTABLE").all():
            rows.append({"file": fname, "name": m["name"], "class": "NOT TESTABLE", "detail": str(g.reason.iloc[0])[:120]})
            continue
        c = cand[cand.file == fname] if len(cand) else pd.DataFrame()
        best = g.sort_values("dev_net_usd", ascending=False).head(1) if len(g) else pd.DataFrame()
        bd = (f"best 2025 cell {best.cell.iloc[0]}: n={int(best.dev_n.iloc[0])} net ${best.dev_net_usd.iloc[0]:.0f} "
              f"win {best.dev_win.iloc[0]:.0%}") if len(best) and best.dev_n.notna().iloc[0] else ""
        if c.empty:
            rows.append({"file": fname, "name": m["name"], "class": "NOT WORKING", "failed_at": "DEVELOP 2025", "detail": bd})
            continue
        c = c.iloc[0]
        if not c.val_pass:
            rows.append({"file": fname, "name": m["name"], "class": "NOT WORKING", "failed_at": "VALIDATE 2026",
                         "cell": c.cell, "detail": f"2025 ${c.dev_net_usd:.0f} → 2026 ${c.get('val_net_usd', 0):.0f} (n={c.get('val_n', 0)})"})
            continue
        o = oos[oos.file == fname] if len(oos) else pd.DataFrame()
        if o.empty:
            rows.append({"file": fname, "name": m["name"], "class": "PROVISIONAL", "failed_at": "", "cell": c.cell,
                         "detail": f"passed 2025+2026; 2016-2024 run pending (2025 ${c.dev_net_usd:.0f}, 2026 ${c.val_net_usd:.0f})"})
            continue
        o = o.iloc[0]
        rows.append({"file": fname, "name": m["name"], "class": "WORKING" if o.oos_pass else "NOT WORKING",
                     "failed_at": "" if o.oos_pass else "OUT-OF-SAMPLE 2016-2024", "cell": c.cell,
                     "detail": f"2025 ${c.dev_net_usd:.0f} | 2026 ${c.val_net_usd:.0f} | 2016-24 ${o.oos_net_usd:.0f} "
                               f"(n={o.oos_n}, PF {o.oos_pf}, {o.oos_pos_years} yrs +)"})
    res = pd.DataFrame(rows)
    res.to_csv(OUT / "ALL_SCRIPTS_CLASSIFIED.csv", index=False)
    return res


def system(files_cells: list[tuple[str, tuple]], lo: str, hi: str, sig_dir, daily_stop: float = -250.0) -> tuple[dict, pd.DataFrame]:
    trades = []
    for fname, cell in files_cells:
        sigs, tf, _ = G.load_signals(sig_dir / fname)
        P = G.build_paths(sigs, tf)
        if P is None:
            continue
        _, tr = G.evaluate_cell(P, tuple(cell), lo, hi)
        if len(tr):
            trades.append(tr.assign(src=fname))
    if not trades:
        return {"n": 0}, pd.DataFrame()
    allt = pd.concat(trades, ignore_index=True).sort_values("entry_ms")
    keep, busy, day, day_pnl = [], -1, None, 0.0
    for r in allt.itertuples():
        d = pd.Timestamp(r.entry_ms, unit="ms").date()
        if d != day:
            day, day_pnl = d, 0.0
        if r.entry_ms <= busy or day_pnl <= daily_stop:
            continue
        keep.append(r.Index)
        busy = r.exit_ms
        day_pnl += r.pts * G.USD
    sysx = allt[allt.index.isin(keep)]
    return G.metrics(sysx.entry_ms.to_numpy(), sysx.pts.to_numpy(), 1000), sysx
