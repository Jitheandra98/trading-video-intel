"""Guard against pandas-3 datetime-resolution bugs (audit R1-B2): integer time arithmetic must go through ns."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "tvie"


def test_no_bare_asi8_arithmetic():
    bad = []
    for f in ROOT.rglob("*.py"):
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if ".asi8" in line and 'as_unit("' not in line and "_ns(" not in line:
                bad.append(f"{f.relative_to(ROOT)}:{i}: {line.strip()}")
    assert not bad, "use .as_unit('ns').asi8:\n" + "\n".join(bad)


def test_histdata_clock_is_calibrated_per_file():
    """FOMC March statements (14:00 New York) must land at 14:00 New York in every gold year (audit R2-1)."""
    import pandas as pd
    import pytest
    from tvie.market.sources import _parse_histdata_zip

    raw = Path(__file__).resolve().parents[3] / "data" / "raw" / "histdata" / "xauusd"
    fomc = {2016: "2016-03-16", 2018: "2018-03-21", 2022: "2022-03-16", 2024: "2024-03-20"}
    for y, day in fomc.items():
        z = raw / f"XAUUSD_{y}.zip"
        if not z.exists():
            pytest.skip("raw gold zips not present")
        d = _parse_histdata_zip(z)
        et = d.index.tz_convert("America/New_York")
        s = d[(et.date == pd.Timestamp(day).date()) & (et.hour >= 13) & (et.hour < 16)]
        spike = (s.high - s.low).idxmax().tz_convert("America/New_York")
        assert spike.hour == 14 and spike.minute < 5, (y, spike)
