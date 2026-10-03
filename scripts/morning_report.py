"""Rebuild the owner's morning report from the latest Study 007 outputs.
usage: .venv/bin/python scripts/morning_report.py   ->  docs/MORNING_REPORT_2026-10-03.md
"""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from tvie.research import study007_final as F  # noqa: E402
from tvie.research import study007_grid as G  # noqa: E402

res = F.classify()
cand = pd.read_csv(G.OUT / "grid_candidates_dev_val.csv") if (G.OUT / "grid_candidates_dev_val.csv").exists() else pd.DataFrame()
grid = pd.read_csv(G.OUT / "grid_dev_all.csv")
oos_f = G.OUT / "grid_oos_stage3.csv"
oos = pd.read_csv(oos_f) if oos_f.exists() and oos_f.stat().st_size > 5 else pd.DataFrame()
counts = res["class"].value_counts().to_dict()

g = grid[grid.stage == "grid"].copy()
best = g.sort_values("dev_net_usd", ascending=False).groupby("file").head(1)
best = best.drop(columns=["name"]).merge(res[["file", "name", "class"]], on="file", how="left")
top = best.sort_values("dev_net_usd", ascending=False).head(15)

# what the owner's own scalping rule does (stop 10/15/25, target 5, break-even 3) across all tested scripts in 2025
own = g[g.cell.isin(["(10.0, 5.0, 3.0, 60)", "(25.0, 5.0, 3.0, 240)", "(10.0, 15.0, None, 240)"])]
own_sum = own.groupby("cell").agg(scripts=("file", "nunique"), profitable=("dev_net_usd", lambda x: int((x > 0).sum())),
                                   median_net=("dev_net_usd", "median"), median_win=("dev_win", "median"))

L = []
L.append("# Morning report — every TradingView script tested (2026-10-03)\n")
L.append("Plain summary first, details after. Paper results only; nothing was traded.\n")
L.append("## Bottom line\n")
working = res[res["class"] == "WORKING"]
if len(working):
    L.append(f"**{len(working)} script(s) passed all three tests** (chosen on 2025, confirmed on 2026, confirmed on 2016–2024):\n")
    for r in working.itertuples():
        L.append(f"* **{r.name}** — exits {r.cell}: {r.detail}")
else:
    L.append("**No script passed all three tests yet.** Nothing is ready for real money.")
L.append("")
L.append("| Class | Scripts |\n|---|---|")
for k in ("WORKING", "PROVISIONAL", "NOT WORKING", "NOT TESTABLE", "PENDING"):
    L.append(f"| {k} | {counts.get(k, 0)} |")
L.append("\n* WORKING = profit on 2025 (selection), 2026 and 2016–2024 with the same frozen exits.\n"
         "* PROVISIONAL = passed 2025 and 2026; 2016–2024 still running.\n"
         "* NOT TESTABLE = the code has no buy/sell markers, needs data we do not have, or PineTS cannot run it.\n"
         "* PENDING = still running in PineTS (heavy Quantum Flow versions; ~1–4 GB of memory each on this Mac).\n")
L.append("## Best-looking scripts on 2025 (before any confirmation)\n")
L.append("| Script | Best 2025 exits (stop, target, break-even, minutes) | Trades | Win | Net $ (1 MGC) | PF | Final class |\n|---|---|---|---|---|---|---|")
for _, r in top.iterrows():
    L.append(f"| {r['name']} | {r['cell']} | {int(r['dev_n'])} | {r['dev_win']:.0%} | {r['dev_net_usd']:,.0f} | {r['dev_pf']} | {r['class']} |")
L.append("\n## Your scalping rule on every script (2025)\n")
L.append("| Exit rule | Scripts | Profitable | Median net $ | Median win |\n|---|---|---|---|---|")
for cell, r in own_sum.iterrows():
    L.append(f"| {cell} | {r.scripts} | {r.profitable} | {r.median_net:,.0f} | {r.median_win:.0%} |")
if len(cand):
    L.append("\n## Scripts that passed 2025 → result on 2026\n")
    L.append("| Script | Exits | 2025 net $ | 2026 trades | 2026 win | 2026 net $ | Passed 2026 |\n|---|---|---|---|---|---|---|")
    for r in cand.itertuples():
        L.append(f"| {r.name} | {r.cell} | {r.dev_net_usd:,.0f} | {r.val_n} | {r.val_win:.0%} | {r.val_net_usd:,.0f} | {r.val_pass} |")
if len(oos):
    L.append("\n## 2016–2024 check for the 2026 survivors\n")
    L.append("| Script | Trades | Win | Net $ | PF | Positive years | Passed |\n|---|---|---|---|---|---|---|")
    for r in oos.itertuples():
        L.append(f"| {r.name} | {r.oos_n} | {r.oos_win:.0%} | {r.oos_net_usd:,.0f} | {r.oos_pf} | {r.oos_pos_years} | {r.oos_pass} |")
# owner's fixed rule (10 stop / 15 target, 4h max) on every tested script, 2025 and 2026 (pre-specified, no selection)
rule = (10.0, 15.0, None, 240)
rows = []
for f in sorted(G.SIG.glob("*.json")):
    sigs, tf, s_ = G.load_signals(f)
    if s_.get("status") not in ("ok", "partial") or not sigs:
        continue
    P = G.build_paths(sigs, tf)
    if P is None:
        continue
    a, _ = G.evaluate_cell(P, rule, *G.DEV)
    b, _ = G.evaluate_cell(P, rule, *G.VAL)
    nm = res.set_index("file").name.get(f.name, f.name)
    rows.append((nm, a.get("n", 0), a.get("win"), a.get("net_usd", 0), b.get("n", 0), b.get("win"), b.get("net_usd", 0)))
fx = pd.DataFrame(rows, columns=["name", "n25", "win25", "net25", "n26", "win26", "net26"]).sort_values("net26", ascending=False)
fx.to_csv(G.OUT / "owner_rule_10_15_all_scripts.csv", index=False)
both = int(((fx.net25 > 0) & (fx.net26 > 0)).sum())
L.append(f"\n## Your original rule: stop $10, target $15 (1 MGC), every tested script\n")
L.append(f"{len(fx)} scripts produced trades. Profitable in 2025: {int((fx.net25 > 0).sum())}; in 2026: {int((fx.net26 > 0).sum())}; "
         f"in both years: {both}. (Profit in both years is still not proof — about a quarter of zero-edge scripts would do that by chance.)\n")
L.append("| Script | 2025 trades | 2025 win | 2025 net $ | 2026 trades | 2026 win | 2026 net $ |\n|---|---|---|---|---|---|---|")
for r in fx.head(20).itertuples():
    L.append(f"| {r.name} | {r.n25} | {(r.win25 or 0):.0%} | {r.net25:,.0f} | {r.n26} | {(r.win26 or 0):.0%} | {r.net26:,.0f} |")
L.append("\n(Full table: `docs/studies/study_007/owner_rule_10_15_all_scripts.csv`.)\n")
L.append("\nFull per-script list: `docs/studies/study_007/ALL_SCRIPTS_CLASSIFIED.csv`.\n")
out = ROOT / "docs" / "MORNING_REPORT_2026-10-03.md"
out.write_text("\n".join(L))
print(out, counts)
