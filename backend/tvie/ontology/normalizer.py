"""Terminology normalization: free text (transcript or OCR) -> ontology concept mentions.

Deterministic and explainable. Every mention keeps the exact surface phrase, its char
span, how it matched (form / abbreviation / ASR variant) and a match confidence.

Confidence here means *confidence that this phrase refers to the concept*, not that the
market event happened.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from tvie.ontology.registry import INSTRUMENT_ALIASES, Ontology, load_ontology

# Common English words that are also trading terms: matched, but with low confidence.
LOW_SPECIFICITY = {
    "range", "trend", "trending", "gap", "support", "demand", "supply", "entry", "enter", "entered", "risk",
    "reward", "long", "longs", "short", "shorts", "target", "targets", "zone", "zones", "stops", "asian", "asia",
    "new york", "ny", "bias", "premium", "discount", "sweep", "continue", "continued", "continues", "reverse",
    "reject", "invalid", "objective", "impulse", "expand", "expanded", "chop", "reversed", "rejected", "macro",
    "buying", "risking", "sl", "tp", "rr", "imbalance", "imbalances", "retest", "came back to", "come back to",
    "comes back to", "coming back to", "enter", "get in", "got in", "big candle", "strong move", "invalidate",
    "consolidation", "sideways", "london", "tokyo", "frankfurt", "fresh zone", "untouched", "half of the range",
    "50%", "midpoint", "ema", "sma", "breaker", "breakers", "mitigate", "mitigated", "tapped into", "tap into",
    "turned around", "turn around", "keep going", "kept going", "first test", "fake out", "fakeout",
    "the highs", "the lows", "relative high", "relative low", "state of delivery", "up close candle", "down close candle",
    "busy", "bc", "ce", "midpoint of the gap",
}

CLAUSE_SPLIT = re.compile(r"[.!?;]+\s+|\n+")


@dataclass
class Mention:
    concept_key: str
    surface: str
    start: int
    end: int
    match_kind: str              # form|abbrev|asr_variant
    confidence: float
    direction: str | None = None
    direction_cue: str | None = None
    negated: bool = False
    hypothetical: bool = False
    clause: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class _Pattern:
    concept_key: str
    regex: re.Pattern
    kind: str
    base_conf: float
    length: int


def _core_regex(form: str) -> str:
    # tolerate hyphen/space variants between words
    parts = [re.escape(p) for p in re.split(r"[\s\-]+", form.strip())]
    return r"[\s\-]+".join(parts)


def _form_regex(form: str) -> str:
    return r"(?<![\w])" + _core_regex(form) + r"(?![\w])"


@lru_cache
def _patterns(version: str = "1") -> list[_Pattern]:
    onto = load_ontology(version)
    pats: list[_Pattern] = []
    for c in onto.concepts:
        for f in c.forms:
            single = len(f.split()) == 1
            conf = 0.5 if f.lower() in LOW_SPECIFICITY else (0.75 if single else 0.92)
            pats.append(_Pattern(c.key, re.compile(_form_regex(f.lower()), re.I), "form", conf, len(f)))
        for a in c.abbrev:
            conf = 0.5 if a.lower() in LOW_SPECIFICITY or len(a) <= 2 else 0.85
            pats.append(_Pattern(c.key, re.compile(r"(?<![\w])" + re.escape(a) + r"(?![\w])"), "abbrev", conf, len(a)))
        for v in c.asr_variants:
            pats.append(_Pattern(c.key, re.compile(_form_regex(v.lower()), re.I), "asr_variant", 0.55, len(v)))
    # longest patterns first so "sell side liquidity" beats "liquidity"
    pats.sort(key=lambda p: (-p.length, p.kind != "form"))
    return pats


@lru_cache
def _cue_regex(words: tuple[str, ...]) -> re.Pattern:
    alts = sorted(words, key=len, reverse=True)
    return re.compile(r"(?<![\w])(" + "|".join(_core_regex(w) for w in alts) + r")(?![\w])", re.I)


def _clause_bounds(text: str, pos: int) -> tuple[int, int]:
    start, end = 0, len(text)
    for m in CLAUSE_SPLIT.finditer(text):
        if m.end() <= pos:
            start = m.end()
        elif m.start() >= pos:
            end = m.start()
            break
    return start, end


_AFTER_NOT_DIR = re.compile(r"\s*-?\s*(?:time\s*-?\s*frames?|tf\b|term\b|run\b|than\b|wicks?\b|highs?\b|lows?\b|"
                            r"time\b|while\b|way\b|period\b|decline\b|number\b|little\b|sale\b|story\b|list\b)", re.I)
_BEFORE_NOT_DIR = re.compile(r"(?:\bas|\bbefore|\bso|\bno|\bhow|\btoo)\s+$", re.I)   # NOT "a": "a short entry" is a trade (R2-2)


def _false_direction(text: str, a: int, b: int) -> bool:
    """'lower timeframe', 'higher time frame', 'as long as', 'before long', 'short-term', 'higher highs' are not
    trade directions (audit R1-A3)."""
    word = text[a:b].lower()
    if word in ("higher", "lower", "long", "short", "high", "low") or word.endswith(("er", "ong", "ort")):
        if _AFTER_NOT_DIR.match(text, b):
            return True
        if word in ("long", "short") and _BEFORE_NOT_DIR.search(text[max(0, a - 12):a]):
            return True
    return False


def _nearest_direction(onto: Ontology, text: str, m_start: int, m_end: int, families: tuple[str, ...]) -> tuple[str | None, str | None]:
    c0, c1 = _clause_bounds(text, m_start)
    best: tuple[int, str, str] | None = None
    for fam in families:
        rx = _cue_regex(tuple(onto.directions[fam]))
        for dm in rx.finditer(text, c0, c1):
            if _false_direction(text, dm.start(), dm.end()):
                continue
            if dm.start() < m_end and dm.end() > m_start:  # inside the mention itself counts (e.g. "sell side liquidity")
                dist = 0
            else:
                dist = min(abs(dm.start() - m_end), abs(m_start - dm.end()))
            if dist > 60:
                continue
            if best is None or dist < best[0]:
                best = (dist, fam, dm.group(0))
    return (best[1], best[2]) if best else (None, None)


def _is_negated(onto: Ontology, text: str, m_start: int) -> bool:
    c0, _ = _clause_bounds(text, m_start)
    window = text[max(c0, m_start - 30):m_start].lower()
    toks = re.findall(r"[\w']+", window)[-4:]
    return any(t in onto.negations for t in toks)


def _is_hypothetical(onto: Ontology, text: str, m_start: int) -> bool:
    c0, c1 = _clause_bounds(text, m_start)
    clause = text[c0:c1].lower()
    rx = _cue_regex(tuple(onto.conditional_markers))
    return bool(rx.search(clause))


def extract_mentions(text: str, version: str = "1") -> list[Mention]:
    """Find non-overlapping concept mentions (longest match wins)."""
    if not text:
        return []
    onto = load_ontology(version)
    taken = [False] * len(text)
    out: list[Mention] = []
    for p in _patterns(version):
        for m in p.regex.finditer(text):
            s, e = m.start(), m.end()
            if any(taken[s:e]):
                continue
            for i in range(s, e):
                taken[i] = True
            concept = onto.concept(p.concept_key)
            mention = Mention(p.concept_key, text[s:e], s, e, p.kind, p.base_conf)
            # direction
            if concept.liquidity_side:
                mention.direction = concept.liquidity_side
                mention.direction_cue = "concept"
            elif concept.directional or concept.key in ("LIQUIDITY_SWEEP", "STOP_HUNT", "LIQUIDITY"):
                fams = ("SELL_SIDE", "BUY_SIDE") if concept.category == "liquidity" else ("BULLISH", "BEARISH")
                d, cue = _nearest_direction(onto, text, s, e, fams)
                mention.direction, mention.direction_cue = d, cue
            elif concept.implied_direction:
                mention.direction, mention.direction_cue = concept.implied_direction, "concept"
            mention.negated = _is_negated(onto, text, s)
            mention.hypothetical = _is_hypothetical(onto, text, s)
            c0, c1 = _clause_bounds(text, s)
            mention.clause = text[c0:c1].strip()
            if concept.key in ("LONG", "SHORT") and _false_direction(text, s, e):
                continue                      # "as long as", "short-term", "before long" are not trades (R1-A3)
            out.append(mention)
    out.sort(key=lambda m: m.start)
    return out


def normalize_text(text: str, version: str = "1") -> str:
    """Rewrite likely ASR misspellings to canonical terms. The original is always kept separately."""
    onto = load_ontology(version)
    result = text
    for c in onto.concepts:
        canonical = c.abbrev[0] if c.abbrev else c.label.lower()
        for v in c.asr_variants:
            result = re.sub(_form_regex(v.lower()), canonical, result, flags=re.I)
    return result


# ---- timeframe & instrument parsing ------------------------------------------------

_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "fifteen": 15, "thirty": 30, "ten": 10, "sixty": 60,
              "twelve": 12, "eight": 8, "six": 6}
_TF_RX = re.compile(
    r"(?<![\w])(?:(?P<n>\d{1,3}|one|two|three|four|five|six|eight|ten|twelve|fifteen|thirty|sixty)[\s\-]?"
    r"(?P<u>minutes?|mins?|m|hours?|hrs?|h|hr)\b(?:[\s\-]?(?:chart|time ?frame|tf|candles?|window))?"
    r"|(?P<pfx>[MH])(?P<pn>\d{1,3})\b"
    r"|(?P<word>daily|weekly|monthly|hourly)(?:\s(?:chart|time ?frame|candle|candles))?)",
    re.I,
)


def parse_timeframes(text: str) -> list[tuple[str, str]]:
    """Return (canonical_tf, surface) pairs, e.g. ("5m", "five minute")."""
    out = []
    for m in _TF_RX.finditer(text):
        if m.group("word"):
            w = m.group("word").lower()
            tf = {"daily": "1d", "weekly": "1w", "monthly": "1M", "hourly": "1h"}[w]
        elif m.group("pfx"):
            n = int(m.group("pn"))
            tf = f"{n}{'m' if m.group('pfx').upper() == 'M' else 'h'}"
        else:
            raw = m.group("n").lower()
            n = int(raw) if raw.isdigit() else _NUM_WORDS[raw]
            u = m.group("u").lower()
            unit = "m" if u.startswith("m") else "h"
            # a bare "m"/"h" after a number is ambiguous in speech ("3 m" could be a price); require <= 240
            if n > 240 or n == 0:
                continue
            tf = f"{n}{unit}"
        out.append((tf, m.group(0)))
    return out


def parse_instruments(text: str) -> list[tuple[str, str]]:
    out = []
    lower = text.lower()
    for sym, aliases in INSTRUMENT_ALIASES.items():
        for a in sorted(aliases, key=len, reverse=True):
            if len(a) <= 2:
                rx = re.compile(r"(?<![\w])" + re.escape(a.upper()) + r"(?![\w])")
                hay = text
            else:
                rx = re.compile(r"(?<![\w])" + re.escape(a) + r"(?![\w])")
                hay = lower
            m = rx.search(hay)
            if m:
                out.append((sym, text[m.start():m.end()]))
                break
    return out
