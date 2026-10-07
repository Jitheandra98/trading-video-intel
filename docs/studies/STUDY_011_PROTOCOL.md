# Study 011 — "watched" zone rule (frozen 2026-10-06 after exploring 2012–2020 only)

Exploration: every 15m Station-zone touch 2012–2020 was replayed bar by bar (`research/zone_watch.py`,
docs/studies/zone_watch_15m_dev.csv). Frozen rule, chosen there, now tested ONCE on 2021-01…2023-06:
* Zone: 15m Station zone (STA-2.2 engine), size ≥ 1 ATR(14,15m), and either kind 4H or overlapping a same-direction
  unbroken 4H station at birth.
* Trigger: the 2nd or later touch (price enters the zone after having left it); zone not yet broken.
* Entry: limit at the near edge (gap inside → fill at the open). Stop: far edge ∓ 0.25 ATR. Target: entry ± 1.5 ATR.
  Time stop 16 bars. Fill bar gets no target credit. Cost 0.40 pt.
* Pass: VALIDATE mean R > 0 with bootstrap CI > 0. DEVELOP reference: n 2,790, +0.009 R (CI −0.013…+0.029).
