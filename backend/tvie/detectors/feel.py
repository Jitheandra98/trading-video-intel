"""U5 — market feel inside the engine (ported from the watch-video skill, scripts/feel.py).

18 feelings per candle, each measured against what is NORMAL FOR THAT TIME SLOT (median range of the previous 20
occurrences of the same clock time), all causal: a candle's feeling uses only that candle and earlier ones.
Names: asleep, coiling, waking_up, confident_up/down, panic_up/down, hesitation_up/down, exhaustion_up/down,
trap_high/low, giveback_up/down, chop, breathing_up/down.
Used as a rule condition with the filter {"feature": "feel", "op": "in" | "neq", "value": [...], "params": {"lookback": k}}:
"in" = one of the feelings appeared in the last k+1 candles up to the decision candle; "neq" = none of them did.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FEELINGS = ("asleep", "coiling", "waking_up", "confident_up", "confident_down", "panic_up", "panic_down",
            "hesitation_up", "hesitation_down", "exhaustion_up", "exhaustion_down", "trap_high", "trap_low",
            "giveback_up", "giveback_down", "chop", "breathing_up", "breathing_down")


def measure(df: pd.DataFrame) -> pd.DataFrame:
    """Per-candle measurements, all CAUSAL (only the candle itself and earlier candles)."""
    o, h, l, c = (df[k].astype(float) for k in ("open", "high", "low", "close"))
    et = df.index.tz_convert("America/New_York")
    rng = (h - l).clip(lower=1e-9)
    slot = et.hour * 60 + et.minute
    # normal range for this time slot = median of the previous 20 occurrences of the slot (excludes today)
    normal = rng.groupby(slot).transform(lambda s: s.shift(1).rolling(20, min_periods=8).median())
    speed = rng / normal
    body = (c - o)
    bfrac = body.abs() / rng
    pos = (c - l) / rng                                              # 0 = closed at low, 1 = at high
    up_w = (h - np.maximum(o, c)) / rng
    dn_w = (np.minimum(o, c) - l) / rng
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    hi6, lo6 = h.rolling(6).max(), l.rolling(6).min()
    span6 = (hi6 - lo6) / (normal * 6 ** 0.5)                        # 6-candle box vs a normal random walk of 6
    sgn = np.sign(body)
    streak_up = sgn.gt(0).astype(int).groupby((~sgn.gt(0)).cumsum()).cumsum()
    streak_dn = sgn.lt(0).astype(int).groupby((~sgn.lt(0)).cumsum()).cumsum()
    flips = (sgn != sgn.shift()).astype(int).rolling(6).sum()
    overlap = ((np.minimum(h, h.shift()) - np.maximum(l, l.shift())).clip(lower=0) / rng).rolling(6).mean()
    new_hi = h > h.shift(1).rolling(12).max()
    new_lo = l < l.shift(1).rolling(12).min()
    # key levels: previous NY trading day high/low (day = 18:00 -> 17:00 NY) and today's Asia (18:00-02:00) high/low
    day = (et - pd.Timedelta(hours=17)).date
    dser = pd.Series(day, index=df.index)
    dh, dl = h.groupby(day).max(), l.groupby(day).min()
    pdh = dser.map(dh.shift(1)).astype(float)
    pdl = dser.map(dl.shift(1)).astype(float)
    asia = (et.hour >= 18) | (et.hour < 2)
    ah = h.where(asia).groupby(day).cummax().where(asia).groupby(day).ffill()
    al = l.where(asia).groupby(day).cummin().where(asia).groupby(day).ffill()
    after_asia = ~asia
    ah, al = ah.where(after_asia), al.where(after_asia)
    m = pd.DataFrame({"o": o, "h": h, "l": l, "c": c, "rng": rng, "normal": normal, "speed": speed, "bfrac": bfrac,
                      "pos": pos, "up_w": up_w, "dn_w": dn_w, "atr": atr, "span6": span6, "streak_up": streak_up,
                      "streak_dn": streak_dn, "flips": flips, "overlap": overlap, "new_hi": new_hi, "new_lo": new_lo,
                      "pdh": pdh, "pdl": pdl, "asia_h": ah, "asia_l": al, "body": body}, index=df.index)
    m["et"] = et
    return m


def feel(m: pd.DataFrame) -> pd.DataFrame:
    """Name the feeling of each candle (one main feeling, strongest wins) with a 0-1 intensity."""
    sp, bf, pos = m["speed"], m["bfrac"], m["pos"]
    calm_before = sp.shift(1).rolling(6).max() < 0.8
    hot_before = sp.shift(1).rolling(4).max()
    push_up = m["streak_up"].shift(1) >= 2
    push_dn = m["streak_dn"].shift(1) >= 2
    levels_hi = pd.concat([m["pdh"], m["asia_h"], m["h"].shift(1).rolling(24).max()], axis=1)
    levels_lo = pd.concat([m["pdl"], m["asia_l"], m["l"].shift(1).rolling(24).min()], axis=1)
    took_hi = (m["h"].values[:, None] > levels_hi.values) & (m["c"].values[:, None] < levels_hi.values)
    took_lo = (m["l"].values[:, None] < levels_lo.values) & (m["c"].values[:, None] > levels_lo.values)
    prev_spike_up = (sp.shift(1) >= 2.5) & (m["body"].shift(1) > 0)
    prev_spike_dn = (sp.shift(1) >= 2.5) & (m["body"].shift(1) < 0)
    spike_ref = m["body"].shift(1).abs()
    gave_back_up = prev_spike_up & ((m["c"].shift(1) - m["c"]) > 0.5 * spike_ref)
    gave_back_dn = prev_spike_dn & ((m["c"] - m["c"].shift(1)) > 0.5 * spike_ref)
    trend_up = m["c"] > m["c"].rolling(24).mean()
    trend_dn = m["c"] < m["c"].rolling(24).mean()
    rules = [  # (name, condition, intensity) — earlier = higher priority
        ("panic_up", (sp >= 3) & (m["body"] > 0) & (pos >= 0.75), (sp / 5).clip(0, 1)),
        ("panic_down", (sp >= 3) & (m["body"] < 0) & (pos <= 0.25), (sp / 5).clip(0, 1)),
        ("giveback_up", gave_back_up, pd.Series(0.8, index=m.index)),
        ("giveback_down", gave_back_dn, pd.Series(0.8, index=m.index)),
        ("trap_high", pd.Series(took_hi.any(axis=1), index=m.index) & (m["up_w"] >= 0.4), m["up_w"]),
        ("trap_low", pd.Series(took_lo.any(axis=1), index=m.index) & (m["dn_w"] >= 0.4), m["dn_w"]),
        ("exhaustion_up", m["new_hi"] & push_up & (bf < 0.35) & (m["up_w"] >= 0.45), m["up_w"]),
        ("exhaustion_down", m["new_lo"] & push_dn & (bf < 0.35) & (m["dn_w"] >= 0.45), m["dn_w"]),
        ("waking_up", calm_before & (sp >= 1.8), (sp / 3).clip(0, 1)),
        ("confident_up", (m["streak_up"] >= 3) & (bf >= 0.6) & (pos >= 0.7) & (sp >= 1.2), (sp / 2.5).clip(0, 1)),
        ("confident_down", (m["streak_dn"] >= 3) & (bf >= 0.6) & (pos <= 0.3) & (sp >= 1.2), (sp / 2.5).clip(0, 1)),
        ("hesitation_up", (hot_before >= 1.5) & push_up & (bf < 0.3) & (m["up_w"] >= 0.25) & (m["dn_w"] >= 0.25), 1 - bf),
        ("hesitation_down", (hot_before >= 1.5) & push_dn & (bf < 0.3) & (m["up_w"] >= 0.25) & (m["dn_w"] >= 0.25), 1 - bf),
        ("breathing_up", trend_up & (m["body"] < 0) & (sp < 0.9) & (m["c"] > m["l"].rolling(12).min() +
                                                                     0.5 * (m["h"].rolling(12).max() - m["l"].rolling(12).min())), 1 - sp.clip(0, 1)),
        ("breathing_down", trend_dn & (m["body"] > 0) & (sp < 0.9) & (m["c"] < m["h"].rolling(12).max() -
                                                                      0.5 * (m["h"].rolling(12).max() - m["l"].rolling(12).min())), 1 - sp.clip(0, 1)),
        ("coiling", (m["span6"] < 0.9) & (sp.rolling(6).mean() < 0.85) & (sp.diff().rolling(6).mean() <= 0), 1 - m["span6"].clip(0, 1)),
        ("chop", (m["flips"] >= 5) & (m["overlap"] >= 0.5), m["overlap"].clip(0, 1)),
        ("asleep", sp.rolling(6).max() < 0.6, 1 - sp.clip(0, 1)),
    ]
    name = pd.Series("", index=m.index, dtype=object)
    inten = pd.Series(0.0, index=m.index)
    for nm, cond, it in rules:
        cond = cond.fillna(False).astype(bool) & (name == "")
        name[cond] = nm
        inten[cond] = it[cond].astype(float).round(2)
    out = m.copy()
    out["feel"], out["intensity"] = name, inten
    out.loc[~np.isfinite(out["speed"]), "feel"] = ""
    return out


def feelings(df: pd.DataFrame) -> np.ndarray:
    """Feeling name per candle ('' = none), causal."""
    return feel(measure(df))["feel"].to_numpy(object)
