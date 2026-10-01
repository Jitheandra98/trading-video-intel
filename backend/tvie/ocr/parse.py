"""Classify OCR strings into chart fields (symbol, timeframe, prices, trade labels...).

Each parse returns a field + parsed value; the OCR confidence is carried through and a
``parse_confidence`` reflects how unambiguous the pattern was.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from tvie.ocr.base import OCRItem
from tvie.ontology.normalizer import extract_mentions, parse_instruments

_PRICE = re.compile(r"^[−\-+]?\d{1,3}(?:[,\s]\d{3})*(?:\.\d+)?$|^[−\-+]?\d+(?:\.\d+)?$")
_TIME = re.compile(r"^(?:[01]?\d|2[0-3]):[0-5]\d$")
_DAY = re.compile(r"^(?:\d{1,2}|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)(?:\s?'?\d{2,4})?$", re.I)
_TRADE = {
    "entry": re.compile(r"(?:^|[^A-Za-z])(?:E|Entry|ENTRY|entry|Ent|@)\s*[:=]?\s*([\d,]{3,}\.?\d*)"),
    "stop": re.compile(r"(?:SL|Stop|STOP|stop|S/L)\s*[:=]?\s*([\d,]{3,}\.?\d*)"),
    "target": re.compile(r"(?:TP\d?|tgt|Tgt|TGT|Target|target|T/P)\s*[:=]?\s*([\d,]{3,}\.?\d*)"),
}
_TV_HEADER_TF = re.compile(r"[·•]\s*(\d{1,3}[smhHDWM]?|[1-9]?[DWM])\s*[·•]")
_TF_TOKEN = re.compile(r"^(\d{1,3})\s?(m|min|h|H|D|W|M)$")
_SESSION_WORDS = {"london": "london", "asia": "asia", "asian": "asia", "tokyo": "asia", "new york": "ny_am", "ny am": "ny_am",
                  "ny pm": "ny_pm", "killzone": "killzone", "kill zone": "killzone"}
_INDICATORS = ["EMA", "SMA", "RSI", "MACD", "VWAP", "Volume", "ATR", "Bollinger", "Stoch", "Ichimoku", "SuperTrend"]
PLATFORM_WORDS = {
    "tradingview": ["tradingview", "indicators", "alert", "replay", "publish", "paper trading", "pine editor",
                    "strategy tester", "object tree", "select bar"],
    "metatrader": ["metatrader", "market watch", "navigator", "toolbox", "mt4", "mt5", "new order", "autotrading", "algo trading"],
    "other_chart": ["ninjatrader", "thinkorswim", "tradovate", "topstepx", "ctrader", "sierra chart", "quantower", "atas", "rithmic"],
}
WEB_WORDS = ["http", "www.", ".com", "google", "youtube", "subscribe", "sign in", "login", "cookie"]


def parse_price(text: str) -> float | None:
    t = text.strip().replace("−", "-").replace(" ", "")
    if not _PRICE.match(t):
        return None
    try:
        return float(t.replace(",", ""))
    except ValueError:
        return None


@dataclass
class ParsedOCR:
    field: str | None
    value: Any
    parse_confidence: float


def classify_item(item: OCRItem) -> ParsedOCR:
    text = item.text.strip()
    # trade labels: "E 4658.820 · SL 4638.975 · tgt 4351.765"
    trade: dict[str, float] = {}
    for k, rx in _TRADE.items():
        m = rx.search(text)
        if m:
            v = parse_price(m.group(1))
            if v is not None:
                trade[k] = v
    if trade:
        return ParsedOCR("trade_label", trade, 0.8)
    price = parse_price(text)
    if price is not None:
        return ParsedOCR("number", price, 0.9 if ("." in text or "," in text) else 0.5)
    if _TIME.match(text):
        return ParsedOCR("time_label", text, 0.8)
    m = _TV_HEADER_TF.search(text)
    if m:
        return ParsedOCR("timeframe", normalize_tf(m.group(1)), 0.7)
    m = _TF_TOKEN.match(text)
    if m:
        return ParsedOCR("timeframe", normalize_tf(text), 0.4)
    syms = parse_instruments(text)
    if syms and len(text) <= 60:
        return ParsedOCR("symbol", syms[0][0], 0.75 if syms[0][0].lower() in text.lower().replace(" ", "") else 0.6)
    low = text.lower()
    for w, s in _SESSION_WORDS.items():
        if w in low and len(text) <= 30:
            return ParsedOCR("session", s, 0.6)
    for ind in _INDICATORS:
        if re.search(rf"\b{ind}\b", text):
            return ParsedOCR("indicator", ind, 0.6)
    mentions = [m for m in extract_mentions(text) if m.confidence >= 0.75]
    if mentions:
        return ParsedOCR("label", [{"concept": m.concept_key, "direction": m.direction, "surface": m.surface} for m in mentions], 0.6)
    if _DAY.match(text):
        return ParsedOCR("time_label", text, 0.4)
    return ParsedOCR(None, None, 0.0)


def normalize_tf(tok: str) -> str:
    tok = tok.strip()
    if tok.isdigit():
        n = int(tok)
        return f"{n}m" if n < 60 or n % 60 else f"{n // 60}h"
    m = re.match(r"^(\d*)\s?([a-zA-Z]+)$", tok)
    if not m:
        return tok
    n = m.group(1) or "1"
    u = m.group(2)
    unit = {"s": "s", "m": "m", "min": "m", "h": "h", "H": "h", "D": "d", "W": "w", "M": "M"}.get(u, u.lower())
    return f"{n}{unit}"
