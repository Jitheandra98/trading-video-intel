# Study 013: Rules with published evidence ("what institutions trade")

Pre-registered 2026-11-26 before any result was computed. The owner asked: "build any rules New York institutions use … bring it into profit … give me the set of rules that works."

## Why these rules
Six earlier studies (Study 012 and the ledger of ~8,000 variants) found no edge in ICT/SMC entries after costs. This study tests effects that have peer-reviewed or practitioner evidence. Each one has a known mechanism: flows, hedging or risk premia. None of them is a chart pattern.

| ID | Rule | Evidence | Markets |
|---|---|---|---|
| F1 | Intraday momentum. The return from the prior 16:00 close to 10:00 ET predicts the last half hour; trade 15:30–16:00 in that direction. | Gao, Han, Li & Zhou (2018, JFE) | SPX, NSX |
| F2 | Opening-range breakout. Trade in the direction of the first N-min candle after 09:30 ET (gold: after 08:20 ET). Stop at the opposite end of the range; exit at the session close. | Zarattini, Barbon & Aziz (2023/24) | SPX, NSX, XAU |
| F3 | Overnight drift. Long index futures from 16:00 to 09:30 the next day. | Kelly & Clark; Lou, Polk & Skouras (2019) | SPX, NSX |
| F4 | Turn of the month. Long from the last trading day to the 3rd trading day of the new month. | Lakonishok & Smidt (1988); McConnell & Xu (2008) | SPY, QQQ, IWM |
| F6 | Time-series momentum. Sign of the past 1/3/12-month return; hold one month; equal-risk portfolio. | Moskowitz, Ooi & Pedersen (2012) | XAU, XAG, SPX, NSX, 7 FX, BTC |
| F7 | Month-end FX fix rebalancing. On the last trading day, 10:00–11:00 ET (the London 4 pm fix): if SPX rose that month, sell USD; if it fell, buy USD. | Melvin & Prins (2015) | 7 FX majors |
| F8 | Gold by session. Long 18:00–03:00 ET (Asia); short 08:20–13:30 ET (COMEX day). | session-decomposition studies of gold returns | XAU |
| F9 | Crypto intraday momentum. The return in the first half hour after 00:00 UTC predicts the last half hour of the UTC day. | Wen et al. (2022) | BTC, ETH |
| F10 | Pre-holiday. Long the day before a US market holiday. | Ariel (1990) | SPY, QQQ |

## Variants (the complete list; nothing gets added after results are seen)
- **F1:** {signal from prior close vs 09:30–10:00 only} × {hold the last 30 vs last 60 min}
- **F2:** opening range 5 / 15 / 30 min
- **F3:** one variant per market
- **F4:** windows {−1..+3, −1..+2}
- **F6:** lookback 1 / 3 / 12 months
- **F7:** the documented sign only
- **F8:** the two legs
- **F9:** BTC and ETH
- **F10:** one variant

## Costs (round trip, charged on every trade)
| Market | Instrument | Round-trip cost |
|---|---|---|
| SPX | MES | $4.00 (0.80 pt) |
| NSX | MNQ | $2.50 (1.25 pt) |
| XAU | MGC | $4.00 (0.40 pt) |
| FX | per standard lot | $13 (≈1.3 pips majors) |
| BTC | MBT | $10 per 0.1 BTC (100 pt) |
| ETH | MET | $2.50 per 0.1 ETH |
| ETFs | — | $0.02 per share |

The stress test doubles every cost.

## Periods
| Period | Dates |
|---|---|
| Discovery | 2012-01 to 2019-12 |
| Validation | 2020-01 to 2023-06 |
| Holdout | **2023-07 onward. Locked; not opened in this study.** |

## Pass bar (all must hold)
1. Discovery: mean after cost > 0 with t ≥ 2.0, and ≥ 60 % of years positive.
2. Validation: mean after cost > 0 with t ≥ 1.0.
3. Validation still > 0 with costs doubled.

**STRONG** additionally requires a deflated Sharpe ≥ 0.95 on discovery, counting every variant in this study as a trial.

Everything is reported, including all failures. A rule that passes is a candidate for forward paper-trading only. It is not a live-trading recommendation (charter: no live risk).
