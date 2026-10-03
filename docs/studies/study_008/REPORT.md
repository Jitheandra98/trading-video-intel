# Study 008 — report: intraday momentum in gold (rejected)

Protocol: `docs/studies/STUDY_008_PROTOCOL.md`. 1 MGC, cost 0.35 pt ($3.50).

| Rule | DEVELOP 2016–2020 $/trade (CI) | VALIDATE 2021–2023H1 | HOLDOUT 2023H2–2026 |
|---|---|---|---|
| Primary: sign(overnight+first half hour) → trade 13:00–13:30 ET | −3.61 (−4.68…−2.53), n 1,257 | −3.61 (−5.58…−1.70), n 547 | **−5.11 (−9.82…−0.19)**, n 811 |
| B: only when 12:30–13:00 agrees | −2.97 | −2.21 | not opened |
| Random direction | −2.90 | −4.45 | — |
| Always long | −3.91 | −1.50 | — |

The predicted direction is worth about $0 before costs; every variant loses roughly the cost of the trade. The effect
documented for the S&P 500 does not exist in gold's last COMEX half hour. Rejected.
