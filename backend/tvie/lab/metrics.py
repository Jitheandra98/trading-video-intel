"""Dollar statistics for a trade list (one row per trade, `net_usd` after costs)."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def _r(v, d: int = 2):
    if v is None:
        return None
    v = float(v)
    return round(v, d) if np.isfinite(v) else None


def max_drawdown_usd(pnl: np.ndarray) -> tuple[float, int]:
    """(max drawdown in $, length in trades) of the cumulative trade P&L, starting from 0."""
    if not len(pnl):
        return 0.0, 0
    eq = np.r_[0.0, np.cumsum(pnl)]
    peak = np.maximum.accumulate(eq)
    dd = peak - eq
    i = int(dd.argmax())
    j = int(np.flatnonzero(eq[: i + 1] == peak[i])[-1]) if i else 0
    return float(dd.max()), i - j


def daily_pnl(trades: pd.DataFrame, all_days: np.ndarray | None = None) -> pd.Series:
    """Net $ per trading day (by exit day); days without trades are 0 when `all_days` is given."""
    s = trades.groupby("day")["net_usd"].sum() if len(trades) else pd.Series(dtype=float)
    if all_days is not None:
        s = s.reindex(all_days, fill_value=0.0)
    return s.astype(float)


def summarize(trades: pd.DataFrame, *, stop_usd: float | None = None, contracts: int = 1,
              all_days: np.ndarray | None = None) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {"n": 0}
    net = trades["net_usd"].to_numpy(float)
    wins, losses = net[net > 0], net[net < 0]
    gp, gl = wins.sum(), -losses.sum()
    dd, dd_len = max_drawdown_usd(net)
    d = daily_pnl(trades, all_days)
    sd = d.std(ddof=1) if len(d) > 1 else np.nan
    dn = d[d < 0]
    down = np.sqrt((np.minimum(d, 0) ** 2).mean()) if len(d) else np.nan
    streak = longest = 0
    for x in net:
        streak = streak + 1 if x < 0 else 0
        longest = max(longest, streak)
    months = trades.groupby(trades["exit_time"].dt.strftime("%Y-%m"))["net_usd"].sum() if n else pd.Series(dtype=float)
    span_days = max(1.0, (trades["exit_time"].max() - trades["entry_time"].min()).total_seconds() / 86400)
    cost = trades["cost_usd"].to_numpy(float)
    out = {
        "n": n, "net_usd": _r(net.sum()), "gross_usd": _r(trades["gross_usd"].sum()), "cost_usd": _r(cost.sum()),
        "avg_trade_usd": _r(net.mean()), "median_trade_usd": _r(np.median(net)),
        "win_rate": _r(len(wins) / n, 4), "avg_win_usd": _r(wins.mean()) if len(wins) else None,
        "avg_loss_usd": _r(losses.mean()) if len(losses) else None,
        "profit_factor": _r(gp / gl, 3) if gl > 0 else None,
        "max_drawdown_usd": _r(dd), "max_drawdown_trades": dd_len, "longest_losing_streak": longest,
        "best_trade_usd": _r(net.max()), "worst_trade_usd": _r(net.min()),
        "trades_per_month": _r(n / (span_days / 30.44), 1),
        "share_months_positive": _r((months > 0).mean(), 3) if len(months) else None,
        "sharpe_daily_ann": _r(d.mean() / sd * np.sqrt(TRADING_DAYS), 3) if sd and np.isfinite(sd) and sd > 0 else None,
        "sortino_daily_ann": _r(d.mean() / down * np.sqrt(TRADING_DAYS), 3) if down and np.isfinite(down) and down > 0 else None,
        "worst_day_usd": _r(d.min()) if len(d) else None, "days": int(len(d)), "days_with_loss": int(len(dn)),
        "avg_cost_usd": _r(cost.mean()),
        "outcomes": trades["outcome"].value_counts().to_dict(),
        "avg_mae_usd": _r(trades["mae_usd"].mean()), "avg_mfe_usd": _r(trades["mfe_usd"].mean()),
        "long_share": _r((trades["direction"] == "long").mean(), 3),
    }
    if stop_usd:
        out["cost_share_of_stop"] = _r(cost.mean() / (stop_usd * contracts), 3)   # how much of the risk is fees
    return out


def by_year(trades: pd.DataFrame) -> list[dict[str, Any]]:
    if not len(trades):
        return []
    g = trades.groupby(trades["exit_time"].dt.year)["net_usd"]
    return [{"year": int(y), "n": int(s.count()), "net_usd": _r(s.sum()), "avg_trade_usd": _r(s.mean()),
             "win_rate": _r((s > 0).mean(), 3)} for y, s in g]


def equity_points(trades: pd.DataFrame, max_points: int = 400) -> list[dict[str, Any]]:
    if not len(trades):
        return []
    eq = np.cumsum(trades["net_usd"].to_numpy(float))
    t = trades["exit_time"]
    step = max(1, len(eq) // max_points)
    keep = np.r_[np.arange(0, len(eq), step), len(eq) - 1]
    keep = np.unique(keep)
    return [{"i": int(i + 1), "t": t.iloc[i].strftime("%Y-%m-%d"), "equity": _r(eq[i])} for i in keep]
