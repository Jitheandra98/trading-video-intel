"""Test configuration: every test session uses an isolated temporary data dir + SQLite DB.

Must run before any `tvie` import (settings and engine are cached)."""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="tvie-test-")
os.environ["TVIE_DATA_DIR"] = _TMP
os.environ["TVIE_DATABASE_URL"] = f"sqlite:///{_TMP}/test.db"
os.environ.setdefault("TVIE_TRANSCRIPTION_PROVIDER", "none")

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from tvie.db.session import migrate  # noqa: E402

migrate()


def make_bars(rows, start="2026-03-03 07:00", freq="5min", tz="UTC") -> pd.DataFrame:
    """rows: list of (open, high, low, close). Synthetic candles with known structure (TEST FIXTURE)."""
    idx = pd.date_range(start, periods=len(rows), freq=freq, tz=tz)
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


def flat(n, price=100.0, rng=0.5):
    return [(price, price + rng, price - rng, price) for _ in range(n)]


@pytest.fixture
def data_dir():
    return _TMP
