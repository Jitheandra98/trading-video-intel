"""OHLCV import (adapters), validation, storage and loading.

Adapters normalise any source into a UTC-indexed DataFrame with columns
open, high, low, close[, volume]. New sources (APIs, Parquet, brokers) only need to
implement ``MarketDataAdapter.load``.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import numpy as np
import pandas as pd
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from tvie.db.models import Bar, MarketDataset

TIME_CANDIDATES = ["timestamp", "time", "datetime", "date", "time_utc", "ts", "open_time", "date_time", "gmt time", "local time"]
TF_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "45m": 45, "1h": 60, "2h": 120, "4h": 240, "1d": 1440}


class MarketDataAdapter(Protocol):
    def load(self, path: Path, source_tz: str, time_col: str | None) -> pd.DataFrame: ...


def _to_utc_index(ts: pd.Series, source_tz: str) -> pd.DatetimeIndex:
    if pd.api.types.is_numeric_dtype(ts):
        v = ts.astype("float64")
        unit = "ms" if v.median() > 1e11 else "s"
        return pd.DatetimeIndex(pd.to_datetime(v, unit=unit, utc=True))
    dt = pd.to_datetime(ts, utc=False, format="mixed")
    if getattr(dt.dt, "tz", None) is None:
        dt = dt.dt.tz_localize(source_tz, ambiguous="infer", nonexistent="shift_forward")
    return pd.DatetimeIndex(dt.dt.tz_convert("UTC"))


def _normalise(df: pd.DataFrame, source_tz: str, time_col: str | None) -> pd.DataFrame:
    df = df.rename(columns={c: str(c).strip().lower() for c in df.columns})
    tcol = (time_col or "").lower() or next((c for c in TIME_CANDIDATES if c in df.columns), None)
    if tcol is None:
        raise ValueError(f"no timestamp column found (looked for {TIME_CANDIDATES}); pass --time-col")
    aliases = {"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume", "vol": "volume", "tick_volume": "volume"}
    df = df.rename(columns={k: v for k, v in aliases.items() if k in df.columns})
    missing = [c for c in ("open", "high", "low", "close") if c not in df.columns]
    if missing:
        raise ValueError(f"missing OHLC columns: {missing}")
    out = pd.DataFrame({c: pd.to_numeric(df[c], errors="coerce") for c in ("open", "high", "low", "close")})
    if "volume" in df.columns:
        out["volume"] = pd.to_numeric(df["volume"], errors="coerce")
    out.index = _to_utc_index(df[tcol], source_tz)
    out.index.name = "ts"
    return out


class CSVAdapter:
    def load(self, path: Path, source_tz: str = "UTC", time_col: str | None = None) -> pd.DataFrame:
        return _normalise(pd.read_csv(path), source_tz, time_col)


class JSONAdapter:
    """List of bar objects, e.g. [{"time": 1769722200, "open": ..., ...}]."""

    def load(self, path: Path, source_tz: str = "UTC", time_col: str | None = None) -> pd.DataFrame:
        data = json.loads(Path(path).read_text())
        if isinstance(data, dict):
            data = data.get("bars") or data.get("data") or next(iter(data.values()))
        return _normalise(pd.DataFrame(data), source_tz, time_col)


def validate(df: pd.DataFrame, timeframe: str) -> tuple[pd.DataFrame, dict]:
    q: dict = {"input_rows": int(len(df))}
    df = df.sort_index()
    dup = df.index.duplicated(keep="last")
    q["duplicates_removed"] = int(dup.sum())
    df = df[~dup]
    nan = df[["open", "high", "low", "close"]].isna().any(axis=1)
    q["nan_rows_removed"] = int(nan.sum())
    df = df[~nan]
    bad = (df["high"] < df[["open", "close"]].max(axis=1) - 1e-9) | (df["low"] > df[["open", "close"]].min(axis=1) + 1e-9) | (df["high"] < df["low"])
    q["inconsistent_bars_removed"] = int(bad.sum())
    df = df[~bad]
    minutes = TF_MINUTES.get(timeframe)
    if minutes and len(df) > 1:
        gaps = df.index.to_series().diff().dt.total_seconds().div(60)
        q["gaps_over_1_bar"] = int((gaps > minutes * 1.5).sum())
        q["gaps_over_1_day"] = int((gaps > 1440 * 1.5).sum())
        q["median_spacing_min"] = float(gaps.median())
        if abs(q["median_spacing_min"] - minutes) > 0.01:
            q["warning"] = f"median bar spacing {q['median_spacing_min']} min != declared timeframe {timeframe}"
    q["rows"] = int(len(df))
    return df, q


def import_ohlcv(db: Session, path: str | Path, *, symbol: str, timeframe: str, source_tz: str = "UTC",
                 time_col: str | None = None, fmt: str = "auto") -> tuple[MarketDataset, bool]:
    path = Path(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    existing = db.scalar(select(MarketDataset).where(MarketDataset.symbol == symbol.upper(),
                                                     MarketDataset.timeframe == timeframe, MarketDataset.sha256 == digest))
    if existing:
        return existing, False
    if fmt == "auto":
        fmt = "json" if path.suffix.lower() == ".json" else "csv"
    adapter: MarketDataAdapter = JSONAdapter() if fmt == "json" else CSVAdapter()
    return import_dataframe(db, adapter.load(path, source_tz, time_col), symbol=symbol, timeframe=timeframe,
                            source=str(path.name), source_tz=source_tz, digest=digest)


def import_dataframe(db: Session, df: pd.DataFrame, *, symbol: str, timeframe: str, source: str,
                     source_tz: str = "UTC", digest: str | None = None) -> tuple[MarketDataset, bool]:
    """Validate + store a UTC-indexed OHLCV frame (used by file imports and the free-data downloaders)."""
    if digest is None:
        digest = hashlib.sha256(pd.util.hash_pandas_object(df[["open", "high", "low", "close"]], index=True)
                                .values.tobytes()).hexdigest()
        existing = db.scalar(select(MarketDataset).where(MarketDataset.symbol == symbol.upper(),
                                                         MarketDataset.timeframe == timeframe,
                                                         MarketDataset.sha256 == digest))
        if existing:
            return existing, False
    df, quality = validate(df, timeframe)
    if df.empty:
        raise ValueError("no valid bars after validation")
    ds = MarketDataset(symbol=symbol.upper(), timeframe=timeframe, source=source, source_tz=source_tz,
                       sha256=digest, rows=len(df), start=df.index[0].to_pydatetime(), end=df.index[-1].to_pydatetime(),
                       has_volume=bool("volume" in df.columns and df["volume"].notna().any()), quality=quality)
    db.add(ds)
    db.flush()
    vol = df["volume"] if "volume" in df.columns else pd.Series(np.nan, index=df.index)
    rows = [{"dataset_id": ds.id, "ts": ts.to_pydatetime(), "open": float(o), "high": float(h), "low": float(l),
             "close": float(c), "volume": None if pd.isna(v) else float(v)}
            for ts, o, h, l, c, v in zip(df.index, df["open"], df["high"], df["low"], df["close"], vol)]
    for i in range(0, len(rows), 20000):
        db.execute(insert(Bar), rows[i:i + 20000])
    db.commit()
    load_bars.cache_clear()
    return ds, True


@lru_cache(maxsize=8)
def load_bars(dataset_id: str) -> pd.DataFrame:
    from tvie.db.models import MarketDataset
    from tvie.db.session import SessionLocal

    with SessionLocal() as db:
        ds = db.get(MarketDataset, dataset_id)
        if ds is not None and ds.storage == "lake":
            from tvie.market import lake

            return lake.load(ds.lake_symbol or ds.symbol, ds.timeframe)
        rows = db.execute(select(Bar.ts, Bar.open, Bar.high, Bar.low, Bar.close, Bar.volume)
                          .where(Bar.dataset_id == dataset_id).order_by(Bar.ts)).all()
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return df.set_index("ts")


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    if "volume" in df.columns:
        agg["volume"] = "sum"
    return df.resample(rule, label="left", closed="left").agg(agg).dropna(subset=["open"])
