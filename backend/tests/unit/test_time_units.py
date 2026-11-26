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
