"""A pretend broker with made-up positions and prices. It never leaves this PC."""
import random
import time
from dataclasses import asdict, replace

from algotrade.broker.desks import DemoDesk
from algotrade.core.models import Fill, Leg, Quote

STEP = 0.05

# symbol, underlying, kind, product, quantity, entry, price
_POSITIONS = [
    ("NIFTY 25000 CE", "NIFTY", "CE", "NRML", -130, 182.0, 190.0),
    ("NIFTY 24800 PE", "NIFTY", "PE", "NRML", -65, 141.0, 128.0),
    ("NIFTY 25500 CE", "NIFTY", "CE", "NRML", 65, 41.0, 38.0),
    ("NIFTY 24000 PE", "NIFTY", "PE", "MIS", -65, 62.0, 53.0),
    ("SENSEX 82000 CE", "SENSEX", "CE", "NRML", -20, 410.0, 395.0),
    ("BANKNIFTY 56000 PE", "BANKNIFTY", "PE", "NRML", -30, 320.0, 334.0),
    ("RELIANCE FUT", "RELIANCE", "FUT", "NRML", 500, 1412.0, 1419.0),
]
_HOLDINGS = [("INFY", 40, 1480.0, 1562.0), ("HDFCBANK", 25, 1650.0, 1712.0)]
_INDICES = [("NIFTY 50", 25012.4), ("BANKNIFTY", 56180.2), ("SENSEX", 81905.7),
            ("INDIA VIX", 12.8), ("NIFTY IT", 38420.0), ("NIFTY AUTO", 24610.0),
            ("NIFTY PHARMA", 22180.0), ("NIFTY METAL", 9420.0)]


def _tidy(price: float) -> float:
    return round(max(STEP, round(price / STEP) * STEP), 2)


class PracticeBroker:
    def __init__(self, seed=None, moving: bool = True):
        self.random = random.Random(seed)
        self.moving = moving
        self.reject = set()          # keys whose exit orders are refused (for tests)
        self.updated = time.time()
        self.reset()

    def reset(self) -> None:
        self._legs, self._quotes, self.exit_log = {}, {}, []
        self._booked = {}
        self._holdings = []
        for symbol, underlying, kind, product, qty, entry, price in _POSITIONS:
            key = f"NFO:{symbol}:{product}"
            self._legs[key] = Leg(key, symbol, underlying, kind, product, qty, entry)
            self.set_price(key, price)
        for symbol, qty, entry, price in _HOLDINGS:
            key = f"NSE:{symbol}:HOLDING"
            self._holdings.append(
                Leg(key, symbol, symbol, "EQ", "CNC", qty, entry, segment="HOLDING"))
            self.set_price(key, price)
        self._indices = [{"name": n, "last": v, "open": v, "high": v, "low": v, "close": v}
                         for n, v in _INDICES]

    def set_price(self, key: str, price: float) -> None:
        price = _tidy(price)
        half = max(STEP, _tidy(price * 0.002))
        self._quotes[key] = Quote(price, _tidy(price - half), _tidy(price + half),
                                  int(time.time()))

    def health(self) -> tuple:
        return True, "Practice prices"

    def prices_flowing(self) -> bool:
        return True

    def feed_alive(self) -> bool:
        return True

    def last_update(self):
        return self.updated

    def step(self) -> None:
        if not self.moving:
            return
        self.updated = time.time()
        for key, quote in list(self._quotes.items()):
            if self.random.random() < 0.3:
                option = " CE:" in key or " PE:" in key
                size = 0.0025 if option else 0.0002     # options swing more than shares
                self.set_price(key, quote.last * (1 + self.random.gauss(0, size)))
        for index in self._indices:
            index["last"] = round(index["last"] * (1 + self.random.gauss(0, 0.00012)), 2)
            index["high"] = max(index["high"], index["last"])
            index["low"] = min(index["low"], index["last"])

    def positions(self) -> list:
        return [replace(leg) for leg in self._legs.values() if leg.quantity]

    def holdings(self) -> list:
        return [replace(leg) for leg in self._holdings]

    def quotes(self) -> dict:
        return dict(self._quotes)

    def indices(self) -> list:
        return [dict(index) for index in self._indices]

    def booked(self) -> list:
        return [{"key": key, "symbol": self._legs[key].symbol, "product": self._legs[key].product,
                 "quantity": self._legs[key].quantity, "booked": amount}
                for key, amount in self._booked.items() if amount]

    def fills_since(self, cursor: int) -> tuple:
        return list(self.exit_log[cursor:]), len(self.exit_log)

    def manual_trade(self, key: str, quantity: int) -> None:
        """A trade made outside the rules, as if on Zerodha or Sensibull."""
        leg, quote = self._legs[key], self._quotes[key]
        price = quote.ask if quantity > 0 else quote.bid
        new_quantity = leg.quantity + quantity
        if leg.quantity * quantity < 0:                # some or all of it is closed: book it
            closed = min(abs(quantity), abs(leg.quantity)) * (1 if leg.quantity > 0 else -1)
            self._booked[key] = round(self._booked.get(key, 0.0)
                                      + (price - leg.entry) * closed * leg.multiplier, 2)
        if leg.quantity * new_quantity < 0:
            leg.entry = price
        elif abs(new_quantity) > abs(leg.quantity):
            added = abs(quantity)
            leg.entry = round((leg.entry * abs(leg.quantity) + price * added)
                              / abs(new_quantity), 4)
        leg.quantity = new_quantity
        self.exit_log.append(Fill(key, quantity, price))

    def offline_fills(self) -> list:
        return []

    def desk(self, mode):
        return DemoDesk(self)

    def place_exit(self, key: str, quantity: int) -> tuple:
        if key in self.reject:
            return False, "Practice broker refused the order"
        leg = self._legs.get(key)
        if leg is None or leg.quantity * quantity >= 0 or abs(quantity) > abs(leg.quantity):
            return False, "Order would not reduce the position"
        self.manual_trade(key, quantity)
        return True, "filled"

    def snapshot(self) -> dict:
        return {"booked": dict(self._booked), "legs": [asdict(leg) for leg in self._legs.values()],
                "quotes": {k: asdict(q) for k, q in self._quotes.items()},
                "fills": [asdict(f) for f in self.exit_log]}

    def restore(self, data: dict) -> None:
        self._booked = dict(data.get("booked", {}))
        self._legs = {d["key"]: Leg(**d) for d in data["legs"]}
        self._quotes.update({k: Quote(**q) for k, q in data["quotes"].items()})
        self.exit_log = [Fill(**f) for f in data["fills"]]
