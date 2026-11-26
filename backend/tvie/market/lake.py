"""Market data lake: one compressed Parquet file of base bars per symbol (1-minute for intraday sources, daily for
end-of-day sources), every other timeframe derived on demand and cached.

    data/market/<SYMBOL>/<base>.parquet      base bars (UTC index, float32 OHLC, float32 volume)
    data/market/<SYMBOL>/<tf>.parquet        derived cache, rebuilt when the base file changes

Why: a SQLite row per bar costs ~120 bytes; 15 years of 1-minute FX bars is ~5.5M rows. Columnar float32 Parquet
keeps the same history in ~60–90 MB, loads in well under a second, and makes 1-minute execution possible for every
market. Each (symbol, timeframe) is still registered as a normal `MarketDataset` row (storage="lake") so the Lab,
the batch and every page treat lake markets exactly like the original datasets.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.config import get_settings

LAKE_VERSION = "1"
TF_RULE = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "1h", "4h": "4h", "1d": "1D"}


def root() -> Path:
    return get_settings().path("market")


def sym_dir(symbol: str) -> Path:
    d = root() / symbol.upper()
    d.mkdir(parents=True, exist_ok=True)
    return d


def base_file(symbol: str) -> Path | None:
    d = sym_dir(symbol)
    for b in ("1m", "1d"):
        if (d / f"{b}.parquet").exists():
            return d / f"{b}.parquet"
    return None


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df[["open", "high", "low", "close"] + (["volume"] if "volume" in df.columns else [])].copy()
    if "volume" not in df.columns:
        df["volume"] = np.nan
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC") if df.index.tz is not None else pd.DatetimeIndex(df.index).tz_localize("UTC")
    df.index = df.index.as_unit("ns")
    df.index.name = "ts"
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["open", "high", "low", "close"])
    bad = (df["high"] < df[["open", "close"]].max(axis=1)) | (df["low"] > df[["open", "close"]].min(axis=1))
    df.loc[bad, "high"] = df.loc[bad, ["high", "open", "close"]].max(axis=1)      # repair inconsistent ticks
    df.loc[bad, "low"] = df.loc[bad, ["low", "open", "close"]].min(axis=1)
    return df.astype("float64")          # full precision: exact touches of $-round stops must not flip (R1-B6)


def write_base(symbol: str, df: pd.DataFrame, base: str = "1m", replace: bool = False) -> Path:
    """Merge new base bars into the symbol's file (dedupe on timestamp; new data wins). replace=True starts the file
    afresh (used when a source correction changes timestamps, so old bars must not survive)."""
    path = sym_dir(symbol) / f"{base}.parquet"
    new = _clean(df)
    if path.exists() and not replace:
        old = pd.read_parquet(path)
        new = pd.concat([old[~old.index.isin(new.index)], new]).sort_index()
    tmp = path.with_suffix(".tmp.parquet")
    new.to_parquet(tmp, compression="zstd")
    tmp.replace(path)
    for f in sym_dir(symbol).glob("*.parquet"):          # derived caches are now stale
        if f.name not in (path.name,) and not f.name.endswith(".tmp.parquet"):
            f.unlink()
    return path


def load(symbol: str, tf: str) -> pd.DataFrame:
    """Bars for (symbol, tf); derived timeframes are resampled from the base file and cached."""
    base = base_file(symbol)
    if base is None:
        raise ValueError(f"no lake data for {symbol}")
    btf = base.stem
    if tf == btf:
        df = pd.read_parquet(base)
    else:
        cache = sym_dir(symbol) / f"{tf}.parquet"
        if cache.exists() and cache.stat().st_mtime >= base.stat().st_mtime:
            df = pd.read_parquet(cache)
        else:
            if TF_RULE.get(tf) is None or (btf == "1d" and tf != "1d"):
                raise ValueError(f"cannot derive {tf} from {btf} bars")
            b = pd.read_parquet(base)
            agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
            df = b.resample(TF_RULE[tf], label="left", closed="left").agg(agg).dropna(subset=["open"])
            df.to_parquet(cache, compression="zstd")
    df = df.astype("float64")
    df.index.name = "ts"
    return df


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    st = path.stat()
    h.update(f"{path.name}|{st.st_size}|{int(st.st_mtime)}|{LAKE_VERSION}".encode())
    return h.hexdigest()


def register(db: Session, symbol: str, timeframes: list[str], *, source: str, asset_class: str) -> list[str]:
    """Create / refresh MarketDataset rows (storage='lake') for each derived timeframe."""
    from tvie.db.models import MarketDataset

    ids = []
    base = base_file(symbol)
    if base is None:
        raise ValueError(f"no lake data for {symbol}")
    for tf in timeframes:
        df = load(symbol, tf)
        sha = file_hash(base) + tf
        ds = db.scalar(select(MarketDataset).where(MarketDataset.symbol == symbol.upper(), MarketDataset.timeframe == tf,
                                                   MarketDataset.storage == "lake"))
        if ds is None:
            ds = MarketDataset(symbol=symbol.upper(), timeframe=tf, source=source, source_tz="UTC", sha256=sha[:64],
                               rows=len(df), start=df.index[0].to_pydatetime(), end=df.index[-1].to_pydatetime(),
                               has_volume=bool(df["volume"].notna().any() and df["volume"].sum() > 0),
                               quality={"asset_class": asset_class, "base": base.stem, "lake": True},
                               storage="lake", lake_symbol=symbol.upper())
            db.add(ds)
        else:
            ds.sha256, ds.rows = sha[:64], len(df)
            ds.start, ds.end = df.index[0].to_pydatetime(), df.index[-1].to_pydatetime()
            ds.source = source
        db.flush()
        ids.append(ds.id)
    db.commit()
    return ids
