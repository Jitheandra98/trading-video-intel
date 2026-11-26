"""Free market-data sources (downloaded, cached, normalised to UTC, imported as datasets).

* HistData.com — free 1-minute FX/metals bars (e.g. XAUUSD) going back many years. No official API: this
  replays the site's own download form, politely (one request at a time, a pause between files, files cached
  so nothing is fetched twice). HistData documents "EST without DST", but cross-checking against CME gold futures
  (Yahoo) and a TradingView export shows the timestamps FOLLOW New York daylight saving (summer bars are 1h
  off under a fixed UTC-5 reading). We therefore localise with America/New_York.
* Yahoo Finance (yfinance) — real CME futures continuous contracts (NQ=F, ES=F, GC=F, MGC=F). Free but short
  intraday history: ~730 days of 1h, ~60 days of 5m/15m, ~7 days of 1m.

Raw downloads live in data/raw/<source>/ so imports are reproducible and auditable.
"""
from __future__ import annotations

import io
import re
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from tvie.config import get_settings
from tvie.log import get_logger

log = get_logger("tvie.sources")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) tvie-research/0.1"


# ------------------------------------------------------------------ HistData


def _histdata_file(pair: str, year: int, month: int | None, pause: float) -> Path:
    import httpx

    raw = get_settings().path("raw", "histdata", pair.lower())
    name = f"{pair}_{year}" + (f"{month:02d}" if month else "") + ".zip"
    dest = raw / name
    if dest.exists() and dest.stat().st_size > 1000:
        return dest
    last: Exception | None = None
    for attempt in range(4):  # HistData often drops slow connections mid-file
        try:
            return _histdata_download(pair, year, month, pause, dest)
        except Exception as exc:  # noqa: BLE001
            last = exc
            log.warning("histdata.retry", period=name, attempt=attempt + 1, error=str(exc)[:100])
            time.sleep(30 * (attempt + 1))
    raise RuntimeError(f"HistData: {name} failed after retries: {last}")


def _histdata_download(pair: str, year: int, month: int | None, pause: float, dest: Path) -> Path:
    import httpx

    page = (f"https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/"
            f"{pair.lower()}/{year}" + (f"/{month}" if month else ""))
    with httpx.Client(headers={"User-Agent": UA}, timeout=120, follow_redirects=True) as c:
        html = c.get(page).text
        tk = re.search(r'name="tk" id="tk" value="([^"]+)"', html)
        if not tk:
            raise RuntimeError(f"HistData: no download token on {page} (no data for that period?)")
        datemonth = f"{year}{month:02d}" if month else str(year)
        time.sleep(pause)
        r = c.post("https://www.histdata.com/get.php", headers={"Referer": page}, timeout=900,
                   data={"tk": tk.group(1), "date": str(year), "datemonth": datemonth, "platform": "ASCII",
                         "timeframe": "M1", "fxpair": pair.upper()})
    if r.status_code != 200 or not r.content.startswith(b"PK"):
        raise RuntimeError(f"HistData: download failed for {pair} {datemonth} (HTTP {r.status_code})")
    tmp = dest.with_suffix(".part")
    tmp.write_bytes(r.content)
    zipfile.ZipFile(tmp).testzip()  # reject truncated archives
    tmp.rename(dest)
    return dest


def _parse_histdata_zip(path: Path) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z:
        csv = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        df = pd.read_csv(io.BytesIO(z.read(csv)), sep=";", header=None,
                         names=["ts", "open", "high", "low", "close", "volume"])
    ts = pd.DatetimeIndex(pd.to_datetime(df.pop("ts"), format="%Y%m%d %H%M%S"))
    # HistData's clock is EET/EEST minus 7 hours (audit R1-B1, 2026-11-25): equal to New York time when the US and
    # EU are both on summer or both on winter time, but 1 hour behind New York in the ~4 weeks a year when their
    # clock changes differ. Verified: daily reopen at 18:00 ET on every weekday; same-hour correlation with CME gold
    # 0.94 in all weeks (was 0.09 in mismatch weeks under the old America/New_York reading).
    # The repeated hour at the autumn change is ambiguous -> dropped (about one hour per year).
    df.index = (ts + pd.Timedelta(hours=7)).tz_localize("Europe/Athens", ambiguous="NaT", nonexistent="shift_forward")
    df = df[df.index.notna()]
    df.index = df.index.tz_convert("UTC")
    df.index.name = "ts"
    return df


def fetch_histdata(pair: str, start_year: int, end_year: int | None = None, pause: float = 2.0,
                   on_progress=None) -> pd.DataFrame:
    """1-minute bars for [start_year, end_year]. Completed years come as yearly files; the current year as
    monthly files (HistData's own layout)."""
    now = datetime.now(timezone.utc)
    end_year = end_year or now.year
    frames, failures = [], []
    for y in range(start_year, end_year + 1):
        parts: list[int | None] = [None] if y < now.year else list(range(1, now.month + 1))
        for m in parts:
            label = f"{y}" + (f"-{m:02d}" if m else "")
            try:
                f = _histdata_file(pair, y, m, pause)
                frames.append(_parse_histdata_zip(f))
                if on_progress:
                    on_progress(label, len(frames[-1]))
            except Exception as exc:  # noqa: BLE001 - e.g. current month not published yet
                failures.append((label, str(exc)[:120]))
                log.warning("histdata.missing", period=label, error=str(exc)[:120])
            time.sleep(pause)
    if not frames:
        raise RuntimeError(f"HistData: nothing downloaded for {pair}: {failures[:3]}")
    df = pd.concat(frames).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    df.attrs["failures"] = failures
    return df


# ------------------------------------------------------------------ Yahoo Finance

YAHOO_LIMITS = {"1m": "7d", "5m": "60d", "15m": "60d", "30m": "60d", "1h": "730d", "1d": "max"}


def fetch_yahoo(ticker: str, interval: str) -> pd.DataFrame:
    import yfinance as yf

    period = YAHOO_LIMITS[interval]
    df = yf.download(ticker, period=period, interval=interval, auto_adjust=False, progress=False, prepost=True,
                     multi_level_index=False)
    if df is None or df.empty:
        raise RuntimeError(f"Yahoo returned no data for {ticker} {interval}")
    df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
    idx = pd.DatetimeIndex(df.index)
    df.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    df.index.name = "ts"
    raw = get_settings().path("raw", "yahoo")
    df.to_csv(raw / f"{ticker.replace('=', '_')}_{interval}_{datetime.now(timezone.utc):%Y%m%d}.csv")
    return df.dropna()


# ------------------------------------------------------------------ helpers


def resample_ohlcv(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    from tvie.market.store import TF_MINUTES, resample

    minutes = TF_MINUTES[timeframe]
    return resample(df, f"{minutes}min")
