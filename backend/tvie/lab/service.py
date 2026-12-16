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

from tvie.backtest.random_exits import LIMIT_ENTRIES, Trades, twin_replicates
from tvie.backtest.random_exits_service import _market
from tvie.db.models import Hypothesis, HypothesisSource, LabRun, MarketDataset, Setup
from tvie.detectors.core import trading_day_ids
from tvie.hypotheses.generator import operationalize_full
from tvie.hypotheses.spec import HypothesisSpec
from tvie.lab import advisor
from tvie.lab.dollar import DollarExit, Exec, exec_for_dataset, shift_latency, signals, simulate_dollar
from tvie.lab.instruments import Costs, Instrument, instrument_for
from tvie.lab.metrics import by_year, daily_pnl, equity_points, summarize
from tvie.validation.montecarlo import bootstrap_ci, equity_fan, replicate_placebo, ruin, shuffle_drawdown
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

FAMILY = {"MGC": "gold", "GC": "gold", "MNQ": "nasdaq", "NQ": "nasdaq", "MES": "sp500", "ES": "sp500"}


def family_of(inst_symbol: str) -> tuple[str, list[str]]:
    fam = FAMILY.get(inst_symbol, inst_symbol)
    return fam, [k for k, v in FAMILY.items() if v == fam] or [inst_symbol]


def trial_counts(db: Session, s_hash: str, inst_symbol: str = "MGC", hypothesis_id: str | None = None) -> dict[str, Any]:
    """Trials are counted per market family (XAUUSD / GC / MGC at any timeframe are one gold history)."""
    fam, members = family_of(inst_symbol)
    fam_total = db.scalar(select(func.coalesce(func.sum(LabRun.n_variants), 0)).where(LabRun.instrument.in_(members))) or 0
    rule_total = db.scalar(select(func.coalesce(func.sum(LabRun.n_variants), 0)).where(LabRun.spec_hash == s_hash)) or 0
    same = (LabRun.spec_hash == s_hash) | (LabRun.hypothesis_id == hypothesis_id) if hypothesis_id else (LabRun.spec_hash == s_hash)
    holdouts = db.scalar(select(func.count()).select_from(LabRun).where(same, LabRun.holdout_opened.is_(True))) or 0
    srs = [x for x in db.scalars(select(LabRun.dev_sharpe).where(LabRun.dev_sharpe.is_not(None),
                                                                 LabRun.instrument.in_(members))) if np.isfinite(x)]
    return {"family": fam, "lab_trials": int(fam_total), "rule_trials": int(rule_total),
            "holdout_opened_before": int(holdouts), "sr_values": srs,
            "ledger_prior_trials": LEDGER_PRIOR_TRIALS if fam == "gold" else 0}


def _record(db: Session, **kw) -> str:
    """Store a Lab run. U9: every run is stamped with the engine/signals version and the data fingerprint, so the
    same id always points at one reproducible result (code version + data + settings)."""
    from tvie.backtest.engine import ENGINE_VERSION
    from tvie.lab.dollar import SIGNALS_VERSION

    params = dict(kw.get("params") or {})
    params.setdefault("engine_version", ENGINE_VERSION)
    params.setdefault("signals_version", SIGNALS_VERSION)
    ds = db.get(MarketDataset, kw.get("dataset_id")) if kw.get("dataset_id") else None
    if ds is not None:
        params.setdefault("data_sha256", ds.sha256)
        params.setdefault("data_rows", ds.rows)
    kw["params"] = params
    run = LabRun(**kw)
    db.add(run)
    db.commit()
    return run.id


# ------------------------------------------------------------------ helpers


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


def execution_for(db: Session, ds: MarketDataset, prefer: str = "1m") -> tuple[Exec | None, str]:
    """The finest bars of the same market to walk exits on: 1-minute from the market lake when available (exact order
    of stop vs target in almost every case), else 5-minute bars of the same source."""
    mins = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}
    own = mins.get(ds.timeframe, 9999)
    order = ["1m", "5m"] if prefer == "1m" else ["5m", "1m"]
    for tf in order:
        if mins[tf] >= own:
            continue
        if tf == "1m":
            if ds.storage != "lake":      # never walk exits on a series with a different clock (audit R2-1)
                continue
            lk = db.scalar(select(MarketDataset).where(MarketDataset.symbol == ds.symbol, MarketDataset.timeframe == "1m",
                                                       MarketDataset.storage == "lake"))
            if lk is not None and lk.start and ds.start and lk.start <= ds.start + pd.Timedelta(days=3):
                return exec_for_dataset(lk.id), "1-minute bars"
            continue
        src = (ds.source or "").split(" ")[0]
        cands = [d for d in db.scalars(select(MarketDataset).where(MarketDataset.symbol == ds.symbol, MarketDataset.timeframe == "5m"))
                 if (d.source or "").split(" ")[0] == src and d.storage == ds.storage and d.start and d.end and ds.start and ds.end
                 and d.start <= ds.start + pd.Timedelta(days=3) and d.end >= ds.end - pd.Timedelta(days=3)]
        if cands:
            return exec_for_dataset(max(cands, key=lambda d: d.rows).id), "5-minute bars"
    if own <= 5:
        return None, f"{ds.timeframe} bars"
    return None, f"{ds.timeframe} bars (no finer data: stop and target inside one bar count as a loss)"


_M1: dict[str, Exec | None] = {}


def minute_exec(db: Session, ds: MarketDataset) -> Exec | None:
    """1-minute bars of the same market (for rules that enter inside the candle, U1). Cached per dataset."""
    if ds.id not in _M1:
        _M1[ds.id] = execution_for(db, ds, prefer="1m")[0]
    return _M1[ds.id]


def timing_exec(db: Session, ds: MarketDataset, rule: HypothesisSpec) -> Exec | None:
    return minute_exec(db, ds) if getattr(rule.entry, "timing", "close") != "close" else None


def _twin_costs(costs: Costs, rule: HypothesisSpec) -> Costs:
    """Twins enter at market; a limit-entry rule's twins must not pay entry slippage the rule never pays."""
    return Costs(costs.commission_side, 0.0, costs.slip_exit_ticks) if rule.entry.type in LIMIT_ENTRIES else costs


def _placebo(df, fs, ps, trades, inst, ex, costs, kw, *, B: int, seed: int, hi: int) -> dict[str, Any]:
    reps = twin_replicates(df, fs.atr, _taken(ps, trades), horizon=ex.time_stop_bars, B=B, seed=seed, max_end_ns=hi)
    means, wins = [], []
    for t in reps:
        tt = simulate_dollar(df, t, inst, ex, costs, **kw)
        if len(tt):
            means.append(float(tt["net_usd"].mean()))
            wins.append(float((tt["net_usd"] > 0).mean()))
    out = replicate_placebo(float(trades["net_usd"].mean()) if len(trades) else np.nan, np.array(means))
    out["twin_win_rate"] = float(np.mean(wins)) if wins else None
    return out


def _extra(summary: dict, trades: pd.DataFrame, ex: DollarExit) -> dict:
    if not summary.get("n"):
        return summary
    k = ex.contracts
    avg_cost = float(trades["cost_usd"].mean())
    if ex.target_usd:
        summary["breakeven_win_rate"] = (ex.stop_usd * k + avg_cost) / ((ex.stop_usd + ex.target_usd) * k)
    summary["ambiguous_share"] = float(trades["ambiguous"].mean())
    summary["gap_share"] = float(trades["gap_fill"].mean())
    summary["worst_loss_vs_stop"] = float(-trades["net_usd"].min() / (ex.stop_usd * k))
    summary["gross_avg_usd"] = float(trades["gross_usd"].mean())
    return summary


def _dsr(daily: np.ndarray, sel: dict) -> dict:
    if len(daily) <= 20:
        return {}
    # V[SR] under "no skill" = sampling variance of the SR estimator (≈ 1/T, adjusted for skew/kurtosis inside
    # deflated_sharpe). The spread of past registry Sharpes overstated it ~6× and made the 95% gate unreachable (R1-B3).
    sr_var = None
    n_lab = sel["lab_trials"] + 1
    n_all = n_lab + sel["ledger_prior_trials"]
    d = deflated_sharpe(daily, n_trials=n_all, sr_var=sr_var)
    d["n_trials"] = n_all
    d["dsr_lab_only"] = deflated_sharpe(daily, n_trials=n_lab, sr_var=sr_var)["dsr"]
    d["min_track_record_days"] = min_track_record(d["sr"], d["skew"], d["kurt"])
    return d


# ------------------------------------------------------------------ one run


def run_lab(db: Session, *, dataset_id: str, exit: DollarExit, hypothesis_id: str | None = None,
            spec: dict | None = None, variant: str = "auto", instrument: str | None = None, costs: Costs | None = None,
            one_at_a_time: bool = True, daily_loss_usd: float | None = None, daily_target_usd: float | None = None,
            account_usd: float = 2000.0, include_holdout: bool = False, holdout_confirm: str | None = None,
            seed: int = 7, record: bool = True, placebo_sets: int = 100) -> dict[str, Any]:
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
    before = trial_counts(db, s_hash, inst.symbol, hypothesis_id)
    df, fs = _market(dataset_id, rule.atr_period)
    execution, exec_label = execution_for(db, ds)
    sig = signals(df, fs, rule, data_key=ds.sha256, execution=execution)
    periods, labels, long_history = _periods(df, include_holdout)
    from tvie.lab.dollar import oat
    kw = dict(execution=execution, one_at_a_time=oat(rule, one_at_a_time), daily_loss_usd=daily_loss_usd, daily_target_usd=daily_target_usd)
    tw_costs = _twin_costs(costs, rule)

    out_periods: dict[str, Any] = {}
    seq: list = []
    all_trades, all_daily = [], []
    for key, (lo, hi) in periods.items():
        ps = _period_signals(sig, df, exit.time_stop_bars, lo, hi)
        trades = simulate_dollar(df, ps, inst, exit, costs, **kw)
        days = _days(df, lo, hi)
        net = trades["net_usd"].to_numpy(float)
        dpl = daily_pnl(trades, days).to_numpy()
        pl = _placebo(df, fs, ps, trades, inst, exit, tw_costs, kw, B=placebo_sets, seed=seed + len(key), hi=hi)
        out_periods[key] = {
            "label": labels[key], "signals": int(len(ps)),
            "summary": _extra(summarize(trades, stop_usd=exit.stop_usd, contracts=exit.contracts, all_days=days), trades, exit),
            "ci_trade": bootstrap_ci(net, seed=seed), "ci_day": bootstrap_ci(dpl, seed=seed, block=5),
            "placebo": pl, "twins": {"avg_trade_usd": pl.get("twin_mean"), "win_rate": pl.get("twin_win_rate")},
            "by_year": by_year(trades), "equity": equity_points(trades),
        }
        seq.append((key, trades))
        if key != "holdout":
            all_trades.append(trades)
            all_daily.append(dpl)

    # Monte Carlo + stress on everything read except the holdout (the holdout is judged on its own)
    ins = pd.concat(all_trades, ignore_index=True) if all_trades else pd.DataFrame()
    pnl = ins["net_usd"].to_numpy(float) if len(ins) else np.zeros(0)
    daily_all = np.concatenate(all_daily) if all_daily else np.zeros(0)
    per_year = max(1.0, len(pnl) / max(1.0, len(daily_all) / 252.0))
    mc: dict[str, Any] = {"shuffle_drawdown": shuffle_drawdown(pnl, seed=seed),
                          "equity_fan_1y": equity_fan(pnl, seed=seed, horizon=int(min(5000, max(5, per_year)))),
                          "trades_per_year": round(per_year, 1)}
    if len(daily_all):
        mc["ruin_1y"] = ruin(daily_all, account_usd, seed=seed)
        cost_per_day = float(ins["cost_usd"].sum() / len(daily_all)) if len(ins) else 0.0
        mc["ruin_1y_zero_edge"] = ruin(daily_all - daily_all.mean() - cost_per_day, account_usd, seed=seed)
    stress = _stress(df, sig, periods, inst, exit, costs, kw)
    dsr = _dsr(all_daily[0] if all_daily else np.zeros(0), before)
    result = {
        "rule": {"label": label, "description": rule.describe(), "spec": rule.model_dump(), "spec_hash": s_hash,
                 "hypothesis_id": hypothesis_id},
        "dataset": {"id": ds.id, "symbol": ds.symbol, "timeframe": ds.timeframe, "rows": ds.rows,
                    "long_history": long_history, "execution": exec_label},
        "instrument": inst.to_dict(), "costs": costs.__dict__, "exit": exit.__dict__,
        "rules": {"one_at_a_time": one_at_a_time, "daily_loss_usd": daily_loss_usd, "daily_target_usd": daily_target_usd,
                  "account_usd": account_usd},
        "periods": out_periods, "monte_carlo": mc, "stress": stress, "whole": _whole(seq, labels, pnl, per_year, seed),
        "selection": {**{k: v for k, v in before.items() if k != "sr_values"},
                      "n_trials_used": (before["lab_trials"] + 1 + before["ledger_prior_trials"]), "deflated_sharpe_dev": dsr},
        "holdout_note": None if include_holdout or not long_history else
        "July 2023 onward is protected and was not read here. Note: older studies and the classic test button have already "
        "looked at those years for many rules, so the cleanest final test is new data after September 2026 (paper trading).",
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


def _stress(df, sig, periods, inst: Instrument, ex: DollarExit, costs: Costs, kw) -> list[dict[str, Any]]:
    """Re-run DEVELOP + VALIDATE under harsher assumptions."""
    keys = [k for k in periods if k != "holdout"]
    lo, hi = periods[keys[0]][0], periods[keys[-1]][1]
    ps = _period_signals(sig, df, ex.time_stop_bars, lo, hi)
    base = simulate_dollar(df, ps, inst, ex, costs, **kw)
    rows = [("as tested", base),
            ("costs × 2", simulate_dollar(df, ps, inst, ex, costs.scaled(2.0), **kw)),
            ("+1 tick slippage each fill", simulate_dollar(df, ps, inst, ex, costs.plus_ticks(1.0), **kw)),
            ("entries 1 bar late", simulate_dollar(df, shift_latency(df, ps, 1), inst, ex, costs, **kw))]
    if len(base) >= 20:
        rows.append(("without the best 5% of trades", base.sort_values("net_usd", ascending=False).iloc[max(1, len(base) // 20):]))
        yr = base.groupby(base["exit_time"].dt.year)["net_usd"].sum()
        if len(yr) > 1:
            rows.append((f"without the best year ({int(yr.idxmax())})", base[base["exit_time"].dt.year != yr.idxmax()]))
    out = []
    for name, t in rows:
        s = summarize(t.sort_values("entry_time") if len(t) else t, stop_usd=ex.stop_usd, contracts=ex.contracts)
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
    before = trial_counts(db, s_hash, inst.symbol)
    df, fs = _market(dataset_id, rule.atr_period)
    execution, exec_label = execution_for(db, ds)
    sig = signals(df, fs, rule, data_key=ds.sha256, execution=execution)
    periods, labels, long_history = _periods(df, False)
    keys = list(periods)
    lo_all, hi_all = periods[keys[0]][0], periods[keys[-1]][1]
    ps_all = _period_signals(sig, df, time_stop_bars, lo_all, hi_all)
    tw = twin_replicates(df, fs.atr, ps_all, horizon=time_stop_bars, B=1, seed=seed, max_end_ns=hi_all)
    tw = tw[0] if tw else ps_all.take(np.zeros(len(ps_all), dtype=bool))
    tw_costs = _twin_costs(costs, rule)
    months = pd.period_range(df.index[0].tz_localize(None), pd.Timestamp(hi_all - 1, tz="UTC").tz_localize(None), freq="M").astype(str)
    dev_days = _days(df, *periods["dev"])
    cells, monthly, daily_dev = [], [], []
    for s in stops_usd:
        for t in targets_usd:
            ex = DollarExit(float(s), None if t in (None, 0) else float(t), time_stop_bars, contracts)
            from tvie.lab.dollar import oat
            trades = simulate_dollar(df, ps_all, inst, ex, costs, execution=execution, one_at_a_time=oat(rule, one_at_a_time))
            twins = simulate_dollar(df, tw, inst, ex, tw_costs, execution=execution, one_at_a_time=oat(rule, one_at_a_time))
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
    sel = {**before, "lab_trials": before["lab_trials"] + len(cells) - 1}
    sr_cells = [x for x in (deflated_sharpe(Md[:, j], 1)["sr"] for j in range(Md.shape[1])) if np.isfinite(x)] if Md.size else []
    sel["sr_values"] = sr_cells if len(sr_cells) >= 5 else before["sr_values"]
    twin_best = max((c["dev"]["twin_avg_trade_usd"] for c in cells if c["dev"]["twin_avg_trade_usd"] is not None), default=None)
    overfit = {"n_cells": len(cells), "best_cell": {"stop_usd": cells[b]["stop_usd"], "target_usd": cells[b]["target_usd"],
                                                    **{k: cells[b][k] for k in keys}},
               "luck_line_dev": twin_best,
               "pbo": pbo_cscv(Mm) if Mm.size else {}, "spa_dev": spa(Md, iters=500, seed=seed) if Md.size else {},
               "deflated_sharpe_best_dev": _dsr(Md[:, b], sel) if Md.size else {},
               "walk_forward": _walk_forward_exit(Mm, list(months), stops_usd, targets_usd),
               "share_cells_dev_positive": float(np.mean([c["dev"]["avg_trade_usd"] is not None and c["dev"]["avg_trade_usd"] > 0 for c in cells])),
               "share_cells_both_positive": float(np.mean([all((c[k]["avg_trade_usd"] or -1) > 0 for k in keys) for c in cells]))}
    result = _clean({"rule": {"label": label, "description": rule.describe(), "spec_hash": s_hash, "hypothesis_id": hypothesis_id},
                     "dataset": {"id": ds.id, "symbol": ds.symbol, "timeframe": ds.timeframe, "execution": exec_label},
                     "instrument": inst.to_dict(), "costs": costs.__dict__, "periods": [{"key": k, "label": labels[k]} for k in keys],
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


def _whole(seq: list, labels: dict, pnl: np.ndarray, per_year: float, seed: int = 7) -> dict[str, Any]:
    """One timeline (owner 2026-11-26): the running $ of every period read, in date order, and a Monte Carlo forecast
    that starts where the NON-holdout history ends and runs to the end of 2026 (at least one year). The forecast
    resamples develop+validate trades only, so if the holdout is opened its actual line can be judged against the fan."""
    parts = [t.assign(period=k) for k, t in seq if len(t)]
    if not parts:
        return {}
    allt = pd.concat(parts, ignore_index=True).sort_values("exit_time", kind="stable")
    eq = np.cumsum(allt["net_usd"].to_numpy(float))
    step = max(1, len(eq) // 600)
    keep = np.unique(np.r_[np.arange(0, len(eq), step), len(eq) - 1])
    times = allt["exit_time"]
    hist = [{"t": times.iloc[i].strftime("%Y-%m-%d"), "y": round(float(eq[i]), 2), "p": allt["period"].iloc[i]} for i in keep]
    bounds = [{"t": allt.loc[allt["period"] == k, "exit_time"].min().strftime("%Y-%m-%d"), "label": labels.get(k, k), "key": k}
              for k, _ in seq if (allt["period"] == k).any()]
    out: dict[str, Any] = {"history": hist, "bounds": bounds}
    ins = allt[allt["period"] != "holdout"]
    if len(pnl) >= 20 and len(ins):
        t0 = ins["exit_time"].max()
        y0 = float(ins["net_usd"].sum())
        end = max(pd.Timestamp("2026-12-31", tz=t0.tz), t0 + pd.Timedelta(days=365))
        years = (end - t0).days / 365.25
        H = int(max(5, min(50_000, round(per_year * years))))
        iters = int(min(2000, max(200, 40_000_000 // H)))
        rng = np.random.default_rng(seed)
        ks = np.unique(np.linspace(0, H, min(80, H + 1)).astype(int))
        cum = np.zeros((iters, len(ks)))
        acc = np.zeros(iters)
        prev = 0
        for j, k in enumerate(ks):                       # walk forward in chunks (memory-light)
            if k > prev:
                acc += pnl[rng.integers(0, len(pnl), (iters, k - prev))].sum(axis=1)
                prev = k
            cum[:, j] = acc
        dates = [(t0 + pd.Timedelta(days=float(k) / per_year * 365.25)).strftime("%Y-%m-%d") for k in ks]
        out["forecast"] = {"start": t0.strftime("%Y-%m-%d"), "start_equity": round(y0, 2), "end": end.strftime("%Y-%m-%d"),
                           "trades": H, "trades_per_year": round(per_year, 1), "t": dates,
                           "bands": {str(q): [round(y0 + float(v), 2) for v in np.quantile(cum, q / 100, axis=0)] for q in (5, 25, 50, 75, 95)},
                           "p_end_below_start": float((cum[:, -1] < 0).mean())}
    return out
