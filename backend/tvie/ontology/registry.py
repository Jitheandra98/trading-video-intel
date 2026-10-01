"""Versioned ontology loader.

The ontology is data (``ontology_v*.json``). This module validates it with Pydantic and
exposes lookups. Adding a concept requires no code change.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, model_validator

ONTOLOGY_DIR = Path(__file__).parent


class Operationalization(BaseModel):
    """How a concept maps to a deterministic market detector primitive (if at all)."""

    primitive: str
    params: dict[str, Any] = Field(default_factory=dict)


class Concept(BaseModel):
    key: str
    label: str
    category: str
    forms: list[str] = Field(default_factory=list)
    abbrev: list[str] = Field(default_factory=list)          # matched case-sensitively
    asr_variants: list[str] = Field(default_factory=list)    # likely speech-to-text misspellings
    event_type: str | None = None
    directional: bool = False
    implied_direction: str | None = None
    liquidity_side: str | None = None
    session: str | None = None
    related: list[str] = Field(default_factory=list)
    operational: Operationalization | None = None
    description: str | None = None


class Ontology(BaseModel):
    version: str
    description: str = ""
    directions: dict[str, list[str]]
    negations: list[str]
    conditional_markers: list[str]
    expectation_markers: list[str]
    sweep_actions: list[str]
    categories: list[str]
    concepts: list[Concept]
    event_types: dict[str, dict[str, Any]] = Field(default_factory=dict)
    sequence_core_types: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> "Ontology":
        keys = [c.key for c in self.concepts]
        dupes = {k for k in keys if keys.count(k) > 1}
        if dupes:
            raise ValueError(f"duplicate concept keys: {sorted(dupes)}")
        for c in self.concepts:
            if c.category not in self.categories:
                raise ValueError(f"concept {c.key} has unknown category {c.category}")
            for r in c.related:
                if r not in keys:
                    raise ValueError(f"concept {c.key} relates to unknown concept {r}")
        return self

    # -- lookups -------------------------------------------------------------
    def concept(self, key: str) -> Concept:
        for c in self.concepts:
            if c.key == key:
                return c
        raise KeyError(key)

    def by_event_type(self, event_type: str) -> list[Concept]:
        return [c for c in self.concepts if c.event_type == event_type]

    @property
    def keys(self) -> list[str]:
        return [c.key for c in self.concepts]


def available_versions() -> list[str]:
    return sorted(p.stem.removeprefix("ontology_v") for p in ONTOLOGY_DIR.glob("ontology_v*.json"))


@lru_cache
def load_ontology(version: str = "1") -> Ontology:
    path = ONTOLOGY_DIR / f"ontology_v{version}.json"
    return Ontology.model_validate(json.loads(path.read_text()))


# ---- instruments -------------------------------------------------------------

INSTRUMENT_ALIASES: dict[str, list[str]] = {
    "XAUUSD": ["xauusd", "xau usd", "xau", "gold", "gold spot", "spot gold", "mgc", "gc", "gold futures"],
    "XAGUSD": ["xagusd", "silver"],
    "ES": ["es", "s&p", "s and p", "spx", "spy", "e-mini", "emini"],
    "NQ": ["nq", "nasdaq", "nas100", "us100", "ndx", "qqq"],
    "YM": ["ym", "dow", "us30", "dow jones"],
    "BTCUSD": ["btc", "btcusd", "bitcoin"],
    "ETHUSD": ["eth", "ethusd", "ethereum"],
    "EURUSD": ["eurusd", "eur usd", "euro dollar", "fiber", "euro"],
    "GBPUSD": ["gbpusd", "gbp usd", "cable", "pound dollar"],
    "GBPJPY": ["gbpjpy", "gbp jpy", "gu", "geppy", "the beast"],
    "USDJPY": ["usdjpy", "usd jpy", "dollar yen"],
    "DXY": ["dxy", "dollar index"],
}
