"""The order desk the exit uses to read and send. Three kinds, one set of methods:

  LiveDesk     real Zerodha: reads, and sends only while the website is Live.
  PretendDesk  Practice on a real account: reads the real positions, orders and GTTs,
               but every order and cancel only happens on paper.
  DemoDesk     the made-up demo broker.
"""
from dataclasses import dataclass, field
from typing import Optional

from algotrade.broker.kite_client import KiteRefused

FINAL = ("COMPLETE", "CANCELLED", "REJECTED")
CANCELLABLE = ("regular", "amo")          # other kinds (cover, iceberg) are left to you


@dataclass
class BookOrder:
    id: str
    key: str                  # "NFO:SYMBOL:PRODUCT"
    side: str                 # BUY or SELL
    quantity: int
    filled: int
    status: str
    tag: str = ""
    variety: str = "regular"
    message: str = ""
    price: float = 0.0

    @property
    def final(self) -> bool:
        return self.status in FINAL

    @property
    def symbol(self) -> str:
        return self.key.split(":")[1]


@dataclass
class Gtt:
    id: int
    target: str               # "NFO:SYMBOL"
    products: tuple
    status: str

    @property
    def symbol(self) -> str:
        return self.target.split(":")[-1]

    def covers(self, key: str) -> bool:
        exchange, symbol, product = key.split(":")
        return self.target == f"{exchange}:{symbol}" and product in self.products


def parse_order(row: dict) -> BookOrder:
    return BookOrder(
        id=str(row["order_id"]), key=f"{row['exchange']}:{row['tradingsymbol']}:{row['product']}",
        side=str(row.get("transaction_type", "")).upper(), quantity=int(row.get("quantity") or 0),
        filled=int(row.get("filled_quantity") or 0), status=str(row.get("status", "")).upper(),
        tag=str(row.get("tag") or ""), variety=str(row.get("variety") or "regular"),
        message=str(row.get("status_message") or ""), price=float(row.get("average_price") or 0))


def parse_gtt(row: dict) -> Gtt:
    condition = row.get("condition") or {}
    return Gtt(id=int(row["id"]), target=f"{condition.get('exchange')}:{condition.get('tradingsymbol')}",
               products=tuple(o.get("product") for o in row.get("orders") or []),
               status=str(row.get("status", "")).lower())


def split(key: str) -> tuple:
    exchange, symbol, product = key.split(":")
    return exchange, symbol, product


class LiveDesk:
    name = "live"

    def __init__(self, broker):
        self.broker, self.client = broker, broker.client

    # ----- reading: always fresh from Zerodha -----

    def positions(self) -> dict:
        net = self.client.get("/portfolio/positions")["net"]
        return {f"{row['exchange']}:{row['tradingsymbol']}:{row['product']}": int(row["quantity"])
                for row in net}

    def orders(self) -> list:
        return [parse_order(row) for row in self.client.get("/orders")]

    def gtts(self) -> list:
        return [parse_gtt(row) for row in self.client.get("/gtt/triggers")]

    def refresh(self) -> None:
        self.broker.refresh_account()

    # ----- writing: the client refuses these unless Live -----

    def send(self, key, side, quantity, tag, autoslice=False) -> tuple:
        exchange, symbol, product = split(key)
        return self.client.place_order(exchange, symbol, side, quantity, product, tag, autoslice)

    def cancel(self, order: BookOrder, stopping=False) -> None:
        if order.variety not in CANCELLABLE:
            raise KiteRefused(f"a {order.variety} order cannot be cancelled here")
        self.client.cancel_order(order.variety, order.id, stopping=stopping)

    def delete_gtt(self, gtt: Gtt) -> None:
        self.client.delete_gtt(gtt.id)


@dataclass
class PretendDesk:
    """Reads the real account, changes nothing on it."""
    reader: LiveDesk
    broker: object
    clock: object
    name: str = "practice"
    sent: list = field(default_factory=list)          # pretend orders, as BookOrder
    cancelled: list = field(default_factory=list)     # real orders and GTTs it pretended to cancel
    taken: dict = field(default_factory=dict)         # pretend position change per key

    def positions(self) -> dict:
        real = self.reader.positions()
        return {key: quantity + self.taken.get(key, 0) for key, quantity in real.items()}

    def orders(self) -> list:
        gone = {item for item in self.cancelled if isinstance(item, str)}
        shown = []
        for order in self.reader.orders():
            if order.id in gone and not order.final:
                order = BookOrder(**{**order.__dict__, "status": "CANCELLED"})
            shown.append(order)
        return shown + [BookOrder(**o.__dict__) for o in self.sent]

    def gtts(self) -> list:
        gone = {item for item in self.cancelled if isinstance(item, int)}
        return [g for g in self.reader.gtts() if g.id not in gone]

    def refresh(self) -> None:
        pass

    def send(self, key, side, quantity, tag, autoslice=False) -> tuple:
        quote = self.broker.quotes().get(key)
        price = quote.last if quote else 0.0
        order_id = f"P{len(self.sent) + 1}"
        self.sent.append(BookOrder(order_id, key, side, quantity, quantity, "COMPLETE", tag,
                                   price=price))
        self.taken[key] = self.taken.get(key, 0) + (quantity if side == "BUY" else -quantity)
        return [order_id], []

    def cancel(self, order: BookOrder, stopping=False) -> None:
        if order.variety not in CANCELLABLE:
            raise KiteRefused(f"a {order.variety} order cannot be cancelled here")
        self.cancelled.append(order.id)

    def delete_gtt(self, gtt: Gtt) -> None:
        self.cancelled.append(gtt.id)


class DemoDesk:
    """For the made-up demo broker: orders fill at once, or are refused when a test says so."""
    name = "demo"

    def __init__(self, broker):
        self.broker = broker
        self.book: list = []

    def positions(self) -> dict:
        return {leg.key: leg.quantity for leg in self.broker.positions()}

    def orders(self) -> list:
        return [BookOrder(**o.__dict__) for o in self.book]

    def gtts(self) -> list:
        return []

    def refresh(self) -> None:
        pass

    def send(self, key, side, quantity, tag, autoslice=False) -> tuple:
        signed = quantity if side == "BUY" else -quantity
        ok, message = self.broker.place_exit(key, signed)
        if not ok:
            raise KiteRefused(message)
        order_id = f"D{len(self.book) + 1}"
        fill = self.broker.exit_log[-1]
        self.book.append(BookOrder(order_id, key, side, quantity, quantity, "COMPLETE", tag,
                                   price=fill.price))
        return [order_id], []

    def cancel(self, order: BookOrder, stopping=False) -> None:
        pass

    def delete_gtt(self, gtt: Gtt) -> None:
        pass
