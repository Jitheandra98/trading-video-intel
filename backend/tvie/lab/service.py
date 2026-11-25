"""Strategy Lab: run any hypothesis (or any rule) with dollar exits and the full validation suite.

Never blocks: every hypothesis runs — its faithful rule, its named approximate variant, or (when the source gave no
direction) the long and the short version. Labels always say which one ran.

Periods for datasets that start before 2021: DEVELOP (closed before 2021), VALIDATE (2021 → June 2023) and the protected
HOLDOUT (July 2023 →). The holdout is read only when the caller asks for it explicitly; every opening is recorded in the
experiment registry and shown on later runs. Shorter datasets are split 60/40 by time.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tvie.backtest.random_exits import Trades, twin_trades
from tvie.backtest.random_exits_service import _market
from tvie.db.models import Hypothesis, HypothesisSource, LabRun, MarketDataset, Setup
from tvie.detectors.core import trading_day_ids
from tvie.hypotheses.generator import operationalize_full
from tvie.hypotheses.spec import HypothesisSpec
from tvie.lab import advisor
from tvie.lab.dollar import DollarExit, shift_latency, signals, simulate_dollar
from tvie.lab.instruments import Costs, Instrument, instrument_for
from tvie.lab.metrics import by_year, daily_pnl, equity_points, summarize
from tvie.validation.montecarlo import bootstrap_ci, equity_fan, placebo_test, ruin, shuffle_drawdown, sign_flip_test
from tvie.validation.overfitting import deflated_sharpe, min_track_record, pbo_cscv, spa

DEV_END = pd.Timestamp("2021-01-01", tz="UTC")
VAL_END = pd.Timestamp("2023-07-01", tz="UTC")
HTF_MULT = {"5m": 12, "15m": 4, "30m": 2, "1h": 4}
HOLDOUT_CONFIRM = "OPEN HOLDOUT"
LEDGER_PRIOR_TRIALS = 6000   # rule variants already tested on this gold history before the lab existed (IDEA_LEDGER)


# ------------------------------------------------------------------ rule resolution (never block)


def variants_for(db: Session, h: Hypothesis) -> list[dict[str, Any]]:
    """Every runnable version of a hypothesis, best first."""
    out = []
    if h.operationalization == "faithful" and h.test_spec:
        out.append({"key": "faithful", "label": "faithful rule", "spec": h.test_spec})
    if h.approx_spec:
        out.append({"key": "approx", "label": "approximate variant (substitutions listed on the hypothesis page)",
                    "spec": h.approx_spec})
    if not out:
        sid = db.scalar(select(HypothesisSource.source_id).where(HypothesisSource.hypothesis_id == h.id,
                                                                 HypothesisSource.source_type == "setup").limit(1))
        setup = db.get(Setup, sid) if sid else None
        base = (setup.setup or {}) if setup else {}
        dirs = [base["direction"]] if base.get("direction") in ("long", "short") else ["long", "short"]
        for d in dirs:
            r = operationalize_full({**base, "direction": d})
            spec = r.faithful or r.approx
            if spec is not None:
                how = "" if r.faithful else ", approximate variant"
                note = f"source gave no direction: tested {d.upper()}{how}" if len(dirs) > 1 else f"{d.upper()}{how}"
                out.append({"key": d, "label": note, "spec": spec.model_dump()})
    return out


def resolve(db: Session, *, hypothesis_id: str | None, spec: dict | None, variant: str = "auto") -> tuple[HypothesisSpec, str]:
    if spec is not None:
        return HypothesisSpec.model_validate(spec), "custom rule (rule builder)"
    h = db.get(Hypothesis, hypothesis_id) if hypothesis_id else None
    if h is None:
        raise ValueError("unknown hypothesis")
    vs = variants_for(db, h)
    if not vs:
        raise ValueError("this hypothesis has no market condition the engine can detect yet — open it in the rule "
                         "builder and choose the events by hand")
    pick = vs[0] if variant == "auto" else next((v for v in vs if v["key"] == variant), None)
    if pick is None:
        raise ValueError(f"variant '{variant}' not available; choose one of {[v['key'] for v in vs]}")
    return HypothesisSpec.model_validate(pick["spec"]), pick["label"]


def _for_tf(spec: HypothesisSpec, tf: str) -> HypothesisSpec:
    d = spec.model_dump()
    for f in d["filters"]:
        if f["feature"] == "htf_trend" and tf in HTF_MULT:
            f["params"]["tf_mult"] = HTF_MULT[tf]
    return HypothesisSpec.model_validate(d)


def spec_hash(spec: HypothesisSpec) -> str:
    return hashlib.sha256(json.dumps(spec.model_dump(), sort_keys=True, default=str).encode()).hexdigest()[:32]


# ------------------------------------------------------------------ periods


def _periods(df: pd.DataFrame, include_holdout: bool) -> tuple[dict[str, tuple[int, int]], dict[str, str], bool]:
    """period -> (start_ns, end_ns) by ENTRY time; trades must also finish before end (purging)."""
    t0, t1 = df.index[0], df.index[-1]
    if t0 < DEV_END < t1:
        p = {"dev": (int(t0.value), DEV_END.value), "val": (DEV_END.value, VAL_END.value)}
        labels = {"dev": f"{t0.year}–2020 · develop", "val": "2021 – Jun 2023 · validate"}
        if include_holdout:
            p["holdout"] = (VAL_END.value, int(t1.value) + 1)
            labels["holdout"] = f"Jul 2023 – {t1:%b %Y} · HOLDOUT"
        return p, labels, True
    cut = int(t0.value + 0.6 * (t1.value - t0.value))
    return ({"dev": (int(t0.value), cut), "val": (cut, int(t1.value) + 1)},
            {"dev": "first 60% of the data", "val": "last 40% of the data"}, False)


def _period_signals(tr: Trades, df: pd.DataFrame, horizon: int, lo: int, hi: int) -> Trades:
    tns = df.index.as_unit("ns").asi8
    end = tns[np.minimum(tr.start + horizon, len(df) - 1)]
    return tr.take((tr.t_entry >= lo) & (tr.t_entry < hi) & (end < hi))


def _in(times: pd.Series, lo: int, hi: int) -> np.ndarray:
    """Mask of timestamps in [lo, hi) given as epoch nanoseconds (resolution-safe)."""
    if not len(times):
        return np.zeros(0, dtype=bool)
    ns = times.dt.as_unit("ns").astype("int64").to_numpy()
    return (ns >= lo) & (ns < hi)


def _days(df: pd.DataFrame, lo: int, hi: int) -> np.ndarray:
    tns = df.index.as_unit("ns").asi8
    m = (tns >= lo) & (tns < hi)
    return np.unique(trading_day_ids(df)[m])


# ------------------------------------------------------------------ registry


def trial_counts(db: Session, s_hash: str) -> dict[str, Any]:
    lab_total = db.scalar(select(func.coalesce(func.sum(LabRun.n_variants), 0))) or 0
    rule_total = db.scalar(select(func.coalesce(func.sum(LabRun.n_variants), 0)).where(LabRun.spec_hash == s_hash)) or 0
    holdouts = db.scalar(select(func.count()).select_from(LabRun).where(LabRun.spec_hash == s_hash,
                                                                        LabRun.holdout_opened.is_(True))) or 0
    srs = [x for x in db.scalars(select(LabRun.dev_sharpe).where(LabRun.dev_sharpe.is_not(None))) if np.isfinite(x)]
    return {"lab_trials": int(lab_total), "rule_trials": int(rule_total), "holdout_opened_before": int(holdouts),
            "sr_values": srs}


def _record(db: Session, **kw) -> str:
    run = LabRun(**kw)
    db.add(run)
    db.commit()
    return run.id


# ------------------------------------------------------------------ one run


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def _taken(tr: Trades, trades: pd.DataFrame) -> Trades:
    m = np.zeros(len(tr), dtype=bool)
    m[trades["sig"].to_numpy(int)] = True
    return tr.take(m)


def run_lab(db: Session, *, dataset_id: str, exit: DollarExit, hypothesis_id: str | None = None,
            spec: dict | None = None, variant: str = "auto", instrument: str | None = None, costs: Costs | None = None,
            one_at_a_time: bool = True, daily_loss_usd: float | None = None, daily_target_usd: float | None = None,
            account_usd: float = 2000.0, include_holdout: bool = False, holdout_confirm: str | None = None,
            seed: int = 7, record: bool = True) -> dict[str, Any]:
    ds = db.get(MarketDataset, dataset_id)
    if ds is None:
        raise ValueError("unknown dataset")
    if include_holdout and holdout_confirm != HOLDOUT_CONFIRM:
        raise ValueError(f'to read the protected holdout, type "{HOLDOUT_CONFIRM}" — it is recorded and shown on every later run')
    exit.validate()
    rule, label = resolve(db, hypothesis_id=hypothesis_id, spec=spec, variant=variant)
    rule = _for_tf(rule, ds.timeframe)
    inst = instrument_for(ds.symbol, instrument)
    costs = costs or Costs.default(inst)
    s_hash = spec_hash(rule)
    before = trial_counts(db, s_hash)
    df, fs = _market(dataset_id, rule.atr_period)
    sig = signals(df, fs, rule, data_key=ds.sha256)
    periods, labels, long_history = _periods(df, include_holdout)
    H = exit.time_stop_bars
    kw = dict(one_at_a_time=one_at_a_time, daily_loss_usd=daily_loss_usd, daily_target_usd=daily_target_usd)

    out_periods: dict[str, Any] = {}
    all_trades, all_daily = [], []
    for key, (lo, hi) in periods.items():
        ps = _period_signals(sig, df, H, lo, hi)
        trades = simulate_dollar(df, ps, inst, exit, costs, **kw)
        days = _days(df, lo, hi)
        tw = twin_trades(df, fs, _taken(ps, trades), horizon=H, seed=seed + len(key), max_end_ns=hi)
        twins = simulate_dollar(df, tw, inst, exit, costs, one_at_a_time=False)
        net = trades["net_usd"].to_numpy(float)
        dpl = daily_pnl(trades, days).to_numpy()
        out_periods[key] = {
            "label": labels[key], "signals": int(len(ps)), "summary": summarize(trades, stop_usd=exit.stop_usd,
                                                                                 contracts=exit.contracts, all_days=days),
            "ci_trade": bootstrap_ci(net, seed=seed), "ci_trade_by_day": bootstrap_ci(dpl[dpl != 0], seed=seed, block=5),
            "sign_flip": sign_flip_test(net, seed=seed),
            "placebo": placebo_test(net, twins["net_usd"].to_numpy(float), seed=seed),
            "twins": summarize(twins, stop_usd=exit.stop_usd, contracts=exit.contracts),
            "by_year": by_year(trades), "equity": equity_points(trades),
        }
        if key != "holdout":
            all_trades.append(trades)
            all_daily.append(dpl)

    # Monte Carlo + stress on everything read except the holdout (the holdout is judged on its own)
    ins = pd.concat(all_trades, ignore_index=True) if all_trades else pd.DataFrame()
    pnl = ins["net_usd"].to_numpy(float) if len(ins) else np.zeros(0)
    daily_all = np.concatenate(all_daily) if all_daily else np.zeros(0)
    per_year = max(1.0, len(pnl) / max(1.0, len(daily_all) / 252.0))
    mc = {"shuffle_drawdown": shuffle_drawdown(pnl, seed=seed),
          "equity_fan_1y": equity_fan(pnl, seed=seed, horizon=int(min(5000, max(5, per_year)))),
          "ruin_1y": ruin(daily_all, account_usd, seed=seed) if len(daily_all) else {},
          "trades_per_year": round(per_year, 1)}
    stress = _stress(df, fs, sig, periods, inst, exit, costs, kw)

    dev_daily = all_daily[0] if all_daily else np.zeros(0)
    n_trials = before["lab_trials"] + 1
    sr_var = float(np.var(before["sr_values"], ddof=1)) if len(before["sr_values"]) >= 5 else None
    dsr = deflated_sharpe(dev_daily, n_trials=n_trials, sr_var=sr_var) if len(dev_daily) > 20 else {}
    if dsr:
        dsr["min_track_record_days"] = min_track_record(dsr["sr"], dsr["skew"], dsr["kurt"])
        dsr["dsr_with_ledger"] = deflated_sharpe(dev_daily, n_trials=n_trials + LEDGER_PRIOR_TRIALS, sr_var=sr_var)["dsr"]
    result = {
        "rule": {"label": label, "description": rule.describe(), "spec": rule.model_dump(), "spec_hash": s_hash,
                 "hypothesis_id": hypothesis_id},
        "dataset": {"id": ds.id, "symbol": ds.symbol, "timeframe": ds.timeframe, "rows": ds.rows,
                    "long_history": long_history},
        "instrument": inst.to_dict(), "costs": costs.__dict__, "exit": exit.__dict__,
        "rules": {"one_at_a_time": one_at_a_time, "daily_loss_usd": daily_loss_usd, "daily_target_usd": daily_target_usd,
                  "account_usd": account_usd},
        "periods": out_periods, "monte_carlo": mc, "stress": stress,
        "selection": {**{k: v for k, v in before.items() if k != "sr_values"}, "n_trials_used": n_trials,
                      "ledger_prior_trials": LEDGER_PRIOR_TRIALS, "deflated_sharpe_dev": dsr},
        "holdout_note": None if include_holdout or not long_history else
        "July 2023 onward is protected and was not read. Open it only once, when the rule is final.",
    }
    result["advice"] = advisor.review_run(result)
    result = _clean(result)
    if record:
        dev_sr = dsr.get("sr") if dsr else None
        result["run_id"] = _record(db, kind="run", hypothesis_id=hypothesis_id, rule_label=label, spec_hash=s_hash,
                                   spec=rule.model_dump(), dataset_id=ds.id, instrument=inst.symbol,
                                   params={"exit": exit.__dict__, "costs": costs.__dict__, **result["rules"]},
                                   n_variants=1, periods_read=list(periods), holdout_opened=include_holdout,
                                   dev_sharpe=dev_sr if dev_sr is not None and np.isfinite(dev_sr) else None,
                                   summary={k: v["summary"] for k, v in result["periods"].items()})
    return result


def _stress(df, fs, sig, periods, inst: Instrument, ex: DollarExit, costs: Costs, kw) -> list[dict[str, Any]]:
    """Re-run DEVELOP + VALIDATE under harsher assumptions."""
    keys = [k for k in periods if k != "holdout"]
    lo, hi = periods[keys[0]][0], periods[keys[-1]][1]
    ps = _period_signals(sig, df, ex.time_stop_bars, lo, hi)
    base = simulate_dollar(df, ps, inst, ex, costs, **kw)
    rows = [("as tested", base)]
    rows.append(("costs × 2", simulate_dollar(df, ps, inst, ex, costs.scaled(2.0), **kw)))
    rows.append(("+1 tick slippage each fill", simulate_dollar(df, ps, inst, ex, costs.plus_ticks(1.0), **kw)))
    rows.append(("entries 1 bar late", simulate_dollar(df, shift_latency(df, ps, 1), inst, ex, costs, **kw)))
    if len(base) >= 20:
        cut = base.sort_values("net_usd", ascending=False).iloc[max(1, len(base) // 20):]
        rows.append(("without the best 5% of trades", cut.sort_values("start")))
    out = []
    for name, t in rows:
        s = summarize(t, stop_usd=ex.stop_usd, contracts=ex.contracts)
        out.append({"test": name, "n": s.get("n", 0), "net_usd": s.get("net_usd"), "avg_trade_usd": s.get("avg_trade_usd"),
                    "profit_factor": s.get("profit_factor")})
    return out


# ------------------------------------------------------------------ exit map (many $ exits at once)


def exit_map(db: Session, *, dataset_id: str, stops_usd: list[float], targets_usd: list[float | None],
             time_stop_bars: int = 48, contracts: int = 1, hypothesis_id: str | None = None, spec: dict | None = None,
             variant: str = "auto", instrument: str | None = None, costs: Costs | None = None,
             one_at_a_time: bool = True, seed: int = 7, record: bool = True) -> dict[str, Any]:
    ds = db.get(MarketDataset, dataset_id)
    if ds is None:
        raise ValueError("unknown dataset")
    if not stops_usd or not targets_usd or len(stops_usd) * len(targets_usd) > 400:
        raise ValueError("choose 1–400 stop × target cells")
    rule, label = resolve(db, hypothesis_id=hypothesis_id, spec=spec, variant=variant)
    rule = _for_tf(rule, ds.timeframe)
    inst = instrument_for(ds.symbol, instrument)
    costs = costs or Costs.default(inst)
    s_hash = spec_hash(rule)
    before = trial_counts(db, s_hash)
    df, fs = _market(dataset_id, rule.atr_period)
    sig = signals(df, fs, rule, data_key=ds.sha256)
    periods, labels, long_history = _periods(df, False)
    keys = list(periods)
    lo_all, hi_all = periods[keys[0]][0], periods[keys[-1]][1]
    ps_all = _period_signals(sig, df, time_stop_bars, lo_all, hi_all)
    tw = twin_trades(df, fs, ps_all, horizon=time_stop_bars, seed=seed, max_end_ns=hi_all)
    months = pd.period_range(df.index[0].tz_localize(None), pd.Timestamp(hi_all - 1, tz="UTC").tz_localize(None), freq="M").astype(str)
    dev_days = _days(df, *periods["dev"])
    cells, monthly, daily_dev = [], [], []
    for s in stops_usd:
        for t in targets_usd:
            ex = DollarExit(float(s), None if t in (None, 0) else float(t), time_stop_bars, contracts)
            trades = simulate_dollar(df, ps_all, inst, ex, costs, one_at_a_time=one_at_a_time)
            twins = simulate_dollar(df, tw, inst, ex, costs, one_at_a_time=False)
            row = {"stop_usd": s, "target_usd": ex.target_usd}
            for key in keys:
                lo, hi = periods[key]
                sub = trades[_in(trades["entry_time"], lo, hi)] if len(trades) else trades
                sm = summarize(sub, stop_usd=ex.stop_usd, contracts=contracts)
                tws = twins[_in(twins["entry_time"], lo, hi)] if len(twins) else twins
                row[key] = {"n": sm.get("n", 0), "avg_trade_usd": sm.get("avg_trade_usd"), "net_usd": sm.get("net_usd"),
                            "win_rate": sm.get("win_rate"), "profit_factor": sm.get("profit_factor"),
                            "twin_avg_trade_usd": float(tws["net_usd"].mean()) if len(tws) else None}
            cells.append(row)
            mp = trades.groupby(trades["exit_time"].dt.strftime("%Y-%m"))["net_usd"].sum() if len(trades) else pd.Series(dtype=float)
            monthly.append(mp.reindex(months, fill_value=0.0).to_numpy())
            dsub = trades[_in(trades["entry_time"], *periods["dev"])] if len(trades) else trades
            daily_dev.append(daily_pnl(dsub, dev_days).to_numpy())
    Mm = np.column_stack(monthly) if monthly else np.zeros((0, 0))
    Md = np.column_stack(daily_dev) if daily_dev else np.zeros((0, 0))
    devs = np.array([c["dev"]["avg_trade_usd"] if c["dev"]["avg_trade_usd"] is not None else -np.inf for c in cells])
    b = int(devs.argmax())
    n_trials = before["lab_trials"] + len(cells)
    best_dsr = deflated_sharpe(Md[:, b], n_trials=n_trials) if Md.size else {}
    overfit = {"n_cells": len(cells), "best_cell": {"stop_usd": cells[b]["stop_usd"], "target_usd": cells[b]["target_usd"],
                                                    **{k: cells[b][k] for k in keys}},
               "pbo": pbo_cscv(Mm) if Mm.size else {}, "spa_dev": spa(Md, iters=500, seed=seed) if Md.size else {},
               "deflated_sharpe_best_dev": best_dsr,
               "walk_forward": _walk_forward_exit(Mm, list(months), stops_usd, targets_usd),
               "share_cells_dev_positive": float(np.mean([c["dev"]["avg_trade_usd"] is not None and c["dev"]["avg_trade_usd"] > 0 for c in cells])),
               "share_cells_both_positive": float(np.mean([all((c[k]["avg_trade_usd"] or -1) > 0 for k in keys) for c in cells]))}
    result = _clean({"rule": {"label": label, "description": rule.describe(), "spec_hash": s_hash, "hypothesis_id": hypothesis_id},
                     "dataset": {"id": ds.id, "symbol": ds.symbol, "timeframe": ds.timeframe}, "instrument": inst.to_dict(),
                     "costs": costs.__dict__, "periods": [{"key": k, "label": labels[k]} for k in keys],
                     "stops_usd": stops_usd, "targets_usd": targets_usd, "time_stop_bars": time_stop_bars,
                     "contracts": contracts, "signals": int(len(ps_all)), "cells": cells, "overfitting": overfit,
                     "selection": {k: v for k, v in before.items() if k != "sr_values"}})
    result["advice"] = advisor.review_exit_map(result)
    if record:
        result["run_id"] = _record(db, kind="exit_map", hypothesis_id=hypothesis_id, rule_label=label, spec_hash=s_hash,
                                   spec=rule.model_dump(), dataset_id=ds.id, instrument=inst.symbol,
                                   params={"stops_usd": stops_usd, "targets_usd": targets_usd, "time_stop_bars": time_stop_bars,
                                           "contracts": contracts, "costs": costs.__dict__}, n_variants=len(cells),
                                   periods_read=keys, holdout_opened=False, dev_sharpe=None,
                                   summary={"best_cell": result["overfitting"]["best_cell"]})
    return result


def _walk_forward_exit(Mm: np.ndarray, months: list[str], stops, targets, train_years: int = 3) -> dict[str, Any]:
    """Each calendar year, use the exit that earned most over the previous `train_years`, trade it for that year.
    The concatenated out-of-sample result is what picking 'the best exit' would really have produced."""
    if Mm.size == 0:
        return {}
    years = np.array([int(m[:4]) for m in months])
    labels = [(s, t) for s in stops for t in targets]
    rows, oos = [], []
    for y in sorted(set(years)):
        train = (years >= y - train_years) & (years < y)
        if train.sum() < 12 * train_years:
            continue
        best = int(Mm[train].sum(0).argmax())
        test = years == y
        pnl = float(Mm[test, best].sum())
        oos.append(pnl)
        rows.append({"year": int(y), "chosen_stop_usd": labels[best][0], "chosen_target_usd": labels[best][1],
                     "oos_net_usd": round(pnl, 2), "best_possible_usd": round(float(Mm[test].sum(0).max()), 2)})
    return {"years": rows, "total_oos_usd": round(float(np.sum(oos)), 2) if oos else None,
            "share_years_positive": float(np.mean(np.array(oos) > 0)) if oos else None}
