"""Value extraction for trading rules: the numbers, times and roles a concept-only extractor throws away.

From one sentence (spoken transcript or written article) it pulls out, deterministically:
* stop and target sizes with units (pips, points, ticks, handles, $, ATR, R) and risk:reward ratios ("1:3", "one to
  three", "3R"),
* retracement / level percentages ("50%", "62%", "seventy point five percent", "the 79"),
* clock windows and times with their time zone ("between 2 and 5 am New York time", "9:30 to 10", "the 10 to 11 hour",
  "midnight open"),
* timeframes with their ROLE (bias vs entry: "daily bias", "drop down to the 1 minute to enter"),
* trade management (break-even, partials / scale out, trailing).

Spoken numbers are normalised first ("seventy point five" -> 70.5, "twenty five" -> 25). Every value keeps the exact
text it came from, so provenance stays checkable. Nothing here decides whether a value is executable — the rule
compiler does that and records any value it could not use.
"""
from __future__ import annotations

import re
from typing import Any

from tvie.ontology.normalizer import parse_timeframes

VALUES_VERSION = "1"

_UNITS = {"pip": "pips", "pips": "pips", "point": "points", "points": "points", "pts": "points", "pt": "points",
          "tick": "ticks", "ticks": "ticks", "handle": "handles", "handles": "handles", "dollar": "usd", "dollars": "usd",
          "bucks": "usd", "usd": "usd", "$": "usd", "atr": "atr", "atrs": "atr", "r": "R", "rs": "R",
          "percent": "percent", "%": "percent"}

_ONES = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
         "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
         "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_WORDS = sorted(list(_ONES) + list(_TENS) + ["hundred"], key=len, reverse=True)
_W = r"(?:" + "|".join(_WORDS) + r")\b"
_NUM_SPAN = re.compile(rf"\b{_W}(?:[\s-]+(?:and[\s-]+)?(?:{_W}|point\b|half\b|a\b))*", re.I)


def _words_to_number(span: str) -> float | None:
    toks = [t for t in re.split(r"[\s-]+", span.lower()) if t and t != "and"]
    total, cur, frac, dec = 0.0, 0.0, None, False
    for t in toks:
        if t == "point":
            dec, frac = True, ""
            continue
        if t == "half":
            cur += 0.5
            continue
        if t == "a":
            continue
        v = _ONES.get(t, _TENS.get(t))
        if t == "hundred":
            cur = (cur or 1) * 100
            continue
        if v is None:
            return None
        if dec:
            frac += str(v)
        else:
            cur += v
    total += cur
    if dec and frac:
        total = float(f"{int(total)}.{frac}")
    return total


def normalise_numbers(text: str) -> str:
    """'seventy point five percent' -> '70.5 percent'; 'one to three' -> '1 to 3'. Keeps everything else."""
    def rep(m: re.Match) -> str:
        v = _words_to_number(m.group(0))
        if v is None:
            return m.group(0)
        return str(int(v)) if float(v).is_integer() else f"{v:g}"
    t = _NUM_SPAN.sub(rep, text)
    t = re.sub(r"\b(\d+)\s+(?:and\s+)?a\s+half\b", lambda m: f"{int(m.group(1))}.5", t)
    return t


_NUM = r"(\d+(?:\.\d+)?)"
_UNIT_RX = r"(pips?|points?|pts|ticks?|handles?|dollars?|bucks|usd|atrs?|r\b|%|percent)"
_STOP_WORDS = r"(?:stop(?:\s*loss)?|sl|risk(?:ing)?(?![\s-]*(?:to[\s-]*)?reward)|invalidation)"
_TARGET_WORDS = r"(?:target(?:ing)?|take\s*profit|tp|profit|aim(?:ing)?\s+for|reward|looking\s+for|run\s+for|go\s+for)"
_RX = {
    "stop_after": re.compile(rf"\b{_STOP_WORDS}\b[^.;]{{0,30}}?(?:\$\s?{_NUM}|{_NUM}\s*{_UNIT_RX})", re.I),
    "stop_before": re.compile(rf"(?:\$\s?{_NUM}|{_NUM}\s*{_UNIT_RX})\s*(?:-\s*)?{_STOP_WORDS}\b", re.I),
    "target_after": re.compile(rf"\b{_TARGET_WORDS}\b[^.;]{{0,30}}?(?:\$\s?{_NUM}|{_NUM}\s*{_UNIT_RX})", re.I),
    "target_before": re.compile(rf"(?:\$\s?{_NUM}|{_NUM}\s*{_UNIT_RX})\s*(?:-\s*)?(?:target|take\s*profit|tp|profit)\b", re.I),
    "rr_colon": re.compile(rf"\b{_NUM}\s*:\s*{_NUM}\b"),
    "stop_range": re.compile(rf"\b{_STOP_WORDS}\b[^.;]{{0,30}}?{_NUM}\s*(?:to|-|–)\s*{_NUM}\s*{_UNIT_RX}", re.I),
    "target_range": re.compile(rf"\b{_TARGET_WORDS}\b[^.;]{{0,30}}?{_NUM}\s*(?:to|-|–)\s*{_NUM}\s*{_UNIT_RX}", re.I),
    "pct_range": re.compile(rf"\b{_NUM}\s*%?\s*(?:to|-|–|and)\s*{_NUM}\s*(?:%|percent)", re.I),
    "mgmt_phrase": re.compile(r"\b(?:move|moving|put)\s+(?:my|the|your)?\s*stop\s+(?:loss\s+)?to\s+break\s*-?\s*even[^.;]{0,25}|"
                              r"\bbreak\s*-?\s*even\s+(?:at|after|once)\s+[^.;]{0,20}", re.I),
    "rr_words": re.compile(rf"\b(?:risk[\s-]*(?:to|vs\.?|-)?[\s-]*reward|r\s*:\s*r|rr|r/r|risk\s+reward)\b[^.;]{{0,25}}?{_NUM}\s*(?:to|:|/|-)\s*{_NUM}", re.I),
    "rr_risk_make": re.compile(rf"\brisk(?:ing)?\s+{_NUM}\s*(?:{_UNIT_RX})?\s+to\s+(?:make|gain|get|earn)\s+{_NUM}", re.I),
    "r_multiple": re.compile(rf"\b{_NUM}\s*(?:r|rr|r\s*multiple|times\s+(?:my|the|your)\s+risk)\b(?!\s*:)", re.I),
    "percent": re.compile(rf"\b{_NUM}\s*(?:%|percent)", re.I),
    "fib_bare": re.compile(r"\b(?:the\s+)?(0?\.\d{3}|0?\.\d{2}|62|70\.5|79|78\.6|61\.8|50)\s*(?:level|fib|retracement|ote)\b", re.I),
    "dollar": re.compile(rf"\$\s?{_NUM}|\b{_NUM}\s*(?:dollars?|bucks|usd)\b", re.I),
}
_PCT_CTX = re.compile(r"\b(fib|fibonacci|retrace|retracement|ote|optimal trade|equilibrium|discount|premium|of the (?:range|leg|move|"
                      r"swing|candle|wick|body|gap|fvg|block)|level|mean threshold|consequent)\b", re.I)

# clock times
_AMPM = r"(a\.?\s?m\.?|p\.?\s?m\.?)"
_TIME = rf"(\d{{1,2}})(?::(\d{{2}}))?\s*{_AMPM}?"
_RANGE_RX = re.compile(rf"\b(?:between|from)?\s*{_TIME}\s*(?:to|-|–|until|till|and)\s*{_TIME}", re.I)
_SINGLE_RX = re.compile(rf"\b(?:at|by|after|before|around)\s+{_TIME}|\b(\d{{1,2}}):(\d{{2}})\b(?:\s*{_AMPM})?|\b(\d{{1,2}})\s*{_AMPM}", re.I)
_TZ = [(re.compile(r"\b(new york|ny|eastern|est|edt|et)\s*(time|local)?\b", re.I), "NY"),
       (re.compile(r"\b(london)\s+(time|local)\b", re.I), "LDN"), (re.compile(r"\b(gmt|utc)\b", re.I), "UTC")]
_TIME_CTX = re.compile(r"\b(am|pm|a\.m|p\.m|o'?clock|time|session|open|close|kill\s*zone|killzone|window|hour|macro|between)\b", re.I)
_NAMED_TIMES = {r"\bmidnight\s+open\b": ("00:00", None, "midnight open"), r"\bnew york\s+(?:stock\s+exchange\s+)?open\b|\bny\s+open\b|\bequities\s+open\b": ("09:30", None, "NY open"),
                r"\bsilver\s+bullet\b": ("10:00", "11:00", "silver bullet (ICT: 10–11 NY)"),
                r"\blondon\s+open\b": ("03:00", None, "London open (NY time)"), r"\bcme\s+open\b|\bglobex\s+open\b": ("18:00", None, "Globex open")}

_ROLE_BIAS = re.compile(r"\b(bias|higher\s+time\s*frame|htf|direction|trend|draw\s+on\s+liquidity|narrative|context|daily\s+bias|order\s+flow)\b", re.I)
_ROLE_ENTRY = re.compile(r"\b(entry|enter|execute|execution|refine|drop\s+down|lower\s+time\s*frame|ltf|trigger|confirm(?:ation)?|look\s+for\s+(?:an?\s+)?(?:entry|setup))\b", re.I)
_MGMT = [("breakeven", re.compile(r"\b(break\s*-?\s*even|breakeven|b/e)\b", re.I)),
         ("partial", re.compile(r"\b(partials?|take\s+(?:some|half)\s+(?:off|profit)|scale\s+out|scaling\s+out|pay\s+yourself)\b", re.I)),
         ("trail", re.compile(r"\b(trail(?:ing)?\s*(?:stop|the\s+stop|my\s+stop)?|trailing)\b", re.I)),
         ("move_stop", re.compile(r"\bmove\s+(?:my|the|your)\s+stop\b", re.I))]


def _hhmm(h: str, mnt: str | None, ap: str | None, default_pm: bool = False) -> str | None:
    hh, mm = int(h), int(mnt or 0)
    if hh > 24 or mm > 59:
        return None
    a = (ap or "").lower().replace(".", "").replace(" ", "")
    if a == "pm" and hh < 12:
        hh += 12
    elif a == "am" and hh == 12:
        hh = 0
    return f"{hh:02d}:{mm:02d}"


def _unit(u: str | None) -> str | None:
    if not u:
        return None
    return _UNITS.get(u.lower().rstrip("."), _UNITS.get(u.lower().rstrip("s"), u.lower()))


def _num_unit(m: re.Match, offset: int = 1) -> tuple[float, str | None]:
    g = m.groups()[offset - 1:]
    if g[0] is not None:                      # "$ 25"
        return float(g[0]), "usd"
    return float(g[1]), _unit(g[2])


def extract_values(sentence: str) -> dict[str, Any]:
    raw = sentence or ""
    t = normalise_numbers(raw)
    out: dict[str, Any] = {"version": VALUES_VERSION, "stops": [], "targets": [], "risk_reward": [], "r_multiples": [],
                           "levels_pct": [], "times": [], "timeframes": [], "management": [], "dollars": []}
    seen_spans: list[tuple[int, int]] = []

    def free(m: re.Match) -> bool:
        return not any(a < m.end() and m.start() < b for a, b in seen_spans)

    for m in _RX["mgmt_phrase"].finditer(t):        # management first: "stop to break even at 1R" is not a stop size
        trig = re.search(rf"{_NUM}\s*({_UNIT_RX})", m.group(0), re.I)
        out["management"].append({"action": "breakeven", "text": m.group(0).strip(),
                                  "trigger": {"value": float(trig.group(1)), "unit": _unit(trig.group(2))} if trig else None})
        seen_spans.append(m.span())
    for key, kind in (("stop_range", "stops"), ("target_range", "targets")):
        for m in _RX[key].finditer(t):
            if not free(m):
                continue
            lo, hi, u = float(m.group(1)), float(m.group(2)), _unit(m.group(3))
            if u == "percent":
                continue
            out[kind].append({"value": hi, "min": lo, "max": hi, "unit": u or "unspecified", "text": m.group(0).strip(),
                              "range": True})
            seen_spans.append(m.span())
    for key in ("rr_words", "rr_risk_make", "rr_colon"):
        for m in _RX[key].finditer(t):
            if not free(m):
                continue
            g = [x for x in m.groups() if x is not None and re.fullmatch(r"\d+(?:\.\d+)?", x)]
            if len(g) < 2:
                continue
            a, b = float(g[0]), float(g[-1])
            if key == "rr_colon":
                ctx = t[max(0, m.start() - 30):m.end() + 30].lower()
                looks_time = re.fullmatch(r"\d{1,2}:\d{2}", m.group(0).replace(" ", "")) and b >= 10
                if looks_time or not re.search(r"risk|reward|r:r|rr|ratio|trade", ctx):
                    continue
            if a <= 0 or b <= 0 or max(a, b) > 50:
                continue
            out["risk_reward"].append({"risk": a, "reward": b, "ratio": round(b / a, 3), "text": m.group(0).strip()})
            if key == "rr_risk_make":                     # "risk 10 points to make 30" also states the stop size
                u = next((g for g in m.groups()[1:-1] if g and not re.fullmatch(r"\d+(?:\.\d+)?", g)), None)
                out["stops"].append({"value": a, "unit": _unit(u) or "unspecified", "text": m.group(0).strip()})
                out["targets"].append({"value": b, "unit": _unit(u) or "unspecified", "text": m.group(0).strip()})
            seen_spans.append(m.span())
    for key, kind in (("stop_after", "stops"), ("stop_before", "stops"), ("target_after", "targets"), ("target_before", "targets")):
        for m in _RX[key].finditer(t):
            if not free(m):
                continue
            v, u = _num_unit(m)
            if u == "percent" or (u is None and v > 1000):
                continue
            out[kind].append({"value": v, "unit": u or "unspecified", "text": m.group(0).strip()})
            seen_spans.append(m.span())
    for tg in [x for x in out["targets"] if x["unit"] == "R"]:      # "target 2R" is an R multiple
        out["targets"].remove(tg)
        out["r_multiples"].append({"value": tg["value"], "text": tg["text"]})
    for m in _RX["r_multiple"].finditer(t):
        if free(m) and 0 < float(m.group(1)) <= 20:
            out["r_multiples"].append({"value": float(m.group(1)), "text": m.group(0).strip()})
            seen_spans.append(m.span())
    for m in _RX["pct_range"].finditer(t):           # "62% to 79%" is a zone, not one level
        if not free(m):
            continue
        a, b = float(m.group(1)), float(m.group(2))
        if 0 < a < b <= 100:
            out["levels_pct"].append({"value": a, "min": a, "max": b, "text": m.group(0).strip(), "context": "zone", "range": True})
            seen_spans.append(m.span())
    for m in _RX["percent"].finditer(t):
        if not free(m):
            continue
        v = float(m.group(1))
        ctx = t[max(0, m.start() - 40):m.end() + 40]
        if 0 < v <= 100 and _PCT_CTX.search(ctx):
            out["levels_pct"].append({"value": v, "text": m.group(0).strip(), "context": _PCT_CTX.search(ctx).group(0).lower()})
            seen_spans.append(m.span())
    for m in _RX["fib_bare"].finditer(t):
        if free(m):
            v = float(m.group(1))
            v = v * 100 if v < 1 else v
            out["levels_pct"].append({"value": round(v, 2), "text": m.group(0).strip(), "context": "fib"})
            seen_spans.append(m.span())
    for m in _RX["dollar"].finditer(t):
        if free(m):
            v = float(m.group(1) or m.group(2))
            out["dollars"].append({"value": v, "text": m.group(0).strip()})
            seen_spans.append(m.span())
    # times
    tz = next((code for rx, code in _TZ if rx.search(t)), None)
    for pat, (a, b, label) in _NAMED_TIMES.items():
        for m in re.finditer(pat, t, re.I):
            out["times"].append({"start": a, "end": b, "tz": "NY", "text": m.group(0), "named": label})
    for m in _RANGE_RX.finditer(t):
        if not free(m):
            continue
        h1, m1, ap1, h2, m2, ap2 = m.groups()
        ctx = t[max(0, m.start() - 25):m.end() + 25]
        if not (ap1 or ap2 or m1 or m2 or _TIME_CTX.search(ctx)):
            continue
        if not (ap1 or ap2 or m1 or m2) and re.search(r"risk|reward|ratio|r:r", ctx, re.I):
            continue
        ap1 = ap1 or ap2
        s, e = _hhmm(h1, m1, ap1), _hhmm(h2, m2, ap2 or ap1)
        if s and e and int(h1) <= 24 and int(h2) <= 24:
            out["times"].append({"start": s, "end": e, "tz": tz, "text": m.group(0).strip()})
            seen_spans.append(m.span())
    for m in _SINGLE_RX.finditer(t):
        if not free(m):
            continue
        g = m.groups()
        if g[0]:
            h, mn, ap = g[0], g[1], g[2]
        elif g[3]:
            h, mn, ap = g[3], g[4], g[5]
        else:
            h, mn, ap = g[6], None, g[7]
        ctx = t[max(0, m.start() - 25):m.end() + 25]
        if not (ap or mn or _TIME_CTX.search(ctx)):
            continue
        s = _hhmm(h, mn, ap)
        if s:
            out["times"].append({"start": s, "end": None, "tz": tz, "text": m.group(0).strip()})
            seen_spans.append(m.span())
    # timeframes with roles: a cue in the same clause wins; otherwise the nearest cue within 60 characters
    clauses = [(c.start(), c.end()) for c in re.finditer(r"[^,;]+?(?=,|;|\bthen\b|\band then\b|$)", raw, re.I)]
    for tf, surface in parse_timeframes(raw):
        i = raw.lower().find(surface.lower())
        role = None
        if i >= 0:
            c0, c1 = next(((a, b) for a, b in clauses if a <= i < b), (0, len(raw)))
            clause = raw[c0:c1]
            bias, entry = _ROLE_BIAS.search(clause), _ROLE_ENTRY.search(clause)
            if bias and not entry:
                role = "bias"
            elif entry and not bias:
                role = "entry"
            else:
                lo = max(0, i - 60)
                win = raw[lo:i + len(surface) + 60]
                centre = i - lo
                cands = [(abs(m.start() - centre), "bias") for m in _ROLE_BIAS.finditer(win)] + \
                        [(abs(m.start() - centre), "entry") for m in _ROLE_ENTRY.finditer(win)]
                role = min(cands)[1] if cands else None
        out["timeframes"].append({"tf": tf, "role": role, "text": surface})
    tfs = out["timeframes"]
    biased = [x for x in tfs if x["role"] == "bias"]
    if len(tfs) > 1 and len(biased) > 1:
        low = raw.lower()
        cues = [m.start() for m in _ROLE_BIAS.finditer(raw)]
        def dist(x):
            i = low.find(x["text"].lower())
            return min((abs(c - i) for c in cues), default=10**9)
        keep = min(biased, key=dist)
        for x in biased:
            if x is not keep:
                x["role"] = "entry" if re.search(r"\bchart\b|\benter|\bentry|\bexecut", raw, re.I) else None
    have = {x["action"] for x in out["management"]}
    for action, rx in _MGMT:
        if action in have:
            continue
        for m in rx.finditer(raw):
            out["management"].append({"action": action, "text": m.group(0)})
    out["n_values"] = sum(len(v) for k, v in out.items() if isinstance(v, list))
    return out
