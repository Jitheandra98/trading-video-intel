"""Test one rule on every market at once.

A rule that captures something real about how markets move should work in more than one market. Dollar exits do not
transfer between markets ($150 on gold is not $150 on EUR/USD), so this mode sets risk in volatility units — stop =
k × ATR(14), target = R × stop — and reports, per market, the average result in R (comparable everywhere) and in $ per
contract (that market's own contract). Every market is judged on its own DEVELOP and VALIDATE years, against
random-time twins with the same exits; the protected holdout (July 2023 →) is not read.
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

import numpy as np
from scipy import stats as sps
from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.backtest.random_exits_service import _market
from tvie.config import get_settings
from tvie.db.models import LabRun, MarketDataset
from tvie.lab.dollar import DollarExit, signals, simulate_dollar
from tvie.lab.instruments import Costs, instrument_for
from tvie.lab.metrics import summarize
from tvie.lab.service import (timing_exec, _clean, _for_tf, _period_signals, _periods, _placebo, _twin_costs, execution_for, resolve,
                              spec_hash)
from tvie.market.universe import UNIVERSE


def markets_for(db: Session, timeframe: str, symbols: list[str] | None = None) -> list[MarketDataset]:
    rows = db.scalars(select(MarketDataset).where(MarketDataset.storage == "lake", MarketDataset.timeframe == timeframe)).all()
    if symbols:
        want = {s.upper() for s in symbols}
        rows = [d for d in rows if d.symbol in want]
    return sorted(rows, key=lambda d: (UNIVERSE[d.symbol].asset_class if d.symbol in UNIVERSE else "z", d.symbol))


def across_markets(db: Session, *, timeframe: str = "1h", hypothesis_id: str | None = None, spec: dict | None = None,
                   variant: str = "auto", stop_atr: float = 1.0, target_r: float | None = 2.0, time_stop_bars: int = 48,
                   contracts: int = 1, placebo_sets: int = 20, symbols: list[str] | None = None, seed: int = 7,
                   record: bool = True, progress: Callable[[int, int], None] | None = None,
                   stop_usd: float | None = None, target_usd: float | None = None) -> dict[str, Any]:
    # owner 2026-11-26: dollar mode — the SAME $ stop / $ target per contract on every market (each market's own
    # default contract), instead of volatility units. $ means a different price distance on each market.
    if stop_usd:
        ex = DollarExit(stop_usd, target_usd, time_stop_bars, contracts)
    else:
        ex = DollarExit(time_stop_bars=time_stop_bars, contracts=contracts, stop_atr=stop_atr, target_r=target_r)
    ex.validate()
    rule0, label = resolve(db, hypothesis_id=hypothesis_id, spec=spec, variant=variant)
    mkts = markets_for(db, timeframe, symbols)
    if not mkts:
        raise ValueError(f"no downloaded markets with {timeframe} data — download markets on the Market Data page first")
    rows, t0 = [], time.time()
    for i, ds in enumerate(mkts):
        rule = _for_tf(rule0, timeframe)
        inst = instrument_for(ds.symbol)
        costs = Costs.default(inst)
        df, fs = _market(ds.id, rule.atr_period)
        sig = signals(df, fs, rule, data_key=ds.sha256, execution=timing_exec(db, ds, rule))
        execution, exec_label = execution_for(db, ds, prefer="5m")
        periods, labels, long_history = _periods(df, False)
        from tvie.lab.dollar import oat
        kw = dict(execution=execution, one_at_a_time=oat(rule, True))
        row = {"symbol": ds.symbol, "asset_class": UNIVERSE[ds.symbol].asset_class if ds.symbol in UNIVERSE else "?",
               "instrument": inst.symbol, "dataset_id": ds.id, "execution": exec_label, "long_history": long_history}
        for key, (lo, hi) in periods.items():
            ps = _period_signals(sig, df, time_stop_bars, lo, hi)
            trades = simulate_dollar(df, ps, inst, ex, costs, **kw)
            pl = (_placebo(df, fs, ps, trades, inst, ex, _twin_costs(costs, rule), kw, B=placebo_sets, seed=seed + i, hi=hi)
                  if len(trades) else {})
            sm = summarize(trades, contracts=contracts)
            r = trades["r"].to_numpy(float) if len(trades) else np.zeros(0)
            row[key] = {"label": labels[key], "n": sm.get("n", 0), "avg_r": float(r.mean()) if len(r) else None,
                        "avg_trade_usd": sm.get("avg_trade_usd"), "win_rate": sm.get("win_rate"),
                        "profit_factor": sm.get("profit_factor"), "vs_twin_usd": pl.get("diff"), "vs_twin_p": pl.get("p")}
        d, v = row["dev"], row["val"]
        if not d["n"]:
            row["status"] = "no trades"
        elif (d["avg_r"] or -1) > 0 and (v["avg_r"] or -1) > 0:
            row["status"] = "positive both" + (" · beats random" if (d.get("vs_twin_p") or 1) <= 0.05 and (v.get("vs_twin_p") or 1) <= 0.05 else "")
        elif (d["avg_r"] or -1) > 0:
            row["status"] = "develop only"
        else:
            row["status"] = "negative"
        rows.append(row)
        if progress:
            progress(i + 1, len(mkts))
    traded = [r for r in rows if r["dev"]["n"] and r["val"]["n"]]
    pos_val = sum(1 for r in traded if (r["val"]["avg_r"] or -1) > 0)
    both = sum(1 for r in traded if (r["dev"]["avg_r"] or -1) > 0 and (r["val"]["avg_r"] or -1) > 0)
    beat = sum(1 for r in traded if (r["dev"].get("vs_twin_p") or 1) <= 0.05 and (r["val"].get("vs_twin_p") or 1) <= 0.05)
    summary = {
        "markets": len(rows), "markets_traded": len(traded), "positive_in_validate": pos_val, "positive_both": both,
        "beat_random_both": beat,
        # under "no edge anywhere" each market is ~a coin flip in validate. Markets share factors (USD, risk),
        # so this p-value is optimistic — shown as a rough guide only (R1-B7)
        "sign_test_p_validate": float(sps.binomtest(pos_val, len(traded), 0.5, alternative="greater").pvalue) if traded else None,
        "median_dev_r": float(np.median([r["dev"]["avg_r"] for r in traded])) if traded else None,
        "median_val_r": float(np.median([r["val"]["avg_r"] for r in traded])) if traded else None,
    }
    result = _clean({"rule": {"label": label, "description": rule0.describe(), "spec_hash": spec_hash(rule0),
                              "hypothesis_id": hypothesis_id},
                     "timeframe": timeframe, "exit": ({"stop_usd": stop_usd, "target_usd": target_usd, "time_stop_bars": time_stop_bars,
                                                       "contracts": contracts, "mode": "usd"} if stop_usd else
                                                      {"stop_atr": stop_atr, "target_r": target_r, "time_stop_bars": time_stop_bars,
                                                       "contracts": contracts, "mode": "atr"}),
                     "placebo_sets": placebo_sets, "summary": summary, "rows": rows,
                     "minutes": round((time.time() - t0) / 60, 1)})
    if record:
        # one registry row per market, under that market's instrument -> trials count in each market family (R1-B7)
        first = None
        for row in rows:
            run = LabRun(kind="cross_market", hypothesis_id=hypothesis_id, rule_label=label, spec_hash=spec_hash(rule0),
                         spec=rule0.model_dump(), dataset_id=row["dataset_id"], instrument=row["instrument"],
                         params={"timeframe": timeframe, "exit": result["exit"]}, n_variants=1,
                         periods_read=["dev", "val"], holdout_opened=False, dev_sharpe=None,
                         summary={"dev": row["dev"], "val": row["val"]})
            db.add(run)
            first = first or run
        db.commit()
        result["run_id"] = first.id
        (get_settings().path("lab") / f"xmkt_{first.id}.json").write_text(json.dumps(result))
    return result


def load_cross(run_id: str) -> dict[str, Any]:
    p = get_settings().path("lab") / f"xmkt_{run_id}.json"
    if not p.exists():
        raise ValueError("cross-market result not found")
    return json.loads(p.read_text())
