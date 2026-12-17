from dataclasses import dataclass
from typing import Optional

from algotrade import config


@dataclass
class Quote:
    last: float
    bid: Optional[float]
    ask: Optional[float]
    ts: int                      # exchange time, whole seconds
    traded: int = 0              # when this price last traded, whole seconds


@dataclass
class Leg:
    key: str                     # instrument + product, e.g. "NFO:NIFTY25000CE:NRML"
    symbol: str
    underlying: str
    kind: str                    # CE, PE, FUT, EQ
    product: str                 # MIS, NRML, CNC
    quantity: int                # negative when sold
    entry: float
    multiplier: float = 1.0
    segment: str = "FO"          # FO or HOLDING
    expiry: str = ""             # "2026-12-29" for F&O, empty for shares
    lot: int = 0                 # contracts in one lot, 0 when not known


@dataclass
class Fill:
    key: str
    quantity: int                # + bought, - sold
    price: float


@dataclass
class RuleSettings:
    stoploss: Optional[float] = None
    target: Optional[float] = None
    buffer: float = config.DEFAULT_BUFFER_SECONDS   # seconds past a level before exit

    @property
    def empty(self) -> bool:
        return self.stoploss is None and self.target is None
