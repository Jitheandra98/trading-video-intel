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
    usd_per_point: float      # $ per 1.00 price move per contract (for USD-base FX: units, converted per trade)
    tick: float               # minimum price step
    commission_side: float    # default $ per contract per side (commission + fees)
    slip_ticks: float         # default slippage, ticks per market fill
    asset_class: str = "future"
    usd_base: bool = False    # USDJPY / USDCAD / USDCHF: P&L is in the quote currency -> $ = units × move / price

    @property
    def tick_value(self) -> float:
        return self.tick * self.usd_per_point

    def usd_per_point_at(self, price):
        """$ per 1.00 move per contract at a given price (array-friendly)."""
        import numpy as np

        p = np.asarray(price, dtype=float)
        return self.usd_per_point / p if self.usd_base else np.full(p.shape, self.usd_per_point)

    def to_dict(self) -> dict:
        return {**asdict(self), "tick_value": self.tick_value}


_FX = dict(asset_class="fx", commission_side=3.50, slip_ticks=3.0)          # per standard lot (100,000 units)
INSTRUMENTS: dict[str, Instrument] = {
    "MGC": Instrument("MGC", "Micro Gold (COMEX)", 10.0, 0.10, 1.00, 1.0),
    "GC": Instrument("GC", "Gold (COMEX)", 100.0, 0.10, 2.50, 1.0),
    "SIL": Instrument("SIL", "Micro Silver (COMEX, 1,000 oz)", 1000.0, 0.005, 1.00, 1.0),
    "MCL": Instrument("MCL", "Micro WTI Crude (100 bbl)", 100.0, 0.01, 1.00, 1.0),
    "DX": Instrument("DX", "US Dollar Index (ICE)", 1000.0, 0.005, 2.50, 1.0),
    "MNQ": Instrument("MNQ", "Micro Nasdaq-100", 2.0, 0.25, 0.75, 1.0),
    "NQ": Instrument("NQ", "Nasdaq-100", 20.0, 0.25, 2.50, 1.0),
    "MES": Instrument("MES", "Micro S&P 500", 5.0, 0.25, 0.75, 1.0),
    "ES": Instrument("ES", "S&P 500", 50.0, 0.25, 2.50, 1.0),
    "MBT": Instrument("MBT", "Micro Bitcoin (CME, 0.1 BTC)", 0.1, 5.0, 2.50, 1.0, asset_class="crypto"),
    "MET": Instrument("MET", "Micro Ether (CME, 0.1 ETH)", 0.1, 0.5, 0.75, 1.0, asset_class="crypto"),
    "EURUSD": Instrument("EURUSD", "EUR/USD, 1 standard lot", 100_000.0, 0.00001, **_FX),
    "GBPUSD": Instrument("GBPUSD", "GBP/USD, 1 standard lot", 100_000.0, 0.00001, **_FX),
    "AUDUSD": Instrument("AUDUSD", "AUD/USD, 1 standard lot", 100_000.0, 0.00001, **_FX),
    "NZDUSD": Instrument("NZDUSD", "NZD/USD, 1 standard lot", 100_000.0, 0.00001, **_FX),
    "USDJPY": Instrument("USDJPY", "USD/JPY, 1 standard lot", 100_000.0, 0.001, usd_base=True, **_FX),
    "USDCAD": Instrument("USDCAD", "USD/CAD, 1 standard lot", 100_000.0, 0.00001, usd_base=True, **_FX),
    "USDCHF": Instrument("USDCHF", "USD/CHF, 1 standard lot", 100_000.0, 0.00001, usd_base=True, **_FX),
    "STOCK": Instrument("STOCK", "Stock / ETF, 1 share", 1.0, 0.01, 0.005, 1.0, asset_class="stock"),
}
# price data symbol -> instrument traded by default (micro contracts where they exist)
DATA_TO_INSTRUMENT = {"XAUUSD": "MGC", "GC": "MGC", "NQ": "MNQ", "ES": "MES"}


def instrument_for(data_symbol: str, override: str | None = None) -> Instrument:
    if override:
        if override not in INSTRUMENTS:
            raise ValueError(f"unknown instrument {override}; choose one of {', '.join(INSTRUMENTS)}")
        return INSTRUMENTS[override]
    sym = data_symbol.upper()
    if sym in DATA_TO_INSTRUMENT:
        return INSTRUMENTS[DATA_TO_INSTRUMENT[sym]]
    from tvie.market.universe import UNIVERSE

    m = UNIVERSE.get(sym)
    if m is not None:
        return INSTRUMENTS[m.instrument]
    if sym in INSTRUMENTS:
        return INSTRUMENTS[sym]
    return INSTRUMENTS["STOCK"]                       # unknown symbol: priced per share / unit


@dataclass(frozen=True)
class Costs:
    commission_side: float    # $ per contract per side
    slip_entry_ticks: float   # market entries
    slip_exit_ticks: float    # stop and time exits (market)

    @classmethod
    def default(cls, inst: Instrument) -> "Costs":
        return cls(inst.commission_side, inst.slip_ticks, inst.slip_ticks)

    def per_trade(self, inst: Instrument, contracts: int, market_entry, market_exit, tick_value=None):
        """$ cost of one round trip (vectorised over numpy bool arrays). tick_value may be per trade (USD-base FX)."""
        tv = inst.tick_value if tick_value is None else tick_value
        return contracts * (2.0 * self.commission_side
                            + tv * (self.slip_entry_ticks * market_entry + self.slip_exit_ticks * market_exit))

    def scaled(self, k: float) -> "Costs":
        return Costs(self.commission_side * k, self.slip_entry_ticks * k, self.slip_exit_ticks * k)

    def plus_ticks(self, ticks: float) -> "Costs":
        return Costs(self.commission_side, self.slip_entry_ticks + ticks, self.slip_exit_ticks + ticks)


def stated_to_usd(value: float, unit: str, inst: Instrument, price: float | None = None) -> tuple[float | None, str | None]:
    """A stop/target size as the source stated it -> $ per contract on this instrument (+ any assumption made)."""
    upp = float(inst.usd_per_point_at(price if price else 1.0)) if inst.usd_base and price else inst.usd_per_point
    u = (unit or "").lower()
    if u == "usd":
        return value, None
    if u in ("points", "handles"):
        return value * upp, None
    if u == "ticks":
        return value * inst.tick * upp, None
    if u == "pips":
        if inst.asset_class == "fx":
            pip = 0.01 if inst.symbol.endswith("JPY") else 0.0001
            return value * pip * upp, None
        return value * 0.10 * upp, "a 'pip' on gold/metals taken as $0.10 of price (broker convention varies)"
    return None, f"unit '{unit}' cannot be converted to dollars"
