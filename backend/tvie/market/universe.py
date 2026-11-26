"""The market universe: every market the engine can download for free and test, beyond gold.

Sources (all public and free; polite, one request at a time):
* HistData.com — 1-minute bars for FX majors, metals, index CFDs, oil and the dollar index (same source as gold).
* data.binance.vision — Binance's public bulk archive of 1-minute crypto klines.
* Yahoo Finance (yfinance) — full DAILY history for stocks and ETFs (free intraday stock history is only ~60 days,
  so long intraday stock tests are not possible from free data — stated, not hidden).

Downloads are converted into the Parquet market lake (tvie.market.lake). Raw zips are kept as the originals (charter:
preserve originals), so the lake can always be rebuilt from them without downloading again.
"""
from __future__ import annotations

import io
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import pandas as pd

from tvie.config import get_settings
from tvie.log import get_logger
from tvie.market import lake

log = get_logger("tvie.universe")


@dataclass(frozen=True)
class Market:
    symbol: str
    source: str          # histdata | binance | yahoo_daily
    ref: str             # symbol at the source
    asset_class: str     # fx | metal | index | energy | crypto | stock | etf
    instrument: str      # key in tvie.lab.instruments.INSTRUMENTS
    since: int = 2012


UNIVERSE: dict[str, Market] = {m.symbol: m for m in [
    Market("XAUUSD", "histdata", "XAUUSD", "metal", "MGC"),
    Market("XAGUSD", "histdata", "XAGUSD", "metal", "SIL"),
    Market("EURUSD", "histdata", "EURUSD", "fx", "EURUSD"),
    Market("GBPUSD", "histdata", "GBPUSD", "fx", "GBPUSD"),
    Market("USDJPY", "histdata", "USDJPY", "fx", "USDJPY"),
    Market("AUDUSD", "histdata", "AUDUSD", "fx", "AUDUSD"),
    Market("USDCAD", "histdata", "USDCAD", "fx", "USDCAD"),
    Market("USDCHF", "histdata", "USDCHF", "fx", "USDCHF"),
    Market("NZDUSD", "histdata", "NZDUSD", "fx", "NZDUSD"),
    Market("SPXUSD", "histdata", "SPXUSD", "index", "MES"),
    Market("NSXUSD", "histdata", "NSXUSD", "index", "MNQ"),
    Market("UDXUSD", "histdata", "UDXUSD", "index", "DX"),
    Market("WTIUSD", "histdata", "WTIUSD", "energy", "MCL"),
    Market("BTCUSDT", "binance", "BTCUSDT", "crypto", "MBT", since=2017),
    Market("ETHUSDT", "binance", "ETHUSDT", "crypto", "MET", since=2017),
] + [Market(t, "yahoo_daily", t, "etf" if t in ("SPY", "QQQ", "IWM", "DIA", "GLD", "SLV", "TLT", "XLE", "XLF", "XLK")
            else "stock", "STOCK", since=1990)
     for t in ("SPY", "QQQ", "IWM", "DIA", "GLD", "SLV", "TLT", "XLE", "XLF", "XLK", "AAPL", "MSFT", "NVDA", "AMZN",
               "GOOGL", "META", "TSLA", "JPM", "XOM", "BRK-B", "V", "UNH", "JNJ", "WMT", "PG", "HD", "KO", "PEP", "COST",
               "NFLX", "AMD", "INTC", "BA", "DIS", "CAT")]}

INTRADAY_TFS = ["1m", "5m", "15m", "1h", "4h"]


def _histdata(m: Market, start_year: int, end_year: int | None, on_progress: Callable | None, rebuild: bool = False) -> int:
    from tvie.market.sources import _histdata_file, _parse_histdata_zip

    now = datetime.now(timezone.utc)
    end_year = end_year or now.year
    raw_dir = get_settings().path("raw", "histdata", m.ref.lower())
    rows, first = 0, True
    for y in range(max(start_year, m.since), end_year + 1):
        parts: list[int | None] = [None] if y < now.year else list(range(1, now.month + 1))
        frames = []
        for mo in parts:
            label = f"{y}" + (f"-{mo:02d}" if mo else "")
            try:
                f = _histdata_file(m.ref, y, mo, 2.0)
                frames.append(_parse_histdata_zip(f))
            except Exception as exc:  # noqa: BLE001 - e.g. a month not yet published
                log.warning("universe.histdata_missing", symbol=m.symbol, period=label, error=str(exc)[:120])
            time.sleep(2.0)
        if frames:
            df = pd.concat(frames)
            lake.write_base(m.symbol, df, "1m", replace=first and rebuild)
            first = False
            rows += len(df)
            if on_progress:
                on_progress(m.symbol, str(y), len(df))
    return rows


def _binance(m: Market, start_year: int, end_year: int | None, on_progress: Callable | None) -> int:
    import httpx

    now = datetime.now(timezone.utc)
    end_year = end_year or now.year
    rows = 0
    with httpx.Client(timeout=120, headers={"User-Agent": "tvie-research/0.2"}) as c:
        for y in range(max(start_year, m.since), end_year + 1):
            frames = []
            for mo in range(1, 13):
                if (y, mo) >= (now.year, now.month):
                    break
                url = f"https://data.binance.vision/data/spot/monthly/klines/{m.ref}/1m/{m.ref}-1m-{y}-{mo:02d}.zip"
                r = c.get(url)
                if r.status_code != 200 or not r.content.startswith(b"PK"):
                    continue
                with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                    name = z.namelist()[0]
                    k = pd.read_csv(io.BytesIO(z.read(name)), header=None, usecols=[0, 1, 2, 3, 4, 5],
                                    names=["t", "open", "high", "low", "close", "volume"])
                k = k[pd.to_numeric(k["t"], errors="coerce").notna()]
                t = k.pop("t").astype("int64")
                unit = "us" if t.iloc[0] > 10**14 else "ms"          # Binance switched to microseconds in 2025
                k.index = pd.to_datetime(t, unit=unit, utc=True)
                frames.append(k.astype(float))
                time.sleep(0.5)
            if frames:
                df = pd.concat(frames)
                lake.write_base(m.symbol, df, "1m")
                rows += len(df)
                if on_progress:
                    on_progress(m.symbol, str(y), len(df))
    return rows


def _yahoo_daily(m: Market, on_progress: Callable | None) -> int:
    import yfinance as yf

    df = yf.download(m.ref, period="max", interval="1d", auto_adjust=True, progress=False, multi_level_index=False)
    if df is None or df.empty:
        raise RuntimeError(f"Yahoo returned no daily data for {m.ref}")
    df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
    idx = pd.DatetimeIndex(df.index)
    df.index = (idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC"))
    df = df[df.index.year >= m.since]
    lake.write_base(m.symbol, df, "1d")
    if on_progress:
        on_progress(m.symbol, "all", len(df))
    return len(df)


def ingest(symbol: str, *, start_year: int = 2012, end_year: int | None = None,
           on_progress: Callable | None = None, rebuild: bool = False) -> dict:
    """Download (or update) one market into the lake and register its datasets."""
    from tvie.db.session import SessionLocal

    m = UNIVERSE.get(symbol.upper())
    if m is None:
        raise ValueError(f"unknown market {symbol}; known: {', '.join(UNIVERSE)}")
    t0 = time.time()
    if m.source == "histdata":
        rows = _histdata(m, start_year, end_year, on_progress, rebuild)
    elif m.source == "binance":
        rows = _binance(m, start_year, end_year, on_progress)
    else:
        rows = _yahoo_daily(m, on_progress)
    tfs = INTRADAY_TFS if m.source != "yahoo_daily" else ["1d"]
    with SessionLocal() as db:
        ids = lake.register(db, m.symbol, tfs, source=f"{m.source} {m.ref} (market lake)", asset_class=m.asset_class)
    base = lake.base_file(m.symbol)
    return {"symbol": m.symbol, "rows_added": rows, "datasets": ids, "minutes": round((time.time() - t0) / 60, 1),
            "lake_mb": round(base.stat().st_size / 1e6, 1) if base else 0}


def rebuild_from_zips(symbol: str) -> dict:
    """Rebuild a HistData market's lake file from the raw zips on disk (no download) — e.g. after a clock fix."""
    from tvie.db.session import SessionLocal
    from tvie.market.sources import _parse_histdata_zip

    m = UNIVERSE[symbol.upper()]
    raw = get_settings().path("raw", "histdata", m.ref.lower())
    zips = sorted(raw.glob("*.zip"))
    if not zips:
        raise ValueError(f"no raw zips for {symbol}")
    clocks = {}
    for i, z in enumerate(zips):
        df = _parse_histdata_zip(z)
        clocks[z.name] = df.attrs.get("clock")
        lake.write_base(m.symbol, df, "1m", replace=(i == 0))
    with SessionLocal() as db:
        ids = lake.register(db, m.symbol, INTRADAY_TFS, source=f"histdata {m.ref} (market lake)", asset_class=m.asset_class)
    return {"symbol": m.symbol, "zips": len(zips), "clocks": clocks, "datasets": ids}


def import_existing_xauusd() -> dict:
    """Move the gold 1-minute history we already have (raw HistData zips, kept) into the lake — no download."""
    from tvie.db.session import SessionLocal
    from tvie.market.sources import _parse_histdata_zip

    raw = get_settings().path("raw", "histdata", "xauusd")
    zips = sorted(raw.glob("*.zip"))
    for i, z in enumerate(zips):
        lake.write_base("XAUUSD", _parse_histdata_zip(z), "1m", replace=(i == 0))
    with SessionLocal() as db:
        ids = lake.register(db, "XAUUSD", INTRADAY_TFS, source="histdata XAUUSD (market lake)", asset_class="metal")
    return {"zips": len(zips), "datasets": ids, "lake_mb": round(lake.base_file("XAUUSD").stat().st_size / 1e6, 1)}


def status() -> list[dict]:
    out = []
    for m in UNIVERSE.values():
        b = lake.base_file(m.symbol)
        out.append({"symbol": m.symbol, "asset_class": m.asset_class, "source": m.source, "instrument": m.instrument,
                    "in_lake": b is not None, "base": b.stem if b else None,
                    "mb": round(b.stat().st_size / 1e6, 1) if b else 0})
    return out


def lake_path() -> Path:
    return lake.root()
