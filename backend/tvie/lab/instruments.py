"""Instrument specs and the dollar cost model for the Strategy Lab.

Costs are explicit and editable because the owner's real fills are unknown: commission is per contract per side
(broker commission + exchange/NFA fees); slippage is in ticks per market fill (entries at market, stops, time exits).
Take-profits are limit orders and get no slippage; limit entries get no entry slippage.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    usd_per_point: float      # $ per 1.00 price move per contract
    tick: float               # minimum price step
    commission_side: float    # default $ per contract per side (commission + fees)
    slip_ticks: float         # default slippage, ticks per market fill

    @property
    def tick_value(self) -> float:
        return self.tick * self.usd_per_point

    def to_dict(self) -> dict:
        return {**asdict(self), "tick_value": self.tick_value}


INSTRUMENTS: dict[str, Instrument] = {
    "MGC": Instrument("MGC", "Micro Gold (COMEX)", 10.0, 0.10, 1.00, 1.0),
    "GC": Instrument("GC", "Gold (COMEX)", 100.0, 0.10, 2.50, 1.0),
    "MNQ": Instrument("MNQ", "Micro Nasdaq-100", 2.0, 0.25, 0.75, 1.0),
    "NQ": Instrument("NQ", "Nasdaq-100", 20.0, 0.25, 2.50, 1.0),
    "MES": Instrument("MES", "Micro S&P 500", 5.0, 0.25, 0.75, 1.0),
    "ES": Instrument("ES", "S&P 500", 50.0, 0.25, 2.50, 1.0),
}
# price data symbol -> instrument traded by default (micro contracts)
DATA_TO_INSTRUMENT = {"XAUUSD": "MGC", "GC": "MGC", "NQ": "MNQ", "ES": "MES"}


def instrument_for(data_symbol: str, override: str | None = None) -> Instrument:
    if override:
        if override not in INSTRUMENTS:
            raise ValueError(f"unknown instrument {override}; choose one of {', '.join(INSTRUMENTS)}")
        return INSTRUMENTS[override]
    return INSTRUMENTS[DATA_TO_INSTRUMENT.get(data_symbol.upper(), "MGC")]


@dataclass(frozen=True)
class Costs:
    commission_side: float    # $ per contract per side
    slip_entry_ticks: float   # market entries
    slip_exit_ticks: float    # stop and time exits (market)

    @classmethod
    def default(cls, inst: Instrument) -> "Costs":
        return cls(inst.commission_side, inst.slip_ticks, inst.slip_ticks)

    def per_trade(self, inst: Instrument, contracts: int, market_entry, market_exit):
        """$ cost of one round trip (vectorised over numpy bool arrays)."""
        return contracts * (2.0 * self.commission_side
                            + inst.tick_value * (self.slip_entry_ticks * market_entry + self.slip_exit_ticks * market_exit))

    def scaled(self, k: float) -> "Costs":
        return Costs(self.commission_side * k, self.slip_entry_ticks * k, self.slip_exit_ticks * k)

    def plus_ticks(self, ticks: float) -> "Costs":
        return Costs(self.commission_side, self.slip_entry_ticks + ticks, self.slip_exit_ticks + ticks)
