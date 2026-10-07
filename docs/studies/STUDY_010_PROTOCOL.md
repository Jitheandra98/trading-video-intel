# Study 010 — H-MTF: 4H Station zones as location, 15m Station zones as trigger (pre-registered 2026-10-06)

Owner's workflow (seen on screen): STATION2 on a 4H pane (bias / location) and a 15m pane (timing). Owner's instruction:
use only the zones the Station code creates, ignore its trading rules, form my own hypothesis.

Zone engine: `backend/tvie/models/station_zones.py` — faithful port of STA-2.2 zone logic (FVG, OB on BOS, 4H FVG,
touch / break / inversion states, station score = size≥1 ATR (+2) + OB (+1) + first touch (+1) + with 100-EMA trend (+1)).

## Hypothesis
H1: the FIRST touch of a 15m station (score ≥ 3 at birth) that overlaps an unbroken 4H station of the SAME direction
(group A) has higher expectancy than a 15m station first touch with no 4H overlap (group B), and than one inside an
OPPOSITE 4H station (group C). H1 also requires A > 0 after costs.
## Mechanics
4H zones from 4H bars (resampled 15m, UTC buckets); a 4H zone is usable from its bar's close and counts as broken from
the 4H bar in which its far edge traded (conservative). Entry at the next 15m open after the touch bar. Stop = 15m zone
far edge ∓ 0.5 ATR(14,15m) (STA-2.2 pad). Target 2R. Time stop 64 bars (16 h). Variant X: owner's fixed 10-pt stop /
15-pt target. One position at a time per group. Cost 0.40 pt; MGC $10/pt.
## Periods / decision
DEVELOP 2012–2020 · VALIDATE 2021–2023H1 · HOLDOUT 2023H2–2026 (opened once if A passes DEVELOP: n ≥ 150, mean R > 0,
CI > 0, A > B; and VALIDATE: n ≥ 50, mean R > 0, A > B). Paper only.
