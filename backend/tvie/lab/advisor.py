"""Deterministic research advisor: reads a Strategy Lab result and writes plain-language findings.

Each note: level ("good" | "info" | "warn" | "serious"), a short title, what it means, and the next step. The verdict is
the strictest summary the evidence supports; it never says a rule is profitable for live trading (paper first).
Thresholds follow docs/CHARTER.md and the pre-registered bars used in the studies.
"""
from __future__ import annotations

from typing import Any

MIN_TRADES = 100
MIN_TRADES_HARD = 30


def _n(x, default=None):
    return default if x is None else x


def _usd(v: float, d: int = 2) -> str:
    """Signed dollars for P&L: +$1.25 / −$1.25."""
    return f"{'+' if v >= 0 else '−'}${abs(v):,.{d}f}"


def _money(v: float, d: int = 0) -> str:
    """Plain amount: $2,000 (true minus sign when negative)."""
    return f"{'−' if v < 0 else ''}${abs(v):,.{d}f}"


def _note(level: str, title: str, text: str, step: str | None = None) -> dict[str, Any]:
    return {"level": level, "title": title, "text": text, "next": step}


def review_run(r: dict[str, Any]) -> dict[str, Any]:
    notes: list[dict[str, Any]] = []
    P = r["periods"]
    dev, val = P.get("dev", {}), P.get("val", {})
    ds, vs = dev.get("summary", {}), val.get("summary", {})
    stop = r["exit"]["stop_usd"] * r["exit"]["contracts"]
    label = r["rule"]["label"]
    if label != "faithful rule":
        notes.append(_note("info", "Which version ran", f"This run used the {label}.",
                           "Compare the other versions on the hypothesis page before drawing conclusions."))
    n_dev, n_val = _n(ds.get("n"), 0), _n(vs.get("n"), 0)
    if n_dev < MIN_TRADES_HARD:
        notes.append(_note("serious", "Too few trades", f"Only {n_dev} trades in the develop period: any result is noise.",
                           "Use a longer dataset or a looser rule before judging it."))
    elif n_dev < MIN_TRADES:
        notes.append(_note("warn", "Small sample", f"{n_dev} develop trades. Under 100 trades, a few lucky trades can make the result.",
                           "Treat the numbers as a first look only."))
    cs = ds.get("cost_share_of_stop")
    if cs is not None and cs > 0.3:
        notes.append(_note("warn", "Fees eat the stop",
                           f"Costs are {cs:.0%} of the {_money(stop)} stop on every trade. Small stops lose to fees even when the "
                           "direction is a coin flip.", "Try a wider stop with the exit map and compare."))
    ad, av = ds.get("avg_trade_usd"), vs.get("avg_trade_usd")
    if ad is not None and av is not None:
        if ad > 0 and av <= 0:
            notes.append(_note("serious", "Did not hold up", f"Develop made {_usd(ad)} a trade, the later validate period {_usd(av)}.",
                               "The develop result was most likely luck or a regime. Do not tune it further on these years."))
        elif ad > 0 and av > 0:
            notes.append(_note("good", "Positive in both periods", f"{_usd(ad)} a trade in develop and {_usd(av)} in validate.",
                               "Check the placebo, the deflated Sharpe and the stress tests below before believing it."))
        elif ad <= 0 and av <= 0:
            notes.append(_note("info", "Loses in both periods", f"{_usd(ad)} and {_usd(av)} a trade after costs.",
                               "The exit alone will not fix an entry with no information — the exit map shows this directly."))
    for key, p in (("develop", dev), ("validate", val)):
        pl = p.get("placebo") or {}
        if pl.get("diff") is not None and pl.get("p") is not None and p.get("summary", {}).get("n", 0) >= MIN_TRADES_HARD:
            if pl["p"] > 0.10:
                worse = pl["diff"] <= 0
                notes.append(_note("warn", f"{'Random times did as well or better' if worse else 'Not clearly better than random timing'} ({key})",
                                   f"Random-time entries with the same exits averaged {_usd(pl['twin_mean'])} vs the rule's "
                                   f"{_usd(pl['rule_mean'])} (p = {pl['p']:.2f})."
                                   + (" The entries add nothing over random timing." if worse else
                                      " The gap is within what luck produces, so the entries are not proven to add anything."),
                                   "Results here come from the exit, costs and market drift — not from the setup."))
            elif pl["diff"] > 0:
                notes.append(_note("good", f"Beats random timing ({key})",
                                   f"{_usd(pl['diff'])} a trade better than random-time entries (p = {pl['p']:.3f}).", None))
    if ds.get("long_share") is not None and ds["long_share"] > 0.8:
        tw = dev.get("twins", {}).get("avg_trade_usd")
        if tw is not None and tw > 0:
            notes.append(_note("warn", "Gold's rise helps every buy",
                               f"{ds['long_share']:.0%} of trades are longs and random-time longs also made {_usd(tw)} a trade.",
                               "Judge the rule against its twins, not against zero."))
    yrs = dev.get("by_year", []) + val.get("by_year", [])
    tot = sum(y["net_usd"] or 0 for y in yrs)
    if tot > 0 and yrs:
        top = max(yrs, key=lambda y: y["net_usd"] or 0)
        if (top["net_usd"] or 0) > 0.5 * tot:
            notes.append(_note("warn", "One year carries it", f"{top['year']} made {_money(top['net_usd'])} of the {_money(tot)} total.",
                               "Ask what was special about that year; expect less from the others."))
    st = {s["test"]: s for s in r.get("stress", [])}
    broke = [k for k, s in st.items() if k != "as tested" and s.get("avg_trade_usd") is not None and s["avg_trade_usd"] <= 0
             and (st.get("as tested", {}).get("avg_trade_usd") or 0) > 0]
    if broke:
        notes.append(_note("warn", "Fragile under stress", "It turns negative with: " + ", ".join(broke) + ".",
                           "Real fills are usually worse than a backtest; a rule that dies with one extra tick will not survive."))
    rn = (r.get("monte_carlo") or {}).get("ruin_1y") or {}
    if rn.get("p_half") is not None:
        acct = r["rules"]["account_usd"]
        lvl = "serious" if rn["p_half"] > 0.10 else "info"
        notes.append(_note(lvl, "Account risk (Monte Carlo)",
                           f"Resampling the daily results 4,000 times: {rn['p_half']:.0%} chance a {_money(acct)} account falls to half "
                           f"within a year and {rn['p_zero']:.0%} that it is wiped out.",
                           "Paper trading only; size so that this is below 5%." if lvl == "serious" else None))
    dl = r["rules"].get("daily_loss_usd")
    if dl and stop > dl:
        notes.append(_note("warn", "One trade can break the daily limit",
                           f"The {_money(stop)} stop is larger than the {_money(dl)} daily loss limit.", "Lower the stop or the size."))
    sel = r.get("selection", {})
    d = sel.get("deflated_sharpe_dev") or {}
    if d.get("dsr") is not None:
        lvl = "good" if d["dsr"] >= 0.95 else "warn"
        notes.append(_note(lvl, "After counting every try",
                           f"The lab has run {sel['n_trials_used']} tests. Taking that into account, the chance the develop "
                           f"Sharpe is real is {d['dsr']:.0%} (95% needed); counting the ~{sel['ledger_prior_trials']:,} earlier "
                           f"variants too, {d.get('dsr_with_ledger', 0):.0%}.",
                           None if lvl == "good" else "Every extra exit or filter you try raises this bar — test fewer, better ideas."))
    if sel.get("rule_trials", 0) >= 20:
        notes.append(_note("warn", "Many tries on this rule", f"This exact rule has been tested {sel['rule_trials']} times before.",
                           "Stop tuning it. Write down the final version and test it once on new data."))
    if sel.get("holdout_opened_before"):
        notes.append(_note("serious", "Holdout already seen",
                           f"The protected period was opened {sel['holdout_opened_before']} time(s) for this rule; it is no longer unseen.",
                           "Judge it on forward paper trades instead."))
    return {"verdict": _verdict(r, notes), "notes": notes}


def _verdict(r: dict[str, Any], notes: list[dict[str, Any]]) -> dict[str, str]:
    P = r["periods"]
    ds, vs = P.get("dev", {}).get("summary", {}), P.get("val", {}).get("summary", {})
    ad, av = ds.get("avg_trade_usd"), vs.get("avg_trade_usd")
    serious = [n for n in notes if n["level"] == "serious"]
    if not ds.get("n"):
        return {"level": "serious", "text": "No trades — the rule never triggered on this data."}
    if ad is None or av is None or ad <= 0 or av <= 0 or serious:
        return {"level": "serious", "text": "Not an edge on this evidence. Nothing here supports trading it, even on paper."}
    pl_ok = all((P[k].get("placebo") or {}).get("p", 1) <= 0.05 for k in ("dev", "val"))
    dsr = (r.get("selection", {}).get("deflated_sharpe_dev") or {}).get("dsr") or 0
    stress_ok = all((s.get("avg_trade_usd") or -1) > 0 for s in r.get("stress", []))
    if pl_ok and dsr >= 0.95 and stress_ok and ds.get("n", 0) >= 300 and vs.get("n", 0) >= 100:
        return {"level": "good", "text": "Passes the research bar so far. Next: freeze it, open the holdout once, then 100+ paper trades."}
    return {"level": "warn", "text": "Promising numbers but unproven: at least one check (placebo, trial count, stress or sample size) is not met."}


def review_exit_map(r: dict[str, Any]) -> dict[str, Any]:
    notes: list[dict[str, Any]] = []
    o = r["overfitting"]
    n = o["n_cells"]
    b = o["best_cell"]
    keys = [p["key"] for p in r["periods"]]
    bd, bv = b.get(keys[0], {}).get("avg_trade_usd"), b.get(keys[-1], {}).get("avg_trade_usd")
    notes.append(_note("info", "Best of many exits",
                       f"The best of {n} exits on develop was stop {_money(b['stop_usd'])} / target "
                       f"{'none' if b['target_usd'] is None else _money(b['target_usd'])}: "
                       f"{_usd(_n(bd, 0))} a trade, then {_usd(_n(bv, 0))} in validate.",
                       "Picking the best of many always flatters it; the checks below correct for that."))
    pb = o.get("pbo") or {}
    pbo = pb.get("pbo")
    if pbo is not None:
        oos = pb.get("is_winner_mean_oos")
        lvl = "serious" if pbo > 0.5 else "warn" if pbo > 0.2 else "good"
        extra = ""
        if lvl == "good" and oos is not None and oos <= 0:
            lvl, extra = "info", (" The ranking of exits is stable, but the exit that wins on one half still loses money on the"
                                  f" other half ({_usd(oos, 0)} a month on average): a stable ranking of losing exits.")
        notes.append(_note(lvl, "Probability the best exit is a fluke (PBO)",
                           f"{pbo:.0%}: how often the exit that looked best on one half of the months landed in the bottom "
                           "half on the other months." + extra,
                           "Above 50% means choosing the 'best' exit is worse than choosing at random." if lvl == "serious" else None))
    sp = o.get("spa_dev") or {}
    if sp.get("p_spa") is not None:
        lvl = "good" if sp["p_spa"] < 0.05 else "warn"
        notes.append(_note(lvl, "Is any exit better than not trading? (Hansen SPA)",
                           f"p = {sp['p_spa']:.2f} after accounting for all {n} exits (below 0.05 needed).", None))
    wf = o.get("walk_forward") or {}
    if wf.get("total_oos_usd") is not None:
        lvl = "good" if wf["total_oos_usd"] > 0 and (wf.get("share_years_positive") or 0) >= 0.6 else "serious"
        notes.append(_note(lvl, "Walk-forward: re-picking the best exit every year",
                           f"Each year, trading the exit that did best over the previous 3 years earned {_usd(wf['total_oos_usd'], 0)} "
                           f"in total; {wf.get('share_years_positive', 0):.0%} of years were positive.",
                           "This is what 'find the best stop and target' really delivers going forward." if lvl == "serious" else None))
    share = o.get("share_cells_both_positive")
    if share is not None:
        notes.append(_note("info", "How many exits work in both periods", f"{share:.0%} of the {n} exits were profitable in both periods.", None))
    return {"notes": notes}
