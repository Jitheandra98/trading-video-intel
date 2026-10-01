# Exploratory: 4H FVG zones — react vs trade-through (DEVELOP 2012–2020 only, 1h bars)

Not a test; no validate/holdout data used. Prompted by owner (2026-10-01): "some zones are trade through zones,
not only touch and react". Script: `zone_through_dev.py`; rows: `zone_through_dev.csv`.

Definitions: arrival = first bar entering a live 4H FVG (≤3 arrivals). React = price reaches near edge + 2 ATR(1h)
in the zone's direction first. Through = a 1h close beyond the far edge first. After a through: continued = 2 ATR
further in the break direction first; reclaimed = closes back beyond the near edge first. Horizon 48 bars.

| | n | react | through |
|---|---|---|---|
| all arrivals | 4,282 | 52.2% | 46.0% |
| with 4H trend | 2,423 | 51.9% | 45.9% |
| against 4H trend | 1,837 | 52.5% | 46.2% |
| 1st / 2nd / 3rd arrival | 2,234 / 1,275 / 773 | 52.9 / 52.0 / 50.7% | 45.7 / 45.9 / 47.0% |
| slow / fast approach (tercile) | 1,428 each | 53.5 / 50.9% | 44.5 / 47.2% |

After a trade-through (n≈1,970): continued 47.2%, reclaimed 50.7%.

Reading: owner's point holds — almost half of zone arrivals trade through. But none of trend, touch count or
approach speed tells them apart in advance, and the post-break move is also ~50/50. A useful rule needs a
different, pre-arrival criterion.
